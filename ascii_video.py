#!/usr/bin/env python3
"""Convert a video file into an animated ASCII-art GIF for GitHub profile READMEs."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ASCII_RAMP = " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
FONT_CANDIDATES = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Monaco.ttf",
    "/Library/Fonts/Courier New.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]


def find_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def probe_video(video_path: str) -> tuple[int, int]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "csv=p=0:s=x",
        video_path,
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    w, h = map(int, out.split("x"))
    return w, h


def render_ascii_gif(
    video_path: str,
    output_path: str,
    cols: int = 80,
    fps: int = 10,
    font_size: int = 10,
    start: float | None = None,
    duration: float | None = None,
    color: bool = False,
    bg_hex: str = "#0d1117",
    fg_hex: str = "#e6edf3",
) -> None:
    w, h = probe_video(video_path)
    # Monospace characters are roughly twice as tall as they are wide
    rows = max(1, round(cols * (h / w) * 0.5))

    font = find_font(font_size)
    bbox = font.getbbox("M")
    char_w = max(1, bbox[2] - bbox[0])
    char_h = max(1, int((bbox[3] - bbox[1]) * 1.25))

    img_w = cols * char_w
    img_h = rows * char_h

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_dir = Path(tmpdir) / "raw"
        ascii_dir = Path(tmpdir) / "ascii"
        raw_dir.mkdir()
        ascii_dir.mkdir()

        ff_cmd = ["ffmpeg", "-y", "-v", "error"]
        if start is not None:
            ff_cmd += ["-ss", str(start)]
        ff_cmd += ["-i", video_path]
        if duration is not None:
            ff_cmd += ["-t", str(duration)]
        ff_cmd += [
            "-vf",
            f"fps={fps},scale={cols}:{rows}:flags=area",
            str(raw_dir / "frame_%05d.png"),
        ]
        subprocess.run(ff_cmd, check=True)

        frames = sorted(raw_dir.glob("frame_*.png"))
        if not frames:
            raise RuntimeError("No frames were extracted from the video.")

        ramp = np.array(list(ASCII_RAMP))
        ramp_len = len(ramp) - 1

        for idx, frame_path in enumerate(frames, start=1):
            src = Image.open(frame_path).convert("RGB")
            arr = np.asarray(src, dtype=np.float32)
            # Perceptual luminance
            lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
            indices = np.clip((lum / 255.0 * ramp_len).round().astype(int), 0, ramp_len)

            canvas = Image.new("RGB", (img_w, img_h), bg_hex)
            draw = ImageDraw.Draw(canvas)

            if color:
                for y in range(rows):
                    py = y * char_h
                    for x in range(cols):
                        ch = ramp[indices[y, x]]
                        if ch == " ":
                            continue
                        r, g, b = int(arr[y, x, 0]), int(arr[y, x, 1]), int(arr[y, x, 2])
                        draw.text((x * char_w, py), ch, font=font, fill=(r, g, b))
            else:
                fg_rgb = tuple(int(fg_hex.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
                for y in range(rows):
                    py = y * char_h
                    for x in range(cols):
                        ch = ramp[indices[y, x]]
                        if ch == " ":
                            continue
                        scale = lum[y, x] / 255.0
                        r = int(fg_rgb[0] * scale)
                        g = int(fg_rgb[1] * scale)
                        b = int(fg_rgb[2] * scale)
                        draw.text((x * char_w, py), ch, font=font, fill=(r, g, b))

            canvas.save(ascii_dir / f"ascii_{idx:05d}.png")

        if output_path.lower().endswith(".webp"):
            webp_frames = [Image.open(p) for p in sorted(ascii_dir.glob("ascii_*.png"))]
            webp_frames[0].save(
                output_path,
                format="WEBP",
                save_all=True,
                append_images=webp_frames[1:],
                duration=round(1000 / fps),
                loop=0,
                quality=75,
                method=4,
            )
        else:
            # Encode high-quality, compact animated GIF via ffmpeg palettegen/paletteuse
            max_colors = 128 if color else 32
            palette_path = Path(tmpdir) / "palette.png"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-framerate",
                    str(fps),
                    "-i",
                    str(ascii_dir / "ascii_%05d.png"),
                    "-vf",
                    f"palettegen=max_colors={max_colors}:stats_mode=diff",
                    str(palette_path),
                ],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-framerate",
                    str(fps),
                    "-i",
                    str(ascii_dir / "ascii_%05d.png"),
                    "-i",
                    str(palette_path),
                    "-lavfi",
                    "paletteuse=dither=none",
                    "-loop",
                    "0",
                    output_path,
                ],
                check=True,
            )

    size_mb = os.path.getsize(output_path) / (1024 * 1024)
    print(f"Created {output_path} ({len(frames)} frames, {img_w}x{img_h}px, {size_mb:.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert video to ASCII animated GIF for GitHub README.")
    parser.add_argument("video", help="Input video file path")
    parser.add_argument("-o", "--output", default="ascii-video.gif", help="Output GIF path")
    parser.add_argument("--cols", type=int, default=80, help="ASCII width in characters (default: 80)")
    parser.add_argument("--fps", type=int, default=10, help="Frames per second (default: 10)")
    parser.add_argument("--font-size", type=int, default=10, help="Font size in px (default: 10)")
    parser.add_argument("--start", type=float, default=None, help="Start time in seconds")
    parser.add_argument("--duration", type=float, default=None, help="Duration in seconds")
    parser.add_argument("--color", action="store_true", help="Render colored ASCII")
    parser.add_argument("--bg", default="#0d1117", help="Background hex color (default: #0d1117)")
    parser.add_argument("--fg", default="#e6edf3", help="Foreground hex color for monochrome (default: #e6edf3)")
    args = parser.parse_args()

    render_ascii_gif(
        video_path=args.video,
        output_path=args.output,
        cols=args.cols,
        fps=args.fps,
        font_size=args.font_size,
        start=args.start,
        duration=args.duration,
        color=args.color,
        bg_hex=args.bg,
        fg_hex=args.fg,
    )


if __name__ == "__main__":
    main()
