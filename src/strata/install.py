"""Additive brownfield-install machinery — the ``strata register`` engine.

This is the stable, documented import surface for the additive install
operations Strata performs when it wires itself into a foreign project:

* the additive ``mcpServers`` merge — into ``.mcp.json`` at the project root
  for Claude Code (that file, not ``.claude/settings.json``, is what Claude
  Code actually reads for project-scoped MCP servers; ``.claude/settings.json``
  has no ``mcpServers`` key in its schema) — an entry is added only when
  absent, user state is never overwritten,
* skill copying into ``.claude/skills/`` (each skill is copied only when
  absent),
* an additive ``permissions.deny`` merge into ``.claude/settings.json`` so
  Claude Code cannot open the resolved store with its file tools (ADR 0013
  D6, issue #173) — Codex's sandbox config cannot deny a workspace path,
  and register does not invent one, and
* ``--diff`` line rendering (the read-only "what would change" view).

The rules live here, once. ``strata register`` (:mod:`strata.__main__`) is
built on this module rather than re-implementing them, and ADR 0009 D3 makes
this boundary a supported public import surface: a tool that installs Strata
wiring into a project reuses these additive-merge semantics instead of forking
them, so there is exactly one implementation. Everything
here is import-name / CLI-name agnostic — it operates on the engine's install
artifacts (the ``strata`` MCP server entry, the ``strata*`` skills), which are
unchanged by the ADR 0009 distribution rename.

The additive rules themselves are ADR 0005 Decision 6 ("strictly additive —
never overwrite user state"); the reverse operations (:func:`remove_gitignore_block`,
:func:`skill_matches_shipped`) back ``strata unregister`` and only ever remove
an artifact that still byte-matches what the current release, or a known
historical release, of register would have written (:data:`_HISTORICAL_ARTIFACT_HASHES`
and ``_classify_drift`` — the same current-or-historical mechanism register's
self-update already uses).

Vocabulary follows CONTEXT.md exactly: scope, fleet, skill, scope-manager.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from strata.agent_apps import APPS

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

__all__ = [
    "MCP_SERVER_NAME",
    "MCP_ENTRY",
    "MCP_ENTRY_HISTORICAL",
    "is_bootstrap_venv_shape_mcp_entry",
    "SKILL_NAMES",
    "HOOK_SCRIPT_NAME",
    "HOOK_COMMAND",
    "HOOK_STOP_ENTRY",
    "HOOK_SCRIPT_NAME_SESSION_START",
    "HOOK_COMMAND_SESSION_START",
    "HOOK_SESSION_START_ENTRY",
    "session_start_hook_present",
    "merge_session_start_hook",
    "remove_session_start_hook",
    "GITIGNORE_MARKER",
    "GITIGNORE_BLOCK",
    "GITIGNORE_BLOCK_HISTORICAL",
    "CONFIG_TOML",
    "is_v1_2_shape_mcp_entry",
    "mcp_server_present",
    "merge_mcp_server",
    "copy_skill",
    "skill_matches_shipped",
    "stop_hook_present",
    "merge_stop_hook",
    "remove_stop_hook",
    "copy_hook",
    "hook_matches_shipped",
    "classify_skill_drift",
    "self_update_skill",
    "classify_hook_drift",
    "self_update_hook",
    "AGENTS_MD_END_MARKER",
    "classify_agents_md_drift",
    "self_update_agents_md_block",
    "remove_gitignore_block",
    "render_action_line",
    "CODEX_MCP_MARKER",
    "CODEX_MCP_BLOCK",
    "CODEX_MCP_BLOCK_HISTORICAL",
    "CODEX_HOOK_MARKER",
    "CODEX_HOOK_BLOCK",
    "CODEX_HOOK_BLOCK_HISTORICAL",
    "codex_config_path",
    "codex_mcp_present",
    "merge_codex_mcp_server",
    "remove_codex_mcp_server",
    "strip_orphaned_mcp_strata_tables",
    "codex_hook_present",
    "merge_codex_freshness_hook",
    "remove_codex_freshness_hook",
    "KNOWN_HARNESSES",
    "find_existing_stores",
    "StoreCandidate",
    "config_toml_for",
    "detect_harnesses",
    "set_default_harness",
    "read_default_harness_from_text",
    "AGENTS_MD_MARKER",
    "agents_md_present",
    "merge_agents_md",
    "remove_agents_md",
    "gitignore_covers_dotenv",
    "write_env_judge_key",
    "CLAUDE_STRATA_DENY_RULES",
    "CLAUDE_STRATA_DENY_COVERAGE",
    "CODEX_WORKSPACE_DENY_GAP",
    "codex_sandbox_can_deny_workspace_path",
    "StoreDenyPlan",
    "claude_store_deny_plan",
    "claude_store_deny_rules",
    "strata_deny_rules_present",
    "merge_strata_deny_rules",
    "remove_strata_deny_rules",
]

# ---------------------------------------------------------------------------
# Canonical install artifacts
# ---------------------------------------------------------------------------

#: Key under the ``mcpServers`` block for the engine's MCP server. This is
#: the import/CLI name (``strata``), unchanged by the ADR 0009 distribution
#: rename — only ``pip install`` names moved. For Claude Code, the
#: ``mcpServers`` block this key lives under is at the PROJECT ROOT's
#: ``.mcp.json`` — Claude Code's actual project-scoped MCP config file, not
#: ``.claude/settings.json`` (that file's schema has no ``mcpServers`` key;
#: ``enabledMcpjsonServers`` there explicitly refers to servers "from
#: .mcp.json"). ``.claude/settings.json`` still carries the ``hooks.Stop``
#: entry below — that location IS correct for hooks.
MCP_SERVER_NAME = "strata"

#: The canonical ``mcpServers.strata`` entry ``strata register`` merges into
#: the project's ``.mcp.json`` and ``strata unregister`` removes (only when
#: the on-disk entry still matches it byte-for-byte). ``strata-mcp`` is
#: resolved on ``PATH`` (ADR 0005 Decision 1).
MCP_ENTRY: dict = {"command": "strata-mcp", "env": {}}

#: No other byte-exact ``mcpServers.strata`` shape has ever shipped besides
#: :data:`MCP_ENTRY` — kept as an explicit empty tuple, not a special case, so
#: legacy-entry migration/removal goes through the same current-or-historical
#: mechanism every other managed artifact does (round-4 unregister fix, bug
#: B: "wire the mechanism uniformly"). The ``--bootstrap-venv`` shape (an
#: absolute ``.strata/.venv/bin/strata-mcp`` path) is NOT a byte-exact entry
#: here — it varies per project — and is matched separately by
#: :func:`is_bootstrap_venv_shape_mcp_entry`.
MCP_ENTRY_HISTORICAL: tuple[dict, ...] = ()

#: The canonical Claude Code skills vendored as package data under
#: ``strata/_skills`` and copied into a project's ``.claude/skills/``.
SKILL_NAMES = ("strata", "strata-worker", "strata-inspect")

#: The vendored ``Stop``-hook script (package data under ``strata/_hooks``),
#: copied into a project's ``.claude/hooks/`` by ``strata register`` (issue #112).
#: A POSIX-``sh`` wrapper that ``exec``s ``strata freshness-hook`` so the running
#: engine is resolved on ``PATH`` like ``strata-mcp`` — no interpreter coupling.
HOOK_SCRIPT_NAME = "strata-stop-hook"

#: The shell command the merged ``hooks.Stop`` entry runs. References the
#: installed wrapper under ``$CLAUDE_PROJECT_DIR`` (the project dir Claude Code
#: exports to hooks) and runs it through ``sh`` so no executable bit is required
#: for the hook to fire. The ``strata-stop-hook`` substring is the marker
#: :func:`stop_hook_present` / :func:`remove_stop_hook` match on.
HOOK_COMMAND = 'sh "$CLAUDE_PROJECT_DIR/.claude/hooks/strata-stop-hook"'

#: Marker substring identifying Strata's own ``hooks.Stop`` command, so the
#: additive merge never mistakes a user's unrelated Stop hook for ours.
_HOOK_COMMAND_MARKER = "strata-stop-hook"

#: The canonical ``hooks.Stop`` group ``strata register`` merges in and
#: ``strata unregister`` removes (only when the on-disk group still matches it
#: byte-for-byte). A single-matcher group with one command hook, matching the
#: Claude Code ``Stop``-hook shape.
HOOK_STOP_ENTRY: dict = {"hooks": [{"type": "command", "command": HOOK_COMMAND}]}

#: The vendored ``SessionStart``-hook script (package data under
#: ``strata/_hooks``), copied into a project's ``.claude/hooks/`` by
#: ``strata register`` — the READ-side trigger, symmetric with
#: :data:`HOOK_SCRIPT_NAME`'s WRITE-side trigger. The Stop hook exists
#: because "contribute before ending" as prose was never enough; the same is
#: true in reverse — an agent's instructions to read its perspective at
#: session start compete with everything else in context and don't fire on
#: their own. A POSIX-``sh`` wrapper that ``exec``s ``strata
#: session-start-hook`` so the running engine is resolved on ``PATH`` like
#: ``strata-mcp``.
HOOK_SCRIPT_NAME_SESSION_START = "strata-session-start-hook"

#: The shell command the merged ``hooks.SessionStart`` entry runs. Mirrors
#: :data:`HOOK_COMMAND` exactly, one hook event over.
HOOK_COMMAND_SESSION_START = 'sh "$CLAUDE_PROJECT_DIR/.claude/hooks/strata-session-start-hook"'

#: Marker substring identifying Strata's own ``hooks.SessionStart`` command,
#: so the additive merge never mistakes a user's unrelated SessionStart hook
#: for ours. Mirrors :data:`_HOOK_COMMAND_MARKER`.
_HOOK_COMMAND_MARKER_SESSION_START = "strata-session-start-hook"

#: The canonical ``hooks.SessionStart`` group ``strata register`` merges in
#: and ``strata unregister`` removes (only when the on-disk group still
#: matches it byte-for-byte). Mirrors :data:`HOOK_STOP_ENTRY`.
HOOK_SESSION_START_ENTRY: dict = {
    "hooks": [{"type": "command", "command": HOOK_COMMAND_SESSION_START}]
}

#: Marker line identifying register's managed ``.gitignore`` block. Matched as
#: an exact line, not a loose ``# Strata`` substring — a user comment like
#: ``# Strata console output`` must not be mistaken for the managed block.
GITIGNORE_MARKER = "# Strata — managed by `strata register`"

#: The managed ``.gitignore`` block register appends (idempotent — detected by
#: :data:`GITIGNORE_MARKER`). ``fleet.yaml`` is deliberately not ignored: it is
#: the team's org chart and must be committed.
GITIGNORE_BLOCK = """\
# Strata — managed by `strata register` — do not remove this line
.strata/.venv/
.strata/strata.db*
.strata/summaries/
.env
# fleet.yaml is intentionally NOT listed above — commit it (it is your team's org chart).
"""

#: Block text register wrote in every release through v1.10.2 (the ``.env``
#: line was folded in at v1.10.3). ``strata unregister`` treats a project
#: registered under one of those older releases the same as one registered
#: under the current release: an unmodified historical block is OURS and is
#: removed cleanly, not flagged as user-edited (round-4 unregister fix, bug
#: B — a project registered under 1.10.2 and unregistered under 1.10.3 saw
#: this exact block misclassified as "edited").
GITIGNORE_BLOCK_HISTORICAL: tuple[str, ...] = (
    "# Strata — managed by `strata register` — do not remove this line\n"
    ".strata/.venv/\n"
    ".strata/strata.db*\n"
    ".strata/summaries/\n"
    "# fleet.yaml is intentionally NOT listed above — commit it (it is your team's org chart).\n",
)

#: Default ``.strata/config.toml`` contents (relative, portable storage paths).
CONFIG_TOML = """\
# Strata per-project configuration — managed by `strata register`.
# Paths are relative to this project's root.
db = ".strata/strata.db"
fleet_yaml = ".strata/fleet.yaml"
summaries_dir = ".strata/summaries"
"""


def config_toml_for(
    *,
    db: str,
    fleet_yaml: str,
    summaries_dir: str,
    adopted: bool = False,
) -> str:
    """Render a ``config.toml`` body pointing at the given project-relative paths.

    :data:`CONFIG_TOML` is the seeded-store default; this renders the same
    file for a store register **adopted** rather than created (issue #178),
    so the config records the layout that was already there instead of the
    one register would have made.
    """
    note = (
        "# Adopted an existing store found in this project — these paths were\n"
        "# already in use, so registering did not create a new one.\n"
        if adopted
        else ""
    )
    return (
        "# Strata per-project configuration — managed by `strata register`.\n"
        "# Paths are relative to this project's root.\n"
        f"{note}"
        f'db = "{db}"\n'
        f'fleet_yaml = "{fleet_yaml}"\n'
        f'summaries_dir = "{summaries_dir}"\n'
    )


# ---------------------------------------------------------------------------
# Self-update — three-state resolution for shipped artifacts (register's
# self-update mechanism).
#
# ``strata register`` re-run today always keeps an existing managed artifact
# (skills, the Stop-hook script, the AGENTS.md block) exactly as it found it
# — so a guidance fix shipped in a new release never reaches an
# already-registered project unless the user deletes the file by hand. This
# table lets register tell "the shipped content changed since this file was
# written, and the user never touched it" (safe to refresh) apart from "the
# user edited this file" (never touch it, ever) — both of which today look
# identical: `installed_text != shipped_text`.
#
# For each managed artifact this records:
#
# - ``"current"``: the sha256 of the content shipped by *this* release.
# - ``"historical"``: the sha256 of every *previous* shipped version — an
#   installed file whose hash lands in this set was written by an older
#   `strata register` and never hand-edited, so it is safe to overwrite with
#   the current shipped content.
#
# MAINTENANCE — read this before editing a shipped artifact:
#
#   Every release that changes a shipped artifact's content (a skill's
#   ``Skill.md``, the Stop-hook script, or ``_templates/AGENTS-strata.md``)
#   MUST, in the same change:
#
#     1. move that artifact's current ``"current"`` hash into its
#        ``"historical"`` set, and
#     2. replace ``"current"`` with the sha256 of the new content.
#
#   Forgetting step 1 means a project running the previous release's content
#   forever reads as "user-edited" and register will never refresh it. The
#   ``test_release_discipline_hashes_are_current`` test in
#   ``tests/test_register_self_update.py`` fails the build if ``"current"``
#   here doesn't match the artifact's actual shipped content — so this table
#   can never silently go stale — but it cannot catch a forgotten step 1: it
#   only proves the *current* recorded, not that the *previous* one moved to
#   history. Do it by hand, every time.
#
# Hashes were extracted from the shipped content at tags v1.10.0, v1.10.1,
# and v1.10.2 (`git show <tag>:<path>` — see the self-update PR for the
# script). The AGENTS.md template first shipped in v1.10.1; v1.10.0 has no
# entry to contribute. All three tags shipped byte-identical content for
# every artifact except ``"strata"`` (the skill) and ``"agents-md"``, which
# both changed again after v1.10.2 — the "current" values below reflect that
# newer content.
# ---------------------------------------------------------------------------

_HISTORICAL_ARTIFACT_HASHES: dict[str, dict[str, object]] = {
    "strata": {
        "current": "30cb5a5f9beb522a1f1ab47f30aaa9b2545b182a719b81576e163eeb01c434e2",
        "historical": frozenset(
            {
                "5865b8090923c1dd0d3f747490b006b4f0b3b4d18bceffb99ef7fb2fe9e577ab",
                "81a0a8debdb183603a985459c17b7e4800e65a5f5ff7b9cb7c7f0526d133087c",
                "1620f11a24ec0d3b1d4e776315e02ff343bcc768b6c6b955a7a4ce865058ba84",
            }
        ),
    },
    "strata-worker": {
        "current": "60b7e03b4ad34db9f73837cd49c4925f6dd10d68df3251867b2486dbe8bf1f09",
        "historical": frozenset(
            {
                "2e2cb5d953d6e97377a347134ebbef989f85f53cb7604a50e53f2516153831e0",
                "110a29368e69e49a45a567f6a91ed3898fa2ebb779a6cb665cb0dde72f79157b",
            }
        ),
    },
    "strata-inspect": {
        "current": "c8021ce536a43b4f2156b172ea196268754898130021d24ca64640d2cada4787",
        "historical": frozenset(
            {
                "707793640183dfd5e503c57c48133c8d56747b74a49268bdd76b8cc77335f2ad",
                "848e7e35726620cf54cab6d19657fcb2e43d71c30ed4ca49bc1cbae2ea6f857e",
            }
        ),
    },
    "strata-stop-hook": {
        "current": "d950ad8fcf436069b49d247543ab6a4a2c98481d6ef853e5c78a5289e0f5c582",
        "historical": frozenset(),
    },
    "strata-session-start-hook": {
        "current": "c21b0282d6cdf7b65e104e243ae3c57daf9c3518c8f32ffa4c7ad208ec14fff6",
        "historical": frozenset(),
    },
    "codex-mcp": {
        # Round-4 unregister fix, bug B (release-discipline extension): the
        # CODEX_MCP_BLOCK constant itself carries the current shipped text
        # (and CODEX_MCP_BLOCK_HISTORICAL the historical text variants
        # remove_codex_mcp_server tries), but this entry exists purely so
        # test_release_discipline_hashes_are_current fails the build the
        # same way it does for the skills/hook/AGENTS.md the moment
        # CODEX_MCP_BLOCK's content changes without a historical entry being
        # added — the exact class of bug this whole fix wave closed.
        "current": "ffe7e644bb000b4d8ce5d154364c9646975aa0152494d7b46c3cb834056ef562",
        "historical": frozenset(),
    },
    "codex-hook": {
        # See "codex-mcp" above — same guardrail, for CODEX_HOOK_BLOCK /
        # CODEX_HOOK_BLOCK_HISTORICAL.
        "current": "1af4838309108ba673f7782536a7657c20ef873dc2354f0eb37bf000b446f483",
        "historical": frozenset(
            {
                # Shipped through M3.
                "df9f579f636015b4060cdabf01ee598698506c7011baba616e7b9ca1620768bf",
            }
        ),
    },
    "agents-md": {
        "current": "6d0eeeb50157a3914458bb6d45e1bef5ea3359ec6d7d7149646d1e0a19b60905",
        "historical": frozenset(
            {
                # Shipped through M2 (before the never-end-silent line and the
                # identity guidance fix).
                "58c0612121bc2f3061f7ba18fa32163a98ed15c88f279b194abe7f0bba5fbbe7",
                "f6df7e82395ba3199d3a52c1651db8afb93b2fdd139b496974f871d453535b68",
                "ceea6568ab9160d54f2d3edd7131bc9b3bf2a694832226e67e7553de7325825f",
                "d4e9b4da5543ad2faf75bedb17c426a8dab72e858955b1a48e7b718f72092aca",
                # Shipped through v1.14.0 (before ADR 0017 P1's acted_on line).
                "4fdc5a5d4fc4a300487e49c0dd1c8449bc0518a32e4ae196990fcec334846c30",
            }
        ),
    },
}


def _sha256_text(text: str) -> str:
    """Return the hex sha256 digest of *text*, encoded as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _historical_hashes(artifact_key: str) -> frozenset:
    return _HISTORICAL_ARTIFACT_HASHES[artifact_key]["historical"]  # type: ignore[return-value]


def _classify_drift(existing_text: str, shipped_text: str, artifact_key: str) -> str:
    """Three-state classification shared by every self-update artifact type.

    Returns:
        - ``"match"``  — *existing_text* is byte-identical to *shipped_text*.
        - ``"stale"``  — differs, but its hash is a known-historical shipped
          hash for *artifact_key* — a previous `strata register` wrote it and
          it was never hand-edited; safe to overwrite.
        - ``"edited"`` — differs, and its hash isn't recognized — user-edited
          (or from a release this table doesn't know about); never touched.
    """
    if existing_text == shipped_text:
        return "match"
    if _sha256_text(existing_text) in _historical_hashes(artifact_key):
        return "stale"
    return "edited"


# ---------------------------------------------------------------------------
# settings.json — additive mcpServers merge (ADR 0005 Decision 6)
# ---------------------------------------------------------------------------


def is_v1_2_shape_mcp_entry(entry: dict) -> bool:
    """Return ``True`` if *entry* matches a known-stale V1.2 ``mcpServer`` shape.

    V1.2 settings shipped::

        command: python
        args: ["-m", "mcp_server.strata_mcp"]
        env: { "STRATA_BACKEND_URL": "...", ... }

    All three of those break on V1.3:

    - ``mcp_server`` is no longer a top-level module (folded into ``strata.mcp``).
    - ``STRATA_BACKEND_URL`` is no longer consumed (embedded mode, ADR 0004 D1).

    Recognising *any* of these signals is enough to warn. The caller stays
    strictly additive — it never rewrites the entry — but can surface the
    upgrade-path issue at register time, when the user is in fix-mind.
    """
    if entry.get("command") == "python":
        args = entry.get("args") or []
        if isinstance(args, list) and "-m" in args:
            tail = args[args.index("-m") + 1 :]
            if tail and "mcp_server" in tail[0]:
                return True
    env = entry.get("env") or {}
    return isinstance(env, dict) and "STRATA_BACKEND_URL" in env


def is_bootstrap_venv_shape_mcp_entry(entry: dict, project_root: Path) -> bool:
    """Return ``True`` if *entry* is exactly what ``--bootstrap-venv`` wrote
    for THIS project.

    ``strata register --bootstrap-venv`` points the entry's ``command`` at an
    absolute, per-project path (``<project_root>/.strata/.venv/bin/strata-mcp``)
    rather than the ``strata-mcp`` name :data:`MCP_ENTRY` resolves on
    ``PATH`` — so it can never byte-match :data:`MCP_ENTRY` or anything in
    :data:`MCP_ENTRY_HISTORICAL`. Still register-written and never
    hand-authored, so a legacy copy of it found in ``.claude/settings.json``
    is just as migratable/removable as an exact match — the caller carries
    the ``command`` value verbatim into ``.mcp.json`` rather than
    overwriting it with the canonical one.

    Deliberately narrow (a live incident found an earlier version of this
    too loose): the ``command`` must match *this* project's venv path
    exactly — a path ending in the right suffix but rooted at another
    project (or hand-typed) is NOT ours — and *entry* must have exactly the
    two keys register ever writes here (``command``, ``env``); an entry
    with extra keys (``args``, or anything beyond those two) was never
    something register wrote and must never be silently deleted/migrated.
    ``env``'s *contents* stay free — register preserves a user-customised
    env block across a bootstrap-venv re-run (see the caller in
    ``__main__.cmd_register``) — only its type is checked here.
    """
    if set(entry) != {"command", "env"}:
        return False
    command = entry.get("command")
    env = entry.get("env")
    expected_command = str(Path(project_root) / ".strata" / ".venv" / "bin" / "strata-mcp")
    return command == expected_command and isinstance(env, dict)


def mcp_server_present(settings_data: dict, name: str = MCP_SERVER_NAME) -> bool:
    """Return whether ``settings_data['mcpServers'][name]`` already exists.

    Generic over which JSON document backs *settings_data* — for Claude Code
    that's the project's ``.mcp.json`` (the file Claude Code actually reads
    for MCP servers); this function only cares about the ``mcpServers`` shape.

    Args:
        settings_data: Parsed JSON contents (``.mcp.json`` for Claude Code).
        name: The ``mcpServers`` key to check (default :data:`MCP_SERVER_NAME`).
    """
    mcp_servers = settings_data.get("mcpServers", {})
    return isinstance(mcp_servers, dict) and name in mcp_servers


def merge_mcp_server(
    settings_data: dict,
    *,
    name: str = MCP_SERVER_NAME,
    entry: dict = MCP_ENTRY,
) -> bool:
    """Additively merge *entry* under ``settings_data['mcpServers'][name]``.

    Strictly additive (ADR 0005 Decision 6): an existing entry for *name* is
    left untouched and every other key in *settings_data* is preserved. The
    ``mcpServers`` block is created only when absent.

    Args:
        settings_data: Parsed ``settings.json`` contents, mutated in place.
        name: The ``mcpServers`` key to write (default :data:`MCP_SERVER_NAME`).
        entry: The entry to add when absent (default :data:`MCP_ENTRY`).

    Returns:
        ``True`` if the entry was added, ``False`` if one already existed and
        was left as the user had it.
    """
    mcp_servers = settings_data.setdefault("mcpServers", {})
    if name in mcp_servers:
        return False
    # Deep-copy so the caller owns the written entry outright: the default is
    # the shared module-level MCP_ENTRY, and a caller that later edits the
    # merged entry must not mutate that global.
    mcp_servers[name] = copy.deepcopy(entry)
    return True


# ---------------------------------------------------------------------------
# skills — additive copy into .claude/skills/ (ADR 0005 Decision 6)
# ---------------------------------------------------------------------------


def copy_skill(
    skills_root: Traversable | Path,
    skill_name: str,
    dest_skills_dir: Path,
    *,
    dry_run: bool = False,
) -> bool:
    """Copy ``<skills_root>/<skill_name>/Skill.md`` into *dest_skills_dir*.

    Strictly additive: if ``<dest_skills_dir>/<skill_name>/`` already exists it
    is left untouched — a user's customised skill is never overwritten.

    Args:
        skills_root: The vendored skills root, e.g.
            ``importlib.resources.files("strata") / "_skills"`` (a Traversable),
            or any directory ``Path`` laid out the same way.
        skill_name: One of :data:`SKILL_NAMES`.
        dest_skills_dir: The project's ``.claude/skills`` directory.
        dry_run: When ``True``, compute the outcome but write nothing.

    Returns:
        ``True`` if the skill was copied, ``False`` if the destination already
        existed and was left in place.
    """
    dest_skill_dir = Path(dest_skills_dir) / skill_name
    if dest_skill_dir.exists():
        return False
    if not dry_run:
        skill_src = skills_root / skill_name / "Skill.md"
        dest_skill_dir.mkdir(parents=True, exist_ok=True)
        (dest_skill_dir / "Skill.md").write_text(
            skill_src.read_text(encoding="utf-8"), encoding="utf-8"
        )
    return True


def _read_shipped_skill_text(skill_name: str) -> str | None:
    """Read the shipped ``Skill.md`` text for *skill_name*, or ``None`` if unreadable."""
    import importlib.resources  # noqa: PLC0415

    try:
        shipped = importlib.resources.files("strata") / "_skills" / skill_name / "Skill.md"
        return shipped.read_text(encoding="utf-8")
    except (OSError, ModuleNotFoundError):
        return None


def classify_skill_drift(installed_md: Path, skill_name: str) -> str:
    """Classify an installed skill's ``Skill.md`` against shipped + historical hashes.

    The three-state resolution register's self-update mechanism is built on
    (see :data:`_HISTORICAL_ARTIFACT_HASHES`). Returns one of:

    - ``"match"``   — byte-identical to the currently shipped copy.
    - ``"stale"``   — differs, but its hash is a known-historical shipped
      hash — a previous ``strata register`` wrote it and it was never
      hand-edited; safe to self-update.
    - ``"edited"``  — differs, and its hash isn't recognized — user-edited;
      never touched.
    - ``"unknown"`` — the shipped reference or the installed file could not
      be read, so no classification can be proven; treat conservatively like
      ``"edited"`` (leave it).
    """
    shipped_text = _read_shipped_skill_text(skill_name)
    if shipped_text is None:
        return "unknown"
    try:
        installed_text = installed_md.read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    return _classify_drift(installed_text, shipped_text, skill_name)


def self_update_skill(installed_md: Path, skill_name: str, *, dry_run: bool = False) -> str:
    """Self-update *installed_md* to the current shipped content when it's stale.

    Classifies via :func:`classify_skill_drift`; when the result is
    ``"stale"`` the file is overwritten with the current shipped content
    (unless *dry_run*, in which case nothing is written but the status is
    still returned so the caller can report what would happen).
    ``"match"``/``"edited"``/``"unknown"`` never write.

    Returns:
        The classification (``"match"``/``"stale"``/``"edited"``/``"unknown"``).
    """
    status = classify_skill_drift(installed_md, skill_name)
    if status == "stale" and not dry_run:
        shipped_text = _read_shipped_skill_text(skill_name)
        if shipped_text is not None:
            installed_md.write_text(shipped_text, encoding="utf-8")
    return status


def skill_matches_shipped(installed_md: Path, skill_name: str) -> bool | None:
    """Return whether an installed skill's ``Skill.md`` matches the shipped copy.

    The byte-identity check that lets ``strata unregister`` remove a skill only
    when it still matches what register wrote. Built on
    :func:`classify_skill_drift` so the two never diverge on what "matches"
    means.

    Returns:
        - ``True``  — the installed ``Skill.md`` is byte-identical to the
          version currently shipped in the running distribution
          (``strata/_skills/<name>``), OR to a known-historical shipped
          version (a previous ``strata register`` wrote it and it was never
          hand-edited — round-4 unregister fix, bug B); safe to delete
          either way.
        - ``False`` — genuinely user-edited: it differs, and its hash isn't
          recognized as any shipped version, current or historical; leave it
          and report.
        - ``None``  — the shipped reference could not be read, so a match
          cannot be proven; treat conservatively as "leave it".
    """
    status = classify_skill_drift(installed_md, skill_name)
    if status == "unknown":
        return None
    return status in ("match", "stale")


# ---------------------------------------------------------------------------
# settings.json — additive hooks.Stop merge (ADR 0005 Decision 6; issue #112)
# ---------------------------------------------------------------------------


def _hook_event_groups(settings_data: dict, event: str) -> list:
    """Return the ``hooks.<event>`` group list, or ``[]`` when absent/malformed.

    Generic over the hook event name (``"Stop"`` / ``"SessionStart"``) so the
    Stop-hook and SessionStart-hook merge machinery share one implementation.
    """
    hooks = settings_data.get("hooks")
    if not isinstance(hooks, dict):
        return []
    group = hooks.get(event)
    return group if isinstance(group, list) else []


def _group_references_marker(group: object, marker: str) -> bool:
    """Return whether *group* contains a command hook whose command carries *marker*."""
    if not isinstance(group, dict):
        return False
    for hook in group.get("hooks", []) or []:
        if isinstance(hook, dict) and marker in str(hook.get("command", "")):
            return True
    return False


def _stop_hook_groups(settings_data: dict) -> list:
    """Return the ``hooks.Stop`` group list, or ``[]`` when absent/malformed."""
    return _hook_event_groups(settings_data, "Stop")


def _group_references_hook(group: object) -> bool:
    """Return whether *group* contains a command hook running Strata's Stop hook."""
    return _group_references_marker(group, _HOOK_COMMAND_MARKER)


def stop_hook_present(settings_data: dict) -> bool:
    """Return whether a Strata ``Stop`` hook is already merged into *settings_data*.

    Detected by the :data:`_HOOK_COMMAND_MARKER` substring in a ``hooks.Stop``
    command — so a user's own, unrelated Stop hooks never count as present, and
    an entry the user lightly edited around our command is still recognised as
    ours (idempotence: register won't add a second copy).
    """
    return any(_group_references_hook(g) for g in _stop_hook_groups(settings_data))


def merge_stop_hook(settings_data: dict, *, entry: dict = HOOK_STOP_ENTRY) -> bool:
    """Additively merge *entry* into ``settings_data['hooks']['Stop']``.

    Strictly additive (ADR 0005 Decision 6): a user's existing ``Stop`` hooks —
    and every other key in *settings_data* and ``hooks`` — are preserved; the
    Strata group is appended, never substituted. The ``hooks`` dict and ``Stop``
    list are created only when absent.

    Returns:
        ``True`` if the Strata group was appended, ``False`` if one was already
        present and the settings were left as the user had them.
    """
    return _merge_hook_event(settings_data, "Stop", entry, present=stop_hook_present)


def remove_stop_hook(settings_data: dict, *, entry: dict = HOOK_STOP_ENTRY) -> str:
    """Remove Strata's ``hooks.Stop`` group from *settings_data*, in place.

    The reverse of :func:`merge_stop_hook`, honouring the strict-additive rule
    in reverse: the group is removed only when it still byte-matches *entry*.
    Empty ``Stop`` / ``hooks`` containers register created are cleaned up so an
    unregister round-trips a project that had no hooks before.

    Returns one of:

    - ``"removed"`` — the canonical Strata group was found and stripped.
    - ``"edited"``  — a Strata Stop command is present but its group no longer
      matches *entry* (the user edited it); *settings_data* is left unchanged.
    - ``"absent"``  — no Strata Stop hook at all; nothing to do.
    """
    return _remove_hook_event(settings_data, "Stop", entry, references=_group_references_hook)


# ---------------------------------------------------------------------------
# settings.json — additive hooks.SessionStart merge — the READ-side trigger,
# symmetric with the hooks.Stop merge above (see HOOK_SCRIPT_NAME_SESSION_START).
# ---------------------------------------------------------------------------


def _group_references_session_start_hook(group: object) -> bool:
    """Return whether *group* contains a command hook running Strata's SessionStart hook."""
    return _group_references_marker(group, _HOOK_COMMAND_MARKER_SESSION_START)


def session_start_hook_present(settings_data: dict) -> bool:
    """Return whether a Strata ``SessionStart`` hook is already merged into *settings_data*.

    Mirrors :func:`stop_hook_present` exactly, one hook event over.
    """
    return any(
        _group_references_session_start_hook(g)
        for g in _hook_event_groups(settings_data, "SessionStart")
    )


def merge_session_start_hook(
    settings_data: dict, *, entry: dict = HOOK_SESSION_START_ENTRY
) -> bool:
    """Additively merge *entry* into ``settings_data['hooks']['SessionStart']``.

    Mirrors :func:`merge_stop_hook` exactly, one hook event over.
    """
    return _merge_hook_event(
        settings_data, "SessionStart", entry, present=session_start_hook_present
    )


def remove_session_start_hook(
    settings_data: dict, *, entry: dict = HOOK_SESSION_START_ENTRY
) -> str:
    """Remove Strata's ``hooks.SessionStart`` group from *settings_data*, in place.

    Mirrors :func:`remove_stop_hook` exactly, one hook event over.
    """
    return _remove_hook_event(
        settings_data,
        "SessionStart",
        entry,
        references=_group_references_session_start_hook,
    )


def _merge_hook_event(
    settings_data: dict,
    event: str,
    entry: dict,
    *,
    present: object,
) -> bool:
    """Shared implementation behind :func:`merge_stop_hook` / :func:`merge_session_start_hook`."""
    if present(settings_data):
        return False
    hooks = settings_data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        # A malformed user "hooks" value: never clobber it — report not-added.
        return False
    group_list = hooks.setdefault(event, [])
    if not isinstance(group_list, list):
        return False
    # Deep-copy so the caller owns the written group outright (the default is a
    # shared module-level constant — a later edit must not mutate it).
    group_list.append(copy.deepcopy(entry))
    return True


def _remove_hook_event(
    settings_data: dict,
    event: str,
    entry: dict,
    *,
    references: object,
) -> str:
    """Shared implementation behind :func:`remove_stop_hook` / :func:`remove_session_start_hook`."""
    groups = _hook_event_groups(settings_data, event)
    ours = [g for g in groups if references(g)]
    if not ours:
        return "absent"
    if not all(g == entry for g in ours):
        # A user-edited Strata group — leave everything as-is.
        return "edited"
    remaining = [g for g in groups if not references(g)]
    hooks = settings_data["hooks"]
    if remaining:
        hooks[event] = remaining
    else:
        del hooks[event]
        if not hooks:
            del settings_data["hooks"]
    return "removed"


# ---------------------------------------------------------------------------
# settings.json — additive permissions.deny for the resolved store
# (ADR 0013 D6, #173)
#
# Verified 2026-10-06 against https://code.claude.com/docs/en/permissions :
#
# * Project ``.claude/settings.json`` honors ``permissions.deny``. A leading
#   ``/`` anchors at the settings file's directory (the project root), so
#   ``Read(/.strata/**)`` matches this project's ``.strata/`` and not a nested
#   copy. A leading ``//`` is a filesystem-absolute path, which is how a store
#   that lives outside the project (``db`` / ``fleet_yaml`` /
#   ``summaries_dir`` in ``.strata/config.toml``) is named.
# * Path rules are consulted only for ``Read(path)`` and ``Edit(path)``. A
#   ``Write(path)`` rule is accepted and never consulted (startup warning
#   since v2.1.210), so one is not seeded. A ``Read`` deny also blocks Edit
#   and Write on the same path (v2.1.208+ for edits, v2.1.228+ for writes).
#   The ``Edit`` deny covers NotebookEdit, which a Read deny does not.
# * Read and Edit deny rules apply to Claude Code's file tools, to the shell
#   file commands it recognizes (``cat``, ``head``, ``tail``, ``sed``,
#   ``tee``), and to Bash redirections (``> file``, ``< file``). They do not
#   apply to a Python or Node process, or the ``sqlite3`` shell, that opens
#   the file itself. This is harness permission enforcement, not an OS
#   boundary.
#
# The seeded layout keeps db, fleet, and summaries under ``.strata/``, and
# those rules are :data:`CLAUDE_STRATA_DENY_RULES`. A project config can point
# the same three paths elsewhere (issue #184; ``resolve_storage_paths``).
# Register denies ``.strata/`` because that directory holds the config, the
# database file (``<db>*``, which also covers ``-wal`` and ``-shm``), and the
# summaries, sessions, and ``.locks`` directories when each one is Strata's
# own. It does not deny a parent directory that merely holds the database or
# ``fleet.yaml`` — a database in a shared checkout directory must not hide
# the other repositories there. ``fleet.yaml`` is a file rule when that file
# is not already inside a denied directory (``/.strata/**`` covers the seeded
# ``.strata/fleet.yaml`` and the backups beside it). The file rule names that
# file exactly, with no wildcard, and a second rule ``<file>.bak*`` denies
# ``fleet.yaml.bak`` and ``fleet.yaml.bak.<utc>``.
# A generic ``summaries`` or ``sessions`` directory directly under the home
# directory, or under an ancestor of the project, is denied only when Strata
# created it. A directory that resolves above the home directory is left
# open. Register never denies the project root or the home directory.
#
# Codex: see :func:`codex_sandbox_can_deny_workspace_path`. Register does not
# write a Codex deny, because the sandbox config cannot express one and the
# newer permission profiles are ignored while ``sandbox_mode`` is set.
# ---------------------------------------------------------------------------

#: Deny rules for the seeded store, which lives entirely under ``.strata/``.
#: :func:`claude_store_deny_rules` returns this pair when that is still true.
CLAUDE_STRATA_DENY_RULES: tuple[str, ...] = (
    "Read(/.strata/**)",
    "Edit(/.strata/**)",
)

#: What those rules block, and what they leave open. Kept next to the rules
#: so doctor, register, and the README describe one verified behavior.
CLAUDE_STRATA_DENY_COVERAGE = (
    "blocks Claude Code's Read, Edit, and Write tools on the resolved store, "
    "the shell file commands it recognizes (cat, head, tail, sed, tee), and "
    "Bash redirections onto those paths; does not block a Python or Node "
    "process, or the sqlite3 shell, that opens the files itself"
)

#: Why ``strata register`` writes no Codex deny. See
#: :func:`codex_sandbox_can_deny_workspace_path`.
CODEX_WORKSPACE_DENY_GAP = (
    "Codex sandbox config cannot deny a path inside a writable workspace "
    "(sandbox_workspace_write has no such key; permission profiles can deny "
    "one but are ignored while sandbox_mode is set), so none is seeded"
)


def codex_sandbox_can_deny_workspace_path() -> bool:
    """Whether Codex's sandbox config can deny a path inside the workspace.

    Verified 2026-10-06 against OpenAI's sandbox and permissions docs:

    * ``sandbox_mode`` / ``[sandbox_workspace_write]`` expose
      ``writable_roots``, ``network_access``, ``exclude_tmpdir_env_var``, and
      ``exclude_slash_tmp``. There is no key that denies an arbitrary
      subdirectory of a writable root. ``.git``, ``.agents``, and ``.codex``
      are hardcoded read-only carve-outs under a writable root; they are not
      unreadable, and ``.strata`` is not one of them.
    * Permission profiles can deny a workspace-relative path
      (``[permissions.<profile>.filesystem.":workspace_roots"]`` with a
      ``".strata/**" = "deny"`` entry). They do not compose with
      ``sandbox_mode``: if ``sandbox_mode`` is set in any loaded config,
      Codex ignores ``default_permissions``. Seeding a profile would either
      do nothing or replace the user's sandbox posture, which is not an
      additive deny.

    Returns:
        ``False``. One function so register, doctor, and tests share the answer.
    """
    return False


def _posix_for_claude(path: Path) -> str:
    """*path* in the POSIX form Claude Code's ``//`` patterns match.

    ``/home/oren/fleet`` stays ``/home/oren/fleet``. A Windows path
    ``C:\\Users\\oren\\fleet`` becomes ``/c/Users/oren/fleet`` (Claude Code
    normalizes drive letters that way before matching).
    """
    posix = path.as_posix()
    if len(posix) >= 2 and posix[1] == ":":
        return "/" + posix[0].lower() + posix[2:]
    return posix


def _deny_spec(path: Path, project_root: Path, *, directory: bool) -> str:
    """The pattern inside ``Read(...)`` / ``Edit(...)`` for *path*.

    A directory inside the project is ``/<relative>/**``. A directory outside
    it is ``//<absolute>/**``. A file omits the trailing ``/**``.
    """
    path = path.resolve()
    root = project_root.resolve()
    suffix = "/**" if directory else ""
    try:
        rel = path.relative_to(root)
    except ValueError:
        rel = None
    if rel is not None:
        rel_posix = rel.as_posix()
        if rel_posix in ("", "."):
            raise ValueError(f"refusing to deny the project root ({root})")
        return f"/{rel_posix}{suffix}"
    return f"/{_posix_for_claude(path)}{suffix}"


def _collapse_directories(directories: list[Path]) -> list[Path]:
    """Drop a directory that lives inside another directory in *directories*."""
    unique: list[Path] = []
    for directory in directories:
        resolved = directory.resolve()
        if resolved not in unique:
            unique.append(resolved)
    return [
        directory
        for directory in unique
        if not any(directory != other and directory.is_relative_to(other) for other in unique)
    ]


@dataclass(frozen=True)
class StoreDenyPlan:
    """Deny rules for one project, and the store paths left open on purpose.

    ``skipped`` lines are what ``strata doctor`` prints. Each one is a path
    Strata was asked about and did not deny: a shared parent of the database
    or ``fleet.yaml`` (the fleet file itself is still denied), the home
    directory, a directory above home, or a generic ``summaries`` /
    ``sessions`` name Strata did not create.
    """

    rules: tuple[str, ...]
    skipped: tuple[str, ...]


#: Directory names that are ordinary words, not Strata's own. Directly under
#: the home directory or an ancestor of the project they are denied only when
#: the directory holds Strata's files and nothing else.
_GENERIC_STORE_DIR_NAMES = frozenset({"summaries", "sessions"})


def _text_head(path: Path, limit: int = 2048) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def _is_summary_artifact(child: Path) -> bool:
    """True for a scope summary, a publication, or the operator layer."""
    if child.is_dir():
        return child.name == "operator"
    if not child.is_file():
        return False
    if not (child.name.endswith(".md") or child.name.endswith(".md.tmp")):
        return False
    return "scope_id:" in _text_head(child)


def _is_session_artifact(child: Path) -> bool:
    """True for a session-state file or its lock, and nothing else."""
    name = child.name
    if name == ".connect-seam-unavailable":
        return child.is_file()
    if name.endswith((".json.eval.lock", ".json.eval.lock.guard", ".json.lock", ".json.tmp")):
        return child.is_file()
    if name.endswith(".json") and child.is_file():
        head = _text_head(child)
        return any(key in head for key in ('"connected_at"', '"strict_blocks"', '"tool_calls"'))
    return False


def _strata_created_directory(directory: Path, kind: str) -> bool:
    """True when *directory* exists and every entry is one of Strata's files.

    A missing or empty directory is not evidence that Strata created it. A
    foreign file means the directory was already somebody else's.
    """
    if not directory.is_dir():
        return False
    try:
        children = list(directory.iterdir())
    except OSError:
        return False
    if not children:
        return False
    check = _is_summary_artifact if kind == "summaries" else _is_session_artifact
    return all(check(child) for child in children)


def _resolves_above_home(directory: Path, home: Path, project_root: Path) -> bool:
    """True when denying *directory* would reach outside *home*.

    The sessions directory is the sibling ``sessions`` of the summaries
    directory. When summaries sits on the home directory, that sibling is
    ``<parent-of-home>/sessions`` — next to home, or higher, such as
    ``/sessions``. Denying it would hide a path the user does not own.
    A path inside the project (``.strata/``) is not above home, even when a
    home directory happens to sit inside that project.
    """
    if directory != home and directory.is_relative_to(home):
        return False
    if directory == home or home.is_relative_to(directory):
        return True
    if directory.is_relative_to(project_root):
        return False
    parent = directory.parent
    return parent == home or home.is_relative_to(parent)


def _generic_shared_place(directory: Path, project_root: Path, home: Path) -> str | None:
    """``"home"`` or ``"ancestor"`` when *directory* is a generic name there.

    ``~/summaries`` and ``~/dev/sessions`` (with the project at
    ``~/dev/repo``) are the cases. ``<project>/summaries`` is not: the
    project itself is not an ancestor of the project.
    """
    if directory.name not in _GENERIC_STORE_DIR_NAMES:
        return None
    parent = directory.parent
    if parent == home:
        return "home"
    current = project_root.parent
    while True:
        if parent == current:
            return "ancestor"
        nxt = current.parent
        if nxt == current:
            return None
        current = nxt


def _skip_line(path: Path, reason: str) -> str:
    return f"{path.as_posix()}: {reason}"


def _user_home() -> Path:
    """The home directory deny rules must not reach outside of."""
    return Path.home().resolve()


def _append_store_directory(
    directories: list[Path],
    skipped: list[str],
    directory: Path,
    *,
    project_root: Path,
    home: Path,
    db_parent: Path,
    fleet_parent: Path,
    kind: str,
) -> None:
    """Add *directory* when Strata owns it; otherwise record why it was left open."""
    resolved = directory.resolve()
    if resolved in (db_parent, fleet_parent):
        skipped.append(
            _skip_line(
                resolved,
                "is the database's or fleet file's parent directory, so it is not denied",
            )
        )
        return
    if resolved == project_root or project_root.is_relative_to(resolved):
        skipped.append(_skip_line(resolved, "contains the project, so it is not denied"))
        return
    if resolved == home:
        skipped.append(_skip_line(resolved, "is the home directory, so it is not denied"))
        return
    if _resolves_above_home(resolved, home, project_root):
        skipped.append(
            _skip_line(resolved, "resolves above the home directory, so it is not denied")
        )
        return
    place = _generic_shared_place(resolved, project_root, home)
    if place is not None and not _strata_created_directory(resolved, kind):
        where = "the home directory" if place == "home" else "an ancestor of the project"
        skipped.append(
            _skip_line(
                resolved,
                "generic directory directly under "
                f"{where}, and Strata did not create it, so it is not denied",
            )
        )
        return
    directories.append(resolved)


def _inside_denied(path: Path, directories: list[Path]) -> bool:
    return any(path == directory or path.is_relative_to(directory) for directory in directories)


def _rules_for_targets(
    project_root: Path,
    directories: list[Path],
    files: list[Path],
    exact_files: list[Path] | None = None,
) -> tuple[str, ...]:
    """Read+Edit rules for directories, database files, and exact files.

    Database *files* gain a trailing ``*`` so the ``-wal`` and ``-shm``
    siblings match. *exact_files* (``fleet.yaml``) stay exact, and gain a
    second rule ``<file>.bak*`` so ``fleet.yaml.bak`` and the timestamped
    ``fleet.yaml.bak.<utc>`` copies are denied too. Project-relative
    patterns sort first.
    """
    specs: list[str] = []
    for directory in directories:
        specs.append(_deny_spec(directory, project_root, directory=True))
    for file in files:
        specs.append(_deny_spec(file, project_root, directory=False) + "*")
    for file in exact_files or []:
        spec = _deny_spec(file, project_root, directory=False)
        specs.append(spec)
        # ``fleet.yaml.bak`` and ``fleet.yaml.bak.<utc>`` sit beside the file.
        # The exact rule does not cover them; ``<file>.bak*`` does.
        specs.append(f"{spec}.bak*")
    rules: list[str] = []
    for spec in sorted(set(specs), key=lambda item: (item.startswith("//"), item)):
        rules.append(f"Read({spec})")
        rules.append(f"Edit({spec})")
    return tuple(rules)


def claude_store_deny_plan(
    project_root: Path,
    *,
    db: Path | None = None,
    fleet_yaml: Path | None = None,
    summaries_dir: Path | None = None,
) -> StoreDenyPlan:
    """Claude Code deny rules for the store *project_root* actually resolves.

    Reads ``<project_root>/.strata/config.toml`` when that file is this
    project's config (a parent project's config is ignored). Relative paths
    in it are resolved the same way :func:`strata.project_config._parse_config`
    resolves them. With no config, the seeded layout under ``.strata/`` is
    used, and :attr:`StoreDenyPlan.rules` is :data:`CLAUDE_STRATA_DENY_RULES`.

    Pass *db*, *fleet_yaml*, and *summaries_dir* together to name a store
    that is not on disk yet — ``strata register --diff`` adopting an existing
    store prints the rules it would write before it writes ``config.toml``.

    ``.strata/`` is always included: it holds the config, and on the seeded
    layout it holds the store. The database is a file rule. Summaries, the
    sessions directory beside them, and ``.locks`` are directory rules only
    when that directory is Strata's own. ``fleet.yaml`` is an exact file
    rule unless a denied directory already covers it, plus ``<file>.bak*``
    for the backups beside that file.
    :attr:`StoreDenyPlan.skipped` names the paths left open, for doctor.
    """
    from strata.project_config import ProjectConfigError, _parse_config  # noqa: PLC0415
    from strata.session_state import sessions_dir_for  # noqa: PLC0415

    root = Path(project_root).resolve()
    supplied = (db, fleet_yaml, summaries_dir)
    if any(path is not None for path in supplied) and not all(
        path is not None for path in supplied
    ):
        raise ValueError("db, fleet_yaml, and summaries_dir must be given together")
    config_path = root / ".strata" / "config.toml"
    if db is None and config_path.is_file():
        try:
            project = _parse_config(config_path, project_root=root)
        except ProjectConfigError:
            project = None
        else:
            db, fleet_yaml, summaries_dir = (
                project.db,
                project.fleet_yaml,
                project.summaries_dir,
            )
    if db is None or fleet_yaml is None or summaries_dir is None:
        db = root / ".strata" / "strata.db"
        fleet_yaml = root / ".strata" / "fleet.yaml"
        summaries_dir = root / ".strata" / "summaries"

    home = _user_home()
    db_path = Path(db).resolve()
    fleet_path = Path(fleet_yaml).resolve()
    summaries = Path(summaries_dir).resolve()
    sessions = sessions_dir_for(summaries).resolve()
    locks = (db_path.parent / ".locks").resolve()

    directories: list[Path] = []
    skipped: list[str] = []
    strata_dir = (root / ".strata").resolve()
    if (
        strata_dir != root
        and not root.is_relative_to(strata_dir)
        and strata_dir != home
        and not _resolves_above_home(strata_dir, home, root)
    ):
        directories.append(strata_dir)

    for directory, kind in (
        (summaries, "summaries"),
        (sessions, "sessions"),
        (locks, "locks"),
    ):
        _append_store_directory(
            directories,
            skipped,
            directory,
            project_root=root,
            home=home,
            db_parent=db_path.parent,
            fleet_parent=fleet_path.parent,
            kind=kind,
        )
    directories = _collapse_directories(directories)

    files: list[Path] = []
    if _inside_denied(db_path, directories):
        pass
    elif db_path in (root, home) or root.is_relative_to(db_path) or home.is_relative_to(db_path):
        skipped.append(_skip_line(db_path, "contains the project or the home directory"))
    else:
        files.append(db_path)

    exact_files: list[Path] = []
    if _inside_denied(fleet_path, directories):
        pass
    elif (
        fleet_path in (root, home)
        or root.is_relative_to(fleet_path)
        or home.is_relative_to(fleet_path)
    ):
        skipped.append(_skip_line(fleet_path, "contains the project or the home directory"))
    else:
        exact_files.append(fleet_path)

    unique_skipped: list[str] = []
    for line in skipped:
        if line in unique_skipped:
            continue
        # A path denied by a broader rule (``.strata/`` covers the seeded
        # store) does not need a "left open" note.
        covered = Path(line.split(": ", 1)[0])
        if _inside_denied(covered, directories):
            continue
        unique_skipped.append(line)
    return StoreDenyPlan(
        rules=_rules_for_targets(root, directories, files, exact_files),
        skipped=tuple(unique_skipped),
    )


def claude_store_deny_rules(
    project_root: Path,
    *,
    db: Path | None = None,
    fleet_yaml: Path | None = None,
    summaries_dir: Path | None = None,
) -> tuple[str, ...]:
    """The deny rules from :func:`claude_store_deny_plan`, without the skip notes."""
    return claude_store_deny_plan(
        project_root, db=db, fleet_yaml=fleet_yaml, summaries_dir=summaries_dir
    ).rules


def _wanted_deny_rules(rules: tuple[str, ...] | None) -> tuple[str, ...]:
    return CLAUDE_STRATA_DENY_RULES if rules is None else rules


def _permissions_deny_list(settings_data: dict) -> list | None:
    """Return ``permissions.deny`` when it is a list, else ``None``.

    A missing ``permissions`` or ``deny`` key is an empty list (register may
    create it). A present value of the wrong type is ``None`` — the caller's
    cue to leave the user's settings untouched.
    """
    if "permissions" not in settings_data:
        return []
    permissions = settings_data.get("permissions")
    if not isinstance(permissions, dict):
        return None
    if "deny" not in permissions:
        return []
    deny = permissions.get("deny")
    if not isinstance(deny, list):
        return None
    return deny


def strata_deny_rules_present(settings_data: dict, rules: tuple[str, ...] | None = None) -> bool:
    """Return whether every deny rule in *rules* is already present.

    *rules* defaults to :data:`CLAUDE_STRATA_DENY_RULES`. Pass
    :func:`claude_store_deny_rules` when the store may not live under
    ``.strata/``. A user's other deny rules do not count against this. A
    malformed ``permissions`` / ``deny`` value counts as absent — doctor then
    asks for ``strata register``, and register itself refuses to clobber
    that value.
    """
    deny = _permissions_deny_list(settings_data)
    if deny is None:
        return False
    return all(rule in deny for rule in _wanted_deny_rules(rules))


def merge_strata_deny_rules(settings_data: dict, rules: tuple[str, ...] | None = None) -> bool:
    """Append *rules* to ``permissions.deny``.

    *rules* defaults to :data:`CLAUDE_STRATA_DENY_RULES`. Strictly additive
    (ADR 0005 Decision 6): existing allow rules, existing deny rules, and
    every other settings key are preserved. Each seeded rule is appended only
    when that exact string is absent, so a second call changes nothing. A
    non-dict ``permissions`` or a non-list ``deny`` is left untouched and
    this returns ``False``.

    Returns:
        ``True`` if at least one rule was appended.
    """
    deny = _permissions_deny_list(settings_data)
    if deny is None:
        return False
    wanted = _wanted_deny_rules(rules)
    missing = [rule for rule in wanted if rule not in deny]
    if not missing:
        return False
    permissions = settings_data.get("permissions")
    if not isinstance(permissions, dict):
        permissions = {}
        settings_data["permissions"] = permissions
    # Re-bind: the list from _permissions_deny_list may be a fresh [] that is
    # not yet the object's list. Attach it before extending.
    attached = permissions.get("deny")
    if not isinstance(attached, list):
        permissions["deny"] = deny
        attached = deny
    attached.extend(missing)
    return True


def remove_strata_deny_rules(settings_data: dict, rules: tuple[str, ...] | None = None) -> str:
    """Remove only the deny rules :func:`merge_strata_deny_rules` seeds.

    *rules* defaults to :data:`CLAUDE_STRATA_DENY_RULES`. The reverse of that
    merge. A user's own deny entries stay, in their original order. An edited
    spelling of a seeded rule is not ours and is left in place. Empty
    ``deny`` / ``permissions`` containers this function empties are dropped so
    a project that had no permissions block before register round-trips.

    Returns one of:

    - ``"removed"`` — at least one seeded rule was stripped.
    - ``"absent"`` — none of the seeded rules were present (including a
      malformed ``permissions`` value, which is never rewritten).
    """
    wanted = _wanted_deny_rules(rules)
    deny = _permissions_deny_list(settings_data)
    if deny is None or not any(rule in deny for rule in wanted):
        return "absent"
    permissions = settings_data["permissions"]
    remaining = [rule for rule in deny if rule not in wanted]
    if remaining:
        permissions["deny"] = remaining
    else:
        del permissions["deny"]
        if not permissions:
            del settings_data["permissions"]
    return "removed"


# ---------------------------------------------------------------------------
# hooks — additive copy into .claude/hooks/ (ADR 0005 Decision 6; issue #112)
# ---------------------------------------------------------------------------


def copy_hook(
    hooks_root: Traversable | Path,
    dest_hooks_dir: Path,
    *,
    script_name: str = HOOK_SCRIPT_NAME,
    dry_run: bool = False,
) -> bool:
    """Copy a vendored hook script into *dest_hooks_dir*.

    Strictly additive, like :func:`copy_skill`: an existing
    ``<dest_hooks_dir>/<script_name>`` is left untouched. The copied script is
    marked executable so a harness may invoke it directly, in addition to the
    merged ``sh``-prefixed hook command.

    Args:
        hooks_root: The vendored hooks root, e.g.
            ``importlib.resources.files("strata") / "_hooks"`` (a Traversable),
            or any directory ``Path`` laid out the same way.
        dest_hooks_dir: The project's ``.claude/hooks`` directory.
        script_name: Which vendored script to copy — :data:`HOOK_SCRIPT_NAME`
            (the Stop hook, default) or :data:`HOOK_SCRIPT_NAME_SESSION_START`.
        dry_run: When ``True``, compute the outcome but write nothing.

    Returns:
        ``True`` if the script was copied, ``False`` if the destination already
        existed and was left in place.
    """
    dest = Path(dest_hooks_dir) / script_name
    if dest.exists():
        return False
    if not dry_run:
        src = hooks_root / script_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        dest.chmod(0o755)
    return True


def _read_shipped_hook_text(script_name: str = HOOK_SCRIPT_NAME) -> str | None:
    """Read the shipped hook script text for *script_name*, or ``None`` if unreadable."""
    import importlib.resources  # noqa: PLC0415

    try:
        shipped = importlib.resources.files("strata") / "_hooks" / script_name
        return shipped.read_text(encoding="utf-8")
    except (OSError, ModuleNotFoundError):
        return None


def classify_hook_drift(installed_script: Path, script_name: str = HOOK_SCRIPT_NAME) -> str:
    """Classify an installed hook script against shipped + historical hashes.

    Mirrors :func:`classify_skill_drift`; see its docstring for the four
    ``"match"``/``"stale"``/``"edited"``/``"unknown"`` states. *script_name*
    selects both which shipped script to compare against and which
    :data:`_HISTORICAL_ARTIFACT_HASHES` entry to classify against — it doubles
    as that table's key, so it must be one of :data:`HOOK_SCRIPT_NAME` or
    :data:`HOOK_SCRIPT_NAME_SESSION_START`.
    """
    shipped_text = _read_shipped_hook_text(script_name)
    if shipped_text is None:
        return "unknown"
    try:
        installed_text = installed_script.read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    return _classify_drift(installed_text, shipped_text, script_name)


def self_update_hook(
    installed_script: Path, script_name: str = HOOK_SCRIPT_NAME, *, dry_run: bool = False
) -> str:
    """Self-update *installed_script* to the current shipped content when stale.

    Mirrors :func:`self_update_skill`. The executable bit is re-applied after
    a write, matching :func:`copy_hook`.
    """
    status = classify_hook_drift(installed_script, script_name)
    if status == "stale" and not dry_run:
        shipped_text = _read_shipped_hook_text(script_name)
        if shipped_text is not None:
            installed_script.write_text(shipped_text, encoding="utf-8")
            installed_script.chmod(0o755)
    return status


def hook_matches_shipped(
    installed_script: Path, script_name: str = HOOK_SCRIPT_NAME
) -> bool | None:
    """Return whether an installed hook script matches the shipped copy.

    The byte-identity check (mirroring :func:`skill_matches_shipped`) that lets
    ``strata unregister`` remove the hook script only when it still matches what
    register wrote. Built on :func:`classify_hook_drift`.

    Returns:
        - ``True``  — byte-identical to the currently shipped
          ``strata/_hooks`` copy, OR to a known-historical shipped version
          (round-4 unregister fix, bug B, mirroring
          :func:`skill_matches_shipped`).
        - ``False`` — genuinely user-edited: it differs, and its hash isn't
          recognized as any shipped version, current or historical.
        - ``None``  — the shipped reference could not be read; treat as "leave it".
    """
    status = classify_hook_drift(installed_script, script_name)
    if status == "unknown":
        return None
    return status in ("match", "stale")


# ---------------------------------------------------------------------------
# .gitignore — managed block removal (reverse of the additive append)
# ---------------------------------------------------------------------------


def remove_gitignore_block(text: str) -> tuple[str, str]:
    """Remove register's managed ``.gitignore`` block from *text*.

    Tries the current :data:`GITIGNORE_BLOCK` first, then each block in
    :data:`GITIGNORE_BLOCK_HISTORICAL` — a project registered under an older
    Strata release wrote an older, still-unmodified block, and that is just
    as much "ours" to remove as the current one (round-4 unregister fix, bug
    B). See :func:`_remove_block` for the shared implementation.

    Returns ``(new_text, status)`` where *status* is one of:

    - ``"removed"``  — a verbatim managed block (current or historical) was
      found and stripped, along with the single blank-line separator
      register prepends, so the surrounding lines stay byte-identical.
    - ``"edited"``   — the managed marker line is present but no known block
      variant matches verbatim (the user edited inside it); *text* is
      returned unchanged so nothing user-authored is destroyed.
    - ``"absent"``   — no managed marker at all; nothing to do.
    """
    return _remove_block(text, (GITIGNORE_BLOCK, *GITIGNORE_BLOCK_HISTORICAL), GITIGNORE_MARKER)


# ---------------------------------------------------------------------------
# --diff rendering
# ---------------------------------------------------------------------------


def render_action_line(
    action: str,
    rel_path: str | Path,
    *,
    diff_mode: bool,
    skipped: bool,
) -> str:
    """Render one register action line for the console.

    In ``--diff`` mode the wording is the read-only "what would change" view
    (``[would create/update]`` / ``[unchanged]``); otherwise it is the applied
    wording (``<action>: <path>`` / ``kept user's <path>``).

    Args:
        action: The applied-mode verb phrase, e.g. ``"created"`` or
            ``"merged strata into"``. Ignored for skipped lines.
        rel_path: Path to show, normally relative to the project root.
        diff_mode: Whether register is running read-only (``--diff``).
        skipped: Whether the artifact already existed and was left in place.

    Returns:
        A single formatted line (two-space indented), without a trailing newline.
    """
    if diff_mode:
        return f"  [unchanged]  {rel_path}" if skipped else f"  [would create/update]  {rel_path}"
    return f"  kept user's {rel_path}" if skipped else f"  {action}: {rel_path}"


# ---------------------------------------------------------------------------
# Codex CLI config.toml — additive TOML-text merge (Task 6.2, local-launch-bar)
#
# Source of truth: docs/marketing/CODEX-surface-2026-08.md (verified against
# OpenAI's Codex docs and reproduced hands-on against codex-cli 0.149.0,
# 2026-08-23). Only claims that document marks [verified] are built as
# "operational"; the Stop-hook block below is schema-verified only — the
# marketing doc could not confirm a plain command-type Stop hook actually
# fires or inherits the launching process's STRATA_AGENT_* env (no OpenAI
# credentials in that sandbox) — so it ships labelled "pending live
# verification" both in this module and in the merged TOML text itself.
#
# Codex's `config.toml` is unstructured TOML with user comments and tables
# register must not disturb, and this project has no TOML *writer* dependency
# (only stdlib `tomllib`, read-only). So — mirroring the existing
# GITIGNORE_BLOCK convention above rather than the JSON deep-merge used for
# settings.json — Codex's config is merged as an additive text append: a
# canonical block, appended once, detected by a marker so a re-run is a
# no-op and the user's own tables/comments are never rewritten.
# ---------------------------------------------------------------------------

#: Marker comment identifying Strata's managed `[mcp_servers.strata]` block.
#: Detected as a plain substring (mirrors GITIGNORE_MARKER) so a user's own,
#: unrelated `mcp_servers` tables are never mistaken for ours.
CODEX_MCP_MARKER = "# Strata — managed by `strata register --harness codex`"

#: [verified] TOML shape — reproduced byte-for-byte by `codex mcp add` against
#: codex-cli 0.149.0 (CODEX-surface-2026-08.md #1). MCP `env` values are
#: literal TOML strings (no `${VAR}` interpolation is documented anywhere in
#: the MCP config reference) so the identity vars ship as empty placeholders.
#: [verified, codex-cli 0.153.4] Codex hands `strata-mcp` ONLY this env table,
#: not the launching shell's environment — so an empty
#: STRATA_AGENT_SESSION_ID falls through to `sess_auto_<parent pid>`, which is
#: distinct per Codex session (one `codex` process each) and matches the hook's.
CODEX_MCP_BLOCK = f"""\
{CODEX_MCP_MARKER}
[mcp_servers.strata]
command = "strata-mcp"

[mcp_servers.strata.env]
STRATA_AGENT_SCOPE = ""
STRATA_AGENT_SKILL = ""
STRATA_AGENT_SESSION_ID = ""
"""

#: Marker comment identifying Strata's managed `hooks.Stop` block.
CODEX_HOOK_MARKER = "# Strata freshness hook — managed by `strata register --harness codex`"

#: [schema-verified on 0.149.0; live-verified on codex-cli 0.153.4] The hook
#: fires at the end of a turn in the interactive TUI once the user trusts it
#: (Codex shows "Hooks need review" on first launch; `codex exec` skips an
#: untrusted hook). It is a direct child of the same `codex` process as that
#: session's `strata-mcp`, so both resolve the same `sess_auto_<parent pid>`;
#: it inherits the launching shell's env, NOT the config's MCP `env` table.
#: `[features] hooks = true` is deliberately omitted: codex-cli 0.149.0 ships
#: hooks on by default, and re-declaring a plain `[features]` table here would
#: conflict with (TOML forbids redefining) a user's own `[features]` table if
#: one already exists in their config.
CODEX_HOOK_BLOCK = f"""\
{CODEX_HOOK_MARKER}
# Runs at the end of each turn. Codex asks you to trust it once ("Hooks need
# review" — choose "Trust all and continue"); it does not run until then. See
# README "Using Strata with Codex CLI".
[[hooks.Stop]]
[[hooks.Stop.hooks]]
type = "command"
command = "strata freshness-hook"
timeout = 30
"""


def codex_config_path() -> Path:
    """Resolve the Codex CLI config file: ``$CODEX_HOME/config.toml``.

    Defaults to ``~/.codex/config.toml`` when ``$CODEX_HOME`` is unset — the
    verified default confirmed hands-on against codex-cli 0.149.0
    (CODEX-surface-2026-08.md #1: ``codex mcp add`` writes here; CLI
    management "only manages the ``~/.codex/config.toml`` (global) server
    table by default in this version"). Project-scoped
    ``<repo>/.codex/config.toml`` is documented as also read for trusted
    projects, but is not what ``codex mcp add``/register targets here.
    """
    codex_home = os.environ.get("CODEX_HOME")
    base = Path(codex_home) if codex_home else Path.home() / ".codex"
    return base / "config.toml"


def _append_block(config_text: str, block: str) -> str:
    """Append *block* to *config_text*, matching GITIGNORE_BLOCK's separator rule."""
    prefix = config_text
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    if prefix:
        prefix += "\n"
    return prefix + block


def codex_mcp_present(config_text: str) -> bool:
    """Return whether a Strata ``[mcp_servers.strata]`` table is already present.

    Tries a real TOML parse first (via stdlib ``tomllib``) so a user who ran
    `codex mcp add strata ...` by hand — with different ``command``/``env``
    values, no marker comment — is still recognised and left untouched.
    Falls back to the :data:`CODEX_MCP_MARKER` substring (mirrors
    :data:`GITIGNORE_MARKER`) when the text does not parse as TOML (e.g. a
    mid-edit file), so register still refuses to double-append.
    """
    import tomllib  # noqa: PLC0415

    try:
        data = tomllib.loads(config_text) if config_text.strip() else {}
        servers = data.get("mcp_servers")
        if isinstance(servers, dict) and "strata" in servers:
            return True
    except tomllib.TOMLDecodeError:
        pass
    return CODEX_MCP_MARKER in config_text


def merge_codex_mcp_server(config_text: str) -> tuple[str, bool]:
    """Additively append :data:`CODEX_MCP_BLOCK` to *config_text*.

    Strictly additive, text-level (ADR 0005 Decision 6, applied to a config
    format this project has no TOML writer for): every existing table,
    comment, and blank line in *config_text* is preserved byte-for-byte; the
    Strata block is appended only when :func:`codex_mcp_present` is false.

    Returns:
        ``(new_text, added)`` — *added* is ``True`` if the block was
        appended, ``False`` (with *new_text* == *config_text*) if a Strata
        (or user-written) ``[mcp_servers.strata]`` entry already existed.
    """
    if codex_mcp_present(config_text):
        return config_text, False
    return _append_block(config_text, CODEX_MCP_BLOCK), True


def codex_hook_present(config_text: str) -> bool:
    """Return whether Strata's managed ``hooks.Stop`` block is already present.

    Detected by the :data:`CODEX_HOOK_MARKER` substring — a text-level marker
    (like :func:`codex_mcp_present`'s fallback) because ``[[hooks.Stop]]`` is
    a TOML array-of-tables: a plain structural parse can't tell "ours" apart
    from a user's own Stop hook entries the way a single-occurrence table can.
    """
    return CODEX_HOOK_MARKER in config_text


def merge_codex_freshness_hook(config_text: str) -> tuple[str, bool]:
    """Additively append :data:`CODEX_HOOK_BLOCK` to *config_text*.

    Strictly additive: a user's own ``[[hooks.Stop]]`` entries are untouched —
    TOML array-of-tables let both coexist — and the Strata block is appended
    only once (idempotent re-merge).

    Returns:
        ``(new_text, added)`` — as :func:`merge_codex_mcp_server`.
    """
    if codex_hook_present(config_text):
        return config_text, False
    return _append_block(config_text, CODEX_HOOK_BLOCK), True


def _remove_block(config_text: str, blocks: tuple[str, ...], marker: str) -> tuple[str, str]:
    """Remove the first of *blocks* that still byte-matches from *config_text*.

    *blocks* is ordered current-shipped-block first, then any known
    historical shipped variants (round-4 unregister fix, bug B): a project
    registered under an older Strata release wrote an older block, and that
    is just as much "ours" as the current one — trying each in turn lets a
    historical, unmodified block be recognized and removed cleanly instead of
    misreported as user-edited. Mirrors :func:`remove_gitignore_block`'s
    verbatim-block-then-marker-only fallback, applied to Codex's
    ``config.toml`` text.

    Returns ``(new_text, status)`` where *status* is one of:

    - ``"removed"`` — a verbatim managed block (current or historical) was
      found and stripped, along with the blank-line separator
      :func:`_append_block` prepends, so surrounding lines stay
      byte-identical.
    - ``"edited"``  — the managed marker is present but no known block
      variant matches verbatim (the user edited inside it); *config_text* is
      returned unchanged.
    - ``"absent"``  — no managed marker at all — including the case where
      register found a *user's own* pre-existing entry and left it untouched
      without ever writing our marker, so there is nothing for us to remove.
    """
    for block in blocks:
        if block in config_text:
            sep_block = "\n" + block
            if sep_block in config_text:
                return config_text.replace(sep_block, "", 1), "removed"
            return config_text.replace(block, "", 1), "removed"
    if marker in config_text:
        return config_text, "edited"
    return config_text, "absent"


#: No Codex ``[mcp_servers.strata]`` block variant has shipped yet besides
#: the current one (CODEX_MCP_BLOCK has been byte-identical across every
#: release that has shipped Codex support) — kept as an explicit empty tuple,
#: not a special case, so :func:`remove_codex_mcp_server` goes through the
#: same current-or-historical mechanism every other managed block does
#: (round-4 unregister fix, bug B: "wire the mechanism uniformly").
CODEX_MCP_BLOCK_HISTORICAL: tuple[str, ...] = ()

#: See :data:`CODEX_MCP_BLOCK_HISTORICAL` — same story for the freshness
#: Stop-hook block.
CODEX_HOOK_BLOCK_HISTORICAL: tuple[str, ...] = (
    # Shipped through M3 (its comment said live firing was not verified).
    '# Strata freshness hook — managed by `strata register --harness codex`\n# Schema accepted by `codex exec --strict-config` (codex-cli 0.149.0). Live\n# Stop-hook firing and STRATA_AGENT_* env inheritance are NOT verified — see\n# README "Using Strata with Codex CLI" before relying on this in production.\n[[hooks.Stop]]\n[[hooks.Stop.hooks]]\ntype = "command"\ncommand = "strata freshness-hook"\ntimeout = 30\n',  # noqa: E501
)


def remove_codex_mcp_server(config_text: str) -> tuple[str, str]:
    """Remove Strata's managed ``[mcp_servers.strata]`` block from *config_text*.

    The reverse of :func:`merge_codex_mcp_server`, honouring the
    strict-additive rule in reverse: removed only when it still byte-matches
    the current or a historical :data:`CODEX_MCP_BLOCK`. See
    :func:`_remove_block` for the status values.

    This removes only the canonical parent block. A third party (most
    notably the Codex CLI itself, writing per-tool approval state) may have
    since appended its own ``[mcp_servers.strata.*]`` subtables — those are
    meaningless without this parent table and are swept up separately by
    :func:`strip_orphaned_mcp_strata_tables`, which the caller runs only
    after this function reports ``"removed"`` (round-4 unregister fix, bug A).
    """
    return _remove_block(
        config_text, (CODEX_MCP_BLOCK, *CODEX_MCP_BLOCK_HISTORICAL), CODEX_MCP_MARKER
    )


def remove_codex_freshness_hook(config_text: str) -> tuple[str, str]:
    """Remove Strata's managed ``hooks.Stop`` block from *config_text*.

    The reverse of :func:`merge_codex_freshness_hook`; see :func:`_remove_block`
    for the status values.
    """
    return _remove_block(
        config_text, (CODEX_HOOK_BLOCK, *CODEX_HOOK_BLOCK_HISTORICAL), CODEX_HOOK_MARKER
    )


#: Matches a TOML table header line — either a plain table (``[name]``) or an
#: array-of-tables (``[[name]]``, the shape :data:`CODEX_HOOK_BLOCK` itself
#: uses for ``[[hooks.Stop]]``). Section boundaries in Codex's config.toml
#: text are defined by *either* form; matching only ``[name]`` would let an
#: adjacent ``[[...]]`` header get swallowed into a preceding orphaned
#: ``mcp_servers.strata.*`` table's span instead of ending it.
_TOML_TABLE_HEADER_RE = re.compile(r"^(\[\[?)([^\[\]]+)(\]\]?)[ \t]*$", re.MULTILINE)


def _table_header_end(text: str, start: int, end: int) -> int:
    """Shrink *end* leftward over trailing blank/comment-only lines.

    Used when computing an orphaned table's removal span: the raw span runs
    from one header up to the next header, but a trailing run of blank lines
    and ``#`` comments right before that next header usually belongs to it
    (e.g. a comment introducing the table that follows) rather than to the
    orphaned table being swept away. Always leaves at least the header line
    itself in the span.
    """
    lines = text[start:end].splitlines(keepends=True)
    while len(lines) > 1:
        stripped = lines[-1].strip()
        if stripped == "" or stripped.startswith("#"):
            lines.pop()
            continue
        break
    return start + sum(len(line) for line in lines)


def strip_orphaned_mcp_strata_tables(config_text: str) -> tuple[str, int]:
    """Remove every remaining ``[mcp_servers.strata]`` / ``[mcp_servers.strata.*]``
    table from *config_text*, plain or array-of-tables.

    Call this only after :func:`remove_codex_mcp_server` has reported
    ``"removed"`` for the canonical parent block — at that point the parent
    is confirmed to be ours (it byte-matched the current or a historical
    shipped block), so anything still named ``mcp_servers.strata`` or
    ``mcp_servers.strata.<...>`` afterwards is meaningless without it. In
    practice this is per-tool approval state the Codex CLI itself appends
    during a live session (``[mcp_servers.strata.tools.<tool>]``) — left
    behind by a plain-block-only removal, it orphans the ``strata`` MCP
    server entry and Codex then refuses to start ("invalid transport in
    mcp_servers.strata") — round-4 unregister fix, bug A.

    A table that is *not* named ``mcp_servers.strata`` or a dotted child of
    it — including a user's own hand-written ``[mcp_servers.strata]`` entry,
    which :func:`remove_codex_mcp_server` never reports ``"removed"`` for in
    the first place (no marker means nothing calls this function at all) —
    is never touched.

    Returns ``(new_text, removed_count)`` — *removed_count* is ``0`` (with
    *new_text* == *config_text*) when nothing orphaned is found.
    """

    def _is_orphan(m: re.Match[str]) -> bool:
        name = m.group(2).strip()
        return name == "mcp_servers.strata" or name.startswith("mcp_servers.strata.")

    headers = list(_TOML_TABLE_HEADER_RE.finditer(config_text))
    spans: list[tuple[int, int]] = []
    for i, m in enumerate(headers):
        if not _is_orphan(m):
            continue
        start = m.start()
        if i + 1 < len(headers):
            raw_end = headers[i + 1].start()
            next_is_orphan = _is_orphan(headers[i + 1])
        else:
            raw_end = len(config_text)
            next_is_orphan = False
        # Only trim trailing blank/comment lines back to the next KEPT
        # header — when the next header is itself orphaned, the text
        # between them is pure separator and belongs to neither side; leave
        # it in the span so it disappears along with both removed tables
        # instead of surviving as a dangling blank line.
        end = raw_end if next_is_orphan else _table_header_end(config_text, start, raw_end)
        spans.append((start, end))
    if not spans:
        return config_text, 0

    new_text = config_text
    for idx in range(len(spans) - 1, -1, -1):
        start, end = spans[idx]
        # Only the earliest span needs its own leading separator stripped —
        # later spans in the list are contiguous with (or already swept up
        # by) an earlier one, and removing this one first (reverse order)
        # never shifts the still-untouched text before it.
        if idx == 0 and start > 0 and new_text[start - 1] == "\n":
            start -= 1
        new_text = new_text[:start] + new_text[end:]
    return new_text, len(spans)


# ---------------------------------------------------------------------------
# AGENTS.md — additive marker-block merge (Task 6, harness parity: the
# Codex-harness analogue of the Claude Code skills — Codex has no skills
# mechanism, so guidance is seeded into the project's AGENTS.md instead).
#
# Same convention as GITIGNORE_BLOCK / CODEX_MCP_BLOCK above: the managed
# block is appended once, detected by a marker, so a re-run is a no-op and
# any of the user's own AGENTS.md content is never rewritten.
# ---------------------------------------------------------------------------

#: Marker identifying Strata's managed AGENTS.md block. An HTML comment so it
#: renders invisibly wherever AGENTS.md is displayed, and is unlikely to
#: collide with a user's own prose the way a bare "# Strata" heading might.
AGENTS_MD_MARKER = "<!-- strata:begin -->"

#: Closing marker of Strata's managed AGENTS.md block. Together with
#: :data:`AGENTS_MD_MARKER` this brackets the block so it can be located and
#: extracted even when its *content* has drifted from what's currently
#: shipped (:func:`classify_agents_md_drift`) — the plain-marker check
#: :func:`agents_md_present` only needs the begin marker, but locating the
#: block's full extent to diff or replace it needs both ends.
AGENTS_MD_END_MARKER = "<!-- strata:end -->"


def _shipped_agents_md_block() -> str:
    """Read the canonical AGENTS.md block from package data.

    Mirrors :func:`hook_matches_shipped`'s ``importlib.resources`` lookup —
    the block lives once, as package data under ``strata/_templates``,
    rather than duplicated as a Python string constant.
    """
    import importlib.resources  # noqa: PLC0415

    shipped = importlib.resources.files("strata") / "_templates" / "AGENTS-strata.md"
    return shipped.read_text(encoding="utf-8")


def agents_md_present(text: str) -> bool:
    """Return whether Strata's managed AGENTS.md block marker is present in *text*."""
    return AGENTS_MD_MARKER in text


def merge_agents_md(existing_text: str) -> tuple[str, bool]:
    """Additively append the canonical Strata block to *existing_text*.

    Strictly additive (ADR 0005 Decision 6): every existing line in
    *existing_text* is preserved byte-for-byte; the Strata block is appended
    only when :func:`agents_md_present` is false.

    Returns:
        ``(new_text, added)`` — *added* is ``True`` if the block was
        appended, ``False`` (with *new_text* == *existing_text*) if a Strata
        block was already present.
    """
    if agents_md_present(existing_text):
        return existing_text, False
    return _append_block(existing_text, _shipped_agents_md_block()), True


def remove_agents_md(existing_text: str) -> tuple[str, str]:
    """Remove Strata's managed AGENTS.md block from *existing_text*.

    The reverse of :func:`merge_agents_md`. Unlike the fixed-block matching
    :func:`_remove_block` does elsewhere, this locates the installed block by
    its begin/end markers (:func:`_extract_agents_md_block`) — so it finds
    the block regardless of which shipped release wrote its *content* — then
    classifies that exact content via :func:`classify_agents_md_drift`
    (current-or-historical-shipped vs. genuinely user-edited). A project
    registered under an older Strata release, whose block still matches what
    that release shipped, is removed cleanly rather than misreported as
    edited (round-4 unregister fix, bug B).

    Returns ``(new_text, status)``:

    - ``"removed"`` — the block matched the current or a historical shipped
      version and was stripped, along with the blank-line separator
      register prepends.
    - ``"edited"``  — the begin marker is present but the block doesn't
      classify as current-or-historical-shipped (user-edited, or the shipped
      reference couldn't be read to prove it); *existing_text* is returned
      unchanged.
    - ``"absent"``  — no managed marker at all; nothing to do.
    """
    block = _extract_agents_md_block(existing_text)
    if not block:
        if AGENTS_MD_MARKER in existing_text:
            return existing_text, "edited"
        return existing_text, "absent"
    status = classify_agents_md_drift(existing_text)
    if status not in ("match", "stale"):
        return existing_text, "edited"
    sep_block = "\n" + block
    if sep_block in existing_text:
        return existing_text.replace(sep_block, "", 1), "removed"
    return existing_text.replace(block, "", 1), "removed"


def _extract_agents_md_block(text: str) -> str:
    """Return the substring of *text* between Strata's begin/end markers
    (inclusive), or ``""`` if the markers aren't both present.

    Unlike the verbatim-block matching :func:`_remove_block` does, this finds
    the block's extent by its markers alone — so it still locates an
    installed block whose *content* has drifted from what's currently
    shipped (an older `strata register` wrote it, or the user edited it).
    """
    start = text.find(AGENTS_MD_MARKER)
    if start == -1:
        return ""
    end = text.find(AGENTS_MD_END_MARKER, start)
    if end == -1:
        return ""
    end += len(AGENTS_MD_END_MARKER)
    # The shipped block (as read from package data, and as merge_agents_md /
    # _append_block write it) ends with a trailing "\n" after the end
    # marker — that newline is part of the block's own content, not a
    # separator the caller added. Include it here too when it's actually
    # there, so a freshly-merged block's extent (and hash) matches the
    # shipped block's exactly, rather than falling one byte short every
    # time. A block whose trailing newline was stripped (a user edit) simply
    # has nothing to include here — bounds-checked, never indexes past len().
    if end < len(text) and text[end] == "\n":
        end += 1
    return text[start:end]


def classify_agents_md_drift(existing_text: str) -> str:
    """Classify AGENTS.md's managed block against shipped + historical hashes.

    Block-level, not file-level: only the fenced block (between
    :data:`AGENTS_MD_MARKER` and :data:`AGENTS_MD_END_MARKER`) is compared —
    everything else in *existing_text* is the user's own content and is
    never examined here.

    Returns:
        - ``"absent"``  — no managed block found (both markers missing, or
          the end marker is missing so the block can't be bounded).
        - ``"match"``   — the block is byte-identical to the currently
          shipped block.
        - ``"stale"``   — differs, but its hash is a known-historical
          shipped hash — safe to self-update.
        - ``"edited"``  — differs, and its hash isn't recognized —
          user-edited; never touched.
        - ``"unknown"`` — the shipped reference could not be read.
    """
    block = _extract_agents_md_block(existing_text)
    if not block:
        return "absent"
    try:
        shipped_block = _shipped_agents_md_block()
    except (OSError, ModuleNotFoundError):
        return "unknown"
    return _classify_drift(block, shipped_block, "agents-md")


def self_update_agents_md_block(existing_text: str) -> tuple[str, str]:
    """Self-update AGENTS.md's managed block in place when it's stale.

    Classifies via :func:`classify_agents_md_drift`. When the result is
    ``"stale"``, the block substring is replaced with the current shipped
    block — every byte of *existing_text* outside the fence (the user's own
    AGENTS.md content) is untouched, reusing the same bracket-and-splice
    approach as :func:`_remove_block` rather than rebuilding the file. Any
    other status returns *existing_text* unchanged.

    Returns:
        ``(new_text, status)`` — *status* is one of the
        :func:`classify_agents_md_drift` values.
    """
    status = classify_agents_md_drift(existing_text)
    if status != "stale":
        return existing_text, status
    block = _extract_agents_md_block(existing_text)
    shipped_block = _shipped_agents_md_block()
    return existing_text.replace(block, shipped_block, 1), status


# ---------------------------------------------------------------------------
# Harness detection
# ---------------------------------------------------------------------------

#: The harnesses Strata knows how to wire, in the order ``detect_harnesses``
#: and ``strata register``/``strata unregister`` report and act on them.
KNOWN_HARNESSES: tuple[str, ...] = tuple(APPS)


def detect_harnesses(home: Path | None = None, path_env: str | None = None) -> list[str]:
    """Return the subset of :data:`KNOWN_HARNESSES` installed on this machine.

    A harness is detected if one of its CLI binaries is found on *path_env*
    (``claude`` / ``codex``) or one of its config directories exists under
    *home* (``~/.claude`` / ``~/.codex``). *home* defaults to ``Path.home()``
    and *path_env* defaults to the real ``PATH`` — parameters exist so tests
    never depend on the real machine.

    Returns harnesses in :data:`~strata.agent_apps.APPS` order, not detection order.
    """
    if home is None:
        home = Path.home()
    return [
        name
        for name, app in APPS.items()
        if any(shutil.which(binary, path=path_env) for binary in app.binaries)
        or any((home / directory).exists() for directory in app.home_dirs)
    ]


# ---------------------------------------------------------------------------
# Existing-store detection (issue #178)
#
# `strata register` seeds a starter fleet and an empty database and then
# writes `.strata/config.toml` pointing at them. Writing that config flips
# storage resolution from the env fallback to the project branch
# (`project_config.resolve_storage_paths`), so seeding beside a store the
# project was already using does not merely add a second store — it makes the
# first one unreachable, silently, while `strata doctor` reports all-green
# against the new empty one.
#
# Detection is deliberately conservative: adopting the wrong directory is a
# worse failure than asking the operator. A candidate must carry BOTH a
# loadable fleet and actual memory beside it, so a stray fleet.yaml is never
# mistaken for a store, and neither is the empty scaffolding register itself
# writes.
# ---------------------------------------------------------------------------

#: Store layouts to probe, relative to the project root, in report order.
#: The project root itself is the pre-`.strata/` layout (what the env-var
#: fallback resolves to); `.strata/` is what register writes today.
_STORE_LAYOUTS: tuple[str, ...] = ("", ".strata")


@dataclass(frozen=True)
class StoreCandidate:
    """An existing Strata store found on disk, with the evidence for it.

    The evidence fields exist so the operator can tell candidates apart when
    more than one is found — that choice is theirs, never register's.
    """

    root: Path
    fleet_yaml: Path
    db_path: Path | None
    summaries_dir: Path | None
    scopes: int
    summary_count: int
    db_bytes: int


def find_existing_stores(project_root: Path) -> list[StoreCandidate]:
    """Return the Strata stores that already exist under *project_root*.

    A directory counts as a store only when it holds a **loadable**
    ``fleet.yaml`` AND memory beside it — a non-empty ``strata.db`` or a
    ``summaries/`` directory containing at least one file. Both halves are
    required on purpose:

    - A lone ``fleet.yaml`` is just a file someone wrote; adopting it would
      point the project at a store that has never held anything.
    - Memory with no fleet cannot be served — there is no topology to read it
      through.
    - The empty ``strata.db`` and ``summaries/`` register itself creates fail
      the memory half, so a half-finished registration is never mistaken for
      a store worth preserving.

    Returns candidates in :data:`_STORE_LAYOUTS` order (project root first,
    then ``.strata/``), so a caller reporting them lists the outer, older
    layout before the one register would write.
    """
    found: list[StoreCandidate] = []
    for layout in _STORE_LAYOUTS:
        root = (project_root / layout) if layout else project_root
        fleet_yaml = root / "fleet.yaml"
        if not fleet_yaml.is_file():
            continue

        try:
            from strata.fleet_config import FleetConfig

            fleet = FleetConfig.load(fleet_yaml)
        except Exception:
            # Unloadable fleet — not a store we can honestly adopt. Register
            # says what it found; it does not try to repair a broken fleet.
            continue

        db_path = root / "strata.db"
        db_bytes = db_path.stat().st_size if db_path.is_file() else 0

        summaries_dir = root / "summaries"
        summary_count = (
            sum(1 for p in summaries_dir.iterdir() if p.is_file()) if summaries_dir.is_dir() else 0
        )

        if db_bytes == 0 and summary_count == 0:
            continue

        found.append(
            StoreCandidate(
                root=root,
                fleet_yaml=fleet_yaml,
                db_path=db_path if db_bytes else None,
                summaries_dir=summaries_dir if summary_count else None,
                scopes=len(fleet.scopes),
                summary_count=summary_count,
                db_bytes=db_bytes,
            )
        )
    return found


# ---------------------------------------------------------------------------
# .strata/config.toml — [launch] table (default harness, Task 4)
# ---------------------------------------------------------------------------

#: Regex matching a top-level ``[launch]`` table header line. The trailing
#: ``\r?`` matters: without it, a CRLF-authored ``config.toml`` (Windows is a
#: supported platform) leaves the header unmatched — ``$`` in MULTILINE mode
#: only matches immediately before ``\n``, and a bare ``[ \t]*`` does not
#: consume the ``\r`` that sits between ``[launch]`` and that ``\n`` — so the
#: whole function fell through to "no table found" and appended a *second*
#: ``[launch]`` table on every CRLF file (reported in review).
_LAUNCH_HEADER_RE = re.compile(r"(?m)^\[launch\][ \t]*\r?$")

#: Regex matching any top-level table (or array-of-tables) header line —
#: used to find where an existing ``[launch]`` table's body ends. Unaffected
#: by CRLF: ``^`` in MULTILINE mode matches right after a ``\n`` regardless
#: of what precedes it.
_TOP_LEVEL_HEADER_RE = re.compile(r"(?m)^\[")

#: Regex matching a ``default_harness = ...`` key line inside a table body,
#: stopping before any ``\r``/``\n`` rather than consuming them (``[^\r\n]*``
#: instead of ``.*$``): a trailing ``\r`` must NOT be swallowed into the
#: match, or replacing it turns that one line's CRLF into a bare LF and the
#: file's line-ending style stops being byte-preserved.
_DEFAULT_HARNESS_KEY_RE = re.compile(r"(?m)^default_harness[ \t]*=[^\r\n]*")


def _detect_newline(text: str) -> str:
    """Return the line-ending style already used in *text*.

    ``"\\r\\n"`` if any CRLF pair is present, else ``"\\n"``. Content this
    module *adds* (a fresh ``[launch]`` table, a fresh ``default_harness``
    key) uses this so a CRLF file stays CRLF throughout, not just on the
    lines it already had.
    """
    return "\r\n" if "\r\n" in text else "\n"


def set_default_harness(config_text: str, name: str) -> str:
    """Set ``default_harness = "<name>"`` under a ``[launch]`` table.

    Read-modify-write, textual (mirrors the Codex config mergers above —
    this project has no TOML writer): every existing table, comment, and
    blank line in *config_text* is preserved byte-for-byte outside the
    ``[launch]`` table's ``default_harness`` line — including its line-ending
    style (CRLF in, CRLF out; see :func:`_detect_newline`).

    - No ``[launch]`` table present: one is appended at the end (via the same
      blank-line separator rule as :func:`_append_block`).
    - ``[launch]`` present, no ``default_harness`` key: the key is appended
      inside the existing table body.
    - ``[launch]`` present with a ``default_harness`` key: that line is
      replaced in place — re-running never duplicates the table or the key.

    Args:
        config_text: The current ``.strata/config.toml`` contents.
        name: The harness name to record (validated by the caller against
            :data:`KNOWN_HARNESSES`).

    Returns:
        The new config text.
    """
    new_line = f'default_harness = "{name}"'
    nl = _detect_newline(config_text)

    header_match = _LAUNCH_HEADER_RE.search(config_text)
    if header_match is None:
        prefix = config_text
        if prefix and not prefix.endswith("\n"):
            prefix += nl
        if prefix:
            prefix += nl
        block = f"[launch]{nl}{new_line}{nl}"
        return prefix + block

    body_start = header_match.end()
    next_header = _TOP_LEVEL_HEADER_RE.search(config_text, body_start + 1)
    body_end = next_header.start() if next_header else len(config_text)
    body = config_text[body_start:body_end]

    key_match = _DEFAULT_HARNESS_KEY_RE.search(body)
    if key_match is not None:
        new_body = body[: key_match.start()] + new_line + body[key_match.end() :]
    else:
        new_body = body
        if new_body and not new_body.endswith("\n"):
            new_body += nl
        new_body += new_line + nl

    return config_text[:body_start] + new_body + config_text[body_end:]


def read_default_harness_from_text(config_text: str) -> str | None:
    """Return the ``[launch].default_harness`` value from *config_text*, or ``None``.

    Parses via ``tomllib`` (validation, not the write path — writes stay
    textual, see :func:`set_default_harness`). Returns ``None`` when the
    table/key is absent or the TOML fails to parse (e.g. mid-edit).

    Named ``*_from_text`` (not ``read_default_harness``, final fix wave item
    4) to disambiguate from :func:`strata.project_config.read_default_harness`
    — same verb, different signature (config text vs. a project root path);
    the two public functions shared one name across modules, which review
    flagged as confusing at call sites and in stack traces.
    """
    import tomllib  # noqa: PLC0415

    try:
        data = tomllib.loads(config_text) if config_text.strip() else {}
    except tomllib.TOMLDecodeError:
        return None
    launch = data.get("launch")
    if not isinstance(launch, dict):
        return None
    value = launch.get("default_harness")
    return value if isinstance(value, str) else None


_FRESHNESS_HEADER_RE = re.compile(r"(?m)^\[freshness\][ \t]*\r?$")
_STRICT_KEY_RE = re.compile(r"(?m)^strict[ \t]*=[^\r\n]*")


def set_freshness_strict(config_text: str, strict: bool) -> str:
    """Set ``strict = true|false`` under a ``[freshness]`` table in *config_text*.

    Textual read-modify-write, like :func:`set_default_harness`: everything else
    in the file (other tables, comments, line-ending style) survives byte for
    byte, and a re-run replaces the value in place instead of duplicating the
    table or the key.
    """
    new_line = f"strict = {'true' if strict else 'false'}"
    nl = _detect_newline(config_text)

    header = _FRESHNESS_HEADER_RE.search(config_text)
    if header is None:
        prefix = config_text
        if prefix and not prefix.endswith("\n"):
            prefix += nl
        if prefix:
            prefix += nl
        return prefix + f"[freshness]{nl}{new_line}{nl}"

    body_start = header.end()
    next_header = _TOP_LEVEL_HEADER_RE.search(config_text, body_start + 1)
    body_end = next_header.start() if next_header else len(config_text)
    body = config_text[body_start:body_end]
    key = _STRICT_KEY_RE.search(body)
    if key is not None:
        new_body = body[: key.start()] + new_line + body[key.end() :]
    else:
        new_body = body
        if new_body and not new_body.endswith("\n"):
            new_body += nl
        new_body += new_line + nl
    return config_text[:body_start] + new_body + config_text[body_end:]


def read_freshness_strict_from_text(config_text: str) -> bool | None:
    """Return ``[freshness].strict`` from *config_text*, or ``None`` if unset/invalid."""
    import tomllib  # noqa: PLC0415

    try:
        data = tomllib.loads(config_text) if config_text.strip() else {}
    except tomllib.TOMLDecodeError:
        return None
    table = data.get("freshness")
    if not isinstance(table, dict):
        return None
    value = table.get("strict")
    return value if isinstance(value, bool) else None


class ConsoleSettingError(ValueError):
    """A ``[console]`` value in ``config.toml`` is not what ``strata start`` can use."""


def read_console_from_text(config_text: str) -> dict[str, bool]:
    """The ``[console]`` booleans (``require_token``, ``accept_network_risk``) set in *config_text*.

    A key that is absent is absent from the result. A value that is not ``true`` or ``false`` raises
    :class:`ConsoleSettingError` naming the key: only ``strata start`` calls this, so no other
    command is affected. An unreadable file reads as unset (the other readers report it).
    """
    import tomllib  # noqa: PLC0415

    try:
        data = tomllib.loads(config_text) if config_text.strip() else {}
    except tomllib.TOMLDecodeError:
        return {}
    table = data.get("console")
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ConsoleSettingError("[console] must be a table")
    found: dict[str, bool] = {}
    for key in ("require_token", "accept_network_risk"):
        if key not in table:
            continue
        value = table[key]
        if not isinstance(value, bool):
            raise ConsoleSettingError(
                f"[console] {key} must be true or false (without quotes), not {value!r}"
            )
        found[key] = value
    return found


_DESCRIPTION_HINT_RE = re.compile(r"(?m)^([ \t]*)# description:[^\r\n]*")


def seed_scope_description(fleet_text: str, description: str) -> str:
    """Write *description* into a freshly seeded ``fleet.yaml`` (#210).

    The minimal template carries a ``# description:`` hint under the first scope's
    name; this turns that hint into the real key, quoted so any text is valid YAML.
    A fleet without the hint (the inline fallback, an older template) gets the key
    right after the first ``name:`` line under ``scopes:``. Blank text changes nothing.
    """
    text = description.strip()
    if not text:
        return fleet_text
    quoted = json.dumps(text, ensure_ascii=False)
    hint = _DESCRIPTION_HINT_RE.search(fleet_text)
    if hint is not None:
        return (
            fleet_text[: hint.start()]
            + f"{hint.group(1)}description: {quoted}"
            + fleet_text[hint.end() :]
        )
    scopes_at = fleet_text.find("scopes:")
    name = re.compile(r"(?m)^([ \t]*)name:[^\r\n]*").search(fleet_text, max(scopes_at, 0))
    if name is None:
        return fleet_text
    insert_at = name.end()
    return (
        fleet_text[:insert_at] + f"\n{name.group(1)}description: {quoted}" + fleet_text[insert_at:]
    )


_INSTALL_HEADER_RE = re.compile(r"(?m)^\[install\][ \t]*\r?$")


def set_install_record(config_text: str, executable: str, version: str) -> str:
    """Record which ``strata`` install registered this project, under ``[install]``.

    Every registered hook calls bare ``strata``, so which install that resolves to
    matters (issue #207); ``strata doctor`` compares this record with what resolves
    now. The table is register-owned, so an existing one is replaced wholesale;
    everything else in *config_text* survives byte for byte.
    """
    nl = _detect_newline(config_text)
    body = f"strata = {json.dumps(executable)}{nl}version = {json.dumps(version)}{nl}"
    header = _INSTALL_HEADER_RE.search(config_text)
    if header is None:
        prefix = config_text
        if prefix and not prefix.endswith("\n"):
            prefix += nl
        if prefix:
            prefix += nl
        return prefix + f"[install]{nl}{body}"
    body_start = header.end()
    next_header = _TOP_LEVEL_HEADER_RE.search(config_text, body_start + 1)
    body_end = next_header.start() if next_header else len(config_text)
    keep_gap = nl if next_header else ""
    return config_text[:body_start] + nl + body + keep_gap + config_text[body_end:]


def read_install_record_from_text(config_text: str) -> tuple[str, str] | None:
    """Return ``(executable, version)`` from ``[install]``, or ``None`` if unset/invalid."""
    import tomllib  # noqa: PLC0415

    try:
        data = tomllib.loads(config_text) if config_text.strip() else {}
    except tomllib.TOMLDecodeError:
        return None
    table = data.get("install")
    if not isinstance(table, dict):
        return None
    executable, version = table.get("strata"), table.get("version")
    if isinstance(executable, str) and isinstance(version, str):
        return executable, version
    return None


def registering_install() -> tuple[str, str] | None:
    """The ``strata`` install running this process: ``(executable, version)``.

    The executable is the ``strata`` script beside the running interpreter (a
    pipx or virtualenv install), resolved through symlinks; when there is none,
    whatever ``strata`` resolves to on PATH. ``None`` when neither exists.
    """
    from strata import __version__  # noqa: PLC0415

    beside = Path(sys.executable).parent / "strata"
    found = beside if beside.exists() else shutil.which("strata")
    if not found:
        return None
    return os.path.realpath(found), __version__


# ---------------------------------------------------------------------------
# .env — judge key capture (register's end-of-run prompt).
#
# GITIGNORE_BLOCK above already lists `.env` (safety gate: a key must never
# land in a project whose .gitignore does not cover it). This section is
# defense in depth for a project registered *before* that line existed, or
# one where a user's own .gitignore edit dropped it: the write still
# happens (skipping it would strand the operator worse than a warning
# would), but the caller is expected to check `gitignore_covers_dotenv`
# first and warn loudly when it returns False.
# ---------------------------------------------------------------------------

#: Matches a `JUDGE_API_KEY=` or `ANTHROPIC_API_KEY=` assignment line (bare or
#: STRATA_-prefixed), so an existing line under either spelling is replaced
#: in place rather than growing a duplicate. Anchored so a commented-out line
#: (`# JUDGE_API_KEY=...`) is left alone.
_ENV_JUDGE_KEY_LINE_RE = re.compile(r"^(?:STRATA_)?(?:JUDGE_API_KEY|ANTHROPIC_API_KEY)=")


def gitignore_covers_dotenv(gitignore_text: str) -> bool:
    """Return ``True`` if *gitignore_text* has a line that ignores ``.env`` exactly.

    A plain ``.env`` line (register's own GITIGNORE_BLOCK writes exactly
    this) is matched; a pattern that merely happens to contain the
    substring ``.env`` (e.g. a comment) is not — each line is matched
    whole, after stripping surrounding whitespace. A broader pattern that
    still covers ``.env`` (``*.env``, ``.env*``, a ``**``-glob) returns
    ``False`` here — a known, accepted false-negative (spurious warning,
    caller-side): the check is deliberately exact-line, not a glob matcher,
    so it never mistakes an unrelated pattern for coverage it doesn't
    actually provide.
    """
    return any(line.strip() == ".env" for line in gitignore_text.splitlines())


#: Matches an existing judge model / endpoint assignment (either spelling).
_ENV_JUDGE_MODEL_LINE_RE = re.compile(r"^(?:STRATA_MANAGER_MODEL|JUDGE_MODEL|STRATA_JUDGE_MODEL)=")
_ENV_JUDGE_BASE_URL_LINE_RE = re.compile(r"^(?:STRATA_)?JUDGE_BASE_URL=")


def write_env_judge_defaults(env_path: Path) -> list[str]:
    """Append ``JUDGE_MODEL`` / ``JUDGE_BASE_URL`` (the default judge) to *env_path*.

    Each line is written only if *env_path* has no assignment for it under either
    spelling — an existing ``JUDGE_*`` line is never overwritten. Everything else
    in the file is preserved byte-for-byte. Returns the names written, in order.
    """
    from strata.settings import DEFAULT_JUDGE_BASE_URL, DEFAULT_JUDGE_MODEL  # noqa: PLC0415

    existing = env_path.read_bytes().decode("utf-8") if env_path.exists() else ""
    stripped = [line.strip() for line in existing.split("\n")]
    wanted = [
        ("JUDGE_MODEL", DEFAULT_JUDGE_MODEL, _ENV_JUDGE_MODEL_LINE_RE),
        ("JUDGE_BASE_URL", DEFAULT_JUDGE_BASE_URL, _ENV_JUDGE_BASE_URL_LINE_RE),
    ]
    written: list[str] = []
    additions = ""
    for name, value, pattern in wanted:
        if any(pattern.match(line) for line in stripped):
            continue
        additions += f"{name}={value}\n"
        written.append(name)
    if additions:
        prefix = existing
        if prefix and not prefix.endswith("\n"):
            prefix += "\n"
        env_path.write_bytes((prefix + additions).encode("utf-8"))
    return written


def write_env_judge_key(env_path: Path, key: str) -> str:
    """Write ``JUDGE_API_KEY=<key>`` into *env_path*, preserving everything else.

    - If *env_path* does not exist, it is created with just this one line.
    - If it exists and already has a line setting ``JUDGE_API_KEY`` or
      ``ANTHROPIC_API_KEY`` (either spelling), that line is replaced in
      place with the new ``JUDGE_API_KEY=<key>`` line — never duplicated.
    - Otherwise the new line is appended, adding a newline first only if
      the file doesn't already end with one.

    All other content is preserved byte-for-byte (read and written with
    explicit ``encoding="utf-8"`` and no newline translation on either
    end). Returns ``"created"``, ``"replaced"``, or ``"appended"``.
    """
    new_line = f"JUDGE_API_KEY={key}"

    if not env_path.exists():
        env_path.write_bytes((new_line + "\n").encode("utf-8"))
        # A freshly-created .env holds a secret — it must not inherit the
        # umask's default (commonly 0644, group/world-readable). Chmod
        # immediately after the write, before anything else can read it.
        # Only the create path touches permissions at all: append/replace
        # below operate on a file the user already owns, with whatever
        # mode they've already set — that's theirs to keep.
        os.chmod(env_path, 0o600)
        return "created"

    existing = env_path.read_bytes().decode("utf-8")
    lines = existing.split("\n")
    for i, line in enumerate(lines):
        if _ENV_JUDGE_KEY_LINE_RE.match(line.strip()):
            lines[i] = new_line
            env_path.write_bytes("\n".join(lines).encode("utf-8"))
            return "replaced"

    prefix = existing
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    env_path.write_bytes((prefix + new_line + "\n").encode("utf-8"))
    return "appended"
