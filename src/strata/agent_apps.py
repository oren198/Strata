"""One description per agent app Strata knows how to wire (#301, #333).

:data:`APPS` is ordered: its order is the order of the ``--harness`` choices, of
detection and of every per-app list. An app's name is both its ``--harness``
value and the name its sessions record.

``strata.install`` imports this module, so this module imports nothing from
``install`` or the CLI. An entry reaches its functions in ``strata.agent_wiring``
through a thin adapter that imports them on first call.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strata.session_state import HARNESS_CLAUDE_CODE, HARNESS_CODEX


@dataclass(frozen=True)
class AgentApp:
    """What Strata knows about one agent app."""

    name: str
    display: str
    #: CLI binaries whose presence on PATH means the app is installed.
    binaries: tuple[str, ...]
    #: Directories under HOME whose presence means the app is installed.
    home_dirs: tuple[str, ...]
    #: Substrings of the MCP ``clientInfo.name`` the app sends.
    client_names: tuple[str, ...]
    #: Project files ``register`` writes or edits for the agent to read.
    instruction_files: tuple[str, ...]
    #: ``"env"``, ``"hook-parent"`` or ``"tool-meta"``.
    session_id_source: str
    #: ``"stop-hook"``, ``"plugin"`` or ``"none"``.
    write_back: str
    #: Where ``register`` copies the skills, or ``None`` when the app has none.
    skills_dir: str | None
    #: Whether this project carries the app's wiring.
    wired: Callable[[Path], bool]


def _wiring(function: str) -> Callable[..., Any]:
    """A thin adapter to ``strata.agent_wiring.<function>``."""

    def call(*args: Any) -> Any:  # noqa: ANN401
        from strata import agent_wiring  # noqa: PLC0415 — it imports install

        return getattr(agent_wiring, function)(*args)

    return call


APPS: dict[str, AgentApp] = {
    app.name: app
    for app in (
        AgentApp(
            name=HARNESS_CLAUDE_CODE,
            display="Claude Code",
            binaries=("claude",),
            home_dirs=(".claude",),
            client_names=("claude",),
            instruction_files=(),
            session_id_source="hook-parent",
            write_back="stop-hook",
            skills_dir=".claude/skills",
            wired=_wiring("claude_code_wired"),
        ),
        AgentApp(
            name=HARNESS_CODEX,
            display="Codex CLI",
            binaries=("codex",),
            home_dirs=(".codex",),
            client_names=("codex",),
            instruction_files=("AGENTS.md",),
            session_id_source="hook-parent",
            write_back="stop-hook",
            skills_dir=None,
            wired=_wiring("codex_wired"),
        ),
    )
}

#: The app used when nothing names one: no flag, no recorded default, none detected.
DEFAULT_APP = HARNESS_CLAUDE_CODE
