"""Each agent app's wiring: what ``register`` and ``unregister`` do, and the wired check.

``strata.agent_apps`` names these functions; the CLI reaches them through it.
"""

from __future__ import annotations

import copy
import importlib.resources
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from strata import agy_config, install, opencode_config
from strata.install import (
    HOOK_SCRIPT_NAME as _HOOK_SCRIPT_NAME,
)
from strata.install import (
    HOOK_SCRIPT_NAME_SESSION_START as _HOOK_SCRIPT_NAME_SESSION_START,
)
from strata.install import (
    MCP_ENTRY as _MCP_ENTRY,
)
from strata.install import (
    MCP_ENTRY_HISTORICAL as _MCP_ENTRY_HISTORICAL,
)
from strata.install import (
    SKILL_NAMES,
    copy_hook,
    copy_skill,
    merge_mcp_server,
    merge_session_start_hook,
    merge_stop_hook,
    render_action_line,
)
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
    hook_matches_shipped as _hook_matches_shipped,
)
from strata.install import (
    is_bootstrap_venv_shape_mcp_entry as _is_bootstrap_venv_shape_mcp_entry,
)
from strata.install import (
    is_v1_2_shape_mcp_entry as _is_v1_2_shape_mcp_entry,
)
from strata.install import (
    mcp_server_present as _mcp_server_present,
)
from strata.install import (
    merge_agents_md as _merge_agents_md,
)
from strata.install import (
    merge_codex_freshness_hook as _merge_codex_freshness_hook,
)
from strata.install import (
    merge_codex_mcp_server as _merge_codex_mcp_server,
)
from strata.install import (
    remove_agents_md as _remove_agents_md,
)
from strata.install import (
    remove_codex_freshness_hook as _remove_codex_freshness_hook,
)
from strata.install import (
    remove_codex_mcp_server as _remove_codex_mcp_server,
)
from strata.install import (
    remove_session_start_hook as _remove_session_start_hook,
)
from strata.install import (
    remove_stop_hook as _remove_stop_hook,
)
from strata.install import (
    self_update_agents_md_block as _self_update_agents_md_block,
)
from strata.install import (
    self_update_hook as _self_update_hook,
)
from strata.install import (
    self_update_skill as _self_update_skill,
)
from strata.install import (
    session_start_hook_present as _session_start_hook_present,
)
from strata.install import (
    skill_matches_shipped as _skill_matches_shipped,
)
from strata.install import (
    stop_hook_present as _stop_hook_present,
)
from strata.install import (
    strip_orphaned_mcp_strata_tables as _strip_orphaned_mcp_strata_tables,
)


@dataclass
class RegisterContext:
    """What ``cmd_register`` hands one app's ``register``."""

    project_root: Path
    diff_mode: bool
    adopted_store: install.StoreCandidate | None
    config_toml_already_registered: bool
    glyph: Callable[[str], str]
    rel: Callable[..., Path]
    emit_action_line: Callable[[str], None]
    act: Callable[..., None]
    report_self_update: Callable[..., None]
    seeded_binding_hint: Callable[[], tuple[bool, str]]
    mcp_entry_is_migratable: Callable[[object, Path], bool]
    #: Set by a register that could not merge a broken JSON file.
    settings_unreadable: bool = False
    mcp_json_unreadable: bool = False
    #: Any other file an app could not merge (project-relative), for the closing problem line.
    unreadable: list[str] = field(default_factory=list)


@dataclass
class UnregisterContext:
    """What ``cmd_unregister`` hands one app's ``unregister``."""

    project_root: Path
    dry_run: bool
    ok: Callable[[str], None]
    #: Say an artifact was left in place; the command then exits 1.
    left: Callable[[str], None]
    would: Callable[[str, str], str]
    #: Every app this run reverses: an ``AGENTS.md`` block another of them reads is not kept.
    harnesses: tuple[str, ...] = ()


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


