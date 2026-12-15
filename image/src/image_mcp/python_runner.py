"""Isolated subprocess runner for analytical / procedural Python renders."""
from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .config import clamp_int
from .themes import get_theme

_RUNNER_PY = r'''
import os, sys, json, math, random as _random_mod, resource, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "config.json"), "r", encoding="utf-8") as _f:
    CFG = json.load(_f)
OUT_PATH = os.path.join(HERE, "out.png")
SCALE = int(CFG["scale"])
width = int(CFG["width"])
height = int(CFG["height"])
WIDTH = width * SCALE
HEIGHT = height * SCALE
W = WIDTH
H = HEIGHT
SEED = int(CFG["seed"])
timeout_s = int(CFG["timeout_s"])

try:
    resource.setrlimit(resource.RLIMIT_CPU, (timeout_s + 2, timeout_s + 4))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128 * 1024 * 1024, 128 * 1024 * 1024))
    _soft, _hard = resource.getrlimit(resource.RLIMIT_AS)
    _lim = 4 * 1024 ** 3
    if _hard == resource.RLIM_INFINITY or _hard >= _lim:
        _new_soft = _lim if _soft == resource.RLIM_INFINITY else min(_soft, _lim)
        resource.setrlimit(resource.RLIMIT_AS, (_new_soft, _hard))
except Exception:
    pass

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps, ImageChops, ImageEnhance, ImageColor
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

_PALETTE = list(CFG["palette"])
PALETTE = _PALETTE
palette = _PALETTE
BG = CFG["bg"]
INK = CFG["ink"]
MUTED = CFG["muted"]
GRID = CFG["grid"]
ACCENT = CFG["accent"]
theme = CFG["theme"]
colors = CFG["theme"]
rng = np.random.default_rng(SEED)
random = _random_mod.Random(SEED)
_DPI = 100 * SCALE

plt.rcParams.update({
    "figure.facecolor": BG,
    "savefig.facecolor": BG,
    "axes.facecolor": BG,
    "axes.edgecolor": GRID,
    "axes.linewidth": 1.0,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.labelcolor": MUTED,
    "axes.titlecolor": INK,
    "axes.titlesize": 16,
    "axes.titleweight": "bold",
    "axes.labelsize": 12,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelsize": 11,
    "ytick.labelsize": 11,
    "text.color": INK,
    "font.family": "DejaVu Sans",
    "legend.frameon": False,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "grid.linestyle": "--",
    "figure.dpi": _DPI,
    "savefig.dpi": _DPI,
})

def new_figure(figsize=None, **kwargs):
    """Create a theme-styled matplotlib (fig, ax) pair. Default size matches the output exactly."""
    if figsize is None:
        figsize = (width / 100.0, height / 100.0)
    return plt.subplots(figsize=figsize, **kwargs)

def save(obj=None):
    """Save a PIL.Image or matplotlib Figure (defaults to the current figure)."""
    if obj is None:
        figs = plt.get_fignums()
        if not figs:
            raise ValueError("save() called without an image/figure and no matplotlib figure exists.")
        obj = plt.figure(figs[-1])
    if hasattr(obj, "savefig"):
        obj.savefig(OUT_PATH, dpi=_DPI)
    elif hasattr(obj, "save"):
        obj.save(OUT_PATH)
    else:
        raise TypeError("save() expects a PIL.Image or matplotlib Figure.")
    return OUT_PATH

with open(os.path.join(HERE, "code.py"), "r", encoding="utf-8") as _f:
    _code = _f.read()

try:
    exec(compile(_code, "render_python.py", "exec"), globals())
except Exception:
    traceback.print_exc()
    sys.exit(1)

if not os.path.exists(OUT_PATH):
    if "img" in globals() and globals()["img"] is not None and hasattr(globals()["img"], "save"):
        globals()["img"].save(OUT_PATH)
    elif "fig" in globals() and globals()["fig"] is not None and hasattr(globals()["fig"], "savefig"):
        globals()["fig"].savefig(OUT_PATH, dpi=_DPI)
    elif plt.get_fignums():
        plt.figure(plt.get_fignums()[-1]).savefig(OUT_PATH, dpi=_DPI)
    else:
        print(
            "Your code did not produce an image. Call save(img) with a PIL.Image or matplotlib Figure, "
            "or assign the result to `img` / `fig`.",
            file=sys.stderr,
        )
        sys.exit(2)

if not os.path.exists(OUT_PATH):
    print("Image file was not written to disk.", file=sys.stderr)
    sys.exit(3)
'''


