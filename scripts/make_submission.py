"""Build the Topcoder submission ZIP (structure only; does not submit).

Includes: source, tests, Docker, README, method note, demo script and
development outputs. Excludes: .env, caches, __pycache__, .git internals
are kept out; repository history ships as `git log` text + the repo can be
re-cloned from the included source. Run: python3 scripts/make_submission.py
"""
from __future__ import annotations
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "satellite-change-detection-assistant.zip"
INCLUDE_DIRS = ["app", "static", "tests", "docs", "scripts",
                "outputs/development"]
INCLUDE_EXTRA = ["outputs/benchmark.json"]
INCLUDE_FILES = ["README.md", "Dockerfile", "docker-compose.yml",
                 "requirements.txt", "requirements-dev.txt", ".env.example",
                 ".gitignore"]
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".git", "dist"}


def main():
    OUT.parent.mkdir(exist_ok=True)
    try:
        log = subprocess.run(["git", "log", "--oneline", "--all"],
                             cwd=ROOT, capture_output=True, text=True,
                             timeout=30).stdout
    except Exception:
        log = ""
    count = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in INCLUDE_FILES:
            p = ROOT / name
            if p.exists():
                zf.write(p, name); count += 1
        for name in INCLUDE_EXTRA:
            p = ROOT / name
            if p.exists():
                zf.write(p, name); count += 1
        for d in INCLUDE_DIRS:
            for p in sorted((ROOT / d).rglob("*")):
                if p.is_file() and not SKIP_PARTS.intersection(p.parts):
                    zf.write(p, str(p.relative_to(ROOT))); count += 1
        if log:
            zf.writestr("GIT_HISTORY.txt", log); count += 1
        zf.writestr("SUBMISSION_README.txt",
                    "Satellite Change Detection Assistant — Topcoder submission.\n"
                    "Run: docker compose up --build  (viewer+API :8000)\n"
                    "Tests: pip install -r requirements-dev.txt && pytest -q\n"
                    "Method note: docs/method-note.md\n"
                    "Development validation: outputs/development/summary.md\n"
                    "Demo video script: docs/demo-video-script.md "
                    "Demo video: https://youtu.be/jNn7GKkaxPI\n"
                    "Code: https://github.com/MasIndra1986/"
                    "satellite-change-detection-assistant\n"
                    "No credentials or API keys are included or required.\n")
        count += 1
    print(f"{OUT}  files={count}  bytes={OUT.stat().st_size}")


if __name__ == "__main__":
    main()
