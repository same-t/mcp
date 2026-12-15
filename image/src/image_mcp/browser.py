"""Warm headless Chromium renderer: HTML/CSS/SVG/Three.js -> PNG + diagnostics."""
from __future__ import annotations

import asyncio
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .config import ASSET_PREFIX, ASSETS_DIR, ORIGIN, PAGE_URL

_HEAD_RE = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_HTML_RE = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
_BODY_RE = re.compile(r"<body\b[^>]*>", re.IGNORECASE)

_CHROMIUM_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
    "--enable-webgl",
    "--force-color-profile=srgb",
    "--hide-scrollbars",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]

_DIAGNOSTICS_JS = r"""
() => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const de = document.documentElement;
  const out = {
    viewport: { width: vw, height: vh },
    page: {
      scrollWidth: de.scrollWidth,
      scrollHeight: de.scrollHeight,
      scrollsHorizontally: false,
      scrollsVertically: false
    },
    overflow: [],
    offscreen: [],
    low_contrast: [],
    broken_images: [],
    fonts: { status: document.fonts ? document.fonts.status : 'unsupported', loaded: [] }
  };

  const snip = (s, n = 70) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const desc = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    const cls = (typeof el.className === 'string' ? el.className : '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    if (cls.length) s += '.' + cls.join('.');
    return s;
  };
  const isVisible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
    if (parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.5 && r.height > 0.5;
  };
  const all = Array.from(document.querySelectorAll('body *'));

  // Page-level scroll flags only when the root actually allows scrolling; a body with
  // overflow:hidden clips intentionally (decorative bleed) and is handled by text checks below.
  const _bcs = getComputedStyle(document.body), _hcs = getComputedStyle(de);
  const _clipVals = ['hidden', 'clip', 'auto', 'scroll'];
  const _rootClipsX = _clipVals.includes(_bcs.overflowX) || _clipVals.includes(_hcs.overflowX);
  const _rootClipsY = _clipVals.includes(_bcs.overflowY) || _clipVals.includes(_hcs.overflowY);
  out.page.scrollsHorizontally = de.scrollWidth > vw + 1 && !_rootClipsX;
  out.page.scrollsVertically = de.scrollHeight > vh + 1 && !_rootClipsY;

  // --- clipped text: text-node boxes cut off by an overflow-hidden/clip ancestor ---
  const overflowHits = [];
  const clipInfo = (anc) => {
    const acs = getComputedStyle(anc);
    const cx = _clipVals.includes(acs.overflowX);
    const cy = _clipVals.includes(acs.overflowY);
    if (!cx && !cy) return null;
    const ar = anc.getBoundingClientRect();
    const bl = parseFloat(acs.borderLeftWidth) || 0, br = parseFloat(acs.borderRightWidth) || 0;
    const bt = parseFloat(acs.borderTopWidth) || 0, bb = parseFloat(acs.borderBottomWidth) || 0;
    return { anc, cx, cy, left: ar.left + bl, right: ar.right - br, top: ar.top + bt, bottom: ar.bottom - bb };
  };
  for (const el of all) {
    if (!isVisible(el) || el.closest('[aria-hidden="true"]')) continue;
    const textNodes = Array.from(el.childNodes).filter(n => n.nodeType === 3 && n.textContent.trim().length > 0);
    if (!textNodes.length) continue;
    const clips = [];
    let anc = el;
    while (anc && anc.nodeType === 1) {
      const info = clipInfo(anc);
      if (info) clips.push(info);
      anc = anc.parentElement;
    }
    if (!clips.length) continue;
    let worstX = 0, worstY = 0, worstClip = null;
    for (const tn of textNodes) {
      const range = document.createRange();
      range.selectNodeContents(tn);
      for (const r of Array.from(range.getClientRects())) {
        if (r.width < 1 || r.height < 1) continue;
        for (const c of clips) {
          const ox = c.cx ? Math.max(0, c.left - r.left, r.right - c.right) : 0;
          const oy = c.cy ? Math.max(0, c.top - r.top, r.bottom - c.bottom) : 0;
          if (ox > worstX) { worstX = ox; worstClip = c; }
          if (oy > worstY) { worstY = oy; worstClip = c; }
        }
      }
    }
    if ((worstX > 2 || worstY > 2) && worstClip) {
      overflowHits.push({
        el: desc(el),
        clipped_by: desc(worstClip.anc),
        text: snip(el.textContent),
        overflowX: Math.round(worstX),
        overflowY: Math.round(worstY)
      });
    }
  }
  overflowHits.sort((a, b) => Math.max(b.overflowX, b.overflowY) - Math.max(a.overflowX, a.overflowY));
  out.overflow = overflowHits.slice(0, 10);

  // --- elements extending past the canvas ---
  for (const el of all) {
    if (!isVisible(el)) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    const hasText = Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim().length > 0);
    const tag = el.tagName.toLowerCase();
    const isMedia = tag === 'img' || tag === 'canvas' || tag === 'video' || tag === 'svg';
    if (!hasText && !isMedia) continue;
    const r = el.getBoundingClientRect();
    const over = {
      left: Math.round(Math.max(0, -r.left)),
      right: Math.round(Math.max(0, r.right - vw)),
      top: Math.round(Math.max(0, -r.top)),
      bottom: Math.round(Math.max(0, r.bottom - vh))
    };
    if (Math.max(over.left, over.right, over.top, over.bottom) > 2) {
      out.offscreen.push({
        el: desc(el),
        text: snip(el.textContent || el.getAttribute('alt') || ''),
        overflow: over
      });
    }
  }
  out.offscreen.sort((a, b) => {
    const s = o => o.overflow.left + o.overflow.right + o.overflow.top + o.overflow.bottom;
    return s(b) - s(a);
  });
  out.offscreen = out.offscreen.slice(0, 10);

  // --- color contrast for leaf text elements ---
  const parseColor = (s) => {
    if (!s) return null;
    const m = s.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const parts = m[1].split(/[,\s\/]+/).filter(Boolean).map(Number);
    if (parts.length < 3 || parts.slice(0, 3).some(Number.isNaN)) return null;
    return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
  };
  const lum = (c) => {
    const f = (v) => { v = v / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const contrast = (a, b) => {
    const l1 = lum(a), l2 = lum(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };
  const bgFor = (el) => {
    const layers = [];
    let n = el, uncertain = false;
    while (n && n.nodeType === 1) {
      const cs = getComputedStyle(n);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') { uncertain = true; break; }
      if (n !== el && parseFloat(cs.opacity) < 0.99) uncertain = true;
      const c = parseColor(cs.backgroundColor);
      if (c && c.a > 0) {
        layers.push(c);
        if (c.a >= 0.999) break;
      }
      n = n.parentElement;
    }
    if (uncertain) return null;
    let base = { r: 255, g: 255, b: 255, a: 1 };
    for (let i = layers.length - 1; i >= 0; i--) {
      const fg = layers[i];
      base = {
        r: fg.r * fg.a + base.r * (1 - fg.a),
        g: fg.g * fg.a + base.g * (1 - fg.a),
        b: fg.b * fg.a + base.b * (1 - fg.a),
        a: 1
      };
    }
    return base;
  };
  for (const el of all) {
    if (!isVisible(el)) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    const hasText = Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim().length > 1);
    if (!hasText) continue;
    const cs = getComputedStyle(el);
    if (parseFloat(cs.opacity) < 0.95) continue;
    let colorStr = cs.color;
    if (el instanceof SVGElement) {
      const fillStr = cs.fill || cs.getPropertyValue('fill');
      if (!fillStr || fillStr === 'none' || fillStr.indexOf('url(') === 0) continue;
      colorStr = fillStr;
    } else if (cs.webkitTextFillColor && cs.webkitTextFillColor !== cs.color) {
      const fill = parseColor(cs.webkitTextFillColor);
      if (fill && fill.a < 0.05) continue;
      colorStr = cs.webkitTextFillColor;
    }
    const fgRaw = parseColor(colorStr);
    if (!fgRaw || fgRaw.a < 0.05) continue;
    const bg = bgFor(el);
    if (!bg) continue;
    const fg = fgRaw.a < 0.999
      ? { r: fgRaw.r * fgRaw.a + bg.r * (1 - fgRaw.a), g: fgRaw.g * fgRaw.a + bg.g * (1 - fgRaw.a), b: fgRaw.b * fgRaw.a + bg.b * (1 - fgRaw.a), a: 1 }
      : fgRaw;
    const ratio = contrast(fg, bg);
    const size = parseFloat(cs.fontSize) || 16;
    const weight = parseInt(cs.fontWeight, 10) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    const threshold = large ? 3.0 : 4.5;
    if (ratio < threshold) {
      const text = snip(el.textContent, 50);
      if (!text) continue;
      out.low_contrast.push({
        el: desc(el),
        text,
        ratio: Math.round(ratio * 100) / 100,
        required: threshold,
        color: colorStr,
        background: 'rgb(' + Math.round(bg.r) + ', ' + Math.round(bg.g) + ', ' + Math.round(bg.b) + ')',
        fontSize: Math.round(size * 10) / 10,
        fontWeight: weight
      });
    }
  }
  out.low_contrast.sort((a, b) => a.ratio - b.ratio);
  out.low_contrast = out.low_contrast.slice(0, 10);

  // --- broken images & loaded fonts ---
  for (const img of Array.from(document.images)) {
    if (img.getAttribute('src') && img.complete && img.naturalWidth === 0) {
      out.broken_images.push(snip(img.getAttribute('src'), 120));
    }
  }
  if (document.fonts) {
    const loaded = Array.from(document.fonts).filter(f => f.status === 'loaded')
      .map(f => (f.family || '').replace(/["']/g, '') + ' ' + f.weight);
    out.fonts.loaded = Array.from(new Set(loaded)).slice(0, 16);
  }
  return out;
}
"""


