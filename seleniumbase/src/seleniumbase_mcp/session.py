"""Long-lived SeleniumBase session used by the MCP tools."""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from mcp.server.fastmcp.exceptions import ToolError
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    InvalidSelectorException,
    JavascriptException,
    NoAlertPresentException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select

from .config import Config, DEVICE_PRESETS
from .jsbridge import bridge_source
from .snapshot import format_page_state
from .util import (
    format_error,
    is_ref,
    key_sequence,
    now_stamp,
    parse_regex,
    redact_url,
    ref_attribute,
    split_target,
    unique_path,
)

try:  # SeleniumBase is a hard dependency but keep the import error readable.
    from seleniumbase import SB
except Exception as exc:  # pragma: no cover - only hit on broken installs
    SB = None
    _SB_IMPORT_ERROR = exc
else:
    _SB_IMPORT_ERROR = None


class BrowserSession:
    """Owns one SeleniumBase browser per context plus all captured page data."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._contexts: dict[str, dict[str, Any]] = {}
        self._driver_value: Any = None
        self._active_context = "default"
        self._lock = threading.RLock()
        self._bridge_installed: set[int] = set()
        self._init_installed: set[int] = set()
        self._closed = False

        # Captured state
        self._nav_id: str | None = None
        self._nav_index = 0
        self._seq: dict[tuple[str, str], int] = {}
        self.console: list[dict[str, Any]] = []
        self.network: list[dict[str, Any]] = []
        self._recorded: list[dict[str, Any]] = []
        self._last_network_listing: list[dict[str, Any]] = []
        self._dialog: dict[str, Any] | None = None
        self._pending_file_chooser = False
        self._webmcp: list[dict[str, Any]] = []
        self._action_config: dict[str, Any] | None = None
        self._last_action: dict[str, Any] | None = None

        # Devtools state
        self._tracing: dict[str, Any] | None = None
        self._video: Any = None
        self._chapters: list[dict[str, Any]] = []
        self._media_state: dict[str, Any] = {}
        self._pending_storage: dict[str, dict[str, str]] = {}
        self._dpr = 1.0
        self._last_used = time.time()
        self._tool_started = 0.0
        self._initial_storage = cfg.storage_state
        self._mouse_x = 0.0
        self._mouse_y = 0.0
        self._last_url = ""
        self._last_title = ""

    # ------------------------------------------------------------- lifecycle
    def _sb_kwargs(self, context: str) -> dict[str, Any]:
        cfg = self.cfg
        width, height = cfg.viewport or (1280, 720)
        kwargs: dict[str, Any] = {
            "browser": cfg.browser,
            "headless": cfg.headless,
            # SeleniumBase always adds --no-sandbox on Linux.
            "window_size": f"{width},{height}",
            "user_data_dir": cfg.profile_dir(context),
            "page_load_strategy": cfg.page_load_strategy or "normal",
        }
        if cfg.uc and cfg.browser == "chrome":
            # Undetected-Chromedriver mode. SeleniumBase only supports Chrome
            # (and Chromium builds) here; Edge/Firefox/Safari run normally.
            kwargs["uc"] = True
        if cfg.executable_path:
            kwargs["binary_location"] = cfg.executable_path
        if cfg.user_agent:
            kwargs["agent"] = cfg.user_agent
        if cfg.locale:
            kwargs["locale_code"] = cfg.locale
        if cfg.proxy_server:
            kwargs["proxy"] = cfg.proxy_server
        if cfg.proxy_bypass:
            kwargs["proxy_bypass_list"] = cfg.proxy_bypass.replace(",", ";")
        if cfg.mobile:
            preset = DEVICE_PRESETS.get(cfg.device or "") or {}
            kwargs["is_mobile"] = True
            kwargs["d_width"] = width
            kwargs["d_height"] = height
            kwargs["d_p_r"] = float(preset.get("dpr", 3))
        if cfg.page_load_strategy and cfg.page_load_strategy not in {"eager", "none"}:
            kwargs.pop("page_load_strategy", None)
        return kwargs

    def _launch(self, context: str | None = None) -> dict[str, Any]:
        if SB is None:  # pragma: no cover
            raise ToolError(
                "SeleniumBase is not installed. Run `pip install seleniumbase`. "
                f"({_SB_IMPORT_ERROR})"
            )
        context = context or self._active_context
        kwargs = self._sb_kwargs(context)
        try:
            manager = SB(**kwargs)
            sb = manager.__enter__()
        except Exception as exc:  # pragma: no cover - depends on host browser
            raise ToolError(format_error(exc)) from exc
        driver = sb.driver
        try:
            driver.set_page_load_timeout(max(1, self.cfg.timeout_navigation) / 1000)
        except Exception:
            pass
        try:
            driver.implicitly_wait(0)
        except Exception:
            pass
        entry = {
            "manager": manager,
            "sb": sb,
            "driver": driver,
            "id": id(driver),
            "profile": kwargs.get("user_data_dir"),
        }
        self._contexts[context] = entry
        if context == self._active_context:
            self._driver = driver
        self._configure_driver(entry)
        return entry

    @property
    def _driver(self) -> Any:
        return getattr(self, "_driver_value", None)

    @_driver.setter
    def _driver(self, value: Any) -> None:
        self._driver_value = value

    @property
    def driver(self) -> Any:
        # Never probe window_handles here: doing so while a JS dialog is open
        # makes ChromeDriver auto-dismiss the dialog before it can be handled.
        if self._driver_value is not None:
            return self._driver_value
        return self.entry()["driver"]

    @property
    def sb(self) -> Any:
        return self.entry()["sb"]

    def entry(self, context: str | None = None) -> dict[str, Any]:
        context = context or self._active_context
        self._ensure_browser(context)
        return self._contexts[context]

    def _alive(self, entry: dict[str, Any] | None) -> bool:
        if not entry:
            return False
        try:
            handles = entry["driver"].window_handles
            return handles is not None
        except Exception:
            return False

    def _ensure_browser(self, context: str | None = None) -> dict[str, Any]:
        context = context or self._active_context
        entry = self._contexts.get(context)
        if self._alive(entry):
            return entry  # type: ignore[return-value]
        idle = self.cfg.idle_timeout or 0
        if idle and self._contexts and (time.time() - self._last_used) * 1000 > idle:
            self._close_all()
        return self._launch(context)

    def _configure_driver(self, entry: dict[str, Any]) -> None:
        driver = entry["driver"]
        width, height = self.cfg.viewport or (1280, 720)
        self._dpr = self._device_pixel_ratio()
        if self.cfg.browser in {"chrome", "edge"}:
            try:
                driver.execute_cdp_cmd(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": width,
                        "height": height,
                        "deviceScaleFactor": self._dpr,
                        "mobile": bool(self.cfg.mobile),
                    },
                )
            except Exception:
                pass
            try:
                driver.execute_cdp_cmd("Network.enable", {})
            except Exception:
                pass
            if self.cfg.grant_permissions:
                try:
                    driver.execute_cdp_cmd(
                        "Browser.grantPermissions",
                        {"permissions": list(self.cfg.grant_permissions)},
                    )
                except Exception:
                    pass
        self._ensure_bridge(entry)

    def _device_pixel_ratio(self) -> float:
        preset = DEVICE_PRESETS.get(self.cfg.device or "") or {}
        return float(preset.get("dpr", 1))

    def switch_context(self, name: str) -> dict[str, Any]:
        self._active_context = name
        entry = self._ensure_browser(name)
        self._driver = entry["driver"]
        return entry

    def close_context(self, name: str) -> None:
        entry = self._contexts.pop(name, None)
        if not entry:
            return
        try:
            entry["manager"].__exit__(None, None, None)
        except Exception:
            try:
                entry["driver"].quit()
            except Exception:
                pass
        if self.cfg.isolated:
            profile = entry.get("profile") or ""
            if profile and Path(profile).exists():
                try:
                    shutil.rmtree(profile, ignore_errors=True)
                except Exception:
                    pass
        if name == self._active_context:
            self._driver = None
            if self._contexts:
                self._active_context = next(iter(self._contexts))
                self._driver = self._contexts[self._active_context]["driver"]

    def _close_all(self) -> None:
        for name in list(self._contexts):
            self.close_context(name)
        self._contexts.clear()
        self._driver = None
        self._active_context = "default"
        self._closed = False

    def close(self) -> str:
        if self._video is not None:
            try:
                self._video.stop()
            except Exception:
                pass
            self._video = None
        if self.cfg.save_session:
            try:
                path = self.cfg.output_path / f"storage-state-{now_stamp()}.json"
                path.write_text(
                    json.dumps(self._collect_storage_state(), indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception:
                pass
        self._close_all()
        self.console.clear()
        self.network.clear()
        self._recorded.clear()
        self._last_network_listing.clear()
        self._seq.clear()
        self._nav_id = None
        self._nav_index = 0
        self._dialog = None
        return "Browser closed."

    # ---------------------------------------------------------------- bridge
    def _source(self) -> str:
        return bridge_source(self.cfg)

    def _ensure_bridge(self, entry: dict[str, Any] | None = None) -> None:
        entry = entry or self.entry()
        driver = entry["driver"]
        driver_id = entry["id"]
        if driver_id not in self._bridge_installed:
            if self.cfg.browser in {"chrome", "edge"}:
                try:
                    driver.execute_cdp_cmd(
                        "Page.addScriptToEvaluateOnNewDocument",
                        {"source": self._source()},
                    )
                except Exception:
                    pass
                for script in self.cfg.init_scripts:
                    try:
                        source = Path(script).expanduser().read_text(encoding="utf-8")
                        driver.execute_cdp_cmd(
                            "Page.addScriptToEvaluateOnNewDocument",
                            {"source": source},
                        )
                    except Exception:
                        continue
            self._bridge_installed.add(driver_id)
        if self._detect_dialog():
            return
        try:
            alive = bool(driver.execute_script("return !!(window.__sbMcp && window.__sbMcp.v === 3)"))
        except (JavascriptException, WebDriverException, TimeoutException):
            alive = False
        if not alive:
            try:
                driver.execute_script(self._source())
            except Exception:
                pass
        if driver_id not in self._init_installed and self.cfg.browser not in {"chrome", "edge"}:
            for script in self.cfg.init_scripts:
                try:
                    driver.execute_script(Path(script).expanduser().read_text(encoding="utf-8"))
                except Exception:
                    continue
            self._init_installed.add(driver_id)

    # ------------------------------------------------------------ tool hooks
    def begin_tool(self, start: bool = True) -> None:
        self._tool_started = time.time()
        if not start:
            self._last_used = time.time()
            return
        # A pending JS dialog prevents any script execution; leave it alone so
        # browser_handle_dialog can deal with it.
        if self._contexts and self._detect_dialog():
            self._last_used = time.time()
            return
        try:
            # entry() checks the idle timeout before reusing/relaunching.
            entry = self.entry()
            self._ensure_bridge(entry)
            self._drain(entry)
        except Exception:
            pass
        finally:
            self._last_used = time.time()

    def end_tool(self, name: str | None = None, settle: bool = False) -> None:
        self._last_used = time.time()
        if not self._contexts:
            return
        try:
            if self._detect_dialog():
                return
            entry = self._contexts.get(self._active_context)
            if not self._alive(entry):
                return
            if name and self._action_config:
                self._show_action_overlay(name)
            if settle and self.cfg.timeout_settle:
                time.sleep(self.cfg.timeout_settle / 1000)
            self._drain(entry)
        except Exception:
            pass

    def _show_action_overlay(self, name: str) -> None:
        label = name[8:] if name.startswith("browser_") else name
        label = label.replace("_", " ")
        try:
            config = self._action_config or {}
            self.driver.execute_script(
                "return window.__sbMcpActionOverlay && window.__sbMcpActionOverlay(arguments[0], arguments[1]);",
                label,
                {
                    "duration": config.get("duration", 800),
                    "position": config.get("position", "top-right"),
                    "cursor": config.get("cursor", "pointer"),
                    "style": config.get("style") or {},
                    "force": True,
                },
            )
        except Exception:
            pass

    def record_tool(self, name: str, arguments: dict[str, Any]) -> None:
        if self._tracing is not None:
            self._tracing["events"].append(
                {"type": "action", "name": name, "args": _jsonable(arguments), "ts": time.time()}
            )
        self._last_action = {"name": name, "args": _jsonable(arguments)}

    def _drain(self, entry: dict[str, Any] | None = None) -> None:
        if not entry:
            return
        if self._detect_dialog():
            return
        try:
            data = entry["driver"].execute_script(
                "return window.__sbMcpDrain ? window.__sbMcpDrain() : null;"
            )
        except (JavascriptException, WebDriverException, TimeoutException, NoAlertPresentException):
            return
        if not isinstance(data, dict):
            return
        nav = str(data.get("navId") or "")
        if nav and nav != self._nav_id:
            self._nav_id = nav
            self._nav_index += 1
        for stream, key, target in (
            ("console", "console", self.console),
            ("network", "network", self.network),
        ):
            marker = (nav, stream)
            last = int(self._seq.get(marker, 0))
            for raw in data.get(key) or []:
                try:
                    seq = int(raw.get("seq", 0))
                except Exception:
                    continue
                if seq <= last:
                    continue
                item = dict(raw)
                item["navIndex"] = self._nav_index
                item["navId"] = nav
                target.append(item)
                last = seq
            self._seq[marker] = last
        self._pending_file_chooser = bool(data.get("pendingFileChooser"))
        webmcp = data.get("webmcp") or []
        if webmcp:
            self._webmcp = list(webmcp)
        if data.get("recording"):
            # The bridge keeps the full list; pull it lazily when recording stops.
            pass
        if len(self._seq) > 200:
            keep = {key for key in self._seq if key[0] == nav}
            self._seq = {key: value for key, value in self._seq.items() if key in keep}
        if len(self.console) > 5000:
            del self.console[: len(self.console) - 5000]
        if len(self.network) > 5000:
            del self.network[: len(self.network) - 5000]

    # --------------------------------------------------------------- dialogs
    def _detect_dialog(self) -> bool:
        if not self._driver:
            return False
        try:
            alert = self._driver.switch_to.alert
            text = alert.text
            self._dialog = {"type": "alert", "message": text}
            return True
        except (NoAlertPresentException, WebDriverException, Exception):
            self._dialog = None
            return False

    def handle_dialog(self, accept: bool, prompt_text: str | None) -> str:
        try:
            alert = self.driver.switch_to.alert
        except Exception:
            self._dialog = None
            return "No dialog is open. It may already have been accepted or dismissed by the browser."
        text = ""
        try:
            text = alert.text
        except Exception:
            pass
        if prompt_text is not None:
            try:
                alert.send_keys(prompt_text)
            except Exception:
                pass
        if accept:
            alert.accept()
            result = "accepted"
        else:
            alert.dismiss()
            result = "dismissed"
        self._dialog = None
        return f'Dialog {result} (message: "{text}").'

    # -------------------------------------------------------------- navigate
    def _validate_url(self, url: str, base_url: str | None = None) -> str:
        value = (url or "").strip()
        if not value:
            raise ToolError("URL must not be empty.")
        lower = value.lower()
        if lower.startswith("file://") and not self.cfg.allow_unrestricted_file_access:
            raise ToolError(
                "file:// navigation is blocked. Pass --allow-unrestricted-file-access to enable it."
            )
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value):
            return value

        base = base_url or self.url()
        usable_base = bool(base and base.startswith(("http://", "https://", "file://")))
        # Paths, queries and fragments are relative to the current page.
        if usable_base and value.startswith(("//", "/", "./", "../", "?", "#")):
            return urljoin(base, value)
        # "second.html" / "data.json" are files, not bare host names.
        extension = value.split("?", 1)[0].split("#", 1)[0].rsplit(".", 1)[-1].lower()
        file_extensions = {
            "html", "htm", "xhtml", "php", "asp", "aspx", "jsp", "js", "mjs",
            "css", "json", "xml", "txt", "md", "csv", "pdf", "png", "jpg",
            "jpeg", "gif", "svg", "webp", "ico", "zip", "gz", "mp4", "webm",
            "mp3", "wav", "woff", "woff2", "ttf", "otf",
        }
        if usable_base and extension in file_extensions:
            return urljoin(base, value)
        # Bare host names (example.com, localhost:8080) default to https.
        if re.match(r"^(?:localhost|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?::\d+)?(?:[/?#]|$)", value):
            return "https://" + value
        if usable_base:
            return urljoin(base, value)
        return "https://" + value

    def navigate(self, url: str, base_url: str | None = None) -> str:
        url = self._validate_url(url, base_url=base_url)
        driver = self.driver
        warning = ""
        try:
            driver.get(url)
        except TimeoutException:
            warning = "Navigation timed out; continuing with the current page."
        except WebDriverException as exc:
            raise ToolError(format_error(exc)) from exc
        self._after_navigation()
        return self.page_state(extra=warning or None)

    def _after_navigation(self) -> None:
        try:
            entry = self.entry()
            self._ensure_bridge(entry)
            if self._initial_storage:
                path = self._initial_storage
                self._initial_storage = None
                try:
                    self._restore_storage_file(path, require_origin=True)
                except Exception:
                    pass
            self._apply_pending_storage()
        except Exception:
            pass

    def back(self) -> str:
        try:
            self.driver.back()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        self._after_navigation()
        return self.page_state()

    def forward(self) -> str:
        try:
            self.driver.forward()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        self._after_navigation()
        return self.page_state()

    def reload(self) -> str:
        try:
            self.driver.refresh()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        self._after_navigation()
        return self.page_state()

    def url(self) -> str:
        try:
            value = self.driver.current_url
            if value:
                self._last_url = value
            return value
        except Exception:
            return self._last_url

    def title(self) -> str:
        try:
            value = self.driver.title
            if value:
                self._last_title = value
            return value
        except Exception:
            return self._last_title

    # -------------------------------------------------------------- snapshot
    def _guard_dialog(self, action: str = "run page scripts") -> None:
        if self._detect_dialog() and self._dialog:
            kind = self._dialog.get("type", "dialog")
            message = self._dialog.get("message", "")
            raise ToolError(
                f'A Javascript {kind} is open ("{message}"). '
                "Call browser_handle_dialog with accept=true/false first; "
                f"the browser cannot {action} while a dialog is blocking the page."
            )

    def snapshot(
        self,
        target: str | None = None,
        depth: int | None = None,
        boxes: bool | None = None,
    ) -> str:
        self._guard_dialog("capture a snapshot")
        driver = self.driver
        element = None
        if target:
            element = self.resolve(target)
        options = {
            "depth": int(depth) if depth else 0,
            "boxes": self.cfg.snapshot_boxes if boxes is None else bool(boxes),
        }
        try:
            text = driver.execute_script(
                "return window.__sbMcpSnapshot(arguments[0], arguments[1]);",
                options,
                element,
            )
        except JavascriptException as exc:
            raise ToolError(f"Could not capture page snapshot: {exc.msg}") from exc
        if not text:
            return "(empty page)"
        return str(text)

    def page_state(self, extra: str | None = None) -> str:
        if not self._contexts:
            return (extra + "\n\n" if extra else "") + "Browser is not open."
        dialog = None
        if self._detect_dialog() and self._dialog:
            dialog = f'{self._dialog.get("type", "dialog")}: "{self._dialog.get("message", "")}"'
        snapshot = None
        if dialog:
            # Any non-alert WebDriver command (title, url, script) auto-dismisses
            # an open prompt with ChromeDriver's default prompt behaviour. Use
            # the last known values instead so browser_handle_dialog still works.
            url = self._last_url
            title = self._last_title
        else:
            if self.cfg.snapshot_mode == "full":
                try:
                    snapshot = self.snapshot()
                except Exception as exc:
                    snapshot = f"(snapshot unavailable: {exc})"
            url = self.url()
            title = self.title()
        url = redact_url(url, self.cfg.redact_url_params)
        return self.cfg.redact(format_page_state(url, title, snapshot, dialog=dialog, extra=extra))

    # --------------------------------------------------------------- targets
    def resolve(self, target: str) -> Any:
        if target is None or str(target).strip() == "":
            raise ToolError("The target element is required.")
        self._guard_dialog("inspect or interact with elements")
        value = str(target).strip()
        driver = self.driver
        element = None
        try:
            element = driver.execute_script(
                "return window.__sbMcpFind ? window.__sbMcpFind(arguments[0]) : null;", value
            )
        except (JavascriptException, InvalidSelectorException, WebDriverException):
            element = None
        if element is not None:
            return element

        candidates: list[tuple[str, str]] = []
        normalised = split_target(value)
        if is_ref(value):
            candidates.append((By.CSS_SELECTOR, f'[data-sb-mcp-ref="{ref_attribute(value)}"]'))
        elif value.startswith("css="):
            candidates.append((By.CSS_SELECTOR, value[4:]))
        elif value.startswith("xpath="):
            candidates.append((By.XPATH, value[6:]))
        elif value.startswith("id="):
            candidates.append((By.ID, value[3:]))
        elif value.startswith("//") or value.startswith("("):
            candidates.append((By.XPATH, value))
        else:
            candidates.append((By.CSS_SELECTOR, value))
            candidates.append((By.XPATH, value))
            candidates.append((By.LINK_TEXT, value))
            candidates.append((By.PARTIAL_LINK_TEXT, value))
            candidates.append((By.NAME, value))
            candidates.append((By.ID, value))
        for by, selector in candidates:
            try:
                found = driver.find_elements(by, selector)
            except (InvalidSelectorException, WebDriverException):
                continue
            for item in found:
                try:
                    if item.is_displayed() or by != By.CSS_SELECTOR:
                        return item
                except StaleElementReferenceException:
                    continue
        hint = (
            " Refs are invalidated by navigation; call browser_snapshot again to get fresh refs."
            if is_ref(value)
            else " Use browser_snapshot to inspect the page and use a ref or a unique CSS selector."
        )
        raise ToolError(f'Element not found: "{normalised}".{hint}')

    def find_all(self, selector: str) -> list[Any]:
        try:
            elements = self.driver.execute_script(
                "return window.__sbMcpFindAll ? window.__sbMcpFindAll(arguments[0]) : [];",
                selector,
            )
            if elements:
                return list(elements)
        except Exception:
            pass
        try:
            return self.driver.find_elements(By.CSS_SELECTOR, selector)
        except Exception:
            return []

    def scroll_into_view(self, element: Any) -> None:
        try:
            self.driver.execute_script(
                "arguments[0].scrollIntoView({block:'center', inline:'center'});", element
            )
        except Exception:
            pass

    def is_visible(self, element: Any) -> bool:
        try:
            return bool(element.is_displayed())
        except Exception:
            return False

    def element_rect(self, element: Any) -> dict[str, float]:
        rect = self.driver.execute_script(
            "const r = arguments[0].getBoundingClientRect();"
            "return {x:r.left, y:r.top, width:r.width, height:r.height};",
            element,
        )
        return rect or {"x": 0, "y": 0, "width": 0, "height": 0}

    # --------------------------------------------------------------- actions
    def click(
        self,
        target: str,
        double: bool = False,
        button: str = "left",
        modifiers: list[str] | None = None,
    ) -> str:
        if button not in {"left", "right", "middle"}:
            raise ToolError('button must be "left", "right" or "middle".')
        element = self.resolve(target)
        self.scroll_into_view(element)
        modifiers = [item.lower() for item in (modifiers or [])]
        try:
            tag = element.tag_name.lower()
            if tag == "input" and (element.get_attribute("type") or "").lower() == "file":
                # Native clicks open the OS file chooser and make ChromeDriver
                # return "invalid argument". Use the bridge instead so the next
                # browser_file_upload call can target this input.
                self.driver.execute_script(
                    "if (window.__sbMcp) window.__sbMcp.pendingFileChooser = arguments[0];"
                    "arguments[0].focus(); arguments[0].click();",
                    element,
                )
                return "Clicked file input (waiting for browser_file_upload)."
        except Exception:
            pass
        try:
            if button == "middle" and self._supports_cdp:
                rect = self.element_rect(element)
                self._cdp_click(
                    rect["x"] + rect["width"] / 2,
                    rect["y"] + rect["height"] / 2,
                    button="middle",
                    click_count=2 if double else 1,
                    modifiers=modifiers,
                )
            elif double or button == "right" or modifiers:
                actions = ActionChains(self.driver)
                modifier_keys = {
                    "alt": Keys.ALT,
                    "control": Keys.CONTROL,
                    "ctrl": Keys.CONTROL,
                    "meta": Keys.META,
                    "shift": Keys.SHIFT,
                }
                pressed = []
                for mod in modifiers:
                    key = modifier_keys.get(mod)
                    if key:
                        actions.key_down(key)
                        pressed.append(key)
                if button == "right":
                    actions.context_click(element)
                elif double:
                    actions.double_click(element)
                else:
                    actions.click(element)
                for key in reversed(pressed):
                    actions.key_up(key)
                actions.perform()
            else:
                try:
                    element.click()
                except (ElementClickInterceptedException, ElementNotInteractableException):
                    self.driver.execute_script("arguments[0].click();", element)
        except (ElementClickInterceptedException, ElementNotInteractableException):
            self.driver.execute_script("arguments[0].click();", element)
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return f"Clicked {target}."

    def type_text(
        self,
        target: str,
        text: str,
        submit: bool = False,
        slowly: bool = False,
    ) -> str:
        element = self.resolve(target)
        self.scroll_into_view(element)
        try:
            try:
                element.click()
            except Exception:
                self.driver.execute_script("arguments[0].focus();", element)
            tag = element.tag_name.lower()
            if tag in {"input", "textarea"}:
                if not slowly:
                    try:
                        element.clear()
                    except Exception:
                        self.driver.execute_script("arguments[0].value = '';", element)
                if slowly:
                    for char in text:
                        element.send_keys(char)
                        time.sleep(0.02)
                elif text:
                    element.send_keys(text)
            elif element.get_attribute("contenteditable") in {"true", ""}:
                self.driver.execute_script("arguments[0].focus();", element)
                if not slowly:
                    self.driver.execute_script(
                        "arguments[0].innerText = arguments[1];"
                        "arguments[0].dispatchEvent(new InputEvent('input', {bubbles:true}));",
                        element,
                        text,
                    )
                else:
                    for char in text:
                        element.send_keys(char)
                        time.sleep(0.02)
            else:
                if slowly:
                    for char in text:
                        element.send_keys(char)
                        time.sleep(0.02)
                else:
                    element.send_keys(text)
            if submit:
                element.send_keys(Keys.ENTER)
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return f'Typed into {target}.' + (" Submitted with Enter." if submit else "")

    def press(self, key: str) -> str:
        sequence = key_sequence(key)
        if not sequence:
            raise ToolError("A key is required.")
        if len(sequence) > 1 and any(part in {Keys.CONTROL, Keys.SHIFT, Keys.ALT, Keys.META} for part in sequence[:-1]):
            last = sequence[-1]
            if len(last) == 1 and last.isalpha():
                sequence[-1] = last.lower()
        try:
            ActionChains(self.driver).send_keys(*sequence).perform()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return f"Pressed {key}."

    def key_down(self, key: str) -> str:
        sequence = key_sequence(key)
        try:
            actions = ActionChains(self.driver)
            for item in sequence:
                actions.key_down(item)
            actions.perform()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return f"Key down: {key}."

    def key_up(self, key: str) -> str:
        sequence = key_sequence(key)
        try:
            actions = ActionChains(self.driver)
            for item in reversed(sequence):
                actions.key_up(item)
            actions.perform()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return f"Key up: {key}."

    def press_sequentially(self, text: str, submit: bool = False) -> str:
        try:
            ActionChains(self.driver).send_keys(text).perform()
            if submit:
                ActionChains(self.driver).send_keys(Keys.ENTER).perform()
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return "Typed text key by key." + (" Submitted with Enter." if submit else "")

    def hover(self, target: str) -> str:
        element = self.resolve(target)
        self.scroll_into_view(element)
        try:
            ActionChains(self.driver).move_to_element(element).perform()
        except Exception:
            try:
                self.driver.execute_script(
                    "arguments[0].dispatchEvent(new MouseEvent('mouseover', {bubbles:true}));", element
                )
            except Exception as exc:
                raise ToolError(format_error(exc)) from exc
        return f"Hovered over {target}."

    def select_option(self, target: str, values: list[str]) -> str:
        element = self.resolve(target)
        self.scroll_into_view(element)
        try:
            select = Select(element)
            selected: list[str] = []
            for value in values:
                try:
                    select.select_by_value(value)
                    selected.append(value)
                    continue
                except Exception:
                    pass
                try:
                    select.select_by_visible_text(value)
                    selected.append(value)
                    continue
                except Exception:
                    pass
                raise ToolError(f'Option "{value}" not found in the dropdown.')
            return "Selected: " + ", ".join(selected)
        except ToolError:
            raise
        except Exception:
            # Custom (non-native) dropdown: click the control, then the option.
            self.click(target)
            time.sleep(0.1)
            for value in values:
                option = None
                try:
                    option = self.driver.find_elements(By.CSS_SELECTOR, '[role="option"]')
                    for item in option:
                        if item.is_displayed() and value.lower() in (item.text or "").lower():
                            item.click()
                            option = item
                            break
                    else:
                        option = None
                except Exception:
                    option = None
                if not option:
                    try:
                        self.driver.execute_script(
                            "const el = window.__sbMcpFind(arguments[0]); if (el) el.click();", value
                        )
                    except Exception:
                        raise ToolError(f'Could not select option "{value}".') from None
            return "Selected: " + ", ".join(values)

    def check(self, target: str, checked: bool) -> str:
        element = self.resolve(target)
        self.scroll_into_view(element)
        try:
            current = bool(element.is_selected())
            if current != checked:
                try:
                    element.click()
                except Exception:
                    self.driver.execute_script("arguments[0].click();", element)
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return ("Checked " if checked else "Unchecked ") + target + "."

    def drag(self, start_target: str, end_target: str) -> str:
        start = self.resolve(start_target)
        end = self.resolve(end_target)
        self.scroll_into_view(start)
        self.scroll_into_view(end)
        try:
            ActionChains(self.driver).drag_and_drop(start, end).perform()
        except Exception:
            if not self._supports_cdp:
                raise
            a = self.element_rect(start)
            b = self.element_rect(end)
            self._cdp_drag(
                a["x"] + a["width"] / 2,
                a["y"] + a["height"] / 2,
                b["x"] + b["width"] / 2,
                b["y"] + b["height"] / 2,
            )
        return f"Dragged {start_target} to {end_target}."

    def drop(self, target: str, paths: list[str] | None, data: dict[str, str] | None) -> str:
        if not paths and not data:
            raise ToolError('At least one of "paths" or "data" must be provided.')
        element = self.resolve(target)
        self.scroll_into_view(element)
        rect = self.element_rect(element)
        x = rect["x"] + rect["width"] / 2
        y = rect["y"] + rect["height"] / 2
        if paths and self._supports_cdp:
            resolved = []
            for raw in paths:
                path = Path(raw).expanduser()
                if not path.exists():
                    raise ToolError(f"File not found: {raw}")
                resolved.append(str(path.resolve()))
            items = [{"mimeType": mime, "data": value, "title": ""} for mime, value in (data or {}).items()]
            drag_data = {"items": items, "files": resolved, "dragOperationsMask": 1}
            for event_type in ("dragEnter", "dragOver", "drop"):
                self.driver.execute_cdp_cmd(
                    "Input.dispatchDragEvent",
                    {"type": event_type, "x": x, "y": y, "data": drag_data},
                )
            return f"Dropped {len(resolved)} file(s) onto {target}."
        if not self._supports_cdp:
            raise ToolError(
                "Dropping files requires CDP (Chrome/Edge). Use browser_file_upload instead."
            )
        # Data-only drop, also works in Firefox.
        self.driver.execute_script(
            """
            const el = arguments[0], data = arguments[1];
            const rect = el.getBoundingClientRect();
            const dt = new DataTransfer();
            Object.keys(data).forEach(k => dt.setData(k, data[k]));
            const opts = {bubbles: true, cancelable: true, dataTransfer: dt,
                          clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2};
            ['dragenter', 'dragover', 'drop'].forEach(type => el.dispatchEvent(new DragEvent(type, opts)));
            """,
            element,
            data or {},
        )
        return f"Dropped data onto {target}."

    def file_upload(self, paths: list[str] | None) -> str:
        element = None
        try:
            element = self.driver.execute_script(
                "return window.__sbMcpPendingFileChooser ? window.__sbMcpPendingFileChooser() : null;"
            )
        except Exception:
            element = None
        if element is None:
            inputs = self.driver.find_elements(By.CSS_SELECTOR, 'input[type="file"]')
            visible = [item for item in inputs if self.is_visible(item)]
            element = (visible or inputs or [None])[-1]
        if element is None:
            raise ToolError(
                "No file input found. Click the upload control first so the file chooser can be intercepted."
            )
        if not paths:
            try:
                element.clear()
            except Exception:
                pass
            try:
                self.driver.execute_script("window.__sbMcpClearPendingFileChooser();")
            except Exception:
                pass
            return "File chooser cancelled."
        resolved = []
        for raw in paths:
            path = Path(raw).expanduser()
            if not path.exists():
                raise ToolError(f"File not found: {raw}")
            resolved.append(str(path.resolve()))

        before_handles = set(self.window_handles())
        uploaded = False
        if self._supports_cdp:
            # ChromeDriver's send_keys on a file input can navigate to file://
            # in some UC builds. DOM.setFileInputFiles is deterministic.
            try:
                selector = self.driver.execute_script(
                    "return window.__sbMcpCssPath ? window.__sbMcpCssPath(arguments[0]) : '';",
                    element,
                )
                if selector:
                    document = self.driver.execute_cdp_cmd(
                        "DOM.getDocument", {"depth": -1, "pierce": True}
                    )
                    node = self.driver.execute_cdp_cmd(
                        "DOM.querySelector",
                        {"nodeId": document["root"]["nodeId"], "selector": selector},
                    )
                    if node.get("nodeId"):
                        self.driver.execute_cdp_cmd(
                            "DOM.setFileInputFiles",
                            {"files": resolved, "nodeId": node["nodeId"]},
                        )
                        uploaded = True
            except Exception:
                uploaded = False
        if not uploaded:
            try:
                element.send_keys("\n".join(resolved))
            except Exception as exc:
                raise ToolError(format_error(exc)) from exc
        try:
            self.driver.execute_script(
                "window.__sbMcpClearPendingFileChooser && window.__sbMcpClearPendingFileChooser();"
            )
        except Exception:
            pass
        # Close any file:// tab a browser/version opened as a side effect.
        try:
            after_handles = set(self.window_handles())
            if before_handles:
                current = self.current_handle()
                for handle in after_handles - before_handles:
                    try:
                        self.driver.switch_to.window(handle)
                        if self.url().startswith("file://"):
                            self.driver.close()
                    except Exception:
                        pass
                if current in set(self.window_handles()):
                    self.driver.switch_to.window(current)
        except Exception:
            pass
        return f"Uploaded {len(resolved)} file(s)."

    # --------------------------------------------------------------- scripts
    def evaluate(self, function: str, target: str | None = None) -> Any:
        if not function or not function.strip():
            raise ToolError("The evaluate function must not be empty.")
        self._guard_dialog("evaluate JavaScript")
        element = self.resolve(target) if target else None
        script = (
            "try {"
            "  const value = (__SB_FN__);"
            "  const call = (typeof value === 'function') ? value(arguments[0]) : value;"
            "  if (call && typeof call.then === 'function') { return call.then(v => v === undefined ? null : v); }"
            "  return call === undefined ? null : call;"
            "} catch (error) { return {__sbMcpError: String(error && (error.stack || error.message || error))}; }"
        ).replace("__SB_FN__", function)
        try:
            result = self.driver.execute_script(script, element)
        except JavascriptException as exc:
            raise ToolError(f"JavaScript evaluation failed: {exc.msg}") from exc
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        if isinstance(result, dict) and "__sbMcpError" in result:
            raise ToolError(f"JavaScript evaluation failed: {result['__sbMcpError']}")
        return result

    def run_code(self, code: str) -> Any:
        if not code or not code.strip():
            raise ToolError("The code must not be empty.")
        namespace: dict[str, Any] = {
            "sb": self.sb,
            "driver": self.driver,
            "page": PageFacade(self),
            "session": self,
            "json": json,
            "time": time,
            "re": re,
        }
        try:
            exec(compile(code, "<seleniumbase-mcp>", "exec"), namespace)
        except SyntaxError as exc:
            if "=>" in code:
                raise ToolError(
                    "This tool runs Python (SeleniumBase), not Playwright JavaScript. "
                    "Use browser_evaluate for page JavaScript, or write Python against `page`, `sb` and `driver`."
                ) from exc
            raise ToolError(f"Python syntax error: {exc}") from exc
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        if "result" in namespace:
            return namespace["result"]
        return None

    # -------------------------------------------------------------- storage
    def cookies_list(self, domain: str | None = None, path: str | None = None) -> list[dict[str, Any]]:
        cookies = self.driver.get_cookies()
        if domain:
            cookies = [item for item in cookies if domain in item.get("domain", "")]
        if path:
            cookies = [item for item in cookies if item.get("path", "") == path]
        return cookies

    def cookie_get(self, name: str) -> dict[str, Any] | None:
        for cookie in self.driver.get_cookies():
            if cookie.get("name") == name:
                return cookie
        return None

    def cookie_set(
        self,
        name: str,
        value: str,
        domain: str | None = None,
        path: str | None = None,
        expires: int | None = None,
        http_only: bool | None = None,
        secure: bool | None = None,
        same_site: str | None = None,
    ) -> dict[str, Any]:
        cookie: dict[str, Any] = {"name": name, "value": value}
        if domain:
            cookie["domain"] = domain
        if path:
            cookie["path"] = path
        if expires is not None:
            cookie["expiry"] = int(expires)
        if http_only is not None:
            cookie["httpOnly"] = bool(http_only)
        if secure is not None:
            cookie["secure"] = bool(secure)
        if same_site:
            cookie["sameSite"] = same_site
        self.driver.add_cookie(cookie)
        return cookie

    def cookie_delete(self, name: str, domain: str | None = None, path: str | None = None) -> str:
        before = len(self.driver.get_cookies())
        if (domain or path) and self._supports_cdp:
            params: dict[str, Any] = {"name": name}
            if domain:
                params["domain"] = domain
            if path:
                params["path"] = path
            try:
                self.driver.execute_cdp_cmd("Network.deleteCookies", params)
            except Exception:
                self.driver.delete_cookie(name)
        else:
            self.driver.delete_cookie(name)
        after = len(self.driver.get_cookies())
        suffix = " (domain/path filter applied)" if (domain or path) else ""
        return f"Deleted cookie {name!r} ({before - after} removed){suffix}."

    def storage(self, kind: str, op: str, key: str | None = None, value: str | None = None) -> Any:
        self._guard_dialog("access web storage")
        result = self.driver.execute_script(
            "return window.__sbMcpStorage(arguments[0], arguments[1], arguments[2], arguments[3]);",
            kind,
            op,
            key,
            value,
        )
        if isinstance(result, dict) and "error" in result:
            raise ToolError(f"Storage access failed: {result['error']}")
        return result

    def storage_state(self, filename: str | None = None) -> str:
        data = self._collect_storage_state()
        if not filename:
            path = self.cfg.output_path / f"storage-state-{now_stamp()}.json"
        else:
            path = self.cfg.resolve_user_path(filename)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return f"Storage state saved to {self.cfg.format_path(path)}"

    def _collect_storage_state(self) -> dict[str, Any]:
        cookies = []
        for cookie in self.driver.get_cookies():
            cookies.append(
                {
                    "name": cookie.get("name"),
                    "value": cookie.get("value"),
                    "domain": cookie.get("domain"),
                    "path": cookie.get("path", "/"),
                    "expires": cookie.get("expiry", -1),
                    "httpOnly": bool(cookie.get("httpOnly", False)),
                    "secure": bool(cookie.get("secure", False)),
                    "sameSite": _normalise_same_site(cookie.get("sameSite")),
                }
            )
        origins: dict[str, dict[str, str]] = dict(self._pending_storage)
        try:
            current = self.driver.execute_script("return window.location.origin;")
            local = self.storage("local", "list") or {}
            if isinstance(local, dict):
                origins[current] = local
        except Exception:
            pass
        return {
            "cookies": cookies,
            "origins": [{"origin": origin, "localStorage": values} for origin, values in origins.items()],
        }

    def set_storage_state(self, filename: str) -> str:
        path = self.cfg.resolve_user_path(filename)
        if not path.exists():
            raise ToolError(f"Storage state file not found: {filename}")
        counts = self._restore_storage_file(str(path), require_origin=True)
        return f"Restored {counts['cookies']} cookie(s) and {counts['origins']} origin(s)."

    def _restore_storage_file(self, filename: str, require_origin: bool) -> dict[str, int]:
        path = Path(filename).expanduser()
        if not path.exists():
            raise ToolError(f"Storage state file not found: {filename}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ToolError(f"Invalid storage state file: {exc}") from exc
        try:
            self.driver.delete_all_cookies()
        except Exception:
            pass
        cookie_count = 0
        for cookie in data.get("cookies") or []:
            payload = {
                "name": cookie.get("name"),
                "value": cookie.get("value"),
                "domain": cookie.get("domain"),
                "path": cookie.get("path", "/"),
                "httpOnly": bool(cookie.get("httpOnly", False)),
                "secure": bool(cookie.get("secure", False)),
            }
            expires = cookie.get("expires", cookie.get("expiry"))
            if expires is not None and float(expires) > 0:
                payload["expiry"] = int(float(expires))
            same_site = cookie.get("sameSite")
            if same_site:
                payload["sameSite"] = _normalise_same_site(same_site)
            try:
                self.driver.add_cookie(payload)
                cookie_count += 1
            except Exception:
                pass
        origins = data.get("origins") or []
        current_origin = ""
        try:
            current_origin = self.driver.execute_script("return window.location.origin;")
        except Exception:
            pass
        applied = 0
        for item in origins:
            origin = item.get("origin")
            values = item.get("localStorage") or {}
            if not origin:
                continue
            if origin == current_origin:
                self._apply_local_storage(values)
                applied += 1
            else:
                self._pending_storage[origin] = values
        return {"cookies": cookie_count, "origins": applied}

    def _apply_local_storage(self, values: dict[str, str]) -> None:
        self.driver.execute_script(
            "const values = arguments[0]; for (const k of Object.keys(values)) localStorage.setItem(k, values[k]);",
            values,
        )

    def _apply_pending_storage(self) -> None:
        if not self._pending_storage:
            return
        try:
            origin = self.driver.execute_script("return window.location.origin;")
        except Exception:
            return
        values = self._pending_storage.pop(origin, None)
        if values:
            try:
                self._apply_local_storage(values)
            except Exception:
                self._pending_storage[origin] = values

    # --------------------------------------------------------------- console
    def console_messages(self, level: str = "info", all_messages: bool = False) -> list[dict[str, Any]]:
        ranks = {"error": 0, "warning": 1, "info": 2, "debug": 3}
        threshold = ranks.get(level, 2)
        entries = self.console if all_messages else [item for item in self.console if item.get("navIndex") == self._nav_index]
        result = []
        for item in entries:
            kind = item.get("type") or "info"
            if kind == "log":
                kind = "info"
            if ranks.get(kind, 2) > threshold:
                continue
            result.append(item)
        return result

    def format_console(self, level: str = "info", all_messages: bool = False) -> str:
        entries = self.console_messages(level, all_messages)
        if not entries:
            return "### Console messages\nNo console messages."
        errors = sum(1 for item in entries if item.get("type") == "error")
        warnings = sum(1 for item in entries if item.get("type") == "warning")
        lines = [
            "### Console messages",
            f"Total messages: {len(entries)} (Errors: {errors}, Warnings: {warnings})",
        ]
        for item in entries:
            kind = str(item.get("type", "info")).lower()
            if kind == "log":
                kind = "info"
            location = item.get("location") or ""
            suffix = f" @ {location}" if location else ""
            lines.append(f"[{kind.upper()}] {item.get('text', '')}{suffix}")
        return self.cfg.redact("\n".join(lines))

    # --------------------------------------------------------------- network
    def network_entries(self, all_requests: bool = False) -> list[dict[str, Any]]:
        if all_requests:
            return list(self.network)
        return [item for item in self.network if item.get("navIndex") == self._nav_index]

    def format_network_requests(
        self,
        include_static: bool = False,
        url_filter: str | None = None,
        all_requests: bool = False,
    ) -> str:
        pattern = parse_regex(url_filter) if url_filter else None
        entries = self.network_entries(all_requests)
        displayed: list[dict[str, Any]] = []
        hidden = 0
        for item in entries:
            if pattern and not pattern.search(item.get("url", "")):
                continue
            status = item.get("status")
            is_static = bool(item.get("static"))
            successful = not item.get("failure") and (status is None or int(status) < 400)
            if not include_static and is_static and successful:
                hidden += 1
                continue
            displayed.append(item)
        self._last_network_listing = displayed
        if not displayed:
            text = "### Network requests\nNo network requests captured."
            if hidden:
                text += f" ({hidden} static request(s) hidden; pass static=true to show them.)"
            return text
        lines = ["### Network requests"]
        for index, item in enumerate(displayed, start=1):
            status = item.get("status")
            status_text = str(status) if status not in (None, "") else "no status"
            if item.get("failure"):
                status_text = f"failed: {item['failure']}"
            url = redact_url(item.get("url", ""), self.cfg.redact_url_params)
            lines.append(
                f"{index}. [{item.get('method', 'GET')}] {url} => {status_text} ({item.get('resourceType', 'other')})"
            )
        if hidden:
            lines.append(f"({hidden} static request(s) hidden; pass static=true to show them.)")
        return self.cfg.redact("\n".join(lines))

    def network_request_details(self, index: int, part: str | None = None) -> str:
        if index < 1:
            raise ToolError("Request index is 1-based.")
        if not self._last_network_listing:
            self.format_network_requests(include_static=False, url_filter=None, all_requests=False)
        entries = self._last_network_listing
        if index > len(entries):
            raise ToolError(f"Request #{index} not found. Use browser_network_requests to see available indexes.")
        item = entries[index - 1]
        url = redact_url(item.get("url", ""), self.cfg.redact_url_params)
        header = f"#{index} [{item.get('method', 'GET')}] {url}"
        request_headers = _format_headers(item.get("requestHeaders"))
        response_headers = _format_headers(item.get("responseHeaders"))
        request_body = item.get("requestBody")
        response_body = item.get("responseBody")
        if part:
            part = part.lower()
            if part in {"request-headers", "request", "headers-request"}:
                return f"{header}\n\nRequest headers:\n{request_headers}"
            if part in {"response-headers", "headers", "headers-response"}:
                return f"{header}\n\nResponse headers:\n{response_headers}"
            if part in {"request-body", "body-request", "post-data"}:
                return f"{header}\n\nRequest body:\n{request_body or '(empty)'}"
            if part in {"response-body", "body", "body-response"}:
                return f"{header}\n\nResponse body:\n{response_body or '(empty)'}"
            raise ToolError(
                'Unknown part. Use "request-headers", "request-body", "response-headers" or "response-body".'
            )
        status = item.get("status")
        details = [
            header,
            f"Status: {status if status is not None else '(unknown)'}",
            f"Resource type: {item.get('resourceType', 'other')}",
            "",
            "Request headers:",
            request_headers,
            "",
            "Request body:",
            request_body or "(empty)",
            "",
            "Response headers:",
            response_headers,
            "",
            "Response body:",
            response_body or "(empty)",
        ]
        return self.cfg.redact("\n".join(details))

    def network_clear(self) -> str:
        self.network.clear()
        self._last_network_listing.clear()
        self._seq = {key: value for key, value in self._seq.items() if key[1] != "network"}
        try:
            self.driver.execute_script("if (window.__sbMcp) { window.__sbMcp.network = []; }")
        except Exception:
            pass
        return "Network requests cleared."

    def set_network_state(self, state: str) -> str:
        offline = state == "offline"
        if self._supports_cdp:
            try:
                self.driver.execute_cdp_cmd(
                    "Network.emulateNetworkConditions",
                    {
                        "offline": offline,
                        "latency": 0,
                        "downloadThroughput": -1,
                        "uploadThroughput": -1,
                    },
                )
            except Exception:
                pass
        try:
            self.driver.execute_script(
                "window.__sbMcpSetOffline && window.__sbMcpSetOffline(arguments[0]);", offline
            )
        except Exception:
            pass
        return f"Network is now {state}."

    def route(self, pattern: str, status: int | None, body: str | None, content_type: str | None, headers: list[str] | None, remove_headers: str | None) -> str:
        if not pattern:
            raise ToolError("A URL pattern is required.")
        header_map: dict[str, str] = {}
        for header in headers or []:
            if ":" in header:
                name, value = header.split(":", 1)
                header_map[name.strip()] = value.strip()
        payload = {
            "pattern": pattern,
            "status": status,
            "body": body or "",
            "contentType": content_type,
            "headers": header_map,
            "removeHeaders": remove_headers or "",
            "mock": bool(body) or status is not None or bool(content_type),
        }
        self.driver.execute_script("window.__sbMcpRoute(arguments[0]);", payload)
        return f'Route added for "{pattern}".'

    def route_list(self) -> str:
        try:
            routes = self.driver.execute_script("return window.__sbMcpRouteList ? window.__sbMcpRouteList() : [];")
        except Exception:
            routes = []
        if not routes:
            return "### Network routes\nNo active routes."
        lines = ["### Network routes"]
        for index, route in enumerate(routes, start=1):
            body = "mock" if route.get("hasBody") else "pass-through"
            ctype = route.get("contentType")
            lines.append(
                f"{index}. {route.get('pattern')} => {route.get('status', 200)} ({body}"
                + (f", {ctype}" if ctype else "")
                + ")"
            )
        return "\n".join(lines)

    def unroute(self, pattern: str | None) -> str:
        self.driver.execute_script("window.__sbMcpUnroute(arguments[0]);", pattern)
        return "All routes removed." if not pattern else f'Routes matching "{pattern}" removed.'

    # --------------------------------------------------------------- devtools
    def emulate_media(
        self,
        color_scheme: str | None = None,
        reduced_motion: str | None = None,
        forced_colors: str | None = None,
        contrast: str | None = None,
        media: str | None = None,
    ) -> str:
        if color_scheme is not None:
            self._media_state["prefers-color-scheme"] = color_scheme
        if reduced_motion is not None:
            self._media_state["prefers-reduced-motion"] = reduced_motion
        if forced_colors is not None:
            self._media_state["forced-colors"] = forced_colors
        if contrast is not None:
            self._media_state["prefers-contrast"] = contrast
        if media is not None:
            self._media_state["media"] = media
        features = [
            {"name": name, "value": value}
            for name, value in self._media_state.items()
            if name != "media" and value
        ]
        if self._supports_cdp:
            try:
                self.driver.execute_cdp_cmd(
                    "Emulation.setEmulatedMedia",
                    {"media": self._media_state.get("media", ""), "features": features},
                )
            except Exception:
                pass
        # Best-effort fallback for Firefox/Safari and for pages that use
        # matchMedia in JavaScript.
        try:
            self.driver.execute_script(
                """
                const state = arguments[0];
                document.documentElement.style.colorScheme = state['prefers-color-scheme'] || '';
                if (!window.__sbMcpMediaPatched) {
                  window.__sbMcpMediaPatched = true;
                  const original = window.matchMedia.bind(window);
                  window.__sbMcpMediaState = {};
                  window.matchMedia = query => {
                    const result = original(query);
                    for (const name of Object.keys(window.__sbMcpMediaState)) {
                      if (query.includes(name)) {
                        try { Object.defineProperty(result, 'matches', {get: () => window.__sbMcpMediaState[name] === 'dark' || window.__sbMcpMediaState[name] === 'reduce'}); } catch (e) {}
                      }
                    }
                    return result;
                  };
                }
                window.__sbMcpMediaState = state;
                """,
                self._media_state,
            )
        except Exception:
            pass
        if not self._supports_cdp:
            return "Media emulation applied best-effort (CDP is required for full fidelity)."
        return "Media emulation applied."

    def highlight(self, key: str, target: str, style: str | None = None) -> str:
        ok = self.driver.execute_script(
            "return window.__sbMcpHighlight ? window.__sbMcpHighlight(arguments[0], arguments[1], arguments[2]) : false;",
            key,
            target,
            style,
        )
        if not ok:
            raise ToolError(f"Could not highlight {target}.")
        return f"Highlighted {target}."

    def hide_highlight(self, key: str | None) -> str:
        self.driver.execute_script(
            "return window.__sbMcpHideHighlight ? window.__sbMcpHideHighlight(arguments[0]) : false;", key
        )
        return "Highlight removed." if key else "All highlights removed."

    def annotate(self) -> tuple[list[list[dict[str, float]]], str, bytes]:
        driver = self.driver
        driver.execute_script("window.__sbMcpAnnotateStart && window.__sbMcpAnnotateStart();")
        deadline = time.time() + (1.5 if self.cfg.headless else 60)
        while time.time() < deadline:
            try:
                status = driver.execute_script(
                    "return window.__sbMcpAnnotateStatus ? window.__sbMcpAnnotateStatus() : {done:true, annotations:[]};"
                )
            except Exception:
                status = {"done": True, "annotations": []}
            if status and status.get("done"):
                break
            time.sleep(0.25)
        # Capture while the drawing canvas is still visible, then remove it.
        png = driver.get_screenshot_as_png()
        annotations = driver.execute_script(
            "return window.__sbMcpAnnotateStop ? window.__sbMcpAnnotateStop() : [];"
        ) or []
        return annotations, "### Annotation", png

    def start_recording(self) -> str:
        try:
            self.driver.execute_script(
                """
                if (window.__sbMcp) {
                  window.__sbMcp.recorded = [];
                  window.__sbMcp.recording = true;
                  window.__sbMcp.recordingStartedAt = Date.now();
                  window.__sbMcp.recorded.push({kind:'navigate', url: location.href, seq: 1});
                }
                """
            )
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        return f"Recording started. The initial URL was {redact_url(self.url(), self.cfg.redact_url_params)}."

    def stop_recording(self) -> str:
        try:
            entries = self.driver.execute_script(
                "if (window.__sbMcp) {"
                "  if (window.__sbMcpFlushRecording) window.__sbMcpFlushRecording();"
                "  window.__sbMcp.recording = false;"
                "  return window.__sbMcp.recorded.slice();"
                "} return [];"
            )
        except Exception as exc:
            raise ToolError(format_error(exc)) from exc
        code = ["# Recorded with seleniumbase-mcp", "from seleniumbase import SB", "", "with SB() as sb:"]
        if not entries:
            return "\n".join(code + ["    pass  # no actions were recorded"])
        for entry in entries:
            kind = entry.get("kind")
            selector = entry.get("selector") or ""
            if kind == "navigate" and entry.get("url"):
                code.append(f"    sb.open({json.dumps(entry['url'])})")
            elif kind == "click" and selector:
                code.append(f"    sb.click({json.dumps('css=' + selector)})")
            elif kind == "fill" and selector:
                code.append(f"    sb.type({json.dumps('css=' + selector)}, {json.dumps(entry.get('value', ''))})")
            elif kind == "select" and selector:
                code.append(
                    f"    sb.select_option_by_text({json.dumps('css=' + selector)}, {json.dumps(entry.get('value', ''))})"
                )
            elif kind == "check" and selector:
                css = json.dumps("css=" + selector)
                code.append(f"    if not sb.is_selected({css}): sb.click({css})")
            elif kind == "uncheck" and selector:
                css = json.dumps("css=" + selector)
                code.append(f"    if sb.is_selected({css}): sb.click({css})")
            elif kind == "press" and selector:
                code.append(
                    f"    sb.press_keys({json.dumps('css=' + selector)}, {json.dumps(str(entry.get('value', '')).upper())})"
                )
            elif kind == "file" and selector:
                code.append(f"    # File input used: {selector}")
        return "\n".join(code)

    def start_tracing(self) -> str:
        self._tracing = {
            "startedAt": time.time(),
            "events": [
                {"type": "context", "url": self.url(), "title": self.title(), "ts": time.time()}
            ],
        }
        return "Trace recording started."

    def stop_tracing(self) -> str:
        if not self._tracing:
            raise ToolError("Tracing is not running. Call browser_start_tracing first.")
        for item in self.console:
            self._tracing["events"].append(
                {
                    "type": "console",
                    "level": item.get("type"),
                    "message": item.get("text"),
                    "ts": (item.get("ts") or 0) / 1000,
                }
            )
        for item in self.network:
            self._tracing["events"].append(
                {
                    "type": "request",
                    "url": item.get("url"),
                    "method": item.get("method"),
                    "status": item.get("status"),
                    "resourceType": item.get("resourceType"),
                    "ts": (item.get("ts") or 0) / 1000,
                }
            )
        path = self.cfg.output_path / f"trace-{now_stamp()}.json"
        payload = {
            "type": "seleniumbase-mcp-trace",
            "version": 1,
            "startedAt": self._tracing.get("startedAt"),
            "stoppedAt": time.time(),
            "events": self._tracing.get("events", []),
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        self._tracing = None
        return (
            f"Trace saved to {self.cfg.format_path(path)}. "
            "This trace contains MCP actions, console messages and network requests "
            "(SeleniumBase cannot produce a Playwright .zip trace)."
        )

    def start_video(
        self,
        filename: str | None = None,
        size: dict[str, int] | None = None,
        fps: int | None = None,
        cursor: bool | None = None,
    ) -> str:
        from .video import VideoRecorder

        if self._video is not None:
            raise ToolError("Video recording is already running.")
        if filename:
            path = self.cfg.resolve_user_path(filename)
        else:
            path = self.cfg.output_path / f"video-{now_stamp()}.webm"
        self._video = VideoRecorder(self, path, size=size, fps=fps or 25, cursor=bool(cursor))
        self._video.start()
        return f"Video recording started: {self.cfg.format_path(path)}"

    def stop_video(self) -> str:
        if self._video is None:
            raise ToolError("Video recording is not running.")
        path = self._video.stop()
        self._video = None
        return f"Video saved to {self.cfg.format_path(path)}"

    def video_chapter(self, title: str, description: str | None, duration: int | None) -> str:
        duration = int(duration or 2000)
        self._chapters.append({"title": title, "description": description, "duration": duration})
        try:
            self.driver.execute_script(
                "window.__sbMcpChapter && window.__sbMcpChapter(arguments[0], arguments[1], arguments[2]);",
                title,
                description or "",
                duration,
            )
        except Exception:
            pass
        return f"Chapter added: {title}."

    def video_show_actions(
        self,
        duration: int | None = None,
        position: str | None = None,
        cursor: str | None = None,
        style: dict[str, str] | None = None,
    ) -> str:
        self._action_config = {
            "duration": int(duration or 800),
            "position": position or "top-right",
            "cursor": cursor or "pointer",
            "style": style or {},
        }
        try:
            self.driver.execute_script(
                "if (window.__sbMcp) { window.__sbMcp.showActions = arguments[0]; }", self._action_config
            )
        except Exception:
            pass
        return "Action overlays enabled."

    def video_hide_actions(self) -> str:
        self._action_config = None
        try:
            self.driver.execute_script("if (window.__sbMcp) { window.__sbMcp.showActions = null; }")
        except Exception:
            pass
        return "Action overlays disabled."

    def resume(self) -> str:
        if not self._supports_cdp:
            return "Script resumption requires CDP (Chrome/Edge); no debugger is attached."
        try:
            self.driver.execute_cdp_cmd("Debugger.resume", {})
            return "Script execution resumed."
        except Exception:
            return "No paused script to resume."

    # --------------------------------------------------------------- screens
    def screenshot(
        self,
        target: str | None = None,
        full_page: bool = False,
        image_type: str | None = None,
        scale: str = "css",
        filename: str | None = None,
    ) -> tuple[Path, bytes, str]:
        from PIL import Image

        fmt = (image_type or (Path(filename).suffix.lstrip(".") if filename else "") or "png").lower()
        if fmt == "jpg":
            fmt = "jpeg"
        if fmt not in {"png", "jpeg", "webp"}:
            raise ToolError('Unsupported image type. Use "png", "jpeg" or "webp".')
        if target and full_page:
            raise ToolError("fullPage cannot be combined with an element screenshot.")
        element = self.resolve(target) if target else None
        data: bytes
        if element is not None:
            self.scroll_into_view(element)
            data = element.screenshot_as_png
        elif full_page and self._supports_cdp:
            try:
                result = self.driver.execute_cdp_cmd(
                    "Page.captureScreenshot",
                    {
                        "format": fmt if fmt != "webp" else "png",
                        "captureBeyondViewport": True,
                        "fromSurface": True,
                    },
                )
                data = base64.b64decode(result["data"])
            except Exception:
                data = self.driver.get_screenshot_as_png()
        else:
            data = self.driver.get_screenshot_as_png()

        image = Image.open(io.BytesIO(data))
        if scale == "css" and self._dpr and self._dpr > 1 and not element:
            width = max(1, int(image.width / self._dpr))
            height = max(1, int(image.height / self._dpr))
            image = image.resize((width, height), Image.LANCZOS)
        output = io.BytesIO()
        if fmt == "jpeg":
            if image.mode not in {"RGB", "L"}:
                image = image.convert("RGB")
            image.save(output, format="JPEG", quality=90)
        elif fmt == "webp":
            image.save(output, format="WEBP", quality=90)
        else:
            image.save(output, format="PNG")
        data = output.getvalue()

        if filename:
            path = self.cfg.resolve_user_path(filename)
        else:
            prefix = "element" if element is not None else "page"
            path = self.cfg.output_path / f"{prefix}-{now_stamp()}.{fmt}"
        path = unique_path(path)
        path.write_bytes(data)
        return path, data, fmt

    def pdf(self, filename: str | None = None) -> Path:
        if not self._supports_cdp:
            raise ToolError("PDF generation requires Chrome or Edge (CDP).")
        result = self.driver.execute_cdp_cmd(
            "Page.printToPDF",
            {"printBackground": True, "preferCSSPageSize": True},
        )
        data = base64.b64decode(result["data"])
        if filename:
            path = self.cfg.resolve_user_path(filename)
        else:
            path = self.cfg.output_path / f"page-{now_stamp()}.pdf"
        path = unique_path(path)
        path.write_bytes(data)
        return path

    # --------------------------------------------------------------- helpers
    @property
    def _supports_cdp(self) -> bool:
        return self.cfg.browser in {"chrome", "edge"}

    def _cdp_click(
        self,
        x: float,
        y: float,
        button: str = "left",
        click_count: int = 1,
        modifiers: list[str] | None = None,
        delay: int = 0,
    ) -> None:
        mask = 0
        for mod in modifiers or []:
            mask |= {"alt": 1, "control": 2, "ctrl": 2, "meta": 4, "shift": 8}.get(mod, 0)
        common = {"x": x, "y": y, "button": button, "clickCount": click_count, "modifiers": mask}
        self.driver.execute_cdp_cmd("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "modifiers": mask})
        self.driver.execute_cdp_cmd("Input.dispatchMouseEvent", {"type": "mousePressed", **common})
        if delay:
            time.sleep(delay / 1000)
        self.driver.execute_cdp_cmd("Input.dispatchMouseEvent", {"type": "mouseReleased", **common})

    def _cdp_drag(self, start_x: float, start_y: float, end_x: float, end_y: float) -> None:
        self.driver.execute_cdp_cmd(
            "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": start_x, "y": start_y}
        )
        self.driver.execute_cdp_cmd(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": start_x, "y": start_y, "button": "left", "clickCount": 1},
        )
        steps = 12
        for step in range(1, steps + 1):
            self.driver.execute_cdp_cmd(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseMoved",
                    "x": start_x + (end_x - start_x) * step / steps,
                    "y": start_y + (end_y - start_y) * step / steps,
                    "button": "left",
                    "buttons": 1,
                },
            )
        self.driver.execute_cdp_cmd(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": end_x, "y": end_y, "button": "left", "clickCount": 1},
        )

    def mouse(self, action: str, **kwargs: Any) -> str:
        x = float(kwargs.get("x", self._mouse_x))
        y = float(kwargs.get("y", self._mouse_y))
        if self._supports_cdp:
            try:
                if action == "move":
                    self.driver.execute_cdp_cmd(
                        "Input.dispatchMouseEvent",
                        {"type": "mouseMoved", "x": x, "y": y},
                    )
                    self._mouse_x, self._mouse_y = x, y
                elif action == "click":
                    self._cdp_click(
                        x,
                        y,
                        button=kwargs.get("button", "left"),
                        click_count=int(kwargs.get("clickCount", 1)),
                        delay=int(kwargs.get("delay", 0) or 0),
                    )
                    self._mouse_x, self._mouse_y = x, y
                elif action == "down":
                    self.driver.execute_cdp_cmd(
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mousePressed",
                            "x": x,
                            "y": y,
                            "button": kwargs.get("button", "left"),
                            "clickCount": 1,
                        },
                    )
                elif action == "up":
                    self.driver.execute_cdp_cmd(
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mouseReleased",
                            "x": x,
                            "y": y,
                            "button": kwargs.get("button", "left"),
                            "clickCount": 1,
                        },
                    )
                elif action == "wheel":
                    self.driver.execute_cdp_cmd(
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mouseWheel",
                            "x": x,
                            "y": y,
                            "deltaX": kwargs.get("deltaX", 0),
                            "deltaY": kwargs.get("deltaY", 0),
                        },
                    )
                elif action == "drag":
                    self._cdp_drag(
                        kwargs["startX"], kwargs["startY"], kwargs["endX"], kwargs["endY"]
                    )
                    self._mouse_x, self._mouse_y = kwargs["endX"], kwargs["endY"]
                return f"Mouse {action} done."
            except Exception:
                pass
        # Fallbacks via element under the point.
        x = kwargs.get("x", kwargs.get("startX", 0))
        y = kwargs.get("y", kwargs.get("startY", 0))
        element = self.driver.execute_script(
            "const el = document.elementFromPoint(arguments[0], arguments[1]); return el;", x, y
        )
        if element is None:
            raise ToolError("No element at that position.")
        rect = self.element_rect(element)
        actions = ActionChains(self.driver)
        offset_x = int(x - rect["x"] - rect["width"] / 2)
        offset_y = int(y - rect["y"] - rect["height"] / 2)
        if action == "move":
            actions.move_to_element_with_offset(element, offset_x, offset_y).perform()
        elif action == "click":
            actions.move_to_element_with_offset(element, offset_x, offset_y)
            if kwargs.get("clickCount", 1) == 2:
                actions.double_click()
            else:
                actions.click()
            actions.perform()
        elif action == "wheel":
            self.driver.execute_script("window.scrollBy(arguments[0], arguments[1]);", kwargs.get("deltaX", 0), kwargs.get("deltaY", 0))
        elif action == "drag":
            end = self.driver.execute_script(
                "const el = document.elementFromPoint(arguments[0], arguments[1]); return el;",
                kwargs["endX"],
                kwargs["endY"],
            )
            if end is not None:
                ActionChains(self.driver).drag_and_drop(element, end).perform()
        return f"Mouse {action} done."

    # ---------------------------------------------------------------- misc
    def window_handles(self) -> list[str]:
        return list(self.driver.window_handles)

    def current_handle(self) -> str:
        return self.driver.current_window_handle

    def switch_to_handle(self, handle: str) -> None:
        self.driver.switch_to.window(handle)

    def tab_info(self) -> list[dict[str, Any]]:
        current = self.current_handle()
        result = []
        for handle in self.window_handles():
            try:
                self.driver.switch_to.window(handle)
                result.append(
                    {
                        "handle": handle,
                        "title": self.title(),
                        "url": redact_url(self.url(), self.cfg.redact_url_params),
                        "current": handle == current,
                    }
                )
            except Exception:
                result.append({"handle": handle, "title": "", "url": "", "current": handle == current})
        try:
            self.driver.switch_to.window(current)
        except Exception:
            pass
        return result

    def new_tab(self, url: str | None = None, isolated_context: str | None = None) -> str:
        if isolated_context and isolated_context != "default":
            self.switch_context(isolated_context)
        base_url = self.url()
        previous_handles = self.window_handles()
        self.driver.switch_to.new_window("tab")
        if url:
            try:
                return self.navigate(url, base_url=base_url)
            except Exception:
                # A failed navigation should not leave a stray empty tab that
                # shifts every subsequent tab index.
                try:
                    self.driver.close()
                    remaining = self.window_handles()
                    if remaining:
                        self.driver.switch_to.window(remaining[0])
                    elif previous_handles:
                        self.driver.switch_to.window(previous_handles[0])
                except Exception:
                    pass
                raise
        return self.page_state(extra="Opened a new tab.")

    def close_tab(self, index: int | None = None) -> str:
        handles = self.window_handles()
        if not handles:
            return "No tabs are open."
        if index is None:
            handle = self.current_handle()
        else:
            if index < 0 or index >= len(handles):
                raise ToolError(f"Tab index {index} is out of range (0-{len(handles) - 1}).")
            handle = handles[index]
        self.driver.switch_to.window(handle)
        self.driver.close()
        remaining = self.window_handles()
        if remaining:
            self.driver.switch_to.window(remaining[0])
            return self.page_state(extra="Tab closed.")
        context = self._active_context
        self.close_context(context)
        return "Tab closed. No tabs remain."

    def select_tab(self, index: int) -> str:
        handles = self.window_handles()
        if index < 0 or index >= len(handles):
            raise ToolError(f"Tab index {index} is out of range (0-{len(handles) - 1}).")
        self.driver.switch_to.window(handles[index])
        self._after_navigation()
        return self.page_state()

    def resize(self, width: int, height: int) -> str:
        if width <= 0 or height <= 0:
            raise ToolError("Width and height must be positive.")
        if self._supports_cdp:
            try:
                self.driver.execute_cdp_cmd(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": width,
                        "height": height,
                        "deviceScaleFactor": self._dpr,
                        "mobile": bool(self.cfg.mobile),
                    },
                )
            except Exception:
                self.driver.set_window_size(width, height)
        else:
            self.driver.set_window_size(width, height)
        return self.page_state(extra=f"Resized to {width}x{height}.")

    def wait_for_text(self, text: str | None, gone: bool = False, timeout_ms: int | None = None) -> bool:
        timeout = (timeout_ms if timeout_ms is not None else self.cfg.timeout_action) / 1000
        deadline = time.time() + max(0.1, timeout)
        needle = text or ""
        while time.time() < deadline:
            try:
                present = bool(
                    self.driver.execute_script(
                        "return window.__sbMcpHasText ? window.__sbMcpHasText(arguments[0]) : false;",
                        needle,
                    )
                )
            except Exception:
                try:
                    present = needle in (self.driver.page_source or "")
                except Exception:
                    present = False
            if present != gone:
                return True
            time.sleep(0.1)
        return False


class PageFacade:
    """Tiny Playwright-like facade used by browser_run_code_unsafe."""

    def __init__(self, session: BrowserSession):
        self.session = session

    @property
    def url(self) -> str:
        return self.session.url()

    def title(self) -> str:
        return self.session.title()

    def goto(self, url: str, **_kwargs: Any) -> None:
        self.session.navigate(url)

    def go_back(self) -> None:
        self.session.back()

    def go_forward(self) -> None:
        self.session.forward()

    def reload(self) -> None:
        self.session.reload()

    def content(self) -> str:
        return self.session.driver.page_source

    def evaluate(self, script: str, arg: Any = None) -> Any:
        if "=>" in script or script.strip().startswith("function"):
            return self.session.evaluate(script, None)
        return self.session.driver.execute_script(script, arg)

    def click(self, selector: str) -> None:
        self.session.click(selector)

    def fill(self, selector: str, value: str) -> None:
        self.session.type_text(selector, value)

    def type(self, selector: str, text: str) -> None:
        self.session.type_text(selector, text, slowly=True)

    def press(self, selector: str, key: str) -> None:
        self.session.click(selector)
        self.session.press(key)

    def wait_for_timeout(self, milliseconds: int) -> None:
        time.sleep(max(0, milliseconds) / 1000)

    def wait_for_selector(self, selector: str, timeout: int | None = None) -> Any:
        timeout = timeout or self.session.cfg.timeout_action
        end = time.time() + timeout / 1000
        while time.time() < end:
            try:
                return self.session.resolve(selector)
            except Exception:
                time.sleep(0.1)
        raise ToolError(f'Timed out waiting for selector "{selector}".')

    def locator(self, selector: str) -> "LocatorFacade":
        return LocatorFacade(self.session, selector)

    def screenshot(self, path: str | None = None, full_page: bool = False) -> bytes:
        _, data, _ = self.session.screenshot(filename=path, full_page=full_page)
        return data

    def set_viewport_size(self, size: dict[str, int]) -> None:
        self.session.resize(int(size["width"]), int(size["height"]))


class LocatorFacade:
    def __init__(self, session: BrowserSession, selector: str):
        self.session = session
        self.selector = selector

    def click(self) -> None:
        self.session.click(self.selector)

    def fill(self, value: str) -> None:
        self.session.type_text(self.selector, value)

    def type(self, text: str) -> None:
        self.session.type_text(self.selector, text, slowly=True)

    def press(self, key: str) -> None:
        self.session.click(self.selector)
        self.session.press(key)

    def text_content(self) -> str | None:
        element = self.session.resolve(self.selector)
        return element.get_attribute("textContent")

    def inner_text(self) -> str:
        element = self.session.resolve(self.selector)
        return element.text

    def is_visible(self) -> bool:
        try:
            return self.session.resolve(self.selector).is_displayed()
        except Exception:
            return False

    def count(self) -> int:
        return len(self.session.find_all(self.selector))

    def all_text_contents(self) -> list[str]:
        return [element.text for element in self.session.find_all(self.selector)]

    def get_attribute(self, name: str) -> str | None:
        return self.session.resolve(self.selector).get_attribute(name)

    def wait_for(self, timeout: int | None = None, **_kwargs: Any) -> None:
        end = time.time() + (timeout or self.session.cfg.timeout_action) / 1000
        while time.time() < end:
            try:
                element = self.session.resolve(self.selector)
                if element.is_displayed():
                    return
            except Exception:
                pass
            time.sleep(0.1)
        raise ToolError(f'Timed out waiting for "{self.selector}".')

    def screenshot(self, path: str | None = None) -> bytes:
        _, data, _ = self.session.screenshot(target=self.selector, filename=path)
        return data


def _normalise_same_site(value: Any) -> str:
    text = str(value or "Lax").strip().lower()
    if text in {"strict"}:
        return "Strict"
    if text in {"none", "no_restriction"}:
        return "None"
    return "Lax"


def _format_headers(headers: Any) -> str:
    if not headers:
        return "(none)"
    if isinstance(headers, list):
        return "\n".join(f"  {item}" for item in headers)
    if isinstance(headers, dict):
        return "\n".join(f"  {name}: {value}" for name, value in headers.items())
    return str(headers)


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except Exception:
        return str(value)
