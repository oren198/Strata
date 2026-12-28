"""Each agent app's wiring: what ``register`` and ``unregister`` do, and the wired check.

``strata.agent_apps`` names these functions; the CLI reaches them through it.
"""

from __future__ import annotations

import json
from pathlib import Path

from strata.install import (
    agents_md_present as _agents_md_present,
)
from strata.install import (
    codex_config_path as _codex_config_path,
)
from strata.install import (
    codex_hook_present as _codex_hook_present,
)
from strata.install import (
    codex_mcp_present as _codex_mcp_present,
)
from strata.install import (
    mcp_server_present as _mcp_server_present,
)
from strata.install import (
    session_start_hook_present as _session_start_hook_present,
)
from strata.install import (
    stop_hook_present as _stop_hook_present,
)


def claude_code_wired(project_root: Path) -> bool:
    """Whether this project carries register's Claude Code markers."""
    mcp_json = project_root / ".mcp.json"
    if mcp_json.exists():
        try:
            mcp_data = json.loads(mcp_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            # Corrupt JSON is not proof there's nothing wired — treat it as
            # conservatively "possibly wired".
            return True
        if not isinstance(mcp_data, dict):
            # Valid JSON but not an object (`[]`, `null`, ...) — same
            # "possibly wired" conservatism as corrupt JSON; the actual
            # unregister step below reports this properly instead of
            # crashing.
            return True
        if _mcp_server_present(mcp_data):
            return True

    settings_json = project_root / ".claude" / "settings.json"
    if not settings_json.exists():
        return False
    try:
        data = json.loads(settings_json.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # Corrupt JSON is not proof there's nothing wired — treat it as
        # conservatively "possibly wired".
        return True
    if not isinstance(data, dict):
        # Valid JSON but not an object (`[]`, `null`, ...) — same
        # "possibly wired" conservatism as corrupt JSON; the actual
        # unregister step below reports this properly instead of
        # crashing.
        return True
    # `_mcp_server_present` here also catches a not-yet-migrated legacy
    # entry (earlier releases wrote mcpServers.strata into settings.json).
    return (
        _mcp_server_present(data) or _stop_hook_present(data) or _session_start_hook_present(data)
    )


def codex_wired(project_root: Path) -> bool:
    """Whether this project is wired for Codex (machine config and ``AGENTS.md``)."""
    # Codex "wiredness" must be project-scoped, not machine-scoped
    # (controller ruling, harness-parity final fix wave): config.toml
    # lives under $CODEX_HOME — a machine-level file shared by every
    # project on the box — so its presence alone is not evidence THIS
    # project registered codex. Require the project-local AGENTS.md
    # marker block too, the project-side evidence register wrote here.
    # This gate applies only to the no-flags default resolution shared
    # by unregister and launch's single-wired fallback; an explicit
    # `--harness codex` bypasses _wired_harnesses entirely and keeps
    # its unconditional-cleanup behavior (Task 3).
    codex_config = _codex_config_path()
    if not codex_config.exists():
        return False
    text = codex_config.read_text(encoding="utf-8")
    if not (_codex_mcp_present(text) or _codex_hook_present(text)):
        return False
    agents_md = project_root / "AGENTS.md"
    if not agents_md.exists():
        return False
    return _agents_md_present(agents_md.read_text(encoding="utf-8"))
