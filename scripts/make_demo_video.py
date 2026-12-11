"""Build the <=5 min demo video from real artefacts + English TTS.

Slides are rendered with Pillow (title, viewer, before/after chips from
outputs/development, evidence JSON excerpt, validation table, tests).
Narration is synthesised with Piper TTS (en_US-lessac-medium, a clear
natural en-US voice; flite was replaced after review found it muffled),
then loudness-normalised with ffmpeg loudnorm (two-pass, I=-16 LUFS,
TP=-1.5 dB) so speech is loud and intelligible. Captions are burned
into each slide. Output: docs/demo-video.mp4 (link added at upload time).
Run: PYTHONPATH=~/workspace/tools/pylibs python3 scripts/make_demo_video.py
Voice model: $PIPER_VOICE or ~/workspace/tools/piper-voices/en_US-lessac-medium.onnx
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo-video.mp4"
WORK = ROOT / "outputs" / "demo-video"
W, H = 1280, 720
BG, FG, ACCENT, MUTED = (13, 27, 42), (240, 244, 248), (64, 196, 255), (160, 175, 190)


def font(size, bold=False):
    names = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
             "NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"]
    for base in ("/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/truetype/noto/"):
        for name in names:
            if Path(base + name).exists():
                return ImageFont.truetype(base + name, size)
    return ImageFont.load_default()


def slide(title, body_lines, caption, image=None):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=ACCENT)
    d.text((60, 42), title, font=font(44, True), fill=FG)
    y = 130
    if image and Path(image).exists():
        pic = Image.open(image).convert("RGB")
        pic.thumbnail((700, 430))
        img.paste(pic, (60, y))
        x = 60 + pic.width + 30
        for line in body_lines:
            for part in textwrap.wrap(line, 30):
                d.text((x, y), part, font=font(25), fill=FG); y += 34
            y += 10
    else:
        for line in body_lines:
            for part in textwrap.wrap(line, 88):
                d.text((60, y), part, font=font(29), fill=FG); y += 40
            y += 12
    d.rectangle([0, H - 92, W, H], fill=(0, 0, 0))
    cy = H - 82
    for part in textwrap.wrap(caption, 104)[:2]:
        d.text((40, cy), part, font=font(23), fill=(255, 255, 180)); cy += 30
    return img


def segments():
    results = json.loads((ROOT / "outputs/development/results.json").read_text())
    removals = [r for r in results if r["kind"] == "removal"]
    before_ok = sum(r["before_correct"] for r in removals)
    after_ok = sum(r["after_correct"] for r in removals)
    vez = next(r for r in results if r["name"] == "vezins-france")
    bench = json.loads((ROOT / "outputs/benchmark.json").read_text())
    cold = max(b["cold_seconds"] for b in bench)
    tests = subprocess.run(["grep", "-rh", "^def test_", "tests"],
                           cwd=ROOT, capture_output=True, text=True).stdout.count("def test_")
    return [
        ("Satellite Change Detection Assistant",
         ["Evidence-first answers about change at a place.",
          "River barrier removed? Flood, vegetation, burn, urban change?",
          "Computed satellite evidence only. Weak evidence: Uncertain."],
         "Satellite Change Detection Assistant. It answers questions about "
         "change at a place, including whether a river barrier was removed, "
         "using only computed satellite evidence. If the evidence is weak, "
         "it says Uncertain.", None),
        ("One command, no credentials",
         ["docker compose up  ->  API + viewer on port 8000",
          "Sentinel-2 L2A + Sentinel-1 RTC via Microsoft Planetary Computer",
          "Public STAC + SAS token endpoint. No GPU, no API keys."],
         "One command starts the API and viewer. No credentials and no GPU: "
         "Sentinel one and two come from the public Microsoft Planetary "
         "Computer catalogue.", None),
        ("Ask the viewer",
         ["Latitude 48.5806, longitude -1.2326, radius 3000 m",
          "Question: Was the dam removed, and when?",
          "Up to 3 Sentinel-2 + 2 Sentinel-1 scenes per period,",
          "cloud-masked, median-composited."],
         "We ask about the Vezins dam on the Selune in France, removed in "
         "twenty nineteen to twenty twenty. Scenes are cloud masked and "
         "median composited per period.", None),
        ("Before / after evidence",
         [f"Water series (ha): {' -> '.join(str(o['water_area_ha']) for o in vez['observations'])}",
          "MNDWI + AWEIsh shadow-water rescue",
          "Sentinel-1 flood minus permanent water",
          "Every number carries its valid-pixel fraction."],
         "Water area collapses as the reservoir drains. Flood area is "
         "reported minus permanent water, so the river itself is not "
         "counted as flood.",
         ROOT / "outputs/development/vezins-france/before_after.png"),
        ("Barrier verdict",
         [f"Status: {vez['status']}",
          f"Removal window: {vez['removal_window']}",
          "Channel continuity + impoundment ratio,",
          "OSM centreline reaches. Association is not causality."],
         "Barrier status comes from channel continuity and the upstream "
         "downstream impoundment ratio, with the removal window between "
         "observations. Association is reported separately from causality.",
         ROOT / "outputs/development/roche-qui-boit-france/before_after.png"),
        ("Evidence in every answer",
         ["Scene IDs, thresholds + bimodality diagnostics",
          "Outputs: COG, GeoJSON, PNG chip, answers JSONL",
          "Method, limitations, needs_review flag"],
         "Every answer carries its evidence: scene identifiers, thresholds "
         "with calibration diagnostics, method and limitations. Outputs "
         "are cloud optimized GeoTIFF, GeoJSON, a PNG chip and JSONL.", None),
        ("Honest validation",
         [f"{len(results)} development sites, 7 countries",
          f"Removals: Present before {before_ok}/{len(removals)}, "
          f"Absent after {after_ok}/{len(removals)}",
          "No-change control stays Present;",
          "sub-pixel weir stays Uncertain.",
          f"Cold question {cold:.0f}s (budget 180s), cached instant.",
          f"{tests} automated tests. No hard-coded answers."],
         "Validation is reported honestly, including Uncertain results. "
         "The no change control stays Present and the sub pixel weir stays "
         "Uncertain. No hard coded answers anywhere.", None),
    ]


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, (title, body, narration, image) in enumerate(segments()):
        png = WORK / f"seg{i}.png"
        slide(title, body, narration, image).save(png)
        wav = WORK / f"seg{i}.wav"
        voice = os.environ.get(
            "PIPER_VOICE",
            str(Path.home() / "workspace/tools/piper-voices/en_US-lessac-medium.onnx"))
        env = dict(os.environ)
        pylibs = str(Path.home() / "workspace/tools/pylibs")
        env["PYTHONPATH"] = pylibs + os.pathsep + env.get("PYTHONPATH", "")
        # Calm explaining tempo: length-scale 1.18 = ~18% slower than
        # normal, 0.55 s silence after each sentence, word by word clear.
        subprocess.run([sys.executable, "-m", "piper", "-m", voice,
                        "--length-scale", "1.18",
                        "--sentence-silence", "0.55",
                        "-f", str(wav)], input=narration, text=True,
                       check=True, capture_output=True, env=env)
        mp4 = WORK / f"seg{i}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", str(png),
                        "-i", str(wav), "-c:v", "libx264", "-tune", "stillimage",
                        "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p",
                        "-r", "24", "-shortest", str(mp4)],
                       check=True, capture_output=True)
        parts.append(mp4)
    listing = WORK / "concat.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    raw = WORK / "concat-raw.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i",
                    str(listing), "-c", "copy", str(raw)],
                   check=True, capture_output=True)
    # Two-pass loudnorm: measure, then apply with measured values so the
    # narration lands at -16 LUFS integrated, true peak -1.5 dB.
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
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration,size", "-of", "json", str(OUT)],
                           capture_output=True, text=True)
    print(OUT, probe.stdout)


if __name__ == "__main__":
    main()
