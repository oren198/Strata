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

from strata.session_state import (
    HARNESS_AGY,
    HARNESS_CLAUDE_CODE,
    HARNESS_CODEX,
    HARNESS_OPENCODE,
)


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
    #: ``register``'s wiring for this app (``agent_wiring.RegisterContext``).
    register: Callable[..., None]
    #: The reverse of ``register`` (``agent_wiring.UnregisterContext``).
    unregister: Callable[..., None]
    #: ``register``'s closing "open the app" line: ``(step number, single scope)``.
    next_step: Callable[[int, bool], str]
    #: Whether this project carries the app's wiring.
    wired: Callable[[Path], bool]
    #: Per-app ``strata doctor`` checks; ``None``: doctor has none of the app's own.
    doctor_checks: Callable[..., list] | None
    #: ``strata launch``'s handoff, ``(env, exec_claude) -> exit code``; ``None``:
    #: the app can't be launched and ``launch_refusal`` says why.
    launch: Callable[..., int] | None
    launch_refusal: str | None = None
    #: Whether ``register --bootstrap-venv`` wires the venv into this app.
    wires_venv: bool = False
    #: What ``--bootstrap-venv`` says for an app it cannot wire a venv into.
    venv_skip_notice: str | None = None
    #: For ``session_id_source="tool-meta"``: the tool call ``_meta`` key holding the session id.
    session_meta_key: str | None = None
    #: Whether plain ``register`` (no ``--harness``) wires the app when it finds it; when
    #: ``False`` it prints ``detected_hint`` instead and writes nothing for the app.
    wired_when_detected: bool = True
    detected_hint: str | None = None


def _hand_off(env: dict[str, str], exec_binary: Callable[[dict[str, str]], int]) -> int:
    """Launch through the CLI's own ``exec_claude``, which it passes in."""
    return exec_binary(env)


_CODEX_LAUNCH_REFUSAL = (
    "Codex launch is not wired yet: Codex hands its MCP server only the "
    "[mcp_servers.strata.env] table from its own config, not your shell's "
    "environment, so there is nothing for `strata launch` to export (see README, "
    "'Using Strata with Codex CLI'). Start codex directly; its identity comes "
    "from that table."
)


def _wiring(function: str) -> Callable[..., Any]:
    """A thin adapter to ``strata.agent_wiring.<function>``."""

    def call(*args: Any) -> Any:
        from strata import agent_wiring  # it imports install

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
            register=_wiring("register_claude_code"),
            unregister=_wiring("unregister_claude_code"),
            next_step=_wiring("claude_code_next_step"),
            wired=_wiring("claude_code_wired"),
            doctor_checks=None,
            launch=_hand_off,
            wires_venv=True,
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
            register=_wiring("register_codex"),
            unregister=_wiring("unregister_codex"),
            next_step=_wiring("codex_next_step"),
            wired=_wiring("codex_wired"),
            doctor_checks=None,
            launch=None,
            launch_refusal=_CODEX_LAUNCH_REFUSAL,
            venv_skip_notice=(
                # Accurate on a machine with both: the flag still runs for Claude Code.
                "\n  --bootstrap-venv: codex has no venv-wiring equivalent yet — skipping "
                "that step for codex only (not the rest of --bootstrap-venv). It only "
                "wires .mcp.json for\n"
                "  Claude Code; install strata normally (pipx/pip) so `strata-mcp` and "
                "`strata` are on PATH for\n"
                "  the Codex config register wrote."
            ),
        ),
        AgentApp(
            name=HARNESS_OPENCODE,
            display="OpenCode",
            binaries=("opencode",),
            home_dirs=(".config/opencode", ".local/share/opencode"),
            # OpenCode 2.6.7 sends clientInfo {"name": "opencode", "version": "2.6.7"}.
            client_names=("opencode",),
            instruction_files=("AGENTS.md",),
            # One MCP server serves every OpenCode session in a directory (the server's
            # parent is OpenCode's shared service), so the id comes from each tool call.
            session_id_source="tool-meta",
            session_meta_key="ai.opencode/sessionID",
            wired_when_detected=False,
            detected_hint=(
                "OpenCode found on this machine — not wired; add it with: "
                "strata register --harness opencode"
            ),
            write_back="plugin",
            skills_dir=None,
            register=_wiring("register_opencode"),
            unregister=_wiring("unregister_opencode"),
            next_step=_wiring("opencode_next_step"),
            wired=_wiring("opencode_wired"),
            doctor_checks=_wiring("opencode_doctor_checks"),
            launch=_wiring("launch_opencode"),
            venv_skip_notice=(
                "\n  --bootstrap-venv: opencode has no venv-wiring equivalent yet — skipping "
                "that step for opencode only.\n"
                "  Install strata normally (pipx/pip) so `strata-mcp` and `strata` are on PATH "
                "for opencode.json."
            ),
        ),
        AgentApp(
            name=HARNESS_AGY,
            display="Antigravity CLI",
            binaries=("agy",),
            home_dirs=(".gemini/antigravity-cli",),
            # Antigravity CLI 1.6.4 sends clientInfo
            # {"name": "antigravity-client", "version": "v1.0.0"}.
            client_names=("antigravity",),
            instruction_files=("AGENTS.md",),
            session_id_source="hook-parent",
            write_back="stop-hook",
            skills_dir=None,
            wired_when_detected=False,
            detected_hint=(
                "Antigravity CLI found on this machine — not wired; add it with: "
                "strata register --harness agy"
            ),
            register=_wiring("register_agy"),
            unregister=_wiring("unregister_agy"),
            next_step=_wiring("agy_next_step"),
            wired=_wiring("agy_wired"),
            doctor_checks=_wiring("agy_doctor_checks"),
            launch=_wiring("launch_agy"),
            venv_skip_notice=(
                "\n  --bootstrap-venv: agy has no venv-wiring equivalent yet — skipping "
                "that step for agy only.\n"
                "  Install strata normally (pipx/pip) so `strata-mcp` and `strata` are on PATH "
                "for .agents/mcp_config.json and .agents/hooks.json."
            ),
        ),
    )
}

#: The app used when nothing names one: no flag, no recorded default, none detected.
DEFAULT_APP = HARNESS_CLAUDE_CODE