class PageEvents:
    def __init__(self) -> None:
        self.console: list[dict[str, str]] = []
        self.page_errors: list[str] = []
        self.blocked: list[str] = []
        self.failed: list[dict[str, str]] = []
        self.http_errors: list[dict[str, Any]] = []


class PageSession:
    def __init__(self, context, page, events: PageEvents):
        self.context = context
        self.page = page
        self.events = events

    async def close(self) -> None:
        try:
            await self.context.close()
        except Exception:
            pass


class BrowserManager:
    """Keeps one Chromium instance warm and reuses it across render calls."""

    def __init__(self) -> None:
        self._pw = None
        self._browser = None
        self._init_lock = asyncio.Lock()
        self._sem = asyncio.Semaphore(int(os.environ.get("IMAGE_MCP_CONCURRENCY", "3")))
        self.channel_used: str | None = None

    async def _launch(self):
        from playwright.async_api import async_playwright

        if self._pw is None:
            self._pw = await async_playwright().start()

        candidates: list[dict[str, Any]] = []
        env_chrome = os.environ.get("IMAGE_MCP_CHROME")
        if env_chrome:
            candidates.append({"executable_path": env_chrome, "label": f"executable:{env_chrome}"})
        candidates.append({"channel": "chromium", "label": "chromium"})
        candidates.append({"label": "bundled"})
        candidates.append({"channel": "chrome", "label": "chrome"})

        errors: list[str] = []
        for cand in candidates:
            opts = {k: v for k, v in cand.items() if k not in ("label",)}
            try:
                self._browser = await self._pw.chromium.launch(
                    headless=True, args=_CHROMIUM_ARGS, timeout=30000, **opts
                )
                self.channel_used = cand["label"]
                return self._browser
            except Exception as exc:  # try next candidate
                errors.append(f"{cand['label']}: {str(exc).splitlines()[0][:180]}")
                self._browser = None
        raise RuntimeError(
            "Could not launch Chromium. Run `playwright install chromium` or set IMAGE_MCP_CHROME "
            "to a Chrome/Chromium executable. Attempts: " + " | ".join(errors)
        )

    async def ensure(self):
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        async with self._init_lock:
            if self._browser is not None and self._browser.is_connected():
                return self._browser
            if self._browser is not None:
                try:
                    await self._browser.close()
                except Exception:
                    pass
                self._browser = None
            return await self._launch()

    async def open_page(
        self,
        html: str,
        *,
        width: int,
        height: int,
        scale: int = 1,
        allow_external: bool = False,
        timeout_ms: int = 20000,
    ) -> PageSession:
        browser = await self.ensure()
        events = PageEvents()
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=scale,
            locale="en-US",
            timezone_id="UTC",
            color_scheme="light",
            reduced_motion="no-preference",
            bypass_csp=True,
        )
        page = await context.new_page()
        page.set_default_timeout(timeout_ms)
        page.set_default_navigation_timeout(timeout_ms)

        def on_console(msg):
            if msg.type in ("error", "warning"):
                events.console.append({"type": msg.type, "text": msg.text[:400]})

        def on_pageerror(err):
            events.page_errors.append(str(err)[:600])

        def on_requestfailed(request):
            failure = request.failure or ""
            events.failed.append({"url": request.url[:200], "error": str(failure)[:160]})

        def on_response(response):
            if response.status >= 400:
                events.http_errors.append({"url": response.url[:200], "status": response.status})

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("requestfailed", on_requestfailed)
        page.on("response", on_response)

        assets_root = ASSETS_DIR.resolve()

        async def handle_route(route):
            request = route.request
            url = request.url
            parsed = urlparse(url)
            if parsed.scheme in ("data", "blob", "about"):
                await route.continue_()
                return
            if parsed.netloc == "image-mcp.local":
                path = unquote(parsed.path)
                if path == "/__page__.html":
                    await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
                    return
                if path.startswith(ASSET_PREFIX):
                    rel = path[len(ASSET_PREFIX):]
                    target = (ASSETS_DIR / rel).resolve()
                    try:
                        target.relative_to(assets_root)
                        ok = target.is_file()
                    except ValueError:
                        ok = False
                    if ok:
                        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                        if target.suffix in (".js", ".mjs"):
                            ctype = "text/javascript; charset=utf-8"
                        elif target.suffix == ".css":
                            ctype = "text/css; charset=utf-8"
                        elif target.suffix == ".woff2":
                            ctype = "font/woff2"
                        await route.fulfill(status=200, content_type=ctype, body=target.read_bytes())
                        return
                await route.fulfill(status=404, content_type="text/plain", body="Not found")
                return
            if allow_external:
                await route.continue_()
                return
            if url not in events.blocked:
                events.blocked.append(url[:200])
            await route.abort()

        await context.route("**/*", handle_route)
        session = PageSession(context, page, events)
        try:
            await page.goto(PAGE_URL, wait_until="load", timeout=timeout_ms)
        except Exception:
            await session.close()
            raise
        return session

    def acquire(self):
        return self._sem


