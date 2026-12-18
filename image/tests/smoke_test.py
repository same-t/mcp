"""End-to-end smoke test: launches the real image-mcp server over stdio and calls every tool.

Run from the `image/` folder:
    .venv/bin/python tests/smoke_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

CHECKS = 0


def ok(label: str, condition: bool, detail: str = "") -> None:
    global CHECKS
    if not condition:
        raise AssertionError(f"FAIL {label}: {detail}")
    CHECKS += 1
    print(f"  ok  {label}" + (f" — {detail}" if detail else ""))


def parse_report(result) -> tuple[list[str], dict | str]:
    types = [c.type for c in result.content]
    texts = [c.text for c in result.content if c.type == "text"]
    report = texts[0] if texts else ""
    return types, report


async def main() -> None:
    tmp = tempfile.mkdtemp(prefix="image-mcp-smoke-")
    env = dict(os.environ)
    env["IMAGE_MCP_OUTPUT_DIR"] = tmp
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("IMAGE_MCP_IMAGE_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    env.pop("IMAGE_MCP_IMAGE_PROVIDER", None)
    params = StdioServerParameters(command=sys.executable, args=["-m", "image_mcp.server"], env=env, cwd=str(ROOT))

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("Connected to image-mcp")

            tools = {t.name for t in (await session.list_tools()).tools}
            expected = {
                "render_svg", "render_html", "render_chart", "render_recipe", "render_three",
                "render_three_animation", "render_animation", "render_python", "generate_image",
                "list_recipes", "get_recipe", "list_fonts", "get_design_guide",
            }
            ok("tools listed", expected <= tools, f"{len(tools)} tools")

            res = await session.call_tool("get_design_guide", {})
            guide = "\n".join(c.text for c in res.content if c.type == "text")
            ok("get_design_guide", not res.isError and len(guide) > 1500, f"{len(guide)} chars")

            res = await session.call_tool("list_fonts", {})
            report = json.loads(res.content[0].text)
            families = [f["family"] for f in report["fonts"]]
            ok("list_fonts", "Inter" in families and "Playfair Display" in families, ", ".join(families))

            res = await session.call_tool("list_recipes", {})
            recipes = json.loads(res.content[0].text)
            names = [r["name"] for r in recipes["recipes"]]
            ok("list_recipes", len(names) == 5, ", ".join(names))

            res = await session.call_tool("get_recipe", {"name": "stat_card"})
            rec = json.loads(res.content[0].text)
            ok("get_recipe", "<html" in rec["html_template"].lower(), f"{len(rec['html_template'])} chars")

            # --- render_svg (resvg fast path) ---
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
                '<rect width="400" height="200" fill="#F4EFE6"/>'
                '<circle cx="100" cy="100" r="60" fill="#C2410C"/>'
                '<rect x="200" y="60" width="150" height="80" rx="16" fill="#1B1813"/></svg>'
            )
            res = await session.call_tool("render_svg", {"svg": svg, "width": 400, "height": 200, "scale": 1})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_svg (resvg)", not res.isError and types[0] == "image" and meta["engine"] == "resvg"
               and Path(meta["path"]).exists() and meta["width"] == 400, f"{meta['render_ms']} ms")

            # --- render_svg with text (Chromium) + custom output path ---
            svg_text = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 140">'
                '<rect width="400" height="140" fill="#0C1016"/>'
                '<text x="24" y="88" font-family="Space Grotesk" font-weight="700" font-size="46" '
                'fill="#F1EEE7">Merhaba Dünya</text></svg>'
            )
            custom = os.path.join(tmp, "custom-svg.png")
            res = await session.call_tool("render_svg", {"svg": svg_text, "scale": 1, "output_path": custom})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_svg (text, Chromium)", not res.isError and types[0] == "image" and meta["engine"] == "chromium"
               and Path(custom).exists(), f"{meta['render_ms']} ms")

            # --- render_html + diagnostics (deliberate clipped text) ---
            html = """<!doctype html><html><head><style>
            body{width:100vw;height:100vh;background:#0C1016;color:#F1EEE7;font-family:'Space Grotesk',sans-serif;
                 display:flex;align-items:center;justify-content:center;}
            .card{width:300px;height:80px;overflow:hidden;white-space:nowrap;font-size:40px;font-weight:700;}
            .small{color:#8d97a3;font-size:14px;font-family:Inter,sans-serif}
            </style></head><body><div><div class="card" id="clip">Bu metin kutuya sığmıyor ve kırpılıyor</div>
            <div class="small">image-mcp diagnostics test</div></div></body></html>"""
            res = await session.call_tool("render_html", {"html": html, "width": 480, "height": 300, "scale": 1,
                                                          "output_path": os.path.join(tmp, "custom-html.png")})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_html", not res.isError and types[0] == "image" and Path(meta["path"]).exists(),
               f"{meta['render_ms']} ms")
            ok("render_html diagnostics detect clipped text", any("Clipped text" in w for w in meta["warnings"]),
               json.dumps(meta["warnings"], ensure_ascii=False)[:200])

            # --- render_chart (webp output) ---
            spec = {
                "type": "bar", "title": "Quarterly revenue", "subtitle": "2026 · USD millions",
                "labels": ["Q1", "Q2", "Q3", "Q4"],
                "series": [{"name": "Revenue", "values": [12.4, 15.1, 14.2, 19.8]}],
                "value_prefix": "$", "value_suffix": "M", "source": "Source: Finance",
            }
            res = await session.call_tool("render_chart", {"spec": spec, "width": 600, "height": 360, "scale": 1,
                                                            "format": "webp"})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_chart (webp)", not res.isError and types[0] == "image" and meta["format"] == "webp"
               and Path(meta["path"]).suffix == ".webp" and meta["warnings"] == [], f"{meta['render_ms']} ms")

            # --- render_recipe ---
            res = await session.call_tool("render_recipe", {"name": "announcement", "width": 540, "height": 540,
                                                             "scale": 1,
                                                             "params": {"headline": "Merhaba\ndünya", "theme": "paper"}})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_recipe", not res.isError and types[0] == "image" and meta["recipe"] == "announcement"
               and not meta["warnings"], f"{meta['render_ms']} ms")

            # --- render_python ---
            code = """
im = Image.new("RGB", (WIDTH, HEIGHT), BG)
d = ImageDraw.Draw(im)
for i in range(24):
    x = rng.uniform(0, WIDTH); y = rng.uniform(0, HEIGHT); r = rng.uniform(10, 50) * SCALE
    d.ellipse([x - r, y - r, x + r, y + r], outline=PALETTE[i % len(PALETTE)], width=2 * SCALE)
save(im)
"""
            res = await session.call_tool("render_python", {"code": code, "width": 300, "height": 200, "scale": 1})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_python", not res.isError and types[0] == "image" and meta["engine"] == "python"
               and Path(meta["path"]).exists(), f"{meta['render_ms']} ms")

            # --- render_three (light scene) ---
            scene = """
const box = new THREE.Mesh(
  new THREE.BoxGeometry(1.4, 1.4, 1.4, 2, 2, 2),
  new THREE.MeshStandardMaterial({ color: 0xff7a59, roughness: 0.3, metalness: 0.1 })
);
box.rotation.set(0.5, 0.7, 0); box.castShadow = true; box.position.y = 0.4; scene.add(box);
const floor = new THREE.Mesh(new THREE.CircleGeometry(6, 24),
  new THREE.MeshStandardMaterial({ color: 0x11161d, roughness: 0.9 }));
floor.rotation.x = -Math.PI / 2; floor.position.y = -0.9; floor.receiveShadow = true; scene.add(floor);
camera.position.set(3.2, 2.2, 4.4); camera.lookAt(0, 0.2, 0);
"""
            res = await session.call_tool("render_three", {"scene_js": scene, "width": 480, "height": 300,
                                                           "scale": 1, "theme": "midnight"})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_three", not res.isError and types[0] == "image" and meta.get("three_info", {}).get("webgl") == "ok",
               f"{meta['render_ms']} ms, tris={meta.get('three_info', {}).get('triangles')}")

            # --- render_animation (HTML -> mp4) ---
            anim_html = """<!doctype html><html><head><style>
            body{width:100vw;height:100vh;background:#0C1016;display:flex;align-items:center;justify-content:center;margin:0}
            .dot{width:48px;height:48px;border-radius:50%;background:#FF7A59}
            </style></head><body><div class="dot" id="dot"></div></body></html>"""
            frame_js = "document.getElementById('dot').style.transform = `translateX(${Math.sin(t * 6) * 90}px)`;"
            res = await session.call_tool("render_animation", {"html": anim_html, "frame_js": frame_js, "width": 320,
                                                               "height": 180, "duration": 0.5, "fps": 8, "scale": 1})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_animation (mp4)", not res.isError and types[0] == "image" and Path(meta["video_path"]).exists()
               and Path(meta["video_path"]).stat().st_size > 500 and Path(meta["poster_path"]).exists(),
               f"{meta['frames']} frames, {meta['bytes']} bytes")

            # --- render_three_animation (tiny) ---
            anim_scene = """
const ball = new THREE.Mesh(new THREE.SphereGeometry(0.9, 16, 12),
  new THREE.MeshStandardMaterial({ color: 0x3dd6c6, roughness: 0.35 }));
ball.position.y = 0.4; scene.add(ball); globalThis.ball = ball;
camera.position.set(0, 1.4, 4.2); camera.lookAt(0, 0.3, 0);
"""
            anim_frame = "globalThis.ball.rotation.y = t * 2.0; globalThis.ball.position.y = 0.4 + Math.sin(t * 5) * 0.15;"
            res = await session.call_tool("render_three_animation", {"scene_js": anim_scene, "frame_js": anim_frame,
                                                                     "width": 320, "height": 200, "duration": 0.5,
                                                                     "fps": 6, "scale": 1})
            types, text = parse_report(res)
            meta = json.loads(text)
            ok("render_three_animation (mp4)", not res.isError and types[0] == "image"
               and Path(meta["video_path"]).exists() and Path(meta["video_path"]).stat().st_size > 500,
               f"{meta['frames']} frames, {meta['bytes']} bytes, {meta['render_ms']} ms")

            # --- generate_image without API key: clear error, server stays alive ---
            res = await session.call_tool("generate_image", {"prompt": "a red apple on a table"})
            text = "\n".join(c.text for c in res.content if c.type == "text")
            ok("generate_image (unconfigured)", bool(res.isError) and "not configured" in text.lower(), text[:120])

            # --- resources ---
            rr = await session.read_resource("image://design-guide")
            content = rr.contents[0]
            ok("resource image://design-guide", len(getattr(content, "text", "") or "") > 1500)

            # server still responsive after an error
            res = await session.call_tool("list_fonts", {})
            ok("server alive after errors", not res.isError)

    print(f"\nAll {CHECKS} checks passed. Outputs in {tmp}")


if __name__ == "__main__":
    t0 = time.perf_counter()
    asyncio.run(main())
    print(f"Total: {time.perf_counter() - t0:.1f}s")
