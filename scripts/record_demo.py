"""Record a real live-demo screen capture of the viewer.

Starts the API server, drives the actual viewer in headless Chromium
(Playwright), types the Vezins coordinates, clicks Ask, and waits for
the computed verdict + before/after chip. Raw recording lands in
outputs/demo-video/live-raw.webm; make_demo_video.py trims/speeds the
waiting part. Nothing is mocked: the answer comes from the live API.
Run: PYTHONPATH=~/workspace/tools/pylibs python3 scripts/record_demo.py
"""
from __future__ import annotations
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "outputs" / "demo-video"
PORT = 8123


def wait_health(timeout=30):
    for _ in range(timeout * 2):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health") as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("server did not start")


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    env = {"PYTHONPATH": str(Path.home() / "workspace/tools/pylibs")}
    import os
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT, env={**os.environ, **env},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(
                viewport={"width": 1280, "height": 720},
                record_video_dir=str(WORK),
                record_video_size={"width": 1280, "height": 720})
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:{PORT}/")
            page.wait_for_timeout(1200)
            # Type the Vezins site like a user would.
            for sel, val in [("#lat", "48.5806"), ("#lon", "-1.2326"),
                             ("#radius", "3000")]:
                page.click(sel)
                page.keyboard.press("Control+a")
                page.keyboard.type(val, delay=90)
                page.wait_for_timeout(350)
            page.click("#q")
            page.keyboard.press("Control+a")
            page.keyboard.type("Was the dam removed, and when?", delay=45)
            page.wait_for_timeout(600)
            page.hover("#go")
            page.wait_for_timeout(400)
            t0 = time.time()
            page.click("#go")
            page.wait_for_timeout(2500)
            page.wait_for_function(
                "() => !document.getElementById('verdict')"
                ".textContent.includes('Computing')",
                timeout=300_000)
            print("ask_seconds", round(time.time() - t0, 1))
            print("verdict", page.text_content("#verdict"))
            print("detail", page.text_content("#detail"))
            page.wait_for_function(
                "() => document.getElementById('chip').style.display==='block'",
                timeout=60_000)
            page.wait_for_timeout(4500)
            page.mouse.wheel(0, 320)
            page.wait_for_timeout(3500)
            ctx.close()
            browser.close()
        videos = sorted(WORK.glob("*.webm"), key=lambda f: f.stat().st_mtime)
        raw = WORK / "live-raw.webm"
        videos[-1].replace(raw)
        print("recorded", raw, raw.stat().st_size)
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