browser_manager = BrowserManager()


def inject_base_head(
    html: str,
    *,
    background: str = "#ffffff",
    transparent: bool = False,
    freeze_animations: bool = True,
) -> str:
    """Insert bundled fonts + minimal canvas reset into an HTML document."""
    if transparent:
        bg_css = "html,body{background:transparent !important;}"
    else:
        bg_css = f"html{{background:{background};}}"
    freeze_css = (
        "*,*::before,*::after{animation:none !important;transition:none !important;caret-color:transparent !important;}"
        if freeze_animations
        else ""
    )
    injected = (
        '<link rel="stylesheet" href="/__assets__/fonts.css">'
        "<style id=\"__image_mcp_base__\">"
        "html,body{margin:0;padding:0;}"
        + bg_css
        + freeze_css
        + "</style>"
    )
    m = _HEAD_RE.search(html)
    if m:
        return html[: m.end()] + injected + html[m.end():]
    m = _HTML_RE.search(html)
    if m:
        return html[: m.end()] + f"<head>{injected}</head>" + html[m.end():]
    m = _BODY_RE.search(html)
    if m:
        return html[: m.start()] + f"<head>{injected}</head>" + html[m.start():]
    return f"<!doctype html><html><head><meta charset=\"utf-8\">{injected}</head><body>{html}</body></html>"


