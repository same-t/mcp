from __future__ import annotations

import json


def register(reg) -> None:
    tool = reg.tool
    cfg = reg.cfg

    @tool(
        "browser_get_config",
        title="Get config",
        read_only=True,
        caps=("config",),
        start=False,
    )
    def browser_get_config() -> str:
        """Get the final resolved config after merging CLI, env and config file."""
        return json.dumps(cfg.public_dict(), indent=2, ensure_ascii=False)