def _run_subprocess(cmd: list[str], *, cwd: str, env: dict[str, str], timeout: float) -> tuple[int, str, str]:
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            proc.kill()
        out, err = proc.communicate()
        msg = (
            f"Python render timed out after {timeout:.0f}s. "
            "Reduce the resolution/work or raise timeout_s (max 120)."
        )
        return 124, out.decode("utf-8", "replace"), msg


async def render_python(
    code: str,
    *,
    width: int = 1200,
    height: int = 800,
    scale: int = 2,
    theme: str = "paper",
    seed: int = 42,
    timeout_s: int = 30,
) -> tuple[bytes, dict[str, Any]]:
    if not code or not code.strip():
        raise ValueError("code is empty.")
    width = clamp_int(width, 1200, 32, 2048)
    height = clamp_int(height, 800, 32, 2048)
    scale = clamp_int(scale, 2, 1, 3)
    if width * scale > 4096:
        scale = max(1, 4096 // width)
    if height * scale > 4096:
        scale = max(1, 4096 // height)
    timeout_s = clamp_int(timeout_s, 30, 1, 120)
    colors = get_theme(theme)
    started = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="image-mcp-py-") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "runner.py").write_text(_RUNNER_PY, encoding="utf-8")
        (tmp_path / "code.py").write_text(code, encoding="utf-8")
        config = {
            "width": width,
            "height": height,
            "scale": scale,
            "seed": int(seed),
            "timeout_s": timeout_s,
            "bg": colors["bg"],
            "ink": colors["ink"],
            "muted": colors["muted"],
            "grid": colors["grid"],
            "accent": colors["accent"],
            "palette": list(colors["palette"]),  # type: ignore[arg-type]
            "theme": {
                "name": theme,
                "bg": colors["bg"],
                "ink": colors["ink"],
                "muted": colors["muted"],
                "grid": colors["grid"],
                "accent": colors["accent"],
                "palette": list(colors["palette"]),  # type: ignore[arg-type]
            },
        }
        (tmp_path / "config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        mpl_dir = tmp_path / "mpl"
        mpl_dir.mkdir()
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": tmp,
            "TMPDIR": tmp,
            "MPLCONFIGDIR": str(mpl_dir),
            "MPLBACKEND": "Agg",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "TZ": "UTC",
            "PYTHONIOENCODING": "utf-8",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        }
        cmd = [sys.executable, "-I", str(tmp_path / "runner.py")]
        rc, stdout, stderr = await asyncio.to_thread(
            _run_subprocess, cmd, cwd=tmp, env=env, timeout=timeout_s + 5
        )
        if rc != 0:
            detail = (stderr or stdout or "unknown error").strip()
            raise RuntimeError(f"Python render failed (exit {rc}):\n{detail[-2500:]}")
        out_file = tmp_path / "out.png"
        if not out_file.exists():
            raise RuntimeError("Python render produced no image file.")
        png = out_file.read_bytes()

    meta: dict[str, Any] = {
        "engine": "python",
        "logical_width": width,
        "logical_height": height,
        "scale": scale,
        "seed": int(seed),
        "theme": theme,
        "render_ms": round((time.perf_counter() - started) * 1000),
        "warnings": [],
    }
    if stdout.strip():
        meta["stdout"] = stdout.strip()[-1500:]
    return png, meta
