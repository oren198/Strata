"""What ``strata register --harness agy`` writes into a project, and how it is undone (#333).

Verified against Antigravity CLI 1.6.4 (``agy``) and ``antigravity.google/docs/*``:

- Workspace MCP servers live in ``<project>/.agents/mcp_config.json`` under
  ``mcpServers.<name>`` as ``{"command": "strata-mcp"}`` (docs:
  ``https://antigravity.google/docs/mcp.md``). Verified live: ``agy`` spawns
  the stdio server with ``cwd=<project>``, ``ppid=<agy pid>``, inherits the
  shell's ``STRATA_AGENT_*`` environment, and sends
  ``clientInfo: {"name": "antigravity-client", "version": "v1.0.0"}`` in
  ``initialize``.
- Workspace lifecycle hooks live in ``<project>/.agents/hooks.json`` (docs:
  ``https://antigravity.google/docs/hooks.md``). Verified live: ``Stop`` fires
  under ``sh`` (grandparent PID ``<agy pid>``, matching ``hook-parent``) with
  camelCase stdin including ``terminationReason``, ``fullyIdle``,
  ``continuationActive``, ``conversationId`` and ``rootConversationId``, and
  expects strict protojson stdout ``{"decision": "continue", "reason": "..."}``
  or ``{}``.
- Project instructions live in ``AGENTS.md`` (always active, no frontmatter;
  docs: ``https://antigravity.google/docs/rules.md``), shared with Codex and
  OpenCode.
- Machine-global settings under ``~/.gemini/*`` are never touched.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Literal

AGENTS_DIR = Path(".agents")
MCP_CONFIG_PATH = AGENTS_DIR / "mcp_config.json"
HOOKS_CONFIG_PATH = AGENTS_DIR / "hooks.json"

#: Tracks which ``.agents/`` files ``register`` created from scratch, so
#: ``unregister`` deletes only files it created and never deletes a pre-existing
#: empty-object file the user already had.
CREATED_MARKER_PATH = Path(".strata") / ".agy-created.json"

#: The ``mcpServers.strata`` entry register writes into ``.agents/mcp_config.json``.
MCP_ENTRY: dict = {"command": "strata-mcp"}

#: Top-level key and value register writes into ``.agents/hooks.json``.
HOOK_KEY = "strata-freshness"
HOOK_ENTRY: dict = {
    "Stop": [
        {
            "type": "command",
            "command": "strata freshness-hook --agy",
            "timeout": 30,
        }
    ]
}

Status = Literal["removed", "edited", "absent"]


def mcp_config_path(project_root: Path) -> Path:
    return project_root / MCP_CONFIG_PATH


def hooks_config_path(project_root: Path) -> Path:
    return project_root / HOOKS_CONFIG_PATH


def load_json_object(path: Path) -> tuple[dict | None, str | None]:
    """``(data, None)`` for a readable JSON object (``{}`` when absent), else ``(None, why)``."""
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, f"not valid JSON ({exc})"
    if not isinstance(data, dict):
        return None, f"not a JSON object (got {type(data).__name__})"
    return data, None


def dump(data: dict) -> str:
    return json.dumps(data, indent=2) + "\n"


def _mcp_servers(data: dict) -> dict | None:
    servers = data.get("mcpServers")
    return servers if isinstance(servers, dict) else None


def mcp_entry(data: dict) -> object | None:
    """The ``mcpServers.strata`` value, or ``None``."""
    servers = _mcp_servers(data)
    return servers.get("strata") if servers is not None else None


def merge_mcp_entry(data: dict) -> Literal["added", "present", "blocked"]:
    """Add :data:`MCP_ENTRY` to *data* in place.

    ``present`` when a strata entry already exists (any shape, left untouched);
    ``blocked`` when ``mcpServers`` exists and is not an object.
    """
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        return "blocked"
    if "strata" in servers:
        return "present"
    servers["strata"] = copy.deepcopy(MCP_ENTRY)
    return "added"


def remove_mcp_entry(data: dict) -> Status:
    """Remove ``mcpServers.strata`` only when it still matches :data:`MCP_ENTRY`."""
    servers = _mcp_servers(data)
    if servers is None or "strata" not in servers:
        return "absent"
    if servers["strata"] != MCP_ENTRY:
        return "edited"
    del servers["strata"]
    if not servers:
        del data["mcpServers"]
    return "removed"


def hook_entry(data: dict) -> object | None:
    """The ``strata-freshness`` hook value, or ``None``."""
    return data.get(HOOK_KEY)


def merge_hook_entry(data: dict) -> Literal["added", "present"]:
    """Add :data:`HOOK_ENTRY` under :data:`HOOK_KEY` in place."""
    if HOOK_KEY in data:
        return "present"
    data[HOOK_KEY] = copy.deepcopy(HOOK_ENTRY)
    return "added"


def remove_hook_entry(data: dict) -> Status:
    """Remove :data:`HOOK_KEY` only when it still matches :data:`HOOK_ENTRY`."""
    if HOOK_KEY not in data:
        return "absent"
    if data[HOOK_KEY] != HOOK_ENTRY:
        return "edited"
    del data[HOOK_KEY]
    return "removed"


def load_created_files(project_root: Path) -> set[str]:
    """Names of ``.agents/`` files ``register`` created from scratch."""
    marker = project_root / CREATED_MARKER_PATH
    if not marker.exists():
        return set()
    try:
        raw = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(raw, list):
        return set()
    return {item for item in raw if isinstance(item, str)}


def record_created_file(project_root: Path, name: str) -> None:
    """Record that ``register`` created ``.agents/<name>`` from scratch."""
    created = load_created_files(project_root)
    if name in created:
        return
    created.add(name)
    marker = project_root / CREATED_MARKER_PATH
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(sorted(created)) + "\n", encoding="utf-8")


def unrecord_created_file(project_root: Path, name: str) -> None:
    """Drop *name* from the created-files record; unlink the marker when empty."""
    marker = project_root / CREATED_MARKER_PATH
    if not marker.exists():
        return
    created = load_created_files(project_root)
    created.discard(name)
    if not created:
        marker.unlink(missing_ok=True)
    else:
        marker.write_text(json.dumps(sorted(created)) + "\n", encoding="utf-8")


def wired(project_root: Path) -> bool:
    """Whether this project carries register's Antigravity CLI wiring."""
    mcp_data, _ = load_json_object(mcp_config_path(project_root))
    if mcp_data is not None and mcp_entry(mcp_data) is not None:
        return True
    hooks_data, _ = load_json_object(hooks_config_path(project_root))
    return hooks_data is not None and hook_entry(hooks_data) is not None
