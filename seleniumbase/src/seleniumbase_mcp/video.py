"""Screenshot based video recording.

Selenium cannot record video natively. This recorder grabs frames in a
background thread and encodes them with ffmpeg when available, falling back to
an animated GIF (and telling the caller about the substituted extension).
"""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


class VideoRecorder:
    def __init__(
        self,
        session: Any,
        path: Path,
        size: dict[str, int] | None = None,
        fps: int = 25,
        cursor: bool = False,
    ):
        self.session = session
        self.path = Path(path)
        self.size = size or {}
        self.fps = max(1, min(int(fps or 25), 30))
        self.cursor = cursor
        self.frames: list[Path] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._dir: Path | None = None
        self._started = time.time()
        self._errors = 0

    def start(self) -> None:
        self._dir = Path(tempfile.mkdtemp(prefix="seleniumbase-mcp-video-"))
        self._thread = threading.Thread(target=self._run, name="sbmcp-video", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        interval = 1.0 / self.fps
        next_frame = time.time()
        index = 0
        while not self._stop.is_set() and index < 6000:
            try:
                png = self.session.driver.get_screenshot_as_png()
            except Exception:
                self._errors += 1
                if self._errors > 50:
                    break
                time.sleep(interval)
                continue
            index += 1
            frame = self._dir / f"frame-{index:06d}.png"  # type: ignore[union-attr]
            if self.size:
                try:
                    from PIL import Image

                    width = int(self.size.get("width") or 0)
                    height = int(self.size.get("height") or 0)
                    if width > 0 and height > 0:
                        image = Image.open(io.BytesIO(png)).convert("RGB")
                        image = image.resize((width, height), Image.LANCZOS)
                        buffer = io.BytesIO()
                        image.save(buffer, format="PNG")
                        png = buffer.getvalue()
                except Exception:
                    pass
            try:
                frame.write_bytes(png)
                self.frames.append(frame)
            except Exception:
                break
            next_frame += interval
            delay = next_frame - time.time()
            if delay > 0:
                time.sleep(delay)
            else:
                next_frame = time.time()

    def stop(self) -> Path:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        if not self.frames:
            raise RuntimeError("No video frames were captured.")
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            try:
                import imageio_ffmpeg  # type: ignore

                ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                ffmpeg = None
        if ffmpeg:
            output = self.path
            if output.suffix.lower() not in {".webm", ".mp4", ".mkv"}:
                output = output.with_suffix(".webm")
            codec = ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p"] if output.suffix.lower() != ".mp4" else ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
            command = [
                ffmpeg,
                "-y",
                "-framerate",
                str(self.fps),
                "-i",
                str(self._dir / "frame-%06d.png"),  # type: ignore[operator]
                *codec,
                str(output),
            ]
            try:
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._cleanup()
                return output
            except Exception:
                pass
        # GIF fallback.
        try:
            from PIL import Image
        except Exception as exc:  # pragma: no cover
            raise RuntimeError(f"Pillow is required for video fallback: {exc}") from exc
        images = []
        for frame in self.frames[:1800]:
            try:
                image = Image.open(frame).convert("RGBA")
                if image.width > 960:
                    ratio = 960 / image.width
                    image = image.resize((960, int(image.height * ratio)), Image.LANCZOS)
                images.append(image.convert("P", palette=Image.ADAPTIVE))
            except Exception:
                continue
        if not images:
            raise RuntimeError("Could not decode captured frames.")
        output = self.path.with_suffix(".gif")
        images[0].save(
            output,
            save_all=True,
            append_images=images[1:],
            duration=int(1000 / self.fps),
            loop=0,
            optimize=False,
        )
        self._cleanup()
        return output

    def _cleanup(self) -> None:
        if self._dir and self._dir.exists():
            for frame in self._dir.glob("frame-*.png"):
                try:
                    frame.unlink()
                except Exception:
                    pass
            try:
                self._dir.rmdir()
            except Exception:
                pass
