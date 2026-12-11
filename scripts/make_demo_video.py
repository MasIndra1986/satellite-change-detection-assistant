"""Build the <=5 min demo video: hook, REAL live viewer recording, verdict.

Live segment comes from scripts/record_demo.py (actual viewer driven in
Chromium against the live API; waiting time is sped up and labelled).
Slides are rendered with Pillow from real validation artefacts; all
on-screen text is human sentences, never raw Python structures.
Narration: Piper en_US-lessac-medium, calm tempo, loudnorm -16 LUFS.
Captions are wrapped by measured pixel width so nothing is cut off;
segments fade cleanly (re-encoded concat, no stream-copy glitches).
Output: docs/demo-video.mp4. Do not upload without owner approval.
Run: PYTHONPATH=~/workspace/tools/pylibs python3 scripts/make_demo_video.py
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo-video.mp4"
WORK = ROOT / "outputs" / "demo-video"
LIVE_RAW = WORK / "live-raw.webm"
W, H = 1280, 720
BG, FG, ACCENT, MUTED = (13, 27, 42), (240, 244, 248), (64, 196, 255), (160, 175, 190)
VIDEO_LINK = "youtu.be/E9u_1dsENgg"
GITHUB_LINK = "github.com/MasIndra1986/satellite-change-detection-assistant"


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    path = "/usr/share/fonts/truetype/dejavu/" + name
    return ImageFont.truetype(path, size) if Path(path).exists() \
        else ImageFont.load_default()


def wrap_px(draw, text, fnt, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def caption_bar(img, caption):
    d = ImageDraw.Draw(img)
    fnt = font(23)
    lines = wrap_px(d, caption, fnt, W - 80)
    bar_h = 26 + 30 * len(lines)
    d.rectangle([0, H - bar_h, W, H], fill=(0, 0, 0))
    y = H - bar_h + 13
    for line in lines:
        d.text((40, y), line, font=fnt, fill=(255, 255, 180))
        y += 30
    return img


def slide(title, body_lines, caption, image=None, title_size=44):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=ACCENT)
    y = 42
    for line in wrap_px(d, title, font(title_size, True), W - 120):
        d.text((60, y), line, font=font(title_size, True), fill=FG)
        y += title_size + 10
    y += 18
    if image and Path(image).exists():
        pic = Image.open(image).convert("RGB")
        pic.thumbnail((640, 400))
        img.paste(pic, (60, y))
        x, max_w = 60 + pic.width + 34, W - (60 + pic.width + 34) - 50
        for line in body_lines:
            for part in wrap_px(d, line, font(26), max_w):
                d.text((x, y), part, font=font(26), fill=FG)
                y += 36
            y += 12
    else:
        for line in body_lines:
            for part in wrap_px(d, line, font(30), W - 120):
                d.text((60, y), part, font=font(30), fill=FG)
                y += 42
            y += 14
    return caption_bar(img, caption)


def water_chart(vez):
    """Bar chart of the real Vezins water-area series."""
    obs = vez["observations"]
    img = Image.new("RGB", (640, 400), (18, 40, 61))
    d = ImageDraw.Draw(img)
    peak = max(o["water_area_ha"] for o in obs)
    bw = 640 // (len(obs) * 2)
    for i, o in enumerate(obs):
        h = int(205 * o["water_area_ha"] / peak)
        x = 40 + i * bw * 2
        d.rectangle([x, 292 - h, x + bw, 292], fill=ACCENT)
        d.text((x, 298), o["date"][:4], font=font(20), fill=FG)
        d.text((x, 292 - h - 28), f"{o['water_area_ha']:.1f}",
               font=font(20, True), fill=FG)
    d.text((40, 8), "Water area (hectares)", font=font(22, True), fill=MUTED)
    # Honest sampling note: the early drop is reservoir emptying that
    # preceded dismantling, not the removal itself (summary.md series:
    # same-season Jun-Sep composites 2016/2017/2018/2021/2022).
    for i, line in enumerate([
            "Summer composites (Jun-Sep), not monthly.",
            "2017-2018 drop = reservoir emptying;",
            "dismantling followed in 2019-2020."]):
        d.text((40, 326 + 23 * i), line, font=font(18), fill=MUTED)
    path = WORK / "vezins-chart.png"
    img.save(path)
    return path


def gelt_card():
    """Real Gelt before/after chip with its actual Uncertain verdict."""
    src = Image.open(ROOT / "outputs/development/gelt-weir-uk"
                     / "before_after.png").convert("RGB")
    half = src.width // 2
    img = Image.new("RGB", (640, 400), (18, 40, 61))
    d = ImageDraw.Draw(img)
    for i, label in enumerate(["2023", "2025"]):
        chip = src.crop((i * half + 2, 0, (i + 1) * half - 2, src.height))
        chip = chip.resize((296, 296), Image.NEAREST)
        x = 16 + i * 312
        img.paste(chip, (x, 44))
        d.text((x, 12), label, font=font(22, True), fill=FG)
    d.text((16, 352), "Status both periods: Uncertain + needs_review",
           font=font(21, True), fill=(255, 209, 102))
    path = WORK / "gelt-uncertain.png"
    img.save(path)
    return path


def human_window(window):
    months = ["January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December"]
    def fmt(span):
        start = span.split("..")[0]
        return f"{months[int(start[5:7]) - 1]} {start[:4]}"
    return (f"Still present in {fmt(window['after'])}; "
            f"gone by {fmt(window['before_or_on'])}.")


def segments():
    results = json.loads((ROOT / "outputs/development/results.json").read_text())
    removals = [r for r in results if r["kind"] == "removal"]
    before_ok = sum(r["before_correct"] for r in removals)
    after_ok = sum(r["after_correct"] for r in removals)
    vez = next(r for r in results if r["name"] == "vezins-france")
    bench = json.loads((ROOT / "outputs/benchmark.json").read_text())
    cold = max(b["cold_seconds"] for b in bench)
    tests = subprocess.run(["grep", "-rh", "^def test_", "tests"],
                           cwd=ROOT, capture_output=True, text=True
                           ).stdout.count("def test_")
    first = vez["observations"][0]["water_area_ha"]
    last = vez["observations"][-1]["water_area_ha"]
    return [
        ("slide", "A dam vanished. The satellite saw it.",
         [f"Vezins Dam, France: reservoir water {first:.0f} hectares "
          f"down to {last:.1f} hectares.",
          "A chatbot would guess. We compute the evidence,",
          "and when evidence is weak, we say Uncertain."],
         "A dam vanished in France. A chatbot would guess what happened. "
         "We compute it from satellite evidence, and when the evidence is "
         "weak, we say Uncertain.", None),
        ("live", None, None,
         "This is the real viewer, not a slide. We enter the Vezins "
         "coordinates, ask whether the dam was removed, and click Ask. "
         "Sentinel scenes are fetched, clouds masked, and the verdict "
         "computed. Waiting is sped up. Barrier removed: absent, with "
         "before and after imagery.", None),
        ("slide", "The verdict, in plain words",
         ["Barrier status: Absent.",
          human_window(vez["removal_window"]),
          "Recorded removal, 2019 to 2020, falls inside that window.",
          "Association in time is not proof of causality."],
         "The verdict in plain words: the barrier is absent. It was still "
         "present in June twenty sixteen and gone by June twenty twenty "
         "two. The recorded removal falls inside that window. The chart "
         "uses summer composites, and its early drop is reservoir "
         "emptying, before dismantling in twenty nineteen to twenty "
         "twenty.",
         water_chart(vez)),
        ("slide", "Why not Earth Engine or a chatbot?",
         ["Earth Engine: a powerful toolbox you must code yourself.",
          "A chatbot: fluent text, no measurement, no uncertainty.",
          "Ours: one command, computed indicators, evidence attached,",
          "and Uncertain when the data cannot support an answer."],
         "Earth Engine is a toolbox you code yourself. A chatbot gives "
         "fluent text with no measurement. Ours runs with one command, "
         "attaches its evidence, and says Uncertain when data is weak.",
         None),
        ("slide", "Honest validation, 10 sites, 7 countries",
         [f"Removals read Absent after: {after_ok} of {len(removals)}; "
          f"Present before: {before_ok} of {len(removals)}.",
          "No-change control stays Present.",
          "Sub-pixel weir stays Uncertain.",
          f"Cold question {cold:.0f} seconds, budget 180. Cached: instant.",
          f"{tests} automated tests. No hard-coded answers."],
         "Validation is honest. Most removals are read correctly, the "
         "no-change control stays present, and the sub-pixel weir stays "
         "Uncertain. No hard-coded answers anywhere.", None),
        ("slide", "Proof it can say Uncertain",
         ["Old Water Weir, River Gelt, England.",
          "Weir about 1 by 8 metres: below one 10 m pixel.",
          "2023 and 2025 both return Uncertain.",
          "When it can't see clearly, it says Uncertain \u2014 not a guess."],
         "Proof: this sub-pixel Gelt weir returns Uncertain in both "
         "observations. When it can't see clearly, it says Uncertain, "
         "not a guess.",
         gelt_card()),
        ("slide", "Try it yourself",
         ["Indra Setiawan",
          "docker compose up",
          "Then open localhost:8000 and ask your own question.",
          f"Code: {GITHUB_LINK}",
          f"Demo video: {VIDEO_LINK}"],
         "Built by Eendra Suh-tee-AH-wahn. Run docker compose up, open "
         "localhost eight thousand, and verify every number yourself.",
         None),
    ]


def narrate(text, wav):
    voice = os.environ.get(
        "PIPER_VOICE",
        str(Path.home() / "workspace/tools/piper-voices/en_US-lessac-medium.onnx"))
    env = dict(os.environ)
    pylibs = str(Path.home() / "workspace/tools/pylibs")
    env["PYTHONPATH"] = pylibs + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run([sys.executable, "-m", "piper", "-m", voice,
                    "--length-scale", "1.18", "--sentence-silence", "0.55",
                    "-f", str(wav)], input=text, text=True, check=True,
                   capture_output=True, env=env)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout
    return float(out.strip())


def live_clip(target_seconds, out):
    """Trim the real recording: typing/click, sped-up wait, verdict."""
    total = duration(LIVE_RAW)
    result_start = total - 8.5
    parts = []
    specs = [(0.3, 10.0, 1.0), (10.0, result_start, 40.0),
             (result_start, total - 0.2, 1.0)]
    for i, (start, end, speed) in enumerate(specs):
        part = WORK / f"live-part{i}.mp4"
        vf = f"setpts=PTS/{speed},fps=24,scale={W}:{H}"
        if speed > 1:
            vf += (",drawtext=text='Computing from Sentinel imagery "
                   "(sped up)':fontsize=34:fontcolor=white:"
                   "box=1:boxcolor=black@0.65:boxborderw=12:x=40:y=h-90")
        subprocess.run(["ffmpeg", "-y", "-ss", str(start), "-to", str(end),
                        "-i", str(LIVE_RAW), "-vf", vf, "-an",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(part)],
                       check=True, capture_output=True)
        parts.append(part)
    listing = WORK / "live-concat.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    joined = WORK / "live-joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i",
                    str(listing), "-c", "copy", str(joined)],
                   check=True, capture_output=True)
    # Fit exactly to narration length (gentle speed change only).
    factor = duration(joined) / target_seconds
    subprocess.run(["ffmpeg", "-y", "-i", str(joined), "-vf",
                    f"setpts=PTS/{factor:.4f},fps=24", "-an",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
                   check=True, capture_output=True)
    print("live clip", duration(out), "target", target_seconds)


def main():
    if not LIVE_RAW.exists():
        raise SystemExit("live recording missing; run scripts/record_demo.py")
    WORK.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, (kind, title, body, narration, image) in enumerate(segments()):
        wav = WORK / f"seg{i}.wav"
        narrate(narration, wav)
        secs = duration(wav)
        mp4 = WORK / f"seg{i}.mp4"
        fade = (f"fade=t=in:st=0:d=0.25,"
                f"fade=t=out:st={max(secs - 0.25, 0):.2f}:d=0.25")
        if kind == "live":
            clip = WORK / "live-clip.mp4"
            live_clip(secs, clip)
            # Burn the same caption bar style over the recording.
            cap = Image.new("RGB", (W, H), (0, 0, 0))
            caption_bar(cap, narration)
            bar = WORK / "live-caption.png"
            cap.crop((0, H - 140, W, H)).save(bar)
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(clip), "-loop", "1", "-i", str(bar),
                 "-i", str(wav), "-filter_complex",
                 f"[0:v]scale=1031:580,pad={W}:{H}:124:0:color=0x0d1b2a[bg];"
                 f"[bg][1:v]overlay=0:{H - 140},{fade}[v]",
                 "-map", "[v]", "-map", "2:a", "-c:v", "libx264",
                 "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p",
                 "-r", "24", "-t", f"{secs:.3f}", str(mp4)],
                check=True, capture_output=True)
        else:
            png = WORK / f"seg{i}.png"
            caption = narration.replace("Eendra Suh-tee-AH-wahn",
                                        "Indra Setiawan")
            slide(title, body, caption, image).save(png)
            subprocess.run(
                ["ffmpeg", "-y", "-loop", "1", "-i", str(png), "-i", str(wav),
                 "-vf", fade, "-c:v", "libx264", "-tune", "stillimage",
                 "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p",
                 "-r", "24", "-t", f"{secs:.3f}", str(mp4)],
                check=True, capture_output=True)
        print(i, kind, round(secs, 1))
        parts.append(mp4)
    listing = WORK / "concat.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    raw = WORK / "concat-raw.mp4"
    # Re-encode on concat: stream copy caused transition glitches.
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i",
                    str(listing), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-r", "24", "-c:a", "aac", "-b:a", "128k", str(raw)],
                   check=True, capture_output=True)
    measure = subprocess.run(
        ["ffmpeg", "-i", str(raw), "-vn", "-af",
         "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
         "-f", "null", "-"], capture_output=True, text=True)
    blob = measure.stderr[measure.stderr.rindex("{"):]
    stats = json.loads(blob[:blob.index("}") + 1])
    print("loudnorm measured:", stats)
    af = ("loudnorm=I=-16:TP=-1.5:LRA=11"
          f":measured_I={stats['input_i']}:measured_TP={stats['input_tp']}"
          f":measured_LRA={stats['input_lra']}"
          f":measured_thresh={stats['input_thresh']}"
          f":offset={stats['target_offset']}:linear=true")
    subprocess.run(["ffmpeg", "-y", "-i", str(raw), "-c:v", "copy",
                    "-af", af, "-c:a", "aac", "-b:a", "160k",
                    "-ar", "48000", str(OUT)],
                   check=True, capture_output=True)
    print(OUT, duration(OUT), OUT.stat().st_size)


if __name__ == "__main__":
    main()
