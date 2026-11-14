"""Compose recorded frames into rfa-demo.mp4: caption band, per-scene timing, one encoded file per scene."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
HERE = REPO / ".dev" / "demo"
FRAMES = HERE / "frames"
OUT = HERE / "composed"
SCENES = HERE / "scenes"
FONTS = REPO / "frontend" / "node_modules" / "@fontsource" / "ibm-plex-sans" / "files"
W, H, BAND = 1920, 1080, 120

# scene -> target seconds (the demonstration script's pacing, leaving room for narration)
TARGET = {1: 10, 2: 18, 3: 14, 4: 46, 5: 26, 6: 24, 7: 44, 8: 40, 9: 28, 10: 20, 11: 32, 12: 16, 13: 26, 14: 24, 15: 12}
FADE_SCENES = {1, 15}

LABEL_FONT = ImageFont.truetype(str(FONTS / "ibm-plex-sans-latin-600-normal.woff"), 27)
TEXT_FONT = ImageFont.truetype(str(FONTS / "ibm-plex-sans-latin-400-normal.woff"), 30)
INK, LABEL, TEXT, RULE = (29, 43, 58), (156, 195, 214), (255, 255, 255), (70, 88, 106)


def wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if font.getlength(trial) <= width:
            line = trial
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def band(label: str, caption: str) -> Image.Image:
    img = Image.new("RGB", (W, BAND), INK)
    d = ImageDraw.Draw(img)
    left, col = 56, 430
    label_lines = wrap(label, LABEL_FONT, col - 24)
    ly = (BAND - 34 * len(label_lines)) // 2 - 2
    for i, ln in enumerate(label_lines):
        d.text((left, ly + i * 34), ln, font=LABEL_FONT, fill=LABEL)
    d.line([(left + col, 26), (left + col, BAND - 26)], fill=RULE, width=2)
    x = left + col + 32
    lines = wrap(caption, TEXT_FONT, W - x - 56)
    if len(lines) > 2:
        raise SystemExit(f"caption too long for two lines: {caption}")
    ty = (BAND - 40 * len(lines)) // 2 - 3
    for i, ln in enumerate(lines):
        d.text((x, ty + i * 40), ln, font=TEXT_FONT, fill=TEXT)
    return img


def compose_frames(frames: list[dict]) -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    cache: dict[tuple[str, str], Image.Image] = {}
    for f in frames:
        src = Image.open(FRAMES / f["file"]).convert("RGB")
        if f["full"]:
            canvas = src.resize((W, H)) if src.size != (W, H) else src
        else:
            canvas = Image.new("RGB", (W, H), INK)
            canvas.paste(src.resize((W, H - BAND)) if src.size != (W, H - BAND) else src, (0, 0))
            key = (f["label"], f["caption"])
            if key not in cache:
                cache[key] = band(*key)
            canvas.paste(cache[key], (0, H - BAND))
        canvas.save(OUT / f["file"], quality=92)


def timings(frames: list[dict]) -> list[dict]:
    out = []
    for scene in sorted({f["scene"] for f in frames}):
        fs = [dict(f) for f in frames if f["scene"] == scene]
        motion = sum(f["hold"] for f in fs if f["hold"] < 0.5)
        holds = sum(f["hold"] for f in fs if f["hold"] >= 0.5)
        target = TARGET.get(scene, motion + holds)
        factor = max(1.0, (target - motion) / holds) if holds else 1.0
        for f in fs:
            if f["hold"] >= 0.5:
                f["hold"] = round(f["hold"] * factor, 3)
        out.extend(fs)
        print(
            f"scene {scene:2d}: motion {motion:5.1f} s, holds {holds:5.1f} s x {factor:.2f} -> {motion + holds * factor:5.1f} s"
        )
    return out


def encode(frames: list[dict]) -> list[Path]:
    if SCENES.exists():
        shutil.rmtree(SCENES)
    SCENES.mkdir()
    files = []
    for scene in sorted({f["scene"] for f in frames}):
        fs = [f for f in frames if f["scene"] == scene]
        listing = SCENES / f"s{scene:02d}.txt"
        lines = []
        for f in fs:
            lines.append(f"file '{OUT / f['file']}'")
            lines.append(f"duration {f['hold']}")
        lines.append(f"file '{OUT / fs[-1]['file']}'")
        listing.write_text("\n".join(lines) + "\n")
        total = sum(f["hold"] for f in fs)
        vf = "fps=30,format=yuv420p"
        if scene in FADE_SCENES:
            vf += f",fade=t=in:st=0:d=0.6,fade=t=out:st={total - 0.6:.2f}:d=0.6"
        tmp, final = SCENES / f"s{scene:02d}.tmp.mp4", SCENES / f"s{scene:02d}.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-vf",
            vf,
            "-t",
            f"{total:.3f}",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "30",
            "-movflags",
            "+faststart",
            str(tmp),
        ]
        subprocess.run(cmd, check=True)
        os.replace(tmp, final)
        files.append(final)
        print(f"encoded scene {scene}: {total:.1f} s")
    return files


def join(files: list[Path], target: Path) -> None:
    listing = SCENES / "all.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in files))
    video = SCENES / "video.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(video)],
        check=True,
    )
    tmp = target.with_suffix(".tmp.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(tmp),
        ],
        check=True,
    )
    os.replace(tmp, target)


if __name__ == "__main__":
    frames = json.loads((HERE / "frames.json").read_text())
    timed = timings(frames)
    if "--plan" in sys.argv:
        print(f"total {sum(f['hold'] for f in timed):.1f} s")
        raise SystemExit
    compose_frames(timed)
    if "--frames-only" in sys.argv:
        raise SystemExit
    files = encode(timed)
    join(files, HERE / "rfa-demo.mp4")
    print("done", HERE / "rfa-demo.mp4")