def register_claude_code(ctx: RegisterContext) -> None:
    """Wire Claude Code: skills, hook scripts, ``.mcp.json``, ``.claude/settings.json``."""
    project_root, diff_mode = ctx.project_root, ctx.diff_mode
    adopted_store = ctx.adopted_store
    config_toml_already_registered = ctx.config_toml_already_registered
    _act, _rel, _report_self_update = ctx.act, ctx.rel, ctx.report_self_update
    _glyph, _mcp_entry_is_migratable = ctx.glyph, ctx.mcp_entry_is_migratable
    settings_unreadable = ctx.settings_unreadable
    mcp_json_unreadable = ctx.mcp_json_unreadable

    # -------------------------------------------------------------------
    # Step 6: Copy canonical skills to .claude/skills/ (skip each if
    # exists — unless it's stale-but-never-edited, in which case it's
    # self-updated to the current shipped content; see
    # strata.install._HISTORICAL_ARTIFACT_HASHES).
    # -------------------------------------------------------------------
    claude_skills_dir = project_root / ".claude" / "skills"
    skills_root = importlib.resources.files("strata") / "_skills"
    for skill_name in SKILL_NAMES:
        dest_skill_dir = claude_skills_dir / skill_name
        skill_md = dest_skill_dir / "Skill.md"
        if not dest_skill_dir.exists():
            copied = copy_skill(skills_root, skill_name, claude_skills_dir, dry_run=diff_mode)
            _act("copied" if copied else "skip", dest_skill_dir, skipped=not copied)
            continue
        status = _self_update_skill(skill_md, skill_name, dry_run=diff_mode)
        if status == "match":
            _act("skip", dest_skill_dir, skipped=True)
        else:
            _report_self_update(skill_md, status)

    # -------------------------------------------------------------------
    # Step 6b: Copy the freshness Stop-hook script to .claude/hooks/
    # (issue #112). Additive like the skills — an existing, unmodified
    # script is self-updated the same way; a hand-edited one is kept.
    # -------------------------------------------------------------------
    claude_hooks_dir = project_root / ".claude" / "hooks"
    hooks_root = importlib.resources.files("strata") / "_hooks"
    dest_hook = claude_hooks_dir / _HOOK_SCRIPT_NAME
    if not dest_hook.exists():
        hook_copied = copy_hook(hooks_root, claude_hooks_dir, dry_run=diff_mode)
        _act("copied" if hook_copied else "skip", dest_hook, skipped=not hook_copied)
    else:
        hook_status = _self_update_hook(dest_hook, dry_run=diff_mode)
        if hook_status == "match":
            _act("skip", dest_hook, skipped=True)
        else:
            _report_self_update(dest_hook, hook_status)

    # -------------------------------------------------------------------
    # Step 6c: Copy the SessionStart-hook script to .claude/hooks/ — the
    # READ-side trigger, symmetric with step 6b above. Nothing fires on
    # its own to make an agent read its perspective at session start;
    # this closes that gap the same way the Stop hook closed the
    # WRITE-side one.
    # -------------------------------------------------------------------
    dest_session_start_hook = claude_hooks_dir / _HOOK_SCRIPT_NAME_SESSION_START
    if not dest_session_start_hook.exists():
        session_start_hook_copied = copy_hook(
            hooks_root,
            claude_hooks_dir,
            script_name=_HOOK_SCRIPT_NAME_SESSION_START,
            dry_run=diff_mode,
        )
        _act(
            "copied" if session_start_hook_copied else "skip",
            dest_session_start_hook,
            skipped=not session_start_hook_copied,
        )
    else:
        session_start_hook_status = _self_update_hook(
            dest_session_start_hook, _HOOK_SCRIPT_NAME_SESSION_START, dry_run=diff_mode
        )
        if session_start_hook_status == "match":
            _act("skip", dest_session_start_hook, skipped=True)
        else:
            _report_self_update(dest_session_start_hook, session_start_hook_status)

    # -------------------------------------------------------------------
    # Step 7: Merge strata into the project's `.mcp.json` — the file
    # Claude Code actually reads for project-scoped MCP servers
    # (`.claude/settings.json` has no `mcpServers` key in its schema;
    # its `enabledMcpjsonServers` setting explicitly refers to servers
    # "from .mcp.json"). `.claude/settings.json` still gets the
    # freshness `hooks.Stop` entry below (issue #112) — that location
    # IS correct for hooks. Both merges are strictly additive.
    #
    # Earlier Strata releases wrote the `mcpServers.strata` entry into
    # `.claude/settings.json` — a location Claude Code never reads for
    # MCP servers, shipping a memory-blind session. A legacy entry that
    # still byte/shape-matches exactly what a previous register wrote
    # is migrated here: removed from settings.json, written into
    # `.mcp.json`, with a "moved" line printed. Anything else there
    # (hand-edited, V1.2-shape, or simply other keys alongside it) is
    # left untouched with a note — never deleted speculatively.
    # -------------------------------------------------------------------
    settings_json = project_root / ".claude" / "settings.json"
    if settings_json.exists():
        try:
            loaded_settings_json = json.loads(settings_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            # NEVER fall through to a write here: writing with an empty dict
            # would replace the user's entire settings file with just the
            # Stop hook entry. Skip the merge outright and fail the run so
            # the user notices ("never overwrite user state").
            print(
                f"  {_glyph('fail')} .claude/settings.json exists but is not valid JSON "
                f"({exc}).\n"
                "    Fix the file, then re-run `strata register` to add the freshness "
                "Stop hook entry.",
                file=sys.stderr,
            )
            settings_unreadable = True
            settings_data: dict = {}
        else:
            # Valid JSON but not an object (`[]`, `null`, ...) — never
            # fall through to a write here either; the merge below
            # assumes a dict.
            if isinstance(loaded_settings_json, dict):
                settings_data = loaded_settings_json
            else:
                print(
                    f"  {_glyph('fail')} .claude/settings.json exists but is not a JSON "
                    f"object (got {type(loaded_settings_json).__name__}).\n"
                    "    Fix the file, then re-run `strata register` to add the freshness "
                    "Stop hook entry.",
                    file=sys.stderr,
                )
                settings_unreadable = True
                settings_data = {}
    else:
        settings_data = {}

    mcp_json = project_root / ".mcp.json"
    mcp_json_data: dict = {}
    if mcp_json.exists():
        try:
            loaded_mcp_json = json.loads(mcp_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(
                f"  {_glyph('fail')} .mcp.json exists but is not valid JSON ({exc}).\n"
                "    Fix the file, then re-run `strata register` to add the strata "
                "mcpServers entry.",
                file=sys.stderr,
            )
            mcp_json_unreadable = True
        else:
            # Valid JSON but not an object (`[]`, `null`, ...) — never
            # fall through to a write here either; the merge below
            # assumes a dict.
            if isinstance(loaded_mcp_json, dict):
                mcp_json_data = loaded_mcp_json
            else:
                print(
                    f"  {_glyph('fail')} .mcp.json exists but is not a JSON object "
                    f"(got {type(loaded_mcp_json).__name__}).\n"
                    "    Fix the file, then re-run `strata register` to add the strata "
                    "mcpServers entry.",
                    file=sys.stderr,
                )
                mcp_json_unreadable = True

    settings_changed = False
    mcp_json_changed = False

    legacy_mcp_servers = settings_data.get("mcpServers") if not settings_unreadable else None
    legacy_entry = (
        legacy_mcp_servers.get("strata") if isinstance(legacy_mcp_servers, dict) else None
    )

    def _migratable_legacy_entry() -> dict | None:
        """Return a deep copy of *legacy_entry* if it's something a
        previous release of `strata register` would have written —
        see :func:`_mcp_entry_is_migratable`. Anything else —
        hand-edited or simply a different tool's entry — returns
        ``None`` and is left untouched.
        """
        if _mcp_entry_is_migratable(legacy_entry, project_root):
            return copy.deepcopy(legacy_entry)
        return None

    def _drop_legacy_entry() -> None:
        nonlocal settings_changed
        del legacy_mcp_servers["strata"]
        if not legacy_mcp_servers:
            del settings_data["mcpServers"]
        settings_changed = True

    migratable_entry = _migratable_legacy_entry()

    if mcp_json_unreadable:
        pass  # merge skipped — reported above; register exits non-zero below
    elif _mcp_server_present(mcp_json_data):
        _act("skip", mcp_json, skipped=True)
        if migratable_entry is not None:
            # .mcp.json already has it (e.g. a previous migration run) but
            # the stale duplicate in settings.json was never cleaned up —
            # sweep it now so re-running register finishes the migration.
            # In --diff mode nothing is actually written below (the
            # settings.json write is gated on `not diff_mode`), so the
            # wording must stay a preview, not a past-tense claim.
            _drop_legacy_entry()
            verb = "would remove" if diff_mode else "removed"
            print(
                f"  {verb} stale duplicate mcpServers.strata entry from "
                f".claude/settings.json ({_rel(mcp_json)} already has it)"
            )
    elif migratable_entry is not None:
        # Something a previous register wrote (byte-exact canonical/
        # historical shape, or the --bootstrap-venv absolute-path shape)
        # — migrate it rather than leaving Claude Code memory-blind.
        # The venv shape's project-specific command is carried over
        # verbatim rather than replaced with the plain-register default.
        _drop_legacy_entry()
        mcp_json_data.setdefault("mcpServers", {})["strata"] = migratable_entry
        mcp_json_changed = True
        _act("moved strata mcpServers entry from .claude/settings.json into", mcp_json)
        if diff_mode:
            # _act's diff-mode wording only names the .mcp.json side
            # ("[would create/update]  .mcp.json") — call out the other
            # half of the move explicitly so --diff doesn't undersell
            # what a real run would do.
            print("  [would remove]  mcpServers.strata entry from .claude/settings.json")
    else:
        if isinstance(legacy_entry, dict):
            if _is_v1_2_shape_mcp_entry(legacy_entry):
                print(
                    f"  {_glyph('warn')} WARNING: your existing strata mcpServer entry in "
                    ".claude/settings.json is V1.2-shape\n"
                    "    and will silently fail on V1.3 (the `mcp_server` Python module "
                    "no longer exists;\n"
                    "    `STRATA_BACKEND_URL` is unused). It is also in a location Claude "
                    "Code never reads for MCP\n"
                    f"    servers — strata register is adding the working entry to "
                    f"{_rel(mcp_json)} instead; run\n"
                    "    `strata register --diff` to see the canonical entry, then remove "
                    "the stale one from\n"
                    "    .claude/settings.json by hand.",
                    file=sys.stderr,
                )
            else:
                print(
                    f"  {_glyph('warn')} NOTE: .claude/settings.json has an "
                    "mcpServers.strata entry that differs from the canonical\n"
                    "    one — Claude Code never reads mcpServers from settings.json, so "
                    "it was never doing\n"
                    f"    anything; left in place. strata register is adding the working "
                    f"entry to {_rel(mcp_json)} instead.",
                    file=sys.stderr,
                )
        merge_mcp_server(mcp_json_data)
        mcp_json_changed = True
        _act("merged strata into", mcp_json)

    if mcp_json_changed and not diff_mode:
        mcp_json.write_text(json.dumps(mcp_json_data, indent=2) + "\n", encoding="utf-8")

    # Step 7b: additively merge the freshness hooks.Stop entry (issue #112)
    # into .claude/settings.json — that location IS correct for hooks. A
    # user's own Stop hooks — and every other settings key — are preserved;
    # the Strata group is appended only when absent.
    if not settings_unreadable:
        if _stop_hook_present(settings_data):
            _act("skip Stop hook in", settings_json, skipped=True)
        else:
            merge_stop_hook(settings_data)
            settings_changed = True
            _act("merged Stop hook into", settings_json)

    # Step 7c: additively merge the hooks.SessionStart entry — the
    # READ-side trigger, symmetric with step 7b above. A user's own
    # SessionStart hooks — and every other settings key — are preserved;
    # the Strata group is appended only when absent.
    if not settings_unreadable:
        if _session_start_hook_present(settings_data):
            _act("skip SessionStart hook in", settings_json, skipped=True)
        else:
            merge_session_start_hook(settings_data)
            settings_changed = True
            _act("merged SessionStart hook into", settings_json)

    # Step 7d: additive permissions.deny for the resolved store
    # (ADR 0013 D6, #173). Config.toml is already written above, so the
    # rules name the db / fleet / summaries this project actually uses.
    # A user's own allow/deny rules stay. A second register appends
    # nothing. The server process is not subject to these rules — they
    # bind Claude Code's tools. Codex is reported, not faked; see
    # install.codex_sandbox_can_deny_workspace_path.
    if not settings_unreadable:
        # An adopted store is not in config.toml yet on --diff (nothing
        # is written). Name that store explicitly so the preview matches
        # the rules a real register would persist.
        if adopted_store is not None and not config_toml_already_registered:
            store_deny = install.claude_store_deny_plan(
                project_root,
                db=adopted_store.root / "strata.db",
                fleet_yaml=adopted_store.fleet_yaml,
                summaries_dir=adopted_store.root / "summaries",
            )
        else:
            store_deny = install.claude_store_deny_plan(project_root)
        store_deny_rules = store_deny.rules
        if install.strata_deny_rules_present(settings_data, store_deny_rules):
            _act("skip store deny rules in", settings_json, skipped=True)
        elif install.merge_strata_deny_rules(settings_data, store_deny_rules):
            settings_changed = True
            _act("merged store deny rules into", settings_json)
        else:
            print(
                f"  {_glyph('warn')} .claude/settings.json permissions is not a "
                "mergeable object (or deny is not a list) — store deny rules "
                "left unmerged. Fix the value, then re-run `strata register`.",
                file=sys.stderr,
            )
        print(
            f"    store deny rules: {', '.join(store_deny_rules)}. "
            f"{install.CLAUDE_STRATA_DENY_COVERAGE}. "
            "Outside a harness that enforces the deny, scoping is discipline, "
            "not security."
        )
        if store_deny.skipped:
            print("    not denied: " + "; ".join(store_deny.skipped) + ".")

    # One write for the settings.json changes (legacy-entry removal, the
    # Stop/SessionStart hook merges, and the .strata/ deny rules) — so
    # bootstrap-venv (step 8) reads the up-to-date file back.
    if settings_changed and not diff_mode:
        (project_root / ".claude").mkdir(parents=True, exist_ok=True)
        settings_json.write_text(json.dumps(settings_data, indent=2) + "\n", encoding="utf-8")

    ctx.settings_unreadable = settings_unreadable
    ctx.mcp_json_unreadable = mcp_json_unreadable


def register_codex(ctx: RegisterContext) -> None:
    """Wire Codex: its own ``config.toml`` and the project's ``AGENTS.md``."""
    diff_mode = ctx.diff_mode
    _act, _emit_action_line = ctx.act, ctx.emit_action_line
    _report_self_update = ctx.report_self_update
    _seeded_binding_hint = ctx.seeded_binding_hint
    # ---------------------------------------------------------------
    # Step 6/7 (codex): merge the [mcp_servers.strata] table and the
    # freshness hooks.Stop block into Codex's own config.toml — never
    # into .claude/settings.json (out of scope for this harness; a
    # broken .claude/settings.json in the same repo must not block a
    # codex-only registration — see test_register_codex.py).
    #
    # Claims only what was verified live (README "Using Strata with Codex
    # CLI"): the MCP table shape and location (codex-cli 0.149.0), and on
    # 0.153.4 the Stop hook firing once trusted, its env inheritance and
    # its parent process. The merged block tells the reader to trust it.
    # ---------------------------------------------------------------
    # codex_config lives under $CODEX_HOME (default ~/.codex), NOT under
    # project_root — unlike every other artifact register touches, so it
    # cannot go through the project-relative _act() helper above
    # (Path.relative_to would raise). Render its lines directly, against
    # the absolute path, via the same render_action_line used everywhere
    # else for consistent [would create/update]/kept-user's wording.
    codex_config = _codex_config_path()
    # read_bytes, not read_text: text-mode I/O strips \r via universal
    # newline translation before it ever reaches the CRLF-preserving
    # merge logic — same bug class as AGENTS.md above (final fix wave,
    # item 3).
    existing_codex_text = codex_config.read_bytes().decode("utf-8") if codex_config.exists() else ""

    def _act_codex(action: str, *, skipped: bool) -> None:
        _emit_action_line(
            render_action_line(action, codex_config, diff_mode=diff_mode, skipped=skipped)
        )

    mcp_already = _codex_mcp_present(existing_codex_text)
    merged_text, mcp_added = _merge_codex_mcp_server(existing_codex_text)
    _act_codex("merged strata into" if mcp_added else "skip", skipped=not mcp_added)
    if mcp_already and not mcp_added:
        print(
            "    (an [mcp_servers.strata] table already exists in Codex's config — left untouched)"
        )

    hook_already = _codex_hook_present(merged_text)
    merged_text, hook_added = _merge_codex_freshness_hook(merged_text)
    _act_codex(
        "merged freshness Stop hook into" if hook_added else "skip Stop hook in",
        skipped=not hook_added,
    )
    if hook_already and not hook_added:
        print("    (a Strata Stop-hook block already exists in Codex's config — left as-is)")

    # ADR 0013 D6: do not write a deny Codex's sandbox config cannot
    # enforce. Permission profiles can deny a workspace subpath, but they
    # are ignored while sandbox_mode is set, so a seeded profile would be
    # either a no-op or a replacement of the user's sandbox posture.
    if not install.codex_sandbox_can_deny_workspace_path():
        print(
            f"  {install.CODEX_WORKSPACE_DENY_GAP}. Outside a harness that "
            "enforces a deny, scoping is discipline, not security."
        )

    if not diff_mode and (mcp_added or hook_added):
        codex_config.parent.mkdir(parents=True, exist_ok=True)
        codex_config.write_bytes(merged_text.encode("utf-8"))

    # Codex has no skills mechanism (unlike Claude Code's
    # .claude/skills/) — seed the same memory-move guidance into the
    # project's own AGENTS.md instead, additively (Task 6, harness
    # parity).
    _seed_agents_md(ctx)

    single_scope, first_scope = _seeded_binding_hint()
    if single_scope:
        # Single-scope auto-bind (operator directive): the engine
        # auto-binds an empty STRATA_AGENT_SCOPE to the fleet's only
        # scope, so Codex's env values can stay exactly as seeded
        # (empty) — nothing to fill in for a fresh, single-scope fleet.
        print(
            f"\n  Codex config: the env values under [mcp_servers.strata.env] in "
            f"{codex_config}\n"
            f"  can stay empty — the fleet has one scope ({first_scope!r}) and the "
            "engine auto-binds to\n"
            "  it. Fill them in only once the fleet grows past one scope. Leave "
            "STRATA_AGENT_SESSION_ID blank.\n"
            '  Codex asks you to trust the Stop hook once ("Hooks need review" — '
            'choose "Trust all and continue");\n'
            '  see README "Using Strata with Codex CLI".'
        )
    else:
        print(
            "\n  Codex config: fill in STRATA_AGENT_SCOPE / STRATA_AGENT_SKILL / "
            "STRATA_AGENT_SESSION_ID under\n"
            f"  [mcp_servers.strata.env] in {codex_config} before running `codex` "
            "(MCP env values are literal\n"
            "  TOML strings — Codex does not interpolate them). Leave "
            "STRATA_AGENT_SESSION_ID blank. Codex asks you\n"
            '  to trust the Stop hook once ("Hooks need review" — choose "Trust '
            'all and continue");\n'
            '  see README "Using Strata with Codex CLI".'
        )


def _seed_agents_md(ctx: RegisterContext) -> None:
    """Add or self-update the Strata block in the project's ``AGENTS.md`` (Codex, OpenCode)."""
    project_root, diff_mode = ctx.project_root, ctx.diff_mode
    _act, _report_self_update = ctx.act, ctx.report_self_update
    agents_md = project_root / "AGENTS.md"
    # read_bytes, not read_text: text-mode I/O strips \r via universal
    # newline translation before it ever reaches the CRLF-preserving
    # merge logic (final fix wave, item 2).
    existing_agents_text = agents_md.read_bytes().decode("utf-8") if agents_md.exists() else ""
    if _agents_md_present(existing_agents_text):
        # The marker's already there — this is a self-update check, not
        # a fresh merge. Block-level (see classify_agents_md_drift):
        # only the fenced <!-- strata:begin -->...<!-- strata:end -->
        # block is compared/replaced, so user content outside the fence
        # is never touched.
        updated_text, agents_status = _self_update_agents_md_block(existing_agents_text)
        if agents_status == "match":
            _act("skip", agents_md, skipped=True)
        else:
            _report_self_update(agents_md, agents_status)
            if agents_status == "stale" and not diff_mode:
                agents_md.write_bytes(updated_text.encode("utf-8"))
    else:
        new_agents_text, agents_added = _merge_agents_md(existing_agents_text)
        _act("merged strata into", agents_md, skipped=False)
        if not diff_mode and agents_added:
            agents_md.write_bytes(new_agents_text.encode("utf-8"))


def claude_code_next_step(step: int, single_scope: bool) -> str:
    """The line ``register`` prints last: how to open Claude Code."""
    return f"  {step}. Open Claude Code in this directory: claude"


def codex_next_step(step: int, single_scope: bool) -> str:
    """The line ``register`` prints last: how to open Codex."""
    if single_scope:
        return (
            f"  {step}. Open Codex CLI in this directory: codex "
            f"(env values in {_codex_config_path()} can stay empty for now)"
        )
    return (
        f"  {step}. Fill in the env values in {_codex_config_path()}, "
        "then open Codex CLI in this directory: codex"
    )


def unregister_claude_code(ctx: UnregisterContext) -> None:
    """Reverse :func:`register_claude_code`, only where nothing was edited."""
    project_root, dry_run = ctx.project_root, ctx.dry_run
    _ok, _left, _would = ctx.ok, ctx.left, ctx.would
    # -----------------------------------------------------------------------
    # Step 2a: `.mcp.json` — the `mcpServers.strata` entry. That file is
    # what Claude Code actually reads for project-scoped MCP servers, so
    # this — not `.claude/settings.json` — is where register's live
    # entry lives now. Removed only when it still byte-matches what
    # register wrote.
    # -----------------------------------------------------------------------
    mcp_json = project_root / ".mcp.json"
    if not mcp_json.exists():
        _ok(".mcp.json: nothing to do (no .mcp.json)")
    else:
        mcp_json_data: dict | None
        try:
            loaded_mcp_json = json.loads(mcp_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            _left(f".mcp.json: not valid JSON ({exc}) — left untouched (fix it, then re-run)")
            mcp_json_data = None
        else:
            if isinstance(loaded_mcp_json, dict):
                mcp_json_data = loaded_mcp_json
            else:
                _left(
                    f".mcp.json: must be a JSON object, got "
                    f"{type(loaded_mcp_json).__name__} — left untouched (fix it, then "
                    "re-run)"
                )
                mcp_json_data = None

        if mcp_json_data is not None:
            mcp_json_changed = False
            mcp_servers = mcp_json_data.get("mcpServers")
            entry = mcp_servers.get("strata") if isinstance(mcp_servers, dict) else None
            removable = isinstance(entry, dict) and (
                entry in (_MCP_ENTRY, *_MCP_ENTRY_HISTORICAL)
                or _is_bootstrap_venv_shape_mcp_entry(entry, project_root)
            )
            if entry is None:
                _ok(".mcp.json: nothing to do (no mcpServers.strata entry)")
            elif removable:
                del mcp_servers["strata"]
                if not mcp_servers:
                    del mcp_json_data["mcpServers"]
                mcp_json_changed = True
                _ok(f".mcp.json: {_would('remove', 'removed')} mcpServers.strata entry")
            else:
                _left(
                    ".mcp.json: mcpServers.strata entry was edited "
                    "(differs from the canonical entry) — left in place"
                )

            if mcp_json_changed:
                if not mcp_json_data:
                    # register only ever creates `.mcp.json` to carry this
                    # one entry, so an empty result has no standalone
                    # reason to exist — delete it for a clean round-trip
                    # (unlike settings.json/.gitignore, where the file
                    # predates register far more often and an emptied
                    # file's authorship isn't detectable).
                    if not dry_run:
                        mcp_json.unlink()
                    _ok(f".mcp.json: {_would('remove', 'removed')} (empty after removal)")
                elif not dry_run:
                    mcp_json.write_text(
                        json.dumps(mcp_json_data, indent=2) + "\n", encoding="utf-8"
                    )

    # -----------------------------------------------------------------------
    # Step 2b: `.claude/settings.json` — a legacy `mcpServers.strata`
    # entry (what a pre-fix `strata register` wrote there; Claude Code
    # never reads mcpServers from settings.json) and the freshness
    # `hooks.Stop` entry (issue #112). Both removed only when they still
    # byte-match what register wrote; one write persists both removals.
    # -----------------------------------------------------------------------
    settings_json = project_root / ".claude" / "settings.json"
    if not settings_json.exists():
        _ok(".claude/settings.json: nothing to do (no settings.json)")
    else:
        settings_data: dict | None
        try:
            loaded_settings_json = json.loads(settings_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            _left(
                f".claude/settings.json: not valid JSON ({exc}) — left untouched "
                "(fix it, then re-run)"
            )
            settings_data = None
        else:
            if isinstance(loaded_settings_json, dict):
                settings_data = loaded_settings_json
            else:
                _left(
                    f".claude/settings.json: must be a JSON object, got "
                    f"{type(loaded_settings_json).__name__} — left untouched (fix it, "
                    "then re-run)"
                )
                settings_data = None

        if settings_data is not None:
            settings_changed = False

            # Legacy mcpServers.strata entry (pre-fix `strata register`).
            legacy_mcp_servers = settings_data.get("mcpServers")
            legacy_entry = (
                legacy_mcp_servers.get("strata") if isinstance(legacy_mcp_servers, dict) else None
            )
            legacy_removable = isinstance(legacy_entry, dict) and (
                legacy_entry in (_MCP_ENTRY, *_MCP_ENTRY_HISTORICAL)
                or _is_bootstrap_venv_shape_mcp_entry(legacy_entry, project_root)
            )
            if legacy_entry is None:
                _ok(".claude/settings.json: nothing to do (no legacy mcpServers.strata entry)")
            elif legacy_removable:
                del legacy_mcp_servers["strata"]
                # Register creates the mcpServers block when absent; if strata
                # was its only key, drop the now-empty block so a project that
                # had no mcpServers before register round-trips byte-for-byte.
                if not legacy_mcp_servers:
                    del settings_data["mcpServers"]
                settings_changed = True
                _ok(
                    f".claude/settings.json: {_would('remove', 'removed')} legacy "
                    "mcpServers.strata entry"
                )
            else:
                _left(
                    ".claude/settings.json: legacy mcpServers.strata entry was edited "
                    "(differs from the canonical entry) — left in place"
                )

            # Freshness hooks.Stop entry (issue #112) — same byte-identity rule;
            # remove_stop_hook drops emptied Stop/hooks containers so a project
            # with no hooks before register round-trips byte-for-byte.
            hook_status = _remove_stop_hook(settings_data)
            if hook_status == "removed":
                settings_changed = True
                _ok(f".claude/settings.json: {_would('remove', 'removed')} freshness Stop hook")
            elif hook_status == "edited":
                _left(
                    ".claude/settings.json: freshness Stop hook was edited "
                    "(differs from the canonical entry) — left in place"
                )
            else:  # absent
                _ok(".claude/settings.json: nothing to do (no freshness Stop hook)")

            # hooks.SessionStart entry — the READ-side trigger, same
            # byte-identity rule, symmetric with the Stop hook above.
            session_start_hook_status = _remove_session_start_hook(settings_data)
            if session_start_hook_status == "removed":
                settings_changed = True
                _ok(f".claude/settings.json: {_would('remove', 'removed')} SessionStart hook")
            elif session_start_hook_status == "edited":
                _left(
                    ".claude/settings.json: SessionStart hook was edited "
                    "(differs from the canonical entry) — left in place"
                )
            else:  # absent
                _ok(".claude/settings.json: nothing to do (no SessionStart hook)")

            # Store deny rules (ADR 0013 D6) — only the exact strings the
            # current config would seed. A user's own deny entries stay.
            deny_status = install.remove_strata_deny_rules(
                settings_data, install.claude_store_deny_rules(project_root)
            )
            if deny_status == "removed":
                settings_changed = True
                _ok(f".claude/settings.json: {_would('remove', 'removed')} store deny rules")
            else:
                _ok(".claude/settings.json: nothing to do (no store deny rules)")

            if settings_changed and not dry_run:
                settings_json.write_text(
                    json.dumps(settings_data, indent=2) + "\n", encoding="utf-8"
                )
            if settings_changed and not settings_data:
                # The file is now an empty object. Register creates settings.json
                # when absent, but that origin is not detectable from content, so
                # the empty file is left rather than risk deleting one the user
                # created — mirroring the empty-.gitignore treatment.
                _ok(
                    ".claude/settings.json: now an empty object — left in place "
                    "(register's authorship is not detectable)"
                )

    # -----------------------------------------------------------------------
    # Step 3: the three vendored skills.
    # -----------------------------------------------------------------------
    claude_skills_dir = project_root / ".claude" / "skills"
    for skill_name in ["strata", "strata-worker", "strata-inspect"]:
        skill_dir = claude_skills_dir / skill_name
        skill_md = skill_dir / "Skill.md"
        if not skill_dir.exists():
            _ok(f"skill {skill_name}: nothing to do (not installed)")
            continue
        match = _skill_matches_shipped(skill_md, skill_name) if skill_md.exists() else False
        if match is True:
            if not dry_run:
                skill_md.unlink()
                # Remove the skill directory only if register's Skill.md was
                # its sole content; never delete other files the user added.
                _rmdir_if_empty(skill_dir)
            _ok(f"skill {skill_name}: {_would('remove', 'removed')} (matched shipped version)")
        elif match is None:
            _left(
                f"skill {skill_name}: could not read the shipped reference to compare "
                "— left in place"
            )
        else:  # False — differs
            _left(
                f"skill {skill_name}: modified or from an older Strata version "
                "(differs from shipped) — left in place"
            )

    # -----------------------------------------------------------------------
    # Step 3b: the vendored freshness Stop-hook script (issue #112).
    # -----------------------------------------------------------------------
    claude_hooks_dir = project_root / ".claude" / "hooks"
    hook_script = claude_hooks_dir / _HOOK_SCRIPT_NAME
    if not hook_script.exists():
        _ok(f"hook {_HOOK_SCRIPT_NAME}: nothing to do (not installed)")
    else:
        hook_match = _hook_matches_shipped(hook_script)
        if hook_match is True:
            if not dry_run:
                hook_script.unlink()
            _ok(
                f"hook {_HOOK_SCRIPT_NAME}: {_would('remove', 'removed')} (matched shipped version)"
            )
        elif hook_match is None:
            _left(
                f"hook {_HOOK_SCRIPT_NAME}: could not read the shipped reference to compare "
                "— left in place"
            )
        else:  # False — differs
            _left(
                f"hook {_HOOK_SCRIPT_NAME}: modified or from an older Strata version "
                "(differs from shipped) — left in place"
            )

    # -----------------------------------------------------------------------
    # Step 3c: the vendored SessionStart-hook script — the READ-side
    # trigger, symmetric with step 3b above.
    # -----------------------------------------------------------------------
    session_start_hook_script = claude_hooks_dir / _HOOK_SCRIPT_NAME_SESSION_START
    if not session_start_hook_script.exists():
        _ok(f"hook {_HOOK_SCRIPT_NAME_SESSION_START}: nothing to do (not installed)")
    else:
        session_start_hook_match = _hook_matches_shipped(
            session_start_hook_script, _HOOK_SCRIPT_NAME_SESSION_START
        )
        if session_start_hook_match is True:
            if not dry_run:
                session_start_hook_script.unlink()
            _ok(
                f"hook {_HOOK_SCRIPT_NAME_SESSION_START}: {_would('remove', 'removed')} "
                "(matched shipped version)"
            )
        elif session_start_hook_match is None:
            _left(
                f"hook {_HOOK_SCRIPT_NAME_SESSION_START}: could not read the shipped "
                "reference to compare — left in place"
            )
        else:  # False — differs
            _left(
                f"hook {_HOOK_SCRIPT_NAME_SESSION_START}: modified or from an older "
                "Strata version (differs from shipped) — left in place"
            )

    # Tidy up register-created empty parent dirs so a clean unregister restores
    # the tree exactly. Only ever removes directories that are already empty.
    if not dry_run:
        _rmdir_if_empty(claude_skills_dir)
        _rmdir_if_empty(claude_hooks_dir)
        _rmdir_if_empty(project_root / ".claude")


def unregister_codex(ctx: UnregisterContext) -> None:
    """Reverse :func:`register_codex`, only where nothing was edited."""
    dry_run = ctx.dry_run
    _ok, _left, _would = ctx.ok, ctx.left, ctx.would
    # ---------------------------------------------------------------
    # Step 2 (codex): reverse of `strata register --harness codex` —
    # the [mcp_servers.strata] table and freshness hooks.Stop block in
    # $CODEX_HOME/config.toml, each removed only when it still
    # byte-matches what register wrote (same rule as the Claude-Code
    # settings.json entries above). .claude/settings.json is untouched
    # by this harness, by design (see cmd_register).
    # ---------------------------------------------------------------
    codex_config = _codex_config_path()
    if not codex_config.exists():
        _ok(f"{codex_config}: nothing to do (no Codex config.toml)")
    else:
        # read_bytes, not read_text — see the matching comment in
        # _register_codex (final fix wave, item 3).
        codex_text = codex_config.read_bytes().decode("utf-8")
        codex_changed = False

        new_text, mcp_status = _remove_codex_mcp_server(codex_text)
        if mcp_status == "removed":
            codex_text = new_text
            codex_changed = True
            # Sweep up any [mcp_servers.strata.*] subtables a third party
            # (most notably the Codex CLI itself, writing per-tool
            # approval state) appended after the canonical block — those
            # are meaningless without the parent table we just confirmed
            # is ours, and left behind they orphan the strata MCP server
            # entry and break Codex startup (round-4 unregister fix, bug
            # A). Only swept when the parent itself matched — a manual,
            # unmarked [mcp_servers.strata] entry (and its subtables) is
            # never touched, because mcp_status is "absent" for that case.
            codex_text, orphaned = _strip_orphaned_mcp_strata_tables(codex_text)
            if orphaned:
                _ok(
                    f"{codex_config}: {_would('remove', 'removed')} [mcp_servers.strata] "
                    f"and {orphaned} related table{'s' if orphaned != 1 else ''}"
                )
            else:
                _ok(f"{codex_config}: {_would('remove', 'removed')} [mcp_servers.strata] table")
        elif mcp_status == "edited":
            _left(
                f"{codex_config}: [mcp_servers.strata] table was edited "
                "(differs from the canonical entry) — left in place"
            )
        else:  # absent
            _ok(f"{codex_config}: nothing to do (no [mcp_servers.strata] table)")

        new_text, hook_status = _remove_codex_freshness_hook(codex_text)
        if hook_status == "removed":
            codex_text = new_text
            codex_changed = True
            _ok(f"{codex_config}: {_would('remove', 'removed')} freshness Stop-hook block")
        elif hook_status == "edited":
            _left(
                f"{codex_config}: freshness Stop-hook block was edited "
                "(differs from the canonical entry) — left in place"
            )
        else:  # absent
            _ok(f"{codex_config}: nothing to do (no freshness Stop-hook block)")

        if codex_changed and not dry_run:
            codex_config.write_bytes(codex_text.encode("utf-8"))

    # Reverse of the AGENTS.md seed in `strata register --harness codex`
    # (Task 6, harness parity). AGENTS.md lives at the project root, not
    # under $CODEX_HOME, unlike config.toml above.
    _unseed_agents_md(ctx, "codex")


def _unseed_agents_md(ctx: UnregisterContext, owner: str) -> None:
    """Remove the Strata block from ``AGENTS.md`` unless another wired app still reads it."""
    project_root, dry_run = ctx.project_root, ctx.dry_run
    _ok, _left, _would = ctx.ok, ctx.left, ctx.would
    agents_md = project_root / "AGENTS.md"
    if not agents_md.exists():
        _ok(f"{agents_md}: nothing to do (no AGENTS.md)")
        return
    from strata.agent_apps import APPS  # noqa: PLC0415 - agent_apps reaches this module lazily

    sharing = [
        app.display
        for name, app in APPS.items()
        if name != owner
        and name not in ctx.harnesses
        and "AGENTS.md" in app.instruction_files
        and app.wired(project_root)
    ]
    if sharing:
        _ok(f"{agents_md}: Strata block left in place ({', '.join(sharing)} still uses it)")
        return
    # read_bytes/write_bytes, not read_text/write_text — see the
    # matching comment in _register_codex (final fix wave, item 2).
    agents_text = agents_md.read_bytes().decode("utf-8")
    new_agents_text, agents_status = _remove_agents_md(agents_text)
    if agents_status == "removed":
        _ok(f"{agents_md}: {_would('remove', 'removed')} the Strata block")
        if not dry_run:
            agents_md.write_bytes(new_agents_text.encode("utf-8"))
    elif agents_status == "edited":
        _left(
            f"{agents_md}: Strata block was edited "
            "(differs from the canonical block) — left in place"
        )
    else:  # absent
        _ok(f"{agents_md}: nothing to do (no Strata block)")


def _rmdir_if_empty(directory: Path) -> None:
    """Remove *directory* only when it exists and is empty. Never touches files."""
    try:
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# OpenCode (#301) — see strata.opencode_config for what was verified, and where.
# ---------------------------------------------------------------------------


def opencode_wired(project_root: Path) -> bool:
    """Whether this project carries register's OpenCode wiring (project files only)."""
    return opencode_config.wired(project_root)


def register_opencode(ctx: RegisterContext) -> None:
    """Wire OpenCode: ``opencode.json``, the write-back plugin and ``AGENTS.md``."""
    project_root, diff_mode = ctx.project_root, ctx.diff_mode
    _act, _glyph, _rel = ctx.act, ctx.glyph, ctx.rel

    config = opencode_config.config_path(project_root)
    data, problem = opencode_config.load(config)
    status = opencode_config.merge_entry(data) if data is not None else "blocked"
    if data is not None and status == "blocked":
        problem = "has an `mcp` or `mcp.servers` value that is not an object"
    if status == "added":
        _act("merged strata into", config)
        if not diff_mode:
            config.write_text(opencode_config.dump(data), encoding="utf-8")
    elif status == "present":
        _act("skip", config, skipped=True)
        if opencode_config.entry(data) != opencode_config.MCP_ENTRY:
            print(
                f"    (an mcp.servers.strata entry already exists in {config.name} — "
                "left untouched)"
            )
    else:
        print(
            f"  {_glyph('fail')} {config.name} exists but is {problem}.\n"
            "    Fix the file, or add the strata server by hand "
            f"(mcp.servers.strata = {json.dumps(opencode_config.MCP_ENTRY)}),\n"
            "    then re-run `strata register --harness opencode`.",
            file=sys.stderr,
        )
        ctx.unreadable.append(str(_rel(config)))

    plugin_dir = project_root / opencode_config.PLUGIN_DIR
    plugin = opencode_config.plugin_status(project_root)
    if plugin == "missing":
        _act("copied", plugin_dir)
        if not diff_mode:
            opencode_config.copy_plugin(project_root)
    else:
        _act("skip", plugin_dir, skipped=True)
        if plugin == "edited":
            print(
                f"    ({_rel(plugin_dir)} differs from the shipped write-back plugin — left "
                "in place; delete it and re-run register to restore it)"
            )

    _seed_agents_md(ctx)

    print(
        f"\n  OpenCode: the strata MCP server is in {_rel(config)}; the write-back reminder "
        f"plugin in\n  {_rel(plugin_dir)}/ loads when OpenCode starts in this directory."
    )


def opencode_next_step(step: int, single_scope: bool) -> str:
    """The line ``register`` prints last: how to open OpenCode."""
    if single_scope:
        return f"  {step}. Open OpenCode in this directory: opencode"
    return (
        f"  {step}. Start OpenCode bound to a scope: strata launch --harness opencode "
        "(it runs `opencode --standalone`,\n"
        "     so the binding reaches the MCP server; OpenCode's shared background service "
        "keeps the\n"
        "     environment of whichever `opencode` started it)"
    )


def unregister_opencode(ctx: UnregisterContext) -> None:
    """Reverse :func:`register_opencode`, only where nothing was edited."""
    project_root, dry_run = ctx.project_root, ctx.dry_run
    _ok, _left, _would = ctx.ok, ctx.left, ctx.would

    config = opencode_config.config_path(project_root)
    name = config.name
    if not config.exists():
        _ok(f"{name}: nothing to do (no {name})")
    else:
        data, problem = opencode_config.load(config)
        status = opencode_config.remove_entry(data) if data is not None else None
        if data is None:
            _left(f"{name}: {problem} — left untouched (fix it, then re-run)")
        elif status == "removed":
            _ok(f"{name}: {_would('remove', 'removed')} mcp.servers.strata entry")
            if not data:
                # register creates the file to carry this one entry when there is none,
                # so an empty result is removed, like `.mcp.json`'s.
                if not dry_run:
                    config.unlink()
                _ok(f"{name}: {_would('remove', 'removed')} (empty after removal)")
            elif not dry_run:
                config.write_text(opencode_config.dump(data), encoding="utf-8")
        elif status == "edited":
            _left(
                f"{name}: mcp.servers.strata entry was edited "
                "(differs from the canonical entry) — left in place"
            )
        else:
            _ok(f"{name}: nothing to do (no mcp.servers.strata entry)")

    plugin_rel = opencode_config.PLUGIN_DIR.as_posix()
    plugin = opencode_config.plugin_status(project_root)
    if plugin == "missing":
        _ok(f"{plugin_rel}: nothing to do (not installed)")
    elif plugin == "match":
        if not dry_run:
            opencode_config.remove_plugin(project_root)
        _ok(f"{plugin_rel}: {_would('remove', 'removed')} (matched shipped version)")
    else:
        _left(
            f"{plugin_rel}: modified or from an older Strata version "
            "(differs from shipped) — left in place"
        )

    _unseed_agents_md(ctx, "opencode")


def opencode_doctor_checks(project_root: Path) -> list:
    """``strata doctor``'s OpenCode checks, for a project wired for OpenCode."""
    from strata.preflight import Check  # noqa: PLC0415

    checks = []
    config = opencode_config.config_path(project_root)
    data, problem = opencode_config.load(config)
    entry = opencode_config.entry(data) if data is not None else None
    if data is None:
        passed, message = False, f"{config.name} is {problem} — fix it, then re-run"
    elif entry is None:
        passed, message = (
            False,
            f"no mcp.servers.strata in {config.name} — run 'strata register --harness opencode'",
        )
    elif entry == opencode_config.MCP_ENTRY:
        passed, message = True, f"present in {config.name}"
    else:
        passed, message = True, f"present in {config.name} (edited by hand)"
    checks.append(Check(name="OpenCode MCP entry", kind="hard", passed=passed, message=message))

    plugin = opencode_config.plugin_status(project_root)
    plugin_rel = opencode_config.PLUGIN_DIR.as_posix()
    plugin_message = {
        "match": f"{plugin_rel}/ present and matches the shipped version",
        "missing": (
            f"{plugin_rel}/ missing: no write-back reminder in OpenCode — run "
            "'strata register --harness opencode'"
        ),
        "edited": f"{plugin_rel}/ differs from the shipped version",
    }[plugin]
    checks.append(
        Check(name="OpenCode plugin", kind="soft", passed=plugin == "match", message=plugin_message)
    )

    agents_md = project_root / "AGENTS.md"
    has_block = agents_md.exists() and _agents_md_present(
        agents_md.read_bytes().decode("utf-8", errors="replace")
    )
    checks.append(
        Check(
            name="OpenCode AGENTS.md",
            kind="soft",
            passed=has_block,
            message=(
                "AGENTS.md carries the Strata block"
                if has_block
                else "AGENTS.md has no Strata block — run 'strata register --harness opencode'"
            ),
        )
    )
    return checks


def launch_opencode(env: dict[str, str], exec_claude: Callable[[dict[str, str]], int]) -> int:
    """``strata launch``'s handoff: ``opencode --standalone`` with the Strata env.

    ``--standalone`` gives the session a private server that inherits *env* (OpenCode
    2.6.7 spawns it with ``extendEnv``); the shared background service would keep the
    environment of whichever ``opencode`` started it, and the MCP server with it.
    """
    from strata.launch import exec_binary  # noqa: PLC0415

    try:
        return exec_binary("opencode", ["--standalone"], env)
    except FileNotFoundError:
        print(
            "Cannot find 'opencode' on PATH. Install OpenCode and ensure it is on your PATH.",
            file=sys.stderr,
        )
        return 1


# ---------------------------------------------------------------------------
# Antigravity CLI (#333) — see strata.agy_config for what was verified, and where.
# ---------------------------------------------------------------------------


def agy_wired(project_root: Path) -> bool:
    """Whether this project carries register's Antigravity CLI wiring (project files only)."""
    return agy_config.wired(project_root)


def register_agy(ctx: RegisterContext) -> None:
    """Wire Antigravity CLI: ``.agents/mcp_config.json``, ``.agents/hooks.json``, ``AGENTS.md``."""
    project_root, diff_mode = ctx.project_root, ctx.diff_mode
    _act, _glyph, _rel = ctx.act, ctx.glyph, ctx.rel

    mcp_path = agy_config.mcp_config_path(project_root)
    mcp_existed = mcp_path.exists()
    mcp_data, mcp_problem = agy_config.load_json_object(mcp_path)
    mcp_status = agy_config.merge_mcp_entry(mcp_data) if mcp_data is not None else "blocked"
    if mcp_data is not None and mcp_status == "blocked":
        mcp_problem = "has an `mcpServers` value that is not an object"
    if mcp_status == "added":
        _act("merged strata into", mcp_path)
        if not diff_mode:
            mcp_path.parent.mkdir(parents=True, exist_ok=True)
            mcp_path.write_text(agy_config.dump(mcp_data), encoding="utf-8")
            if not mcp_existed:
                agy_config.record_created_file(project_root, mcp_path.name)
    elif mcp_status == "present":
        _act("skip", mcp_path, skipped=True)
        if agy_config.mcp_entry(mcp_data) != agy_config.MCP_ENTRY:
            print(
                f"    (an mcpServers.strata entry already exists in {_rel(mcp_path)} — "
                "left untouched)"
            )
    else:
        print(
            f"  {_glyph('fail')} {_rel(mcp_path)} exists but is {mcp_problem}.\n"
            "    Fix the file, or add the strata server by hand "
            f"(mcpServers.strata = {json.dumps(agy_config.MCP_ENTRY)}),\n"
            "    then re-run `strata register --harness agy`.",
            file=sys.stderr,
        )
        ctx.unreadable.append(str(_rel(mcp_path)))

    hooks_path = agy_config.hooks_config_path(project_root)
    hooks_existed = hooks_path.exists()
    hooks_data, hooks_problem = agy_config.load_json_object(hooks_path)
    hooks_status = agy_config.merge_hook_entry(hooks_data) if hooks_data is not None else "blocked"
    if hooks_status == "added":
        _act("merged Stop hook into", hooks_path)
        if not diff_mode:
            hooks_path.parent.mkdir(parents=True, exist_ok=True)
            hooks_path.write_text(agy_config.dump(hooks_data), encoding="utf-8")
            if not hooks_existed:
                agy_config.record_created_file(project_root, hooks_path.name)
    elif hooks_status == "present":
        _act("skip", hooks_path, skipped=True)
        if agy_config.hook_entry(hooks_data) != agy_config.HOOK_ENTRY:
            print(
                f"    (a {agy_config.HOOK_KEY} hook already exists in {_rel(hooks_path)} — "
                "left untouched)"
            )
    else:
        print(
            f"  {_glyph('fail')} {_rel(hooks_path)} exists but is {hooks_problem}.\n"
            "    Fix the file, then re-run `strata register --harness agy`.",
            file=sys.stderr,
        )
        ctx.unreadable.append(str(_rel(hooks_path)))

    _seed_agents_md(ctx)

    print(
        f"\n  Antigravity CLI: the strata MCP server is in {_rel(mcp_path)}; the write-back "
        f"Stop hook is in\n  {_rel(hooks_path)}. Your global ~/.gemini/ settings were not touched."
    )


def agy_next_step(step: int, single_scope: bool) -> str:
    """The line ``register`` prints last: how to open Antigravity CLI."""
    if single_scope:
        return f"  {step}. Open Antigravity CLI in this directory: agy"
    return (
        f"  {step}. Start Antigravity CLI bound to a scope: strata launch --harness agy "
        "(it runs `agy --no-server`,\n"
        "     so the binding reaches the MCP server even if a shared local server is enabled)"
    )


def unregister_agy(ctx: UnregisterContext) -> None:
    """Reverse :func:`register_agy`, only where nothing was edited."""
    project_root, dry_run = ctx.project_root, ctx.dry_run
    _ok, _left, _would = ctx.ok, ctx.left, ctx.would
    created_files = agy_config.load_created_files(project_root)

    mcp_path = agy_config.mcp_config_path(project_root)
    mcp_rel = agy_config.MCP_CONFIG_PATH.as_posix()
    if not mcp_path.exists():
        _ok(f"{mcp_rel}: nothing to do (no {mcp_rel})")
    else:
        data, problem = agy_config.load_json_object(mcp_path)
        status = agy_config.remove_mcp_entry(data) if data is not None else None
        if data is None:
            _left(f"{mcp_rel}: {problem} — left untouched (fix it, then re-run)")
        elif status == "removed":
            _ok(f"{mcp_rel}: {_would('remove', 'removed')} mcpServers.strata entry")
            if not data:
                if mcp_path.name in created_files:
                    if not dry_run:
                        mcp_path.unlink()
                        agy_config.unrecord_created_file(project_root, mcp_path.name)
                    _ok(f"{mcp_rel}: {_would('remove', 'removed')} (empty after removal)")
                else:
                    if not dry_run:
                        mcp_path.write_text(agy_config.dump(data), encoding="utf-8")
                    _ok(
                        f"{mcp_rel}: now an empty object — left in place "
                        "(register's authorship is not detectable)"
                    )
            elif not dry_run:
                mcp_path.write_text(agy_config.dump(data), encoding="utf-8")
                agy_config.unrecord_created_file(project_root, mcp_path.name)
        elif status == "edited":
            _left(
                f"{mcp_rel}: mcpServers.strata entry was edited "
                "(differs from the canonical entry) — left in place"
            )
        else:
            _ok(f"{mcp_rel}: nothing to do (no mcpServers.strata entry)")

    hooks_path = agy_config.hooks_config_path(project_root)
    hooks_rel = agy_config.HOOKS_CONFIG_PATH.as_posix()
    if not hooks_path.exists():
        _ok(f"{hooks_rel}: nothing to do (no {hooks_rel})")
    else:
        data, problem = agy_config.load_json_object(hooks_path)
        status = agy_config.remove_hook_entry(data) if data is not None else None
        if data is None:
            _left(f"{hooks_rel}: {problem} — left untouched (fix it, then re-run)")
        elif status == "removed":
            _ok(f"{hooks_rel}: {_would('remove', 'removed')} {agy_config.HOOK_KEY} Stop hook")
            if not data:
                if hooks_path.name in created_files:
                    if not dry_run:
                        hooks_path.unlink()
                        agy_config.unrecord_created_file(project_root, hooks_path.name)
                    _ok(f"{hooks_rel}: {_would('remove', 'removed')} (empty after removal)")
                else:
                    if not dry_run:
                        hooks_path.write_text(agy_config.dump(data), encoding="utf-8")
                    _ok(
                        f"{hooks_rel}: now an empty object — left in place "
                        "(register's authorship is not detectable)"
                    )
            elif not dry_run:
                hooks_path.write_text(agy_config.dump(data), encoding="utf-8")
                agy_config.unrecord_created_file(project_root, hooks_path.name)
        elif status == "edited":
            _left(
                f"{hooks_rel}: {agy_config.HOOK_KEY} Stop hook was edited "
                "(differs from the canonical entry) — left in place"
            )
        else:
            _ok(f"{hooks_rel}: nothing to do (no {agy_config.HOOK_KEY} Stop hook)")

    if not dry_run:
        _rmdir_if_empty(project_root / agy_config.AGENTS_DIR)

    _unseed_agents_md(ctx, "agy")


def agy_doctor_checks(project_root: Path) -> list:
    """``strata doctor``'s Antigravity CLI checks, for a project wired for ``agy``."""
    from strata.preflight import Check  # noqa: PLC0415

    checks = []
    mcp_path = agy_config.mcp_config_path(project_root)
    mcp_rel = agy_config.MCP_CONFIG_PATH.as_posix()
    mcp_data, mcp_problem = agy_config.load_json_object(mcp_path)
    mcp_val = agy_config.mcp_entry(mcp_data) if mcp_data is not None else None
    if mcp_data is None:
        passed, message = False, f"{mcp_rel} is {mcp_problem} — fix it, then re-run"
    elif mcp_val is None:
        passed, message = (
            False,
            f"no mcpServers.strata in {mcp_rel} — run 'strata register --harness agy'",
        )
    elif mcp_val == agy_config.MCP_ENTRY:
        passed, message = True, f"present in {mcp_rel}"
    else:
        passed, message = True, f"present in {mcp_rel} (edited by hand)"
    checks.append(
        Check(name="Antigravity CLI MCP entry", kind="hard", passed=passed, message=message)
    )

    hooks_path = agy_config.hooks_config_path(project_root)
    hooks_rel = agy_config.HOOKS_CONFIG_PATH.as_posix()
    hooks_data, hooks_problem = agy_config.load_json_object(hooks_path)
    hook_val = agy_config.hook_entry(hooks_data) if hooks_data is not None else None
    if hooks_data is None:
        hook_passed, hook_msg = False, f"{hooks_rel} is {hooks_problem} — fix it, then re-run"
    elif hook_val is None:
        hook_passed, hook_msg = (
            False,
            f"no {agy_config.HOOK_KEY} in {hooks_rel} — run 'strata register --harness agy'",
        )
    elif hook_val == agy_config.HOOK_ENTRY:
        hook_passed, hook_msg = True, f"present in {hooks_rel} and matches the shipped version"
    else:
        hook_passed, hook_msg = False, f"{hooks_rel} differs from the shipped version"
    checks.append(
        Check(name="Antigravity CLI Stop hook", kind="soft", passed=hook_passed, message=hook_msg)
    )

    agents_md = project_root / "AGENTS.md"
    has_block = agents_md.exists() and _agents_md_present(
        agents_md.read_bytes().decode("utf-8", errors="replace")
    )
    checks.append(
        Check(
            name="Antigravity CLI AGENTS.md",
            kind="soft",
            passed=has_block,
            message=(
                "AGENTS.md carries the Strata block"
                if has_block
                else "AGENTS.md has no Strata block — run 'strata register --harness agy'"
            ),
        )
    )
    return checks


def launch_agy(env: dict[str, str], exec_claude: Callable[[dict[str, str]], int]) -> int:
    """``strata launch``'s handoff: ``agy --no-server`` with the Strata env.

    ``--no-server`` runs an embedded local server that inherits *env* even if
    the user configured ``sharedServer`` in ``~/.gemini/antigravity-cli/settings.json``.
    """
    from strata.launch import exec_binary  # noqa: PLC0415

    try:
        return exec_binary("agy", ["--no-server"], env)
    except FileNotFoundError:
        print(
            "Cannot find 'agy' on PATH. Install Antigravity CLI and ensure it is on your PATH.",
            file=sys.stderr,
        )
        return 1
