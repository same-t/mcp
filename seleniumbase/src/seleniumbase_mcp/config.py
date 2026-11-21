"""Configuration for the SeleniumBase MCP server.

The option surface intentionally mirrors Playwright MCP where it makes sense so
that existing MCP client configuration can be reused by swapping the command.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CORE_CAPABILITIES = {
    "core",
    "tabs",
    "pdf",
    "vision",
    "devtools",
    "network",
    "storage",
    "testing",
    "config",
}

# Extra tools that upstream ships as "skill only" (not exposed through MCP).
# They are opt-in here because they are genuinely useful for agents.
SKILL_CAPABILITIES = {
    "skills",
    "check",
    "uncheck",
    "reload",
    "navigate_forward",
    "press_sequentially",
    "keydown",
    "keyup",
    "console_clear",
    "network_clear",
    "webmcp",
}

DEFAULT_CAPABILITIES = CORE_CAPABILITIES

DEVICE_PRESETS: dict[str, dict[str, Any]] = {
    "iPhone 15": {"width": 393, "height": 852, "dpr": 3, "mobile": True},
    "iPhone 15 Pro": {"width": 393, "height": 852, "dpr": 3, "mobile": True},
    "iPhone 15 Pro Max": {"width": 430, "height": 932, "dpr": 3, "mobile": True},
    "iPhone 14": {"width": 390, "height": 844, "dpr": 3, "mobile": True},
    "iPhone 13": {"width": 390, "height": 844, "dpr": 3, "mobile": True},
    "iPhone SE": {"width": 375, "height": 667, "dpr": 2, "mobile": True},
    "Pixel 7": {"width": 412, "height": 915, "dpr": 2.625, "mobile": True},
    "Pixel 5": {"width": 393, "height": 851, "dpr": 2.75, "mobile": True},
    "Galaxy S9+": {"width": 320, "height": 658, "dpr": 4.5, "mobile": True},
    "Galaxy S24": {"width": 384, "height": 854, "dpr": 3, "mobile": True},
    "iPad Mini": {"width": 768, "height": 1024, "dpr": 2, "mobile": True},
    "iPad Pro 11": {"width": 834, "height": 1194, "dpr": 2, "mobile": True},
    "Desktop Chrome": {"width": 1280, "height": 720, "dpr": 1, "mobile": False},
    "Desktop Firefox": {"width": 1280, "height": 720, "dpr": 1, "mobile": False},
}

DEFAULT_VIEWPORT = (1280, 720)


def _env_bool(value: str) -> bool:
    return value.strip().lower() not in {"", "0", "false", "no", "off", "none"}


def _env_first(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value is not None and value != "":
            return value
    return None


def workspace_root() -> Path:
    raw = _env_first("SELENIUMBASE_MCP_WORKSPACE", "PLAYWRIGHT_MCP_WORKSPACE")
    return Path(raw).expanduser().resolve() if raw else Path.cwd().resolve()


@dataclass
class Config:
    # Browser
    browser: str = "chrome"
    headless: bool = False
    uc: bool = True
    executable_path: str | None = None
    user_data_dir: str | None = None
    isolated: bool = False
    viewport: tuple[int, int] | None = DEFAULT_VIEWPORT
    device: str | None = None
    mobile: bool = False
    user_agent: str | None = None
    locale: str | None = None
    proxy_server: str | None = None
    proxy_bypass: str | None = None
    ignore_https_errors: bool = False
    no_sandbox: bool = True
    page_load_strategy: str | None = None
    grant_permissions: list[str] = field(default_factory=list)
    init_scripts: list[str] = field(default_factory=list)
    storage_state: str | None = None
    allowed_origins: list[str] = field(default_factory=list)
    blocked_origins: list[str] = field(default_factory=list)

    # Timeouts / behaviour
    timeout_action: int = 5000
    timeout_navigation: int = 60000
    timeout_settle: int = 500
    timeout_expect: int = 5000
    idle_timeout: int | None = None
    console_level: str = "info"

    # Output / files
    output_dir: str | None = None
    file_paths: str = "relative"
    image_responses: str = "allow"
    snapshot_mode: str = "full"
    snapshot_boxes: bool = False
    allow_unrestricted_file_access: bool = False
    save_session: bool = False

    # Privacy
    secrets: dict[str, str] = field(default_factory=dict)
    redact_url_params: list[str] = field(default_factory=list)
    test_id_attribute: str = "data-testid"

    # Server
    host: str = "localhost"
    port: int = 0
    capabilities: set[str] = field(default_factory=lambda: set(DEFAULT_CAPABILITIES))
    codegen: str = "python"
    workspace: str = field(default_factory=lambda: str(workspace_root()))
    config_file: str | None = None

    # ------------------------------------------------------------------ paths
    @property
    def workspace_path(self) -> Path:
        return Path(self.workspace).expanduser().resolve()

    @property
    def output_path(self) -> Path:
        if self.output_dir:
            path = Path(self.output_dir).expanduser()
            path.mkdir(parents=True, exist_ok=True)
            return path.resolve()
        path = Path(tempfile.gettempdir()) / "seleniumbase-mcp-output"
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    def profile_dir(self, context: str = "default") -> str:
        if self.isolated:
            path = Path(tempfile.mkdtemp(prefix=f"seleniumbase-mcp-{context}-"))
        elif self.user_data_dir:
            path = Path(self.user_data_dir).expanduser()
            if context != "default":
                path = path.parent / f"{path.name}-{context}"
        else:
            # Key the profile by workspace, like Playwright MCP does, so two
            # projects do not fight over the same persistent Chrome profile.
            digest = hashlib.sha256(str(self.workspace_path).encode("utf-8")).hexdigest()[:10]
            path = Path.home() / ".cache" / "seleniumbase-mcp" / f"profile-{digest}"
            if context != "default":
                path = path.parent / f"{path.name}-{context}"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def resolve_user_path(self, filename: str) -> Path:
        """Resolve an explicit filename supplied by the model.

        Mirrors Playwright MCP: relative paths live under the workspace root and
        absolute paths outside of it are refused unless unrestricted access was
        explicitly enabled.
        """
        raw = Path(filename).expanduser()
        if raw.is_absolute():
            resolved = raw.resolve()
        else:
            resolved = (self.workspace_path / raw).resolve()
        if not self.allow_unrestricted_file_access:
            root = self.workspace_path
            try:
                resolved.relative_to(root)
            except ValueError:
                raise PermissionError(
                    f'File access outside the workspace is blocked: "{filename}". '
                    f'Use a path inside "{root}" or pass --allow-unrestricted-file-access.'
                ) from None
        resolved.parent.mkdir(parents=True, exist_ok=True)
        return resolved

    def format_path(self, path: Path | str) -> str:
        path = Path(path)
        if self.file_paths == "absolute":
            return str(path)
        try:
            return str(path.resolve().relative_to(self.workspace_path))
        except ValueError:
            return str(path)

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    # --------------------------------------------------------------- privacy
    def redact(self, text: str) -> str:
        if not text:
            return text
        for value in sorted(self.secrets.values(), key=len, reverse=True):
            if value and len(value) >= 4:
                text = text.replace(value, "<secret>")
        return text

    def public_dict(self) -> dict[str, Any]:
        data = dataclasses.asdict(self)
        data["secrets"] = {key: "<secret>" for key in self.secrets}
        data["capabilities"] = sorted(self.capabilities)
        data["workspace"] = str(self.workspace_path)
        data["output_dir"] = str(self.output_path)
        return data


def _read_config_file(path: str) -> dict[str, Any]:
    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise SystemExit(f"Config file not found: {file_path}")
    try:
        return json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in config file {file_path}: {exc}") from exc


def _apply_file_config(cfg: Config, data: dict[str, Any], base_dir: Path) -> None:
    def resolve(raw: str | None) -> str | None:
        if not raw:
            return raw
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = base_dir / path
        return str(path.resolve())

    browser = data.get("browser") or {}
    if isinstance(browser, dict):
        launch = browser.get("launchOptions") or {}
        context = browser.get("contextOptions") or {}
        cfg.browser = browser.get("browserName", cfg.browser)
        cfg.headless = bool(launch.get("headless", cfg.headless))
        cfg.uc = bool(browser.get("uc", cfg.uc))
        cfg.executable_path = resolve(launch.get("executablePath") or cfg.executable_path)
        cfg.user_data_dir = resolve(browser.get("userDataDir") or cfg.user_data_dir)
        cfg.isolated = bool(browser.get("isolated", cfg.isolated))
        if "viewport" in context and context["viewport"]:
            vp = context["viewport"]
            if isinstance(vp, dict):
                cfg.viewport = (int(vp.get("width", 1280)), int(vp.get("height", 720)))
            elif isinstance(vp, (list, tuple)) and len(vp) == 2:
                cfg.viewport = (int(vp[0]), int(vp[1]))
        if launch.get("args"):
            cfg.no_sandbox = "--no-sandbox" in launch["args"]
        cfg.user_agent = context.get("userAgent", cfg.user_agent)
        cfg.ignore_https_errors = bool(context.get("ignoreHTTPSErrors", cfg.ignore_https_errors))
        cfg.locale = context.get("locale", cfg.locale)
        cfg.proxy_server = (context.get("proxy") or {}).get("server", cfg.proxy_server)
        cfg.proxy_bypass = (context.get("proxy") or {}).get("bypass", cfg.proxy_bypass)
        cfg.grant_permissions = list(context.get("permissions", cfg.grant_permissions))
        cfg.storage_state = resolve(browser.get("storageState") or cfg.storage_state)
        cfg.init_scripts = [resolve(p) for p in browser.get("initScript", cfg.init_scripts) or []]

    server = data.get("server") or {}
    cfg.port = int(server.get("port", cfg.port) or 0)
    cfg.host = server.get("host", cfg.host)

    caps = data.get("capabilities")
    if caps:
        cfg.capabilities = _parse_caps(caps)

    if data.get("console", {}).get("level"):
        cfg.console_level = data["console"]["level"]
    if data.get("snapshot", {}).get("mode"):
        cfg.snapshot_mode = data["snapshot"]["mode"]
    if "boxes" in data.get("snapshot", {}):
        cfg.snapshot_boxes = bool(data["snapshot"]["boxes"])
    if data.get("outputDir"):
        cfg.output_dir = resolve(data["outputDir"])
    if data.get("filePaths"):
        cfg.file_paths = data["filePaths"]
    if data.get("imageResponses"):
        cfg.image_responses = data["imageResponses"]
    if data.get("testIdAttribute"):
        cfg.test_id_attribute = data["testIdAttribute"]
    if data.get("codegen"):
        cfg.codegen = data["codegen"]
    cfg.save_session = bool(data.get("saveSession", cfg.save_session))
    if data.get("secrets"):
        cfg.secrets.update({str(k): str(v) for k, v in data["secrets"].items()})
    if data.get("redactUrlParams"):
        cfg.redact_url_params = list(data["redactUrlParams"])
    network = data.get("network") or {}
    if network.get("allowedOrigins"):
        cfg.allowed_origins = list(network["allowedOrigins"])
    if network.get("blockedOrigins"):
        cfg.blocked_origins = list(network["blockedOrigins"])
    timeouts = data.get("timeouts") or {}
    for key, target in (
        ("action", "timeout_action"),
        ("navigation", "timeout_navigation"),
        ("settle", "timeout_settle"),
        ("expect", "timeout_expect"),
        ("idle", "idle_timeout"),
    ):
        if timeouts.get(key) is not None:
            setattr(cfg, target, int(timeouts[key]))


def _parse_caps(raw: Any) -> set[str]:
    if isinstance(raw, str):
        items = [item.strip() for item in raw.split(",") if item.strip()]
    else:
        items = [str(item).strip() for item in raw or []]
    caps: set[str] = set()
    for item in items:
        if item in {"all", "*"}:
            caps |= CORE_CAPABILITIES
        elif item == "skills":
            caps |= SKILL_CAPABILITIES
        elif item in CORE_CAPABILITIES or item in SKILL_CAPABILITIES:
            caps.add(item)
        else:
            raise SystemExit(
                f"Unknown capability {item!r}. "
                f"Choose from: {', '.join(sorted(CORE_CAPABILITIES | SKILL_CAPABILITIES))}"
            )
    caps.add("core")
    return caps


def _parse_viewport(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    try:
        width, height = raw.lower().split("x", 1)
        return int(width), int(height)
    except ValueError:
        raise SystemExit(f'Invalid viewport "{raw}". Expected WIDTHxHEIGHT, e.g. 1280x720.') from None


def _parse_list(raw: str | None, sep: str = ",") -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(sep) if item.strip()]


def _load_secrets(path: str, existing: dict[str, str]) -> dict[str, str]:
    secrets = dict(existing)
    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise SystemExit(f"Secrets file not found: {file_path}")
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        secrets[key.strip()] = value
    return secrets


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seleniumbase-mcp",
        description="SeleniumBase browser automation MCP server",
    )
    parser.add_argument("--config", help="Path to a JSON configuration file")
    parser.add_argument("--browser", help="chrome, chromium, edge, firefox or safari")
    parser.add_argument("--headless", action="store_true", default=None)
    parser.add_argument("--uc", dest="uc", action="store_true", default=None)
    parser.add_argument("--no-uc", dest="uc", action="store_false")
    parser.add_argument("--executable-path", dest="executable_path")
    parser.add_argument("--user-data-dir", dest="user_data_dir")
    parser.add_argument("--isolated", action="store_true", default=None)
    parser.add_argument("--viewport-size", dest="viewport_size")
    parser.add_argument("--device")
    parser.add_argument("--mobile", action="store_true", default=None)
    parser.add_argument("--user-agent", dest="user_agent")
    parser.add_argument("--locale")
    parser.add_argument("--proxy-server", dest="proxy_server")
    parser.add_argument("--proxy-bypass", dest="proxy_bypass")
    parser.add_argument("--ignore-https-errors", dest="ignore_https_errors", action="store_true", default=None)
    parser.add_argument("--no-sandbox", dest="no_sandbox", action="store_true", default=None)
    parser.add_argument("--sandbox", dest="no_sandbox", action="store_false")
    parser.add_argument("--page-load-strategy", dest="page_load_strategy")
    parser.add_argument("--grant-permissions", dest="grant_permissions")
    parser.add_argument("--init-script", dest="init_scripts", action="append", default=None)
    parser.add_argument("--storage-state", dest="storage_state")
    parser.add_argument("--allowed-origins", dest="allowed_origins")
    parser.add_argument("--blocked-origins", dest="blocked_origins")
    parser.add_argument("--timeout-action", dest="timeout_action", type=int)
    parser.add_argument("--timeout-navigation", dest="timeout_navigation", type=int)
    parser.add_argument("--timeout-settle", dest="timeout_settle", type=int)
    parser.add_argument("--idle-timeout", dest="idle_timeout", type=int)
    parser.add_argument("--console-level", dest="console_level")
    parser.add_argument("--output-dir", dest="output_dir")
    parser.add_argument("--file-paths", dest="file_paths", choices=["relative", "absolute"])
    parser.add_argument("--image-responses", dest="image_responses", choices=["allow", "omit", "only"])
    parser.add_argument("--snapshot-mode", dest="snapshot_mode", choices=["full", "none"])
    parser.add_argument("--snapshot-boxes", dest="snapshot_boxes", action="store_true", default=None)
    parser.add_argument("--allow-unrestricted-file-access", dest="allow_unrestricted_file_access", action="store_true", default=None)
    parser.add_argument("--save-session", dest="save_session", action="store_true", default=None)
    parser.add_argument("--secrets")
    parser.add_argument("--redact-url-params", dest="redact_url_params")
    parser.add_argument("--test-id-attribute", dest="test_id_attribute")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--caps")
    parser.add_argument("--codegen", choices=["python", "none"])
    parser.add_argument("--workspace")
    return parser


def load_config(argv: list[str] | None = None) -> Config:
    parser = build_parser()
    args = parser.parse_args(argv)

    cfg = Config()

    # 1) config file (CLI/env override it below)
    config_path = args.config or _env_first("SELENIUMBASE_MCP_CONFIG", "PLAYWRIGHT_MCP_CONFIG")
    if config_path:
        cfg.config_file = config_path
        data = _read_config_file(config_path)
        _apply_file_config(cfg, data, Path(config_path).expanduser().resolve().parent)

    # 2) environment
    cfg.browser = _env_first("SELENIUMBASE_MCP_BROWSER", "PLAYWRIGHT_MCP_BROWSER") or cfg.browser
    if _env_first("SELENIUMBASE_MCP_HEADLESS", "PLAYWRIGHT_MCP_HEADLESS") is not None:
        cfg.headless = _env_bool(_env_first("SELENIUMBASE_MCP_HEADLESS", "PLAYWRIGHT_MCP_HEADLESS") or "")
    env_uc = _env_first("SELENIUMBASE_MCP_UC", "PLAYWRIGHT_MCP_UC")
    if env_uc is not None:
        cfg.uc = _env_bool(env_uc)
    env_exec = _env_first("SELENIUMBASE_MCP_EXECUTABLE_PATH", "PLAYWRIGHT_MCP_EXECUTABLE_PATH")
    if env_exec:
        cfg.executable_path = env_exec
    env_udd = _env_first("SELENIUMBASE_MCP_USER_DATA_DIR", "PLAYWRIGHT_MCP_USER_DATA_DIR")
    if env_udd:
        cfg.user_data_dir = env_udd
    env_isolated = _env_first("SELENIUMBASE_MCP_ISOLATED", "PLAYWRIGHT_MCP_ISOLATED")
    if env_isolated is not None:
        cfg.isolated = _env_bool(env_isolated)
    env_vp = _env_first("SELENIUMBASE_MCP_VIEWPORT_SIZE", "PLAYWRIGHT_MCP_VIEWPORT_SIZE")
    if env_vp:
        cfg.viewport = _parse_viewport(env_vp)
    env_device = _env_first("SELENIUMBASE_MCP_DEVICE", "PLAYWRIGHT_MCP_DEVICE")
    if env_device:
        cfg.device = env_device
    env_mobile = _env_first("SELENIUMBASE_MCP_MOBILE", "PLAYWRIGHT_MCP_MOBILE")
    if env_mobile is not None:
        cfg.mobile = _env_bool(env_mobile)
    for env_name, attr in (
        ("USER_AGENT", "user_agent"),
        ("LOCALE", "locale"),
        ("PROXY_SERVER", "proxy_server"),
        ("PROXY_BYPASS", "proxy_bypass"),
        ("STORAGE_STATE", "storage_state"),
        ("CONSOLE_LEVEL", "console_level"),
        ("OUTPUT_DIR", "output_dir"),
        ("FILE_PATHS", "file_paths"),
        ("IMAGE_RESPONSES", "image_responses"),
        ("SNAPSHOT_MODE", "snapshot_mode"),
        ("TEST_ID_ATTRIBUTE", "test_id_attribute"),
        ("SECRETS_FILE", "secrets_file"),
        ("HOST", "host"),
        ("CODEGEN", "codegen"),
        ("WORKSPACE", "workspace"),
    ):
        value = _env_first(f"SELENIUMBASE_MCP_{env_name}", f"PLAYWRIGHT_MCP_{env_name}")
        if value:
            if attr == "secrets_file":
                cfg.secrets = _load_secrets(value, cfg.secrets)
            else:
                setattr(cfg, attr, value)
    for env_name, attr in (
        ("IGNORE_HTTPS_ERRORS", "ignore_https_errors"),
        ("ALLOW_UNRESTRICTED_FILE_ACCESS", "allow_unrestricted_file_access"),
        ("SNAPSHOT_BOXES", "snapshot_boxes"),
        ("SAVE_SESSION", "save_session"),
    ):
        value = _env_first(f"SELENIUMBASE_MCP_{env_name}", f"PLAYWRIGHT_MCP_{env_name}")
        if value is not None:
            setattr(cfg, attr, _env_bool(value))
    env_sandbox = _env_first("SELENIUMBASE_MCP_SANDBOX", "PLAYWRIGHT_MCP_SANDBOX")
    if env_sandbox is not None:
        cfg.no_sandbox = not _env_bool(env_sandbox)
    env_caps = _env_first("SELENIUMBASE_MCP_CAPS", "PLAYWRIGHT_MCP_CAPS")
    if env_caps:
        cfg.capabilities = _parse_caps(env_caps)
    env_port = _env_first("SELENIUMBASE_MCP_PORT", "PLAYWRIGHT_MCP_PORT")
    if env_port:
        cfg.port = int(env_port)
    for env_name, attr in (
        ("GRANT_PERMISSIONS", "grant_permissions"),
        ("ALLOWED_ORIGINS", "allowed_origins"),
        ("BLOCKED_ORIGINS", "blocked_origins"),
        ("REDACT_URL_PARAMS", "redact_url_params"),
    ):
        value = _env_first(f"SELENIUMBASE_MCP_{env_name}", f"PLAYWRIGHT_MCP_{env_name}")
        if value:
            setattr(cfg, attr, _parse_list(value))
    for env_name, attr in (
        ("TIMEOUT_ACTION", "timeout_action"),
        ("TIMEOUT_NAVIGATION", "timeout_navigation"),
        ("TIMEOUT_SETTLE", "timeout_settle"),
        ("IDLE_TIMEOUT", "idle_timeout"),
    ):
        value = _env_first(f"SELENIUMBASE_MCP_{env_name}", f"PLAYWRIGHT_MCP_{env_name}")
        if value is not None:
            setattr(cfg, attr, int(value))

    # 3) CLI
    if args.browser:
        cfg.browser = args.browser
    if args.headless is not None:
        cfg.headless = args.headless
    if args.uc is not None:
        cfg.uc = args.uc
    if args.executable_path:
        cfg.executable_path = args.executable_path
    if args.user_data_dir:
        cfg.user_data_dir = args.user_data_dir
    if args.isolated is not None:
        cfg.isolated = args.isolated
    if args.viewport_size:
        cfg.viewport = _parse_viewport(args.viewport_size)
    if args.device:
        cfg.device = args.device
    if args.mobile is not None:
        cfg.mobile = args.mobile
    if args.user_agent:
        cfg.user_agent = args.user_agent
    if args.locale:
        cfg.locale = args.locale
    if args.proxy_server:
        cfg.proxy_server = args.proxy_server
    if args.proxy_bypass:
        cfg.proxy_bypass = args.proxy_bypass
    if args.ignore_https_errors is not None:
        cfg.ignore_https_errors = args.ignore_https_errors
    if args.no_sandbox is not None:
        cfg.no_sandbox = args.no_sandbox
    if args.page_load_strategy:
        cfg.page_load_strategy = args.page_load_strategy
    if args.grant_permissions:
        cfg.grant_permissions = _parse_list(args.grant_permissions)
    if args.init_scripts:
        cfg.init_scripts = list(args.init_scripts)
    if args.storage_state:
        cfg.storage_state = args.storage_state
    if args.allowed_origins:
        cfg.allowed_origins = _parse_list(args.allowed_origins)
    if args.blocked_origins:
        cfg.blocked_origins = _parse_list(args.blocked_origins)
    if args.timeout_action is not None:
        cfg.timeout_action = args.timeout_action
    if args.timeout_navigation is not None:
        cfg.timeout_navigation = args.timeout_navigation
    if args.timeout_settle is not None:
        cfg.timeout_settle = args.timeout_settle
    if args.idle_timeout is not None:
        cfg.idle_timeout = args.idle_timeout
    if args.console_level:
        cfg.console_level = args.console_level
    if args.output_dir:
        cfg.output_dir = args.output_dir
    if args.file_paths:
        cfg.file_paths = args.file_paths
    if args.image_responses:
        cfg.image_responses = args.image_responses
    if args.snapshot_mode:
        cfg.snapshot_mode = args.snapshot_mode
    if args.snapshot_boxes is not None:
        cfg.snapshot_boxes = args.snapshot_boxes
    if args.allow_unrestricted_file_access is not None:
        cfg.allow_unrestricted_file_access = args.allow_unrestricted_file_access
    if args.save_session is not None:
        cfg.save_session = args.save_session
    if args.secrets:
        cfg.secrets = _load_secrets(args.secrets, cfg.secrets)
    if args.redact_url_params:
        cfg.redact_url_params = _parse_list(args.redact_url_params)
    if args.test_id_attribute:
        cfg.test_id_attribute = args.test_id_attribute
    if args.host:
        cfg.host = args.host
    if args.port is not None:
        cfg.port = args.port
    if args.caps:
        cfg.capabilities = _parse_caps(args.caps)
    if args.codegen:
        cfg.codegen = args.codegen
    if args.workspace:
        cfg.workspace = args.workspace

    # ------------------------------------------------------------------ post
    cfg.browser = cfg.browser.lower()
    if cfg.browser == "chromium":
        cfg.browser = "chrome"
    if cfg.browser not in {"chrome", "edge", "firefox", "safari"}:
        raise SystemExit(
            f'Unsupported browser "{cfg.browser}". Use chrome, chromium, edge, firefox or safari.'
        )
    if cfg.device:
        preset = DEVICE_PRESETS.get(cfg.device)
        if preset:
            cfg.viewport = (int(preset["width"]), int(preset["height"]))
            cfg.mobile = bool(preset["mobile"])
        else:
            cfg.mobile = True
    if cfg.mobile and not cfg.viewport:
        cfg.viewport = (393, 852)
    if cfg.no_sandbox is None:
        cfg.no_sandbox = True
    if cfg.idle_timeout is None:
        # Milliseconds, matching Playwright MCP: one hour for headless sessions.
        cfg.idle_timeout = 3_600_000 if cfg.headless else 0
    if cfg.timeout_settle < 0:
        cfg.timeout_settle = 0
    if cfg.snapshot_mode not in {"full", "none"}:
        cfg.snapshot_mode = "full"
    if cfg.image_responses not in {"allow", "omit", "only"}:
        cfg.image_responses = "allow"
    cfg.workspace = str(Path(cfg.workspace).expanduser().resolve())
    if cfg.storage_state and not Path(cfg.storage_state).expanduser().exists():
        raise SystemExit(f"Storage state file not found: {cfg.storage_state}")

    if cfg.browser in {"chrome", "edge"} and cfg.ignore_https_errors:
        # The flag is applied as a Chromium argument at launch.
        pass
    return cfg