async def wait_for_page(
    page,
    *,
    ready_js: str | None = None,
    wait_for: str | None = None,
    wait_ms: int = 0,
    timeout_ms: int = 20000,
) -> None:
    if ready_js:
        await page.wait_for_function(ready_js, timeout=timeout_ms)
    if wait_for:
        if wait_for.startswith("js:"):
            await page.wait_for_function(wait_for[3:], timeout=timeout_ms)
        else:
            await page.wait_for_selector(wait_for, state="attached", timeout=timeout_ms)
    if wait_ms and wait_ms > 0:
        await page.wait_for_timeout(int(wait_ms))
    try:
        await asyncio.wait_for(
            page.evaluate(
                """async () => {
                  try { if (document.fonts && document.fonts.ready) await document.fonts.ready; } catch (e) {}
                  const imgs = Array.from(document.images || []);
                  await Promise.race([
                    Promise.all(imgs.map(img => img.complete ? Promise.resolve() : new Promise(res => {
                      img.addEventListener('load', res, { once: true });
                      img.addEventListener('error', res, { once: true });
                    }))),
                    new Promise(res => setTimeout(res, 4000))
                  ]);
                  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))));
                  return true;
                }"""
            ),
            timeout=min(15.0, max(5.0, timeout_ms / 1000.0)),
        )
    except asyncio.TimeoutError:
        pass


