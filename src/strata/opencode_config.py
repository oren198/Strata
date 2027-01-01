"""What ``strata register --harness opencode`` writes into a project, and how it is undone (#301).

Verified against OpenCode 2.6.7 (``@opencode/cli``):

- ``opencode mcp add`` writes the project's servers into ``opencode.json`` at the
  project root, under ``mcp.servers.<name>`` as ``{"type": "local", "command":
  [...]}``. OpenCode also reads ``opencode.jsonc``; when only that one exists it
  is the file used here, as long as it is plain JSON.
- Project plugins load from ``.opencode/plugins/<dir>/``: a directory whose
  ``index.js`` default-exports ``{id, setup}``. Strata ships one in
  ``strata/_opencode/plugin`` (the write-back reminder).
- OpenCode reads ``AGENTS.md`` (and ``CLAUDE.md`` only when asked to), so the
  project's ``AGENTS.md`` gets the same Strata block Codex gets.
"""

from __future__ import annotations

import copy
import importlib.resources
import json
from pathlib import Path
from typing import Literal

CONFIG_NAMES = ("opencode.json", "opencode.jsonc")

#: The ``mcp.servers.strata`` entry register writes. No ``environment``: the MCP
#: server inherits OpenCode's environment, as Claude Code's does.
MCP_ENTRY: dict = {"type": "local", "command": ["strata-mcp"]}

#: Where the write-back plugin goes, relative to the project root.
PLUGIN_DIR = Path(".opencode") / "plugins" / "strata"
PLUGIN_FILES = ("package.json", "index.js")

Status = Literal["removed", "edited", "absent"]


def config_path(project_root: Path) -> Path:
    """The project's OpenCode config: ``opencode.json``, or ``opencode.jsonc`` if only it exists."""
    json_path = project_root / CONFIG_NAMES[0]
    jsonc_path = project_root / CONFIG_NAMES[1]
    if not json_path.exists() and jsonc_path.exists():
        return jsonc_path
    return json_path


def load(path: Path) -> tuple[dict | None, str | None]:
    """``(data, None)`` for a readable config (``{}`` when absent), else ``(None, why)``.

    JSON with comments or trailing commas, which OpenCode accepts, is refused here
    rather than rewritten without them.
    """
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, f"not plain JSON ({exc})"
    if not isinstance(data, dict):
        return None, f"not a JSON object (got {type(data).__name__})"
    return data, None


def dump(data: dict) -> str:
    return json.dumps(data, indent=2) + "\n"


def _servers(data: dict) -> dict | None:
    mcp = data.get("mcp")
    if not isinstance(mcp, dict):
        return None
    servers = mcp.get("servers")
    return servers if isinstance(servers, dict) else None


def entry(data: dict) -> object | None:
    """The ``mcp.servers.strata`` value, or ``None``."""
    servers = _servers(data)
    return servers.get("strata") if servers is not None else None


def merge_entry(data: dict) -> Literal["added", "present", "blocked"]:
    """Add :data:`MCP_ENTRY` to *data* in place.

    ``present`` when a strata entry is there already (any shape, left as it is);
    ``blocked`` when ``mcp`` or ``mcp.servers`` is not an object.
    """
    mcp = data.setdefault("mcp", {})
    if not isinstance(mcp, dict):
        return "blocked"
    servers = mcp.setdefault("servers", {})
    if not isinstance(servers, dict):
        return "blocked"
    if "strata" in servers:
        return "present"
    servers["strata"] = copy.deepcopy(MCP_ENTRY)
    return "added"


def remove_entry(data: dict) -> Status:
    """Remove the strata entry only when it is still :data:`MCP_ENTRY`; drop emptied parents."""
    servers = _servers(data)
    if servers is None or "strata" not in servers:
        return "absent"
    if servers["strata"] != MCP_ENTRY:
        return "edited"
    del servers["strata"]
    if not servers:
        del data["mcp"]["servers"]
        if not data["mcp"]:
            del data["mcp"]
    return "removed"


def shipped_plugin(name: str) -> bytes:
    return (importlib.resources.files("strata") / "_opencode" / "plugin" / name).read_bytes()


def plugin_status(project_root: Path) -> Literal["match", "missing", "edited"]:
    """``match`` when every plugin file is byte-identical to the shipped one."""
    plugin_dir = project_root / PLUGIN_DIR
    if not plugin_dir.exists():
        return "missing"
    for name in PLUGIN_FILES:
        path = plugin_dir / name
        if not path.is_file() or path.read_bytes() != shipped_plugin(name):
            return "edited"
    return "match"


def copy_plugin(project_root: Path) -> None:
    plugin_dir = project_root / PLUGIN_DIR
    plugin_dir.mkdir(parents=True, exist_ok=True)
    for name in PLUGIN_FILES:
        (plugin_dir / name).write_bytes(shipped_plugin(name))


def remove_plugin(project_root: Path) -> None:
    """Delete the shipped files and the directories register made, if they are empty."""
    plugin_dir = project_root / PLUGIN_DIR
    for name in PLUGIN_FILES:
        (plugin_dir / name).unlink(missing_ok=True)
    for directory in (plugin_dir, plugin_dir.parent, plugin_dir.parent.parent):
        try:
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            pass


def wired(project_root: Path) -> bool:
    """Whether this project carries register's OpenCode wiring (the entry or the plugin)."""
    data, _ = load(config_path(project_root))
    if data is not None and entry(data) is not None:
        return True
    return (project_root / PLUGIN_DIR / "index.js").exists()
