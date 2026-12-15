"""Frame sequence -> animated file (MP4 via ffmpeg, GIF/WebP via Pillow)."""
from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path


def find_ffmpeg() -> str | None:
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def encode_frames(frames: list[bytes], *, fps: int, output_format: str, path: Path, loop: bool = True) -> None:
    fmt = (output_format or "mp4").strip().lower()
    if fmt in ("mp4", "webm"):
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError(
                "ffmpeg not found. Install `imageio-ffmpeg` (Python package) or system ffmpeg to export MP4."
            )
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-framerate",
            str(int(fps)),
            "-i",
            "-",
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        ]
        if fmt == "webm":
            cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "32", "-pix_fmt", "yuv420p"]
        else:
            cmd += [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "18",
                "-preset",
                "medium",
                "-movflags",
                "+faststart",
            ]
        cmd.append(str(path))
        proc = subprocess.run(cmd, input=b"".join(frames), capture_output=True, timeout=240)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {proc.stderr.decode('utf-8', 'replace')[-800:]}")
        return

    if fmt not in ("gif", "webp"):
        raise ValueError("output_format must be 'mp4', 'webm', 'gif' or 'webp'.")

    from PIL import Image

    imgs = [Image.open(io.BytesIO(f)).convert("RGBA") for f in frames]
    duration = max(20, int(round(1000 / max(1, int(fps)))))
    if fmt == "gif":
        # Composite onto white and quantize for a clean, small GIF.
        flat = []
        for im in imgs:
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            flat.append(bg.convert("P", palette=Image.Palette.ADAPTIVE))
        flat[0].save(
            path,
            format="GIF",
            save_all=True,
            append_images=flat[1:],
            duration=duration,
            loop=0 if loop else 1,
            optimize=True,
            disposal=2,
        )
    else:
        imgs[0].save(
            path,
            format="WEBP",
            save_all=True,
            append_images=imgs[1:],
            duration=duration,
            loop=0 if loop else 1,
            quality=88,
            method=4,
        )