def build_warnings(diag: dict[str, Any], events: PageEvents, *, omit_requests: bool = False) -> list[str]:
    warnings: list[str] = []
    page = diag.get("page") or {}
    vw = diag.get("viewport", {}).get("width")
    vh = diag.get("viewport", {}).get("height")
    if page.get("scrollsHorizontally") or page.get("scrollsVertically"):
        warnings.append(
            f"Page content ({page.get('scrollWidth')}x{page.get('scrollHeight')}px) is larger than the canvas "
            f"({vw}x{vh}px); parts may be clipped."
        )
    overflow = diag.get("overflow") or []
    if overflow:
        for item in overflow[:3]:
            warnings.append(
                f"Clipped text in {item['el']} (cut by {item.get('clipped_by', 'ancestor')}: "
                f"x={item['overflowX']}px, y={item['overflowY']}px): \"{item['text']}\""
            )
        if len(overflow) > 3:
            warnings.append(f"... and {len(overflow) - 3} more element(s) with clipped text.")
    offscreen = diag.get("offscreen") or []
    if offscreen:
        for item in offscreen[:3]:
            ov = item["overflow"]
            sides = ", ".join(f"{k}={v}px" for k, v in ov.items() if v > 2)
            warnings.append(f"Content extends beyond the canvas ({sides}) in {item['el']}: \"{item['text']}\"")
        if len(offscreen) > 3:
            warnings.append(f"... and {len(offscreen) - 3} more element(s) extending past the canvas.")
    low = diag.get("low_contrast") or []
    if low:
        for item in low[:3]:
            warnings.append(
                f"Low contrast {item['ratio']}:1 (needs {item['required']}:1) for {item['el']} "
                f"({item['fontSize']}px, {item['color']} on {item['background']}): \"{item['text']}\""
            )
        if len(low) > 3:
            warnings.append(f"... and {len(low) - 3} more low-contrast text element(s).")
    for src in diag.get("broken_images") or []:
        warnings.append(f"Broken image: {src}")
    for err in events.page_errors[:3]:
        warnings.append(f"JavaScript error: {err.splitlines()[0][:200]}")
    console_errors = [c["text"] for c in events.console if c["type"] == "error"]
    for err in console_errors[:3]:
        warnings.append(f"Console error: {err[:200]}")
    if not omit_requests:
        for url in events.blocked[:3]:
            warnings.append(
                f"Blocked external request (pass allow_external=True to permit network access): {url}"
            )
        if len(events.blocked) > 3:
            warnings.append(f"... and {len(events.blocked) - 3} more blocked external request(s).")
        for item in events.failed[:3]:
            if item["url"] in events.blocked:
                continue
            warnings.append(f"Request failed: {item['url']} ({item['error']})")
        for item in events.http_errors[:3]:
            warnings.append(f"HTTP {item['status']}: {item['url']}")
    return warnings


def collect_diagnostics(diag: dict[str, Any], events: PageEvents) -> dict[str, Any]:
    return {
        "page": diag.get("page"),
        "overflow": diag.get("overflow"),
        "offscreen": diag.get("offscreen"),
        "low_contrast": diag.get("low_contrast"),
        "broken_images": diag.get("broken_images"),
        "fonts_loaded": (diag.get("fonts") or {}).get("loaded"),
        "console_errors": [c["text"] for c in events.console if c["type"] == "error"][:6],
        "console_warnings": [c["text"] for c in events.console if c["type"] == "warning"][:4],
        "page_errors": events.page_errors[:4],
        "blocked_requests": events.blocked[:6],
        "failed_requests": events.failed[:6],
        "http_errors": events.http_errors[:6],
    }


async def render_document(
    html: str,
    *,
    width: int,
    height: int,
    scale: int = 2,
    background: str = "#ffffff",
    transparent: bool = False,
    freeze_animations: bool = True,
    selector: str | None = None,
    full_page: bool = False,
    allow_external: bool = False,
    wait_for: str | None = None,
    wait_ms: int = 0,
    ready_js: str | None = None,
    timeout_ms: int = 20000,
    diagnostics: bool = True,
    prebuilt_html: bool = False,
    omit_request_warnings: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Render an HTML string to PNG using the warm Chromium instance."""
    started = time.perf_counter()
    document = html if prebuilt_html else inject_base_head(
        html, background=background, transparent=transparent, freeze_animations=freeze_animations
    )
    async with browser_manager.acquire():
        session = await browser_manager.open_page(
            document, width=width, height=height, scale=scale, allow_external=allow_external, timeout_ms=timeout_ms
        )
        try:
            page = session.page
            await wait_for_page(
                page, ready_js=ready_js, wait_for=wait_for, wait_ms=wait_ms, timeout_ms=timeout_ms
            )
            extra: dict[str, Any] = {}
            page_error = await page.evaluate("() => window.__IMAGE_ERROR__ || null")
            if page_error:
                raise RuntimeError(f"Page script error: {str(page_error)[:1500]}")
            for key, expr in (
                ("three_info", "() => window.__THREE_INFO__ || null"),
                ("ready_info", "() => window.__IMAGE_INFO__ || null"),
            ):
                try:
                    val = await page.evaluate(expr)
                    if val:
                        extra[key] = val
                except Exception:
                    pass

            diag: dict[str, Any] = {"page": {}, "overflow": [], "offscreen": [], "low_contrast": [], "broken_images": [], "fonts": {}}
            if diagnostics:
                try:
                    diag = await page.evaluate(_DIAGNOSTICS_JS)
                except Exception as exc:
                    diag["error"] = str(exc)[:200]

            if selector:
                loc = page.locator(selector).first
                await loc.wait_for(state="visible", timeout=timeout_ms)
                png = await loc.screenshot(type="png", omit_background=transparent, timeout=timeout_ms)
            else:
                png = await page.screenshot(type="png", full_page=full_page, omit_background=transparent, timeout=timeout_ms)

            warnings = build_warnings(diag, session.events, omit_requests=omit_request_warnings) if diagnostics else []
            meta: dict[str, Any] = {
                "render_ms": round((time.perf_counter() - started) * 1000),
                "warnings": warnings,
            }
            if diagnostics:
                meta["diagnostics"] = collect_diagnostics(diag, session.events)
            meta.update(extra)
            return png, meta
        finally:
            await session.close()


async def evaluate_in_page(html: str, js: str, *, width: int, height: int, scale: int = 1, **kwargs):
    """Utility for internal pages: open page, run JS, return value (used by animations)."""
    async with browser_manager.acquire():
        session = await browser_manager.open_page(html, width=width, height=height, scale=scale, **kwargs)
        return session
