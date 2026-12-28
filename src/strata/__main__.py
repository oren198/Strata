"""Entry point for ``strata`` and ``python -m strata``.

A small CLI that wraps the backend's common operations into a single
runnable. Subcommands:

* ``strata start``     — apply migrations, auto-seed fleet.yaml if absent,
                        run the FastAPI app via uvicorn.
* ``strata migrate``   — apply SQLite schema migrations.
* ``strata bootstrap`` — validate fleet.yaml and prepare the in-memory
                        FleetConfig mirror (no DB writes).
* ``strata scopes``    — terminal-friendly listing of the fleet.
* ``strata summary``   — print a scope's curated summary.
* ``strata record``    — print a scope's record (contributions + judgments).
* ``strata launch``       — validate scope, resolve skill, and exec ``claude``
                           with STRATA_AGENT_* env vars set (ADR 0003).
* ``strata export-fleet`` — read V1 fleet tables and write fleet.yaml for
                           the V1 → V1.2 upgrade path.
* ``strata doctor``       — diagnose a project's config/DB/fleet/install
                           wiring/agent binding in one offline pass.
* ``strata judge-check``  — measure the configured judge against the frozen set.

All commands — including the inspection commands (``scopes``, ``summary``,
``record``) and ``launch`` — read ``fleet.yaml`` and the record/summary
stores directly (embedded mode, ADR 0004 D1). No backend needs to be
running; ``strata start`` is required only for the Console UI.

Vocabulary throughout follows ``CONTEXT.md``.
"""

# ---------------------------------------------------------------------------
# V1 → V1.2 upgrade guard
# ---------------------------------------------------------------------------
#
# ``strata start`` auto-applies migration 0002_drop_fleet_tables.sql, which
# drops the V1 fleet tables (strata, scopes, edges) that were the V1
# operational source of truth.  A V1 operator who runs ``strata start``
# before exporting their fleet config will silently lose it.
#
# ``_v1_upgrade_guard_should_refuse`` detects this situation by issuing
# read-only SELECTs against the source DB (same discipline as fleet_export.py)
# and returns True only when all four conditions hold:
#
#   1. The DB file exists.
#   2. Migration 0002_drop_fleet_tables.sql is pending (not in _migrations, or
#      the _migrations table itself doesn't exist yet).
#   3. The three V1 fleet tables (strata, scopes, edges) are present in
#      sqlite_master.
#   4. No fleet.yaml exists at the resolved path.
#
# ``cmd_start`` calls this before ``run_migrations``.  If it returns True,
# start exits non-zero with an actionable error message.  Pass
# ``--skip-upgrade-check`` to bypass.

from __future__ import annotations

import argparse
import copy
import getpass
import json
import os
import re
import shutil
import sqlite3
import sys
import textwrap
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from strata import memory_settings as _memory_settings

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.record_store import Contribution, ContributionState, RecordStore
    from strata.scope_manager import ScopeManager
    from strata.summary_store import SummaryStore

from strata import DISTRIBUTION_NAME, __version__, install
from strata.install import (
    CONFIG_TOML as _CONFIG_TOML,
)
from strata.install import (
    GITIGNORE_BLOCK as _GITIGNORE_BLOCK,
)
from strata.install import (
    GITIGNORE_MARKER as _GITIGNORE_MARKER,
)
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
    classify_hook_drift as _classify_hook_drift,
)
from strata.install import (
    classify_skill_drift as _classify_skill_drift,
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
    remove_gitignore_block as _remove_gitignore_block,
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
from strata.launch import (
    SkillResolutionError,
    StrataRoleParseError,
    exec_claude,
    find_strata_role,
    is_interactive,
    make_session_id,
    parse_strata_role,
    prompt_scope,
    resolve_skill,
)
from strata.preflight import Check, run_launch_preflight, run_start_preflight

# Path to the bundled starter templates directory (package data, like _skills).
_TEMPLATES_DIR = Path(__file__).parent / "_templates"
_DEFAULT_TEMPLATE = _TEMPLATES_DIR / "dev-team.yaml"


def _storage_paths():
    """Resolve storage paths through the single source of truth (issue #44).

    ``.strata/config.toml`` (walk-up discovery) wins over env-var settings,
    exactly as the MCP server and the backend resolve them, so no two entry
    points can ever operate on different state.

    A pure resolver, deliberately: it is called eagerly by ``_build_parser``
    on EVERY ``main()`` invocation just to render ``--db``'s help text
    (``_db_path_default``), before any subcommand is chosen — so it must
    never have a side effect keyed to "the paths this run will actually
    use". :func:`strata.locks.configure_lock_dir` (issue #19, ADR 0012) used
    to be called here and that is exactly the bug it caused: this function
    runs against the real cwd on invocations that never touch a scope lock
    at all (``strata --help``, `pytest` collecting the CLI test module),
    silently pointing the process-global lock directory at whatever the
    caller's cwd happened to be. The actual lock-dir wiring for every CLI
    command that can take ``scope_lock`` — ``strata operator
    publish``/``supersede``/``retire``, ``strata publication bootstrap`` —
    lives in :func:`strata.stores.open_embedded_stores`, the store-init path
    those commands actually call; see its docstring.
    """
    from strata.project_config import resolve_storage_paths

    return resolve_storage_paths()


def _db_path_default() -> str:
    return _storage_paths().db_path


def _fleet_config_default() -> str:
    """Resolve the canonical fleet config path (ADR 0002 + ADR 0005 D2).

    Project config (``.strata/config.toml``) wins when present; otherwise
    ``STRATA_FLEET_CONFIG`` / the ``./fleet.yaml`` default via the same
    :class:`Settings` the backend uses, so the CLI and the running app never
    diverge on which file is canonical.
    """
    return _storage_paths().fleet_yaml_path


_UNRESOLVED_DEFAULT_HINT = "resolved from the project"


def _default_hint(resolver) -> str:
    """Render a default-value hint for argparse help text, never raising.

    ``_build_parser`` calls ``_db_path_default``/``_fleet_config_default``
    eagerly, before any subcommand is chosen, purely to render a couple of
    ``--db``/``--config`` help strings — so a failure in that resolution
    (e.g. ``Path.cwd()`` raising ``FileNotFoundError`` because the shell's
    cwd was deleted, such as a removed git worktree) must never take down
    parser construction itself. ``strata --version`` and ``strata --help``
    have to work from anywhere, even a dead cwd. On any failure here, fall
    back to a plain, non-specific hint instead of the resolved path.
    """
    try:
        return resolver()
    except Exception:
        return _UNRESOLVED_DEFAULT_HINT


def _resolve_fleet_config(explicit: str | None) -> str | None:
    """Pick the config path: explicit arg → Settings path.

    Returns ``None`` when neither resolves to an existing file — the caller
    reports "no fleet config found" rather than trying to load a path that
    doesn't exist. (There used to be a further fallback to a root-level
    ``fleet.example.yaml``; it was removed — ``src/strata/_templates/`` is
    the single starter-fleet source, issue #64.)
    """
    if explicit:
        return explicit
    settings_path = _fleet_config_default()
    if Path(settings_path).exists():
        return settings_path
    return None


_GUARD_MIGRATION = "0002_drop_fleet_tables.sql"
_V1_FLEET_TABLES = frozenset({"strata", "scopes", "edges"})


def _v1_upgrade_guard_should_refuse(
    db_path: str,
    fleet_yaml_path: str,
    *,
    skip: bool,
) -> bool:
    """Return True when ``strata start`` should refuse due to a risky V1→V1.2 upgrade.

    All DB access is read-only (SELECT only). The connection is opened, checked,
    and closed before any other action, following the same discipline as
    ``src/strata/fleet_export.py``.

    Refuse when all four conditions hold:
    1. The DB file exists (not a fresh install).
    2. Migration ``0002_drop_fleet_tables.sql`` is pending (absent from
       ``_migrations``, or the ``_migrations`` table doesn't exist yet).
    3. The three V1 fleet tables (``strata``, ``scopes``, ``edges``) are
       present in ``sqlite_master``.
    4. No ``fleet.yaml`` exists at the resolved path.

    Args:
        db_path:        Resolved path to the SQLite DB.
        fleet_yaml_path: Resolved path to fleet.yaml (from ``_fleet_config_default()``).
        skip:           When True, bypass the check and return False unconditionally.
    """
    if skip:
        return False

    # Condition 1: DB file must exist.
    if not Path(db_path).exists():
        return False

    # Condition 4: fleet.yaml must be absent.
    if Path(fleet_yaml_path).exists():
        return False

    # Open a read-only connection for conditions 2 and 3.
    conn = sqlite3.connect(db_path)
    try:
        # Condition 2: 0002_drop_fleet_tables.sql pending.
        try:
            applied = {row[0] for row in conn.execute("SELECT name FROM _migrations").fetchall()}
            migration_pending = _GUARD_MIGRATION not in applied
        except sqlite3.OperationalError:
            # _migrations table doesn't exist → migration definitely pending.
            migration_pending = True

        if not migration_pending:
            return False

        # Condition 3: All three V1 fleet tables present in sqlite_master.
        present = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type='table' AND name IN ('strata','scopes','edges')"
            ).fetchall()
        }
        if present != _V1_FLEET_TABLES:
            return False
    finally:
        conn.close()

    return True


# ---------------------------------------------------------------------------
# Console glyphs — ASCII-safe on non-UTF8 terminals (issue #66)
# ---------------------------------------------------------------------------
#
# Status output uses Unicode markers (✓ ⚠ ✗). A non-UTF8 console — e.g. a
# Windows code page such as cp1255 — cannot encode them and raises
# UnicodeEncodeError mid-print. ``_glyph`` returns the Unicode marker when the
# console can encode it and an ASCII token otherwise, so output degrades
# gracefully instead of crashing.

_GLYPHS: dict[str, tuple[str, str]] = {
    "pass": ("✓", "OK"),
    "warn": ("⚠", "!"),
    "fail": ("✗", "x"),
    "skip": ("-", "-"),
}


def _glyph(status: str) -> str:
    """Return a status marker safe for the current console encoding.

    Maps a semantic *status* (``"pass"`` / ``"warn"`` / ``"fail"``) to its
    Unicode glyph, falling back to an ASCII token when either stdout or stderr
    cannot encode it — e.g. a cp1255 Windows console (issue #66), which would
    otherwise raise UnicodeEncodeError mid-print.
    """
    unicode_glyph, ascii_fallback = _GLYPHS[status]
    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        if not encoding:
            continue
        try:
            unicode_glyph.encode(encoding)
        except (UnicodeError, LookupError):
            return ascii_fallback
    return unicode_glyph


# ---------------------------------------------------------------------------
# Preflight runner
# ---------------------------------------------------------------------------


def _run_preflight(checks: list[Check]) -> int:
    """Print structured preflight output and return non-zero on any hard failure.

    Output symbols:
      ✓  — check passed (hard or soft)
      ⚠  — soft check failed (warning; continues)
      ✗  — hard check failed (fatal; will exit 1)

    Returns 0 when all hard checks pass (soft failures are printed but
    do not affect the exit code).  Returns 1 when any hard check fails.
    """
    has_hard_failure = False
    for check in checks:
        if check.skipped:
            print(f"  {_glyph('skip')} {check.name}: {check.message}")
        elif check.passed:
            print(f"  {_glyph('pass')} {check.name}: {check.message}")
        elif check.kind == "soft":
            print(f"  {_glyph('warn')} {check.name}: {check.message}", file=sys.stderr)
        else:
            print(f"  {_glyph('fail')} {check.name}: {check.message}", file=sys.stderr)
            has_hard_failure = True
    return 1 if has_hard_failure else 0


# ---------------------------------------------------------------------------
# Subcommand implementations
# ---------------------------------------------------------------------------


def cmd_migrate(args: argparse.Namespace) -> int:
    """Apply pending SQLite migrations to the DB."""
    from strata.migrator import run_migrations

    db_path = args.db or _db_path_default()
    applied = run_migrations(db_path)
    if applied:
        print(f"Applied {len(applied)} migration(s) to {db_path}:")
        for name in applied:
            print(f"  · {name}")
    else:
        print(f"No pending migrations for {db_path}.")
    return 0


def cmd_bootstrap(args: argparse.Namespace) -> int:
    """Validate fleet.yaml and prepare the in-memory FleetConfig mirror.

    No DB writes are made.  The command validates all load-time invariants
    (the original 8 from ADR 0002, plus ADR 0004's and ADR 0008's) and
    reports success or the first error encountered.
    """
    import yaml  # noqa: PLC0415

    from strata.bootstrap import load_fleet_config
    from strata.fleet_config import FleetConfigError

    config_path = _resolve_fleet_config(args.config)
    if config_path is None:
        print(
            "No fleet config found. Pass --config <path>, set STRATA_FLEET_CONFIG, "
            "or place fleet.yaml in the current directory.",
            file=sys.stderr,
        )
        return 1
    if not Path(config_path).exists():
        print(f"Fleet config not found: {config_path}", file=sys.stderr)
        return 1

    try:
        config = load_fleet_config(config_path)
    except (FleetConfigError, yaml.YAMLError) as exc:
        kind = getattr(exc, "kind", "yaml")
        print(f"Fleet config invalid [{kind}]: {exc}", file=sys.stderr)
        return 1

    print(f"Fleet config valid: {config_path}")
    print(f"  strata: {len(config.strata)}")
    print(f"  scopes: {len(config.scopes)}")
    print(f"  edges:  {len(config.edges)}")
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    """Apply migrations, auto-seed fleet.yaml if absent, then run uvicorn."""
    from strata.migrator import run_migrations

    paths = _storage_paths()
    db_path = args.db or paths.db_path
    fleet_yaml_path = paths.fleet_yaml_path
    if paths.source == "project":
        print(f"using project config: {paths.project_root}/.strata/config.toml")
        if args.db and args.db != paths.db_path:
            print(
                f"--db {args.db} conflicts with .strata/config.toml (db = {paths.db_path}).\n"
                "The project config is the single source of truth for a registered "
                "project — edit .strata/config.toml instead of passing --db.",
                file=sys.stderr,
            )
            return 1
    else:
        if args.db:
            # The served app resolves its own paths via Settings; export the
            # override so migrations, the upgrade guard, and the app all use the
            # SAME database (previously --db was migrated but ./strata.db served).
            os.environ["STRATA_DB_PATH"] = args.db
            from strata.settings import get_settings

            get_settings.cache_clear()
        print(
            f"Note: {Path.cwd()} is not a registered Strata project — using "
            f"{db_path}, {fleet_yaml_path}, and {paths.summaries_dir} "
            "(run `strata register` in a project root to keep them under .strata/).",
            file=sys.stderr,
        )

    # [console] in config.toml: a flag can turn a setting on; nothing but editing the file turns
    # require_token off. A value that is not a boolean stops `strata start`, and only it.
    console_settings: dict[str, bool] = {}
    if paths.source == "project" and paths.project_root is not None:
        from strata.install import ConsoleSettingError
        from strata.project_config import read_console_settings

        try:
            console_settings = read_console_settings(Path(paths.project_root))
        except ConsoleSettingError as exc:
            print(
                f"{paths.project_root}/.strata/config.toml: {exc}. Fix the file, then run "
                "`strata start` again.",
                file=sys.stderr,
            )
            return 1
    require_token = bool(args.require_token or console_settings.get("require_token"))
    accept_risk = bool(args.accept_network_risk or console_settings.get("accept_network_risk"))

    # 1. Preflight — prerequisite hygiene checks before any DB or server work.
    if not args.skip_preflight:
        rc = _run_preflight(run_start_preflight(port=args.port, db_path=db_path))
        if rc != 0:
            return rc

    # 2. V1 → V1.2 upgrade guard: refuse if migration 0002 is pending but
    #    the V1 fleet tables are still present and no fleet.yaml exists.
    #    Must run before run_migrations so we catch the footgun before it fires.
    if _v1_upgrade_guard_should_refuse(
        db_path,
        fleet_yaml_path,
        skip=args.skip_upgrade_check,
    ):
        print(
            f"Detected a V1 fleet config in {db_path} and no fleet.yaml at {fleet_yaml_path}.\n"
            "Run `strata export-fleet` first to preserve it, then re-run `strata start`.\n"
            "(Pass --skip-upgrade-check to bypass this check.)",
            file=sys.stderr,
        )
        return 1

    from strata.config_report import batch_cap_notice

    notice = batch_cap_notice()
    if notice:
        print(notice)

    # 3. Migrate.
    applied = run_migrations(db_path)
    if applied:
        print(f"Applied {len(applied)} migration(s).")

    # 4. Auto-seed fleet.yaml if absent. Only for the env-driven dev flow —
    #    in a registered project (source == "project") the fleet was seeded
    #    by `strata register`; a missing file there is a broken state the
    #    user should repair, not silently paper over with the dev template.
    fleet_path = Path(fleet_yaml_path)
    if not fleet_path.exists():
        if paths.source == "project":
            print(
                f"fleet.yaml missing at {fleet_path} (listed in .strata/config.toml).\n"
                "Re-run `strata register` from the project root to re-seed it.",
                file=sys.stderr,
            )
            return 1
        if _DEFAULT_TEMPLATE.exists():
            from strata.fleet_config import create_fleet_file

            # A file that is not there yet needs no flock. Exclusive create
            # leaves an existing file alone if one appears first.
            if create_fleet_file(fleet_path, _DEFAULT_TEMPLATE.read_bytes()):
                print("seeded fleet.yaml from the default template; edit to suit")

    # 5. Serve.
    import uvicorn

    from strata.console_guard import ALLOWED_HOSTS_ENV, TOKEN_ENV, network_warning, url_host

    token: str | None = None
    if require_token:
        import secrets

        token = secrets.token_urlsafe(32)  # 256 bits, for this run only; written to no file
        os.environ[TOKEN_ENV] = token
    else:
        os.environ.pop(TOKEN_ENV, None)  # a leftover one would lock this Console with no link
    os.environ[ALLOWED_HOSTS_ENV] = json.dumps(list(args.allowed_host))
    shown_host = url_host(
        "127.0.0.1" if args.host in ("0.0.0.0", "::", "[::]") else args.host  # noqa: S104
    )
    backend_host = url_host(args.host)
    print()
    for line in network_warning(
        args.host, args.port, token_required=require_token, accept_risk=accept_risk
    ):
        print(line, file=sys.stderr)
    print(f"Strata backend → http://{backend_host}:{args.port}")
    if token is None:
        print(f"Strata Console → http://{backend_host}:{args.port}/")
    else:
        print(
            f"Strata Console (token required) → http://{shown_host}:{args.port}/ui/index.html#token={token}"
        )
        print("  Open that link; the token stays in your browser tab and is written to no file.")
    from strata.config_report import judge_lines  # noqa: PLC0415

    for line in judge_lines():
        print(line)
    print()
    uvicorn.run(
        "strata.console_server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def cmd_scopes(args: argparse.Namespace) -> int:
    """List the fleet's active scopes (embedded read — fleet.yaml, ADR 0004 D1). With ``--json``,
    what ``GET /scopes`` returns, each scope with its counts."""
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    if args.json:
        from strata import memory_settings, scope_reads  # noqa: PLC0415
        from strata.session_state import SessionStateStore, sessions_dir_for  # noqa: PLC0415
        from strata.settings import get_settings  # noqa: PLC0415

        with stores:
            report = scope_reads.scopes_report(
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
                session_store=SessionStateStore(
                    sessions_dir_for(stores.summary_store.summaries_dir)
                ),
                settings=get_settings(),
                config_path=memory_settings.project_config_path(),
            )
        print(json.dumps(report, indent=2))
        return 0

    with stores:
        fleet = stores.fleet_config
        active = fleet.active_scopes()
        active_ids = {s.id for s in active}
        active_edges = [e for e in fleet.edges if e.from_ in active_ids and e.to in active_ids]

        print(f"Strata ({len(fleet.strata)}):")
        for s in fleet.strata:
            print(f"  [{s.ordinal}] {s.id:6s}  {s.name}")
        print()
        print(f"Scopes ({len(active)}):")
        for sc in active:
            print(f"  {sc.id:12s}  stratum={sc.stratum_id:4s}  {sc.name}")
        print()
        print(f"Edges ({len(active_edges)}):")
        for e in active_edges:
            print(f"  {e.from_:12s} → {e.to:12s}  {e.kind or ''}")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    """Print a scope's curated summary as markdown (embedded read, ADR 0004 D1)."""
    from datetime import UTC, datetime

    from strata.stores import EmbeddedStoreError, open_embedded_stores
    from strata.summary_store import ScopeSummary

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        summary = stores.summary_store.read(args.scope_id)
        if summary is None:
            # Scope exists but has no summary yet — synthesize an empty one,
            # matching GET /scopes/{id}/summary (issue #59: version=0,
            # exists=False marks it as never actually written).
            summary = ScopeSummary(
                scope_id=args.scope_id,
                directives=[],
                context="",
                updated_at=datetime.now(tz=UTC).isoformat(),
                version=0,
                exists=False,
            )

        print(f"# Scope: {summary.scope_id}")
        print(f"_updated_at: {summary.updated_at}_")
        print()
        print("## Directives")
        if not summary.directives:
            print("_(none yet)_")
        for d in summary.directives:
            print()
            print(f"### [{d.id}] {d.content}")
            if d.subject:
                print(f"- subject: {d.subject}")
            # Skill is optional (issue #121): show the scope alone when absent,
            # never the literal "None".
            if d.source_skill:
                source = (
                    f"- source: scope={d.source_scope_id} · skill={d.source_skill}"
                    f" · at={d.created_at}"
                )
            else:
                source = f"- source: scope={d.source_scope_id} · at={d.created_at}"
            print(source)
        print()
        print("## Context")
        print(summary.context or "_(none yet)_")
    return 0


def _print_swept(scope_id: str, *, record_store: RecordStore) -> int:
    """``strata record <scope> --swept`` — the Console's "Correction
    withdrawals" view, printed as text: every withdrawal a correction sweep
    made in *scope_id*, newest first, plus #219 C's own unresolved/overflow
    rows, flagged."""
    from strata.publication import list_correction_withdrawals, list_unresolved_carrier_checks

    rows = list_correction_withdrawals(scope_id, record_store=record_store)
    unresolved = list_unresolved_carrier_checks(scope_id, record_store=record_store)
    print(f"Scope: {scope_id}")
    print(f"Correction withdrawals: {len(rows)} (newest first; restored/acknowledged hidden)")
    print()
    if not rows:
        print("  (none)")
    for row in rows:
        print(
            f"  · {row.act.withdraws}  [{row.method}]  withdrawn {row.act.created_at}  "
            f"readers notified: {row.reader_count}"
        )
        if row.correction is not None:
            print(f"      refuted claim: {row.correction.corrected_claim_content}")
            print(f"      correcting content: {row.correction.correcting_content}")
        print(
            f"      restore with: strata operator restore {scope_id} {row.act.withdraws} "
            f"(withdraw act {row.act.id})"
        )
    if unresolved:
        print()
        print(f"UNRESOLVED (#219 C — never classified, flagged): {len(unresolved)}")
        for check in unresolved:
            print(f"  · {check.item_id}  [{check.outcome}]  {check.created_at}")
    return 0


def _record_verdict(contribution: Contribution, state: ContributionState | None) -> str:
    """The verdict label ``strata record`` and ``strata contribution`` print for one
    contribution and its :class:`~strata.record_store.ContributionState` (or ``None``)."""
    from strata.record_store import is_engine_note

    if is_engine_note(contribution.subject):
        return "(note)"
    if state is None or state.state == "pending":
        n = state.failed_attempts if state is not None else 0
        return f"(pending — {n} failed attempt{'s' if n != 1 else ''})" if n else "(pending)"
    if state.state == "judge_failed":
        return f"(judge errored — {state.error_class})"
    if state.state == "dismissed":
        return "(dismissed: closed unjudged, not in memory)"
    return str(state.decision)


def cmd_record(args: argparse.Namespace) -> int:
    """Print one page of a scope's record (contributions + judgments) — embedded read.

    Bounded by default (issue #130), like every other door onto the record: the
    newest page, walked back with ``--before``.  The record only ever grows, so
    printing all of it was unbounded by construction.
    """
    from strata.settings import get_settings
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        if getattr(args, "swept", False):
            return _print_swept(args.scope_id, record_store=stores.record_store)

        limit = args.limit if args.limit is not None else get_settings().record_page_size
        filtered = getattr(args, "admitted_not_in_summary", False)
        only_ids = None
        if filtered:
            from strata.note_status import admitted_not_in_summary_ids

            only_ids = admitted_not_in_summary_ids(
                args.scope_id,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
            )
        try:
            page = stores.record_store.page_record(
                scope_id=args.scope_id, limit=limit, before_id=args.before, only_ids=only_ids
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1

        contributions = page.contributions
        judgments = page.judgments
        states = {s.contribution_id: s for s in page.contribution_states}

        print(f"Scope: {args.scope_id}")
        if filtered:
            print("Filter: admitted, no longer in the current summary")
        print(f"Contributions: {len(contributions)} of {page.total} (newest first)")
        print(f"Judgments:     {len(judgments)}")
        print()
        for c in contributions:
            # The states the library derives (issue #118, #196): a verdict, the
            # mechanical judge-failed marker, an engine note, or pending.
            # "judge errored" is what #118 exists for — a contribution the
            # judge tried and failed to judge must not read as one still in
            # flight. An engine note is not pending and is not re-judged.
            #
            # Failed attempts recorded before the marker existed keep the #57
            # rendering — "(pending — N failed attempts)" — because nothing
            # observed that those runs ended, and the record is not rewritten to
            # pretend otherwise.
            state = states.get(c.id)
            verdict = _record_verdict(c, state)
            print(f"  · {c.id}  [{c.proposed_classification:9s} → {verdict}]")
            contributor = c.contributor
            # Skill is optional (issue #121): render the scope alone when the
            # contribution carries no skill, never "None@scope".
            if contributor.skill:
                by = f"{contributor.skill}@{contributor.scope_id}"
            else:
                by = contributor.scope_id
            print(f"      by {by} at {contributor.ts}")
            if c.received_via:
                from strata.console_marks import received_via_mark

                print(f"      {received_via_mark(c.received_via)}")
            if c.subject:
                print(f"      subject: {c.subject}")
            if c.supersedes:
                print(f"      supersedes: {c.supersedes}")
            # ADR 0017 P5: derived at read time from `raised_from` — never a
            # stored field on this contribution itself (the plan's own words:
            # "the reporter's side shows 'raised to <issuer> as <id>'").
            raised = stores.record_store.get_raised_contribution(c.id)
            if raised is not None:
                print(f"      raised to {raised.scope_id} as {raised.id}")
            else:
                raised_evidence = stores.record_store.get_raised_operator_evidence(c.id)
                if raised_evidence is not None:
                    print(f"      raised to the operator as {raised_evidence.id}")
            # ADR 0017 P6 part 1, issue #202: this item's text was mechanically
            # found gone at a later amendment. The wording says what the test
            # actually measures, never asserts a cause: a verbatim-substring
            # test cannot tell condensation from a live judge's common case,
            # REWORDING a still-standing claim — "unexamined", never "poorly
            # standing" (the separate wording rule for state_at_drop itself).
            for drop in stores.record_store.list_condensation_drops(contribution_id=c.id):
                print(
                    f"      no longer verbatim in the summary at v{drop.summary_version} "
                    f"(condensed away or reworded) "
                    f"({drop.state_at_drop}, {drop.words_before}→{drop.words_after} words, "
                    f"budget {drop.budget})"
                )
            # Issue #219 C: a correction AGAINST this contribution (this
            # claim was found wrong, same-scope or via a drained refresh) may
            # have sent the scope's own published face through the
            # owner-judge's paraphrase check. UNRESOLVED outcomes are surfaced
            # explicitly — they are a judgment never made, not a clean verdict.
            for check in stores.record_store.list_claim_carrier_checks(corrected_claim_id=c.id):
                if check.outcome in ("unresolved_overflow", "unresolved_unreadable"):
                    print(
                        f"      claim-carrier check on published item {check.item_id}: "
                        f"{check.outcome} — see strata_rejudge or operator review"
                    )
                elif check.outcome == "kept_by_guard":
                    print(
                        f"      claim-carrier check on published item {check.item_id}: "
                        "kept_by_guard — the judge said carries, but the item states "
                        "the observed value, not the refuted one"
                    )
                else:
                    print(
                        f"      claim-carrier check on published item {check.item_id}: "
                        f"{check.outcome}"
                    )
            if state is not None and state.state == "judge_failed":
                print(f"      judge failed at {state.failed_at}: {state.error_message}")
                print("      re-judge with the strata_rejudge MCP tool")
            # Indent multi-line content.
            for line in c.content.splitlines():
                print(f"      | {line}")
            print()

        # Name the exact next command rather than leaving the reader to work
        # the cursor out — the older pages are one keystroke away, not hidden.
        if page.next_before_id is not None:
            flag = " --admitted-not-in-summary" if filtered else ""
            print(f"Older: strata record {args.scope_id}{flag} --before {page.next_before_id}")
    return 0


def cmd_contribution(args: argparse.Namespace) -> int:
    """``strata contribution <id> [--json]`` — one contribution by id, embedded read.

    The CLI door onto the by-id record read (issue #130): the contribution, its derived state,
    the verdict, the judgment attempts, ``raised_to`` (ADR 0017 P5), and for an ADMITTED note
    the four 1.25 A1 keys from :func:`strata.note_status.note_status` (``admitted_at``,
    ``in_summary``, ``dropped_at``, ``dropped_by``). ``--json`` prints the keys
    ``strata_read_contribution`` returns. Read-only, like ``strata record``.
    """
    import json
    from dataclasses import asdict

    from strata.note_status import note_status
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        record_store = stores.record_store
        entry = record_store.get_record_entry(args.contribution_id)
        if entry is None:
            print(f"Contribution not found: {args.contribution_id!r}", file=sys.stderr)
            return 1
        c = entry.contribution
        raised_to: dict | None = None
        raised = record_store.get_raised_contribution(c.id)
        if raised is not None:
            raised_to = {"scope_id": raised.scope_id, "contribution_id": raised.id}
        else:
            raised_evidence = record_store.get_raised_operator_evidence(c.id)
            if raised_evidence is not None:
                raised_to = {"operator": True, "evidence_id": raised_evidence.id}
        status = note_status(
            c.id,
            c.scope_id,
            entry.state,
            entry.judgment,
            record_store=record_store,
            summary_store=stores.summary_store,
        )

    if args.json:
        payload = {
            "contribution": asdict(c),
            "state": asdict(entry.state),
            "judgment": asdict(entry.judgment) if entry.judgment is not None else None,
            "judgment_attempts": [asdict(a) for a in entry.judgment_attempts],
            "raised_to": raised_to,
        }
        if status is not None:
            payload.update(status)
        print(json.dumps(payload, indent=2))
        return 0

    contributor = c.contributor
    # Skill is optional (issue #121): the scope alone, never "None@scope".
    by = (
        f"{contributor.skill}@{contributor.scope_id}" if contributor.skill else contributor.scope_id
    )
    print(f"Contribution: {c.id}")
    print(f"Scope:        {c.scope_id}")
    print(f"Proposed:     {c.proposed_classification}")
    print(f"Verdict:      {_record_verdict(c, entry.state)}")
    print(f"By:           {by} at {contributor.ts}")
    if c.subject:
        print(f"Subject:      {c.subject}")
    if c.supersedes:
        print(f"Supersedes:   {c.supersedes}")
    if entry.judgment is not None and entry.judgment.notes:
        print(f"Judge notes:  {entry.judgment.notes}")
    if entry.state.state == "dismissed":
        print(f"Dismissed:    {entry.state.dismissed_reason}")
    if entry.state.state == "judge_failed":
        print(f"Judge failed: {entry.state.failed_at}: {entry.state.error_message}")
    if raised_to is not None:
        if raised_to.get("operator"):
            print(f"Raised to:    the operator as {raised_to['evidence_id']}")
        else:
            print(f"Raised to:    {raised_to['scope_id']} as {raised_to['contribution_id']}")
    if status is not None:
        # 1.25 A1: from the stored lineage and drop/retirement rows, never from the text.
        in_summary = {
            True: "yes",
            False: "no",
            None: "unknown (no lineage stored for the current context)",
        }
        print(f"Admitted at:  {status['admitted_at']}")
        print(f"In summary:   {in_summary[status['in_summary']]}")
        print(f"Dropped at:   {status['dropped_at'] or '-'}")
        print(f"Dropped by:   {status['dropped_by'] or '-'}")
    print("Content:")
    for line in c.content.splitlines():
        print(f"  | {line}")
    return 0


_stats_parser: argparse.ArgumentParser | None = None


def cmd_stats_judge(args: argparse.Namespace) -> int:
    """``strata stats judge`` — tokens and cost per scope, call kind, and day.

    Cost comes only from ``STRATA_JUDGE_PRICE_TABLE``. With no price for a
    model, that row shows tokens and says so.
    """
    import json

    from strata.judge_usage import (  # noqa: PLC0415
        format_judge_usage_report,
        judge_usage_report,
    )
    from strata.project_config import resolve_storage_paths  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    since = args.since
    if since is not None and not since.strip():
        print("--since must be an ISO date or time.", file=sys.stderr)
        return 1
    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        db_path = resolve_storage_paths().db_path
    report = judge_usage_report(db_path, since=since, scope_id=args.scope)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_judge_usage_report(report))
    return 0


def cmd_stats_forgetting(args: argparse.Namespace) -> int:
    """``strata stats forgetting`` — scope retirements and candidates.

    Operator-item forgetting is left out. The report says so on its own line.
    """
    import json

    from strata.forgetting_surface import (  # noqa: PLC0415
        forgetting_metrics,
        format_forgetting_metrics,
    )
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        fleet = stores.fleet_config
        if args.scope is not None:
            if fleet.get_scope(args.scope) is None:
                print(f"Scope not found: {args.scope}", file=sys.stderr)
                return 1
            scope_ids = [args.scope]
            scope_id = args.scope
        else:
            scope_ids = [scope.id for scope in fleet.active_scopes()]
            scope_id = None
        report = forgetting_metrics(stores.record_store, scope_ids=scope_ids, scope_id=scope_id)
    if args.json:
        print(json.dumps(report))
    else:
        print(format_forgetting_metrics(report))
    return 0


def cmd_stats_memory(args: argparse.Namespace) -> int:
    """``strata stats memory`` — the memory metrics rows and the open own-directive size alerts.

    Read-only. Per-kind totals over ``--since`` days, plus the scopes whose own directives are
    above a size level right now (the alerts are visible here only, until the digest, slice 5)."""
    import json

    from strata.metrics import format_memory_report, memory_report  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        if args.scope is not None and stores.fleet_config.get_scope(args.scope) is None:
            print(f"Scope not found: {args.scope}", file=sys.stderr)
            return 1
        report = memory_report(
            stores.record_store,
            since_days=args.since,
            scope_id=args.scope,
            fleet=stores.fleet_config,
            summaries=stores.summary_store,
        )
        report["automation"] = stores.fleet_config.automation
    print(
        json.dumps(report, indent=2)
        if args.json
        else f"{format_memory_report(report)}\n\nFleet automation level: {report['automation']}"
    )
    return 0


def cmd_review_pass(args: argparse.Namespace) -> int:
    """``strata review-pass [--scope S ...] [--no-judge] [--json]`` and the operator switch
    ``enable [--every N] | disable | status`` (ADR 0020 D3).

    The pass flags and never deletes. It is always runnable, enabled or not: the switch only
    governs the counter that starts it after every Nth judgment."""
    import json

    from strata import review_pass as _rp  # noqa: PLC0415
    from strata.fingerprints import ItemTexts  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    sub_cmd = getattr(args, "review_pass_command", None)
    with stores:
        if sub_cmd in ("enable", "disable"):
            every = getattr(args, "every", None)
            if every is not None and every < 1:
                print("--every must be at least 1.", file=sys.stderr)
                return 1
            path = _memory_settings.project_config_path()
            if path is None:
                print(
                    "No .strata/config.toml found: the pass settings live there. Run this from "
                    "your project, or create .strata/config.toml first (strata init writes one "
                    "with db, fleet_yaml and summaries_dir; a file with only [review_pass] "
                    "would break the project, so none is created here).",
                    file=sys.stderr,
                )
                return 1
            _rp.set_switch(path, enabled=sub_cmd == "enable", every=every)
            _rp.record_act(stores.record_store, sub_cmd, every if sub_cmd == "enable" else None)
            print(f"Review pass {sub_cmd}d in {path}.")
            return 0
        if sub_cmd == "reports":
            texts = ItemTexts(
                record_store=stores.record_store,
                summary_store=stores.summary_store,
                fleet=stores.fleet_config,
            )
            if not _rp.dismiss_report(
                stores.record_store, args.report_id, reason=args.reason, texts=texts
            ):
                print(
                    f"No open report {args.report_id!r} (or the reason was empty).",
                    file=sys.stderr,
                )
                return 1
            print(f"Report {args.report_id} dismissed.")
            return 0
        if sub_cmd == "status":
            info = _rp.status(
                stores.record_store, config_path=_memory_settings.project_config_path()
            )
            if args.json:
                print(json.dumps(info, indent=2))
            else:
                state = "ON" if info["enabled"] else "OFF"
                print(
                    f"Review pass: {state}; every {info['every']} judgments; "
                    f"{info['judgments']} judged so far; next at judgment "
                    f"{info['next_trigger_at_judgment']}."
                )
                if info["running"]:
                    print(
                        f"  running: {info['running']['id']} since {info['running']['started_at']}"
                    )
                print(
                    f"  not raised again because you dismissed them: {info['suppressed']} "
                    f"finding(s), {(info['last_pass'] or {}).get('suppressed', 0)} in the last pass"
                )
            return 0
        judge = None if args.no_judge else _review_scope_manager()
        report = _rp.run(
            stores.record_store,
            stores.fleet_config,
            stores.summary_store,
            judge=judge,
            scopes=args.scope or None,
            trigger=args.trigger,
            pass_id=args.pass_id,
            config_path=_memory_settings.project_config_path(),
        )
    _alerts_wait()
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("pass_id") else 1
    if not report.get("pass_id"):
        print(report["error"], file=sys.stderr)
        return 1
    print(
        f"Review pass {report['pass_id']}: {len(report['findings'])} finding(s), "
        f"{report['judge_calls']} judge call(s), cost {report['cost']}."
    )
    if report["suppressed"]:
        print(f"  not raised again because you dismissed them: {report['suppressed']}")
    for f in report["findings"]:
        ids = ", ".join(f["item_ids"])
        print(f"  [{f['kind']}] {f['scope_id'] or 'fleet'}: {ids} - {f['reason']}")
    if report["skipped"]:
        print(f"  skipped (max_judge_calls): {', '.join(report['skipped'])}")
    if report["error"]:
        print(f"  error: {report['error']}", file=sys.stderr)
    return 0


def _alerts_wait() -> None:
    from strata import alerts as _alerts  # noqa: PLC0415

    _alerts.wait_for_commands()


def _read_history(args: argparse.Namespace, key: str, read) -> int:  # noqa: ANN001
    """Run one history read and print it: as JSON, or through *key*'s text form."""
    import json

    from strata import history  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            data = read(history, stores)
        except history.UnknownItem:
            print(f"No item {args.item_id!r}.", file=sys.stderr)
            return 1
        except ValueError as exc:
            print(f"Not a date: {exc}", file=sys.stderr)
            return 1
    if args.json:
        print(json.dumps(data, indent=2))
    elif key == "history":
        print(history.format_history(data))
    elif key == "removals":
        print("\n".join(history.format_removal(r) for r in data[key]) or "Nothing was removed.")
    else:
        for row in data[key]:
            since = f"{row['started_at']} ({row['source']})" if row["source"] else "not recorded"
            print(f"{row['scope_id']}  {since}")
    return 0


def cmd_removals(args: argparse.Namespace) -> int:
    """``strata removals [--scope S] [--since D] [--until D] [--json]``."""
    from strata import memory_settings  # noqa: PLC0415

    return _read_history(
        args,
        "removals",
        lambda h, s: {
            "removals": h.removals(
                s.record_store,
                args.scope,
                args.since,
                args.until,
                config_path=memory_settings.project_config_path(),
            )
        },
    )


def cmd_history(args: argparse.Namespace) -> int:
    """``strata history <id> [--json]``."""
    return _read_history(
        args,
        "history",
        lambda h, s: h.history_of(
            args.item_id, record_store=s.record_store, summary_store=s.summary_store
        ),
    )


def cmd_scope_starts(args: argparse.Namespace) -> int:
    """``strata scope-starts [--json]``."""
    return _read_history(
        args, "scopes", lambda h, s: {"scopes": h.scope_starts(s.record_store, s.fleet_config)}
    )


def _print_read(
    args: argparse.Namespace,
    read: Callable[..., dict[str, Any]],
    as_text: Callable[[dict[str, Any]], str],
) -> int:
    """Run *read* over the opened stores and print it: with ``--json`` what its route returns,
    else *as_text* of it."""
    from strata.memory_search import SearchRefused  # noqa: PLC0415
    from strata.scope_reads import UnknownDirective, UnknownScope  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            report = read(
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
            )
        except UnknownScope as exc:
            print(f"There is no scope {str(exc)!r} in the fleet.", file=sys.stderr)
            return 1
        except UnknownDirective as exc:
            print(f"There is no directive {str(exc)!r}.", file=sys.stderr)
            return 1
        except SearchRefused as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(json.dumps(report, indent=2) if args.json else as_text(report))
    return 0


def cmd_knowledge(args: argparse.Namespace) -> int:
    """``strata knowledge <scope> [--json]``: what a scope holds, grouped by subject."""
    from strata.scope_reads import format_knowledge, knowledge  # noqa: PLC0415

    return _print_read(args, partial(knowledge, args.scope), format_knowledge)


def cmd_search(args: argparse.Namespace) -> int:
    """``strata search <text> [--scope S] [--limit N] [--json]``: what matches, in memory and on
    record."""
    from strata.memory_search import format_search, search  # noqa: PLC0415

    read = partial(search, args.q, scope_id=args.scope, limit=args.limit)
    return _print_read(args, read, format_search)


def cmd_left_memory(args: argparse.Namespace) -> int:
    """``strata left-memory [--scope S] [--since D] [--until D] [--states a,b] [--limit N]
    [--before KEY] [--json]``: what left memory or never got in, and why."""
    from strata import memory_settings  # noqa: PLC0415
    from strata.left_memory import format_left_memory, left_memory  # noqa: PLC0415

    read = partial(
        left_memory,
        scope_id=args.scope,
        since=args.since,
        until=args.until,
        states=args.states,
        limit=args.limit,
        before=args.before,
        config_path=memory_settings.project_config_path(),
    )
    return _print_read(args, read, format_left_memory)


def cmd_binds(args: argparse.Namespace) -> int:
    """``strata binds <id> [--json]``: the scopes that receive a directive."""
    from strata.scope_reads import binds, format_binds  # noqa: PLC0415

    return _print_read(args, partial(binds, args.id), format_binds)


def cmd_perspective(args: argparse.Namespace) -> int:
    """``strata perspective <scope> --sizes [--json]``: how big what its agents read is (#136)."""
    from strata.perspective_view import composed_for_viewer, format_sizes, sizes  # noqa: PLC0415
    from strata.scope_reads import UnknownScope  # noqa: PLC0415

    def read(**stores: Any) -> dict[str, Any]:
        if stores["fleet"].get_scope(args.scope) is None:
            raise UnknownScope(args.scope)
        return sizes(composed_for_viewer(args.scope, **stores))

    return _print_read(args, read, partial(format_sizes, args.scope))


def cmd_attention(args: argparse.Namespace) -> int:
    """``strata attention [--scope S] [--settled] [--json]``: what needs the operator, or what the
    operator marked as handled."""
    import json

    from strata import attention, memory_settings  # noqa: PLC0415
    from strata.stores import (  # noqa: PLC0415
        EmbeddedStoreError,
        FleetFileInvalid,
        open_embedded_stores,
    )

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        if isinstance(exc, FleetFileInvalid) and not args.settled and args.scope is None:
            report = attention.fleet_file_report(exc.fault)
            print(json.dumps(report, indent=2) if args.json else attention.format_attention(report))
            return 0
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            if args.settled:
                report = attention.settled_report(
                    stores.record_store, stores.fleet_config, scope_id=args.scope
                )
            else:
                report = attention.attention_report(
                    stores.record_store,
                    stores.summary_store,
                    stores.fleet_config,
                    config_path=memory_settings.project_config_path(),
                    scope_id=args.scope,
                )
        except attention.UnknownScope:
            print(f"There is no scope {args.scope!r} in the fleet.", file=sys.stderr)
            return 1
    as_text = attention.format_settled if args.settled else attention.format_attention
    print(json.dumps(report, indent=2) if args.json else as_text(report))
    return 0


def cmd_operator_attention_settle(args: argparse.Namespace) -> int:
    """``strata operator attention settle <id> --reason TEXT``: mark an entry as handled."""
    from strata import attention, memory_settings  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            done = attention.settle(
                args.id,
                reason=args.reason,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
                fleet=stores.fleet_config,
                config_path=memory_settings.project_config_path(),
            )
        except (attention.NothingToSettle, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(f"Marked as handled ({done['id']}): {done['what']}")
    return 0


def cmd_operator_rejudge(args: argparse.Namespace) -> int:
    """``strata operator rejudge <id>``: have a note without a verdict judged again, as the MCP
    tool ``strata_rejudge`` does. A note that has its verdict keeps it, and no judge is called."""
    from strata.app import JudgeUnavailable, rejudge_contribution  # noqa: PLC0415
    from strata.settings import get_settings  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    settings = get_settings()
    if not settings.effective_judge_key:
        print(_no_key_text(settings, "a note can't be judged without one"), file=sys.stderr)
        return 1
    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        judged_before = stores.record_store.get_judgment(args.id) is not None
        try:
            outcome = rejudge_contribution(
                args.id,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
                scope_manager=_review_scope_manager(),
                summary_max_words=settings.summary_max_words,
                window_verbatim_tail=settings.window_verbatim_tail,
                recency_window_size=settings.recency_window_size,
            )
        except KeyError:
            print(f"There is no note {args.id!r} on record.", file=sys.stderr)
            return 1
        except JudgeUnavailable as exc:
            print(
                f"The judge failed again ({exc.error_class}): {exc}. The note stays pending, so "
                "run this again once the judge works.",
                file=sys.stderr,
            )
            return 1
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(f"{args.id}{' already had its verdict' if judged_before else ''}: {outcome.decision}")
    if outcome.reasoning:
        print(f"  {outcome.reasoning}")
    return 0


def cmd_digest(args: argparse.Namespace) -> int:
    """``strata digest [--since DATE] [--json]`` — one read-only report for the operator."""
    import json

    from strata import memory_settings as _ms  # noqa: PLC0415
    from strata.digest import build_digest, format_digest  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        from strata import alerts as _alerts  # noqa: PLC0415

        _alerts.evaluate_for_operator(
            stores.record_store, fleet=stores.fleet_config
        )  # a read: the time triggers, now
        _alerts.wait_for_commands()
        try:
            report = build_digest(
                stores.record_store,
                stores.fleet_config,
                stores.summary_store,
                since=args.since,
                config_path=_ms.project_config_path(),
            )
        except ValueError:
            print(f"--since must be a date, YYYY-MM-DD (got {args.since!r}).", file=sys.stderr)
            return 1
    print(json.dumps(report, indent=2) if args.json else format_digest(report))
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    """``strata skills show|edit``: a skill's text, as the operator (#300)."""
    from strata import skill_edit as se  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        fleet = stores.fleet_config
        try:
            if args.skills_command == "show":
                shown = se.read_skill(fleet, args.name)
                if not shown["editable"]:
                    print(shown["why"], file=sys.stderr)
                    return 1
                sys.stdout.write(shown["text"])
                return 0
            try:
                text = Path(args.from_file).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                print(f"{args.from_file} could not be read as text: {exc}", file=sys.stderr)
                return 1
            seen = se.preview(fleet, stores.record_store, args.name, is_new=args.new, text=text)
            result = se.save(
                fleet,
                stores.record_store,
                args.name,
                reason=args.reason,
                base_hash=seen["base_hash"],
                is_new=args.new,
                text=text,
            )
        except se.SkillRefused as exc:
            said = str(exc)
            if exc.kind == "missing":  # the page's button is this command's flag
                said = f"There is no skill named {args.name}. Add it with --new."
            print(said, file=sys.stderr)
            return 1
    print(f"Saved skill {args.name}." + ("" if result["recorded"] else " It was not recorded."))
    if result["backup"]:
        print(f"The old text is in {result['backup']}")
    print("\n".join(seen["notes"]))
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    """``strata health``: notes, judge use and sessions per day, and comparisons."""
    import json

    from strata import health_series as hs  # noqa: PLC0415
    from strata.session_state import SessionStateStore, sessions_dir_for  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        shared = {
            "scope_id": args.scope,
            "fleet": stores.fleet_config,
            "record_store": stores.record_store,
            "session_store": SessionStateStore(
                sessions_dir_for(stores.summary_store.summaries_dir)
            ),
        }
        comparing = args.compare_version is not None or args.compare_date is not None
        try:
            if comparing:
                report = hs.compare(
                    version=args.compare_version, at=args.compare_date, days=args.days, **shared
                )
            else:
                since, until = hs.default_range(args.since, args.until)
                report = hs.with_states(
                    hs.health_series(since=since, until=until, **shared), stores.summary_store
                )
        except hs.HealthRefused as exc:
            print(str(exc), file=sys.stderr)
            return 1
    if args.json:  # the bytes GET /health answers
        print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    else:
        print(hs.format_comparison(report) if comparing else hs.format_series(report))
    return 0


def cmd_stats_root(args: argparse.Namespace) -> int:
    """``strata stats`` with no subcommand — print the group's help."""
    if _stats_parser is not None:
        _stats_parser.print_help()
    return 0


#: Said with every write-back report so the rate is never read as "N% of all
#: sessions must contribute": a session with nothing worth keeping should close out.
_BAR_QUALIFIER = (
    "The write-back rate is meaningful only over sessions that learned something worth "
    "keeping; a session with nothing to keep should close out, which counts in "
    "accounted for, not in the write-back rate."
)


def _writeback_report_dict(report) -> dict:  # noqa: ANN001
    """The report as plain JSON-able data, each row carrying its rate and rate text."""

    def row(r) -> dict:  # noqa: ANN001
        return {
            **r.model_dump(),
            "rate": r.rate,
            "rate_text": r.rate_text,
            "accounted": r.accounted,
            "accounted_rate": r.accounted_rate,
            "accounted_rate_text": r.accounted_rate_text,
        }

    payload = report.model_dump()
    payload["bar_qualifier"] = _BAR_QUALIFIER
    payload["rows"] = [row(r) for r in report.rows]
    payload["overall"] = row(report.overall)
    return payload


_DURATION_RE = re.compile(r"^(\d+)([smhd]?)$")
_DURATION_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def _parse_duration(text: str) -> timedelta | None:
    """Parse ``30m`` / ``24h`` / ``2d`` / ``90s`` (a bare number is seconds), or ``None``."""
    match = _DURATION_RE.match(text.strip())
    if match is None or int(match.group(1)) == 0:
        return None
    return timedelta(seconds=int(match.group(1)) * _DURATION_UNITS[match.group(2)])


def _format_duration(seconds: int) -> str:
    """Render a whole number of seconds as the largest exact h/m/s unit (86400 -> 24h)."""
    for unit, size in (("h", 3600), ("m", 60)):
        if seconds % size == 0:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def cmd_stats_writeback(args: argparse.Namespace) -> int:
    """``strata stats writeback`` — the write-back rate, split by harness.

    Of the sessions that connected, how many made at least one
    ``strata_contribute`` call (any verdict). Counts ENDED sessions by default
    (``--include-open`` adds the rest). Raw counts sit beside every percentage;
    an empty row says "no sessions", never a rate. All aggregation lives in
    :func:`strata.session_state.compute_writeback_report`.
    """
    import json

    from strata.session_state import (
        SessionStateStore,
        compute_writeback_report,
        sessions_dir_for,
        writeback_export_rows,
    )
    from strata.settings import get_settings
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    if args.idle_window is not None:
        idle_window = _parse_duration(args.idle_window)
        if idle_window is None:
            print(
                f"--idle-window {args.idle_window!r} must look like 30m, 24h, 2d or 90s.",
                file=sys.stderr,
            )
            return 1
    else:
        idle_window = timedelta(seconds=get_settings().session_idle_window_seconds)

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    selection = {
        "since": args.since,
        "include_open": args.include_open,
        "idle_window": idle_window,
    }
    with stores:
        store = SessionStateStore(sessions_dir_for(str(stores.summary_store.summaries_dir)))
        try:
            report = compute_writeback_report(store, **selection)
            export_rows = writeback_export_rows(store, **selection) if args.export else None
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        # ADR 0017 P5, CEO add: a raised contribution is never a session's own
        # second act (see the raise's own docstrings) — computed here, printed
        # separately, never folded into any row above.
        by_issuer = stores.record_store.count_raised_by_issuer()
        operator_total = stores.record_store.count_raised_operator_evidence()

    note_out = sys.stderr if args.json else sys.stdout
    if export_rows is not None:
        with open(args.export, "w", encoding="utf-8") as fh:
            for row in export_rows:
                fh.write(json.dumps(row) + "\n")
        print(f"Exported {len(export_rows)} session outcome(s) to {args.export}", file=note_out)

    if args.json:
        print(json.dumps(_writeback_report_dict(report), indent=2))
        return 0

    window = (
        f"{report.first_session_at} to {report.last_session_at}"
        if report.first_session_at
        else "no sessions"
    )
    since = f"since {report.since}" if report.since else "no --since bound"
    idle = _format_duration(report.idle_window_seconds)
    print("Write-back rate: sessions that made at least one strata_contribute call")
    print("(any verdict — a declined contribution counts).")
    print()
    print(f"Window: {window} ({since})")
    if report.include_open:
        print("Note: this includes sessions still open — a session that has not ended yet")
        print("counts as silent until it contributes or closes out.")
    else:
        print(
            f"Counts ended sessions only (idle window {idle}: a session with no recorded "
            "end counts as ended after that long)."
        )
        print(f"{report.open_excluded} open session(s) left out; add --include-open to count them.")
    print()
    print("write-back rate = sessions with at least one strata_contribute call, out of all")
    print("sessions counted (the launch bar: at least 80 percent).")
    print("accounted for = sessions that wrote back OR closed out with a reason, out of all")
    print("sessions counted (reported alongside; it is not the bar).")
    print()
    table_rows = [*report.rows, report.overall, report.strict_on, report.strict_off]
    width = max(len(r.harness) for r in table_rows)
    print(
        f"  {'harness':{width}}  sessions  contributed  accepted  closed out  silent  "
        f"strict  {'write-back rate':<17}  accounted for"
    )

    def _pct(rate_text: str, count: int, n: int) -> str:
        return "no sessions" if not n else f"{rate_text} ({count}/{n})"

    for r in table_rows:
        rate = _pct(r.rate_text, r.contributed, r.n)
        accounted = _pct(r.accounted_rate_text, r.accounted, r.n)
        print(
            f"  {r.harness:{width}}  {r.n:<8}  {r.contributed:<11}  {r.accepted:<8}  "
            f"{r.closed_out:<10}  {r.silent:<6}  {r.strict_on}/{r.n:<4}  {rate:<17}  {accounted}"
        )
    print()
    print(
        "strict = sessions that ran with strict Stop-hook enforcement on (a silent session "
        "is reminded at its end, at most twice); 'strict off' includes sessions that never "
        "recorded a setting."
    )
    print(textwrap.fill(_BAR_QUALIFIER, width=100))
    print("publish/withdraw are sharing acts and don't count as write-back.")
    print(
        "Retention: session files are never deleted automatically (only by "
        "`strata unregister --purge-data` or by hand), so the window above is every "
        "session on disk."
    )
    if report.unreadable_files:
        print(f"Not counted: {report.unreadable_files} unreadable session file(s).")
    if report.denominator_note:
        print(f"Warning — {report.denominator_note}")

    system_raised_total = sum(by_issuer.values()) + operator_total
    if system_raised_total:
        print()
        print(
            f"System-raised (excluded above — not any session's own act): "
            f"{system_raised_total} total"
        )
        for scope_id, n in sorted(by_issuer.items()):
            print(f"  to {scope_id}: {n}")
        if operator_total:
            print(f"  to the operator: {operator_total}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Show the per-scope memory-freshness (staleness) metric — embedded read.

    Mechanical (issue #110): for each active scope, "N sessions read this scope's
    perspective since its last accepted contribution", over a recency window. A
    high count is the drift signal — memory being consumed but not updated. The
    metric never triggers or gates judgment; it only measures.
    """
    from strata.session_state import (
        DEFAULT_STALENESS_WINDOW_DAYS,
        SessionStateStore,
        compute_fleet_staleness,
        sessions_dir_for,
    )
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    window_days = getattr(args, "window_days", None) or DEFAULT_STALENESS_WINDOW_DAYS

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        summaries_dir = str(stores.summary_store.summaries_dir)
        session_store = SessionStateStore(sessions_dir_for(summaries_dir))
        active = stores.fleet_config.active_scopes()
        metrics = compute_fleet_staleness(
            [s.id for s in active],
            record_store=stores.record_store,
            session_store=session_store,
            window_days=window_days,
        )

        print(
            f"Memory freshness — staleness over a {window_days}-day window "
            f"({len(active)} scope(s)):"
        )
        print()
        if not active:
            print("  _(no active scopes)_")
            return 0
        # Column width tracks the longest scope id so the metric column lines up.
        id_width = max((len(m.scope_id) for m in metrics), default=6)
        print(f"  {'scope':{id_width}}  reads-since-contrib  last accepted contribution")
        for m in metrics:
            last = m.last_accepted_contribution_at or "(none)"
            print(f"  {m.scope_id:{id_width}}  {m.reads_since_last_contribution:<19}  {last}")
    return 0


def _mcp_entry_is_migratable(entry: object, project_root: Path) -> bool:
    """Whether *entry* is something a previous `strata register` would have
    written into `.claude/settings.json`'s legacy `mcpServers.strata`
    location — byte-exact against the canonical/historical shape
    (:data:`_MCP_ENTRY` / :data:`_MCP_ENTRY_HISTORICAL`), or this exact
    project's `--bootstrap-venv` absolute-path shape
    (:func:`_is_bootstrap_venv_shape_mcp_entry`). Anything else — a
    hand-edited entry, or a different tool's — is not.

    Shared by `cmd_register`'s legacy-entry migration and `cmd_doctor`'s
    advice so the two never give conflicting guidance about the same
    on-disk entry: register only ever moves what doctor calls migratable,
    and doctor only ever tells the user to expect an automatic move for
    entries register will actually move.
    """
    if not isinstance(entry, dict):
        return False
    if entry in (_MCP_ENTRY, *_MCP_ENTRY_HISTORICAL):
        return True
    return _is_bootstrap_venv_shape_mcp_entry(entry, project_root)


# ---------------------------------------------------------------------------
# strata doctor — diagnose a registered project's wiring (Task 2.1,
# local-launch-bar plan).
#
# Entirely offline (ADR 0004 D1): reads files, opens the SQLite DB directly,
# and inspects fleet.yaml/env vars. Never makes an HTTP request — no backend
# needs to be running. One line per check with a pass/fail glyph; every
# failure line says how to fix it. Exits 0 when every check passes, 1
# otherwise (mirrors `strata start`'s preflight, see `strata.preflight`).
# ---------------------------------------------------------------------------


def _check_strata_on_path(project_root: Path) -> Check:
    """`strata doctor` check: the ``strata`` on PATH is the install that registered."""
    import subprocess  # noqa: PLC0415

    from strata.project_config import read_install_record

    name = "strata on PATH"
    on_path = shutil.which("strata")
    if on_path is None:
        return Check(
            name=name,
            kind="hard",
            passed=False,
            message=(
                "no `strata` on PATH — the registered hooks call bare `strata`, so they "
                "will fail. Put the install that registered this project on PATH "
                "(pipx ensurepath), or re-run `strata register`."
            ),
        )
    resolved = os.path.realpath(on_path)
    try:
        out = subprocess.run(  # noqa: S603
            [resolved, "--version"], capture_output=True, text=True, timeout=10, check=False
        ).stdout.strip()
        found_version = out.split()[-1] if out else "unknown"
    except (OSError, subprocess.SubprocessError):
        found_version = "unknown"

    recorded = read_install_record(project_root)
    if recorded is None:
        return Check(
            name=name,
            kind="soft",
            passed=False,
            message=(
                f"{resolved} (version {found_version}); this project was registered before "
                "the registering install was recorded, so it cannot be compared — re-run "
                "`strata register` to record it."
            ),
        )
    recorded_path, recorded_version = recorded
    if resolved != os.path.realpath(recorded_path):
        return Check(
            name=name,
            kind="hard",
            passed=False,
            message=(
                f"`strata` on PATH is {resolved} (version {found_version}), but this project "
                f"was registered by {recorded_path} (version {recorded_version}). The registered "
                "hooks call bare `strata`, so they run the PATH one. Put the registering "
                "install first on PATH (or uninstall the other one), or re-run "
                "`strata register` with the install you want."
            ),
        )
    note = ""
    if found_version not in ("unknown", recorded_version):
        note = (
            f" (upgraded from {recorded_version} since register; re-run `strata register` "
            "to refresh the project's skills and hooks)"
        )
    return Check(
        name=name,
        kind="hard",
        passed=True,
        message=f"{resolved} (version {found_version}), the install that registered this "
        f"project{note}",
    )


def _traces_of_use(db_file: Path, summaries_dir: Path) -> list[str]:
    """Real signs that a project with no database was used before: scope summaries, session
    records, or what is left of a database (its WAL files or a copy). Editing the config or the
    fleet file, registering again, or a stray file is not a sign of use. Empty for a fresh
    project."""
    from strata.session_state import sessions_dir_for  # noqa: PLC0415

    found: list[str] = []
    if summaries_dir.is_dir() and any(f.is_file() for f in summaries_dir.rglob("*.md")):
        found.append(f"summaries in {summaries_dir}")
    sessions = sessions_dir_for(summaries_dir)
    if sessions.is_dir() and any(f.is_file() for f in sessions.iterdir()):
        found.append(f"session records in {sessions}")
    if db_file.parent.is_dir():
        left = sorted(
            e.name
            for e in db_file.parent.iterdir()
            if e.is_file() and e.name.startswith(db_file.name) and e.name != db_file.name
        )
        if left:
            found.append(f"{', '.join(left)} in {db_file.parent}")
    return found


def cmd_doctor(args: argparse.Namespace) -> int:
    """Diagnose a project's Strata wiring: config, DB, fleet, install, binding.

    Checks (independent — one broken piece never masks the others):

    1. Project config (``.strata/config.toml``) resolvable.
    2. DB reachable and migrated.
    3. ``fleet.yaml`` valid.
    4. MCP server entry present in ``.mcp.json`` (flags a legacy, unread
       ``.claude/settings.json`` copy if that's all that's present).
    5. Stop hook script present and matching the shipped version.
    6. ``hooks.Stop`` entry present in ``.claude/settings.json``.
    6b. SessionStart hook script present and matching the shipped version —
        the READ-side trigger, symmetric with check 5.
    6c. ``hooks.SessionStart`` entry present in ``.claude/settings.json`` —
        symmetric with check 6.
    6d. Claude Code ``permissions.deny`` rules for the resolved store
        (ADR 0013 D6). The seeded layout is ``/.strata/**``. A database
        elsewhere is a file rule; summaries, sessions, and ``.locks`` are
        directory rules only when Strata owns that directory. ``fleet.yaml``
        is an exact file rule when a denied directory does not already
        cover it, plus ``<file>.bak*`` for the backups beside it; the
        directory that holds the file stays open. Paths left
        open (a shared parent, a generic name Strata did not create, a
        directory above the home directory) are named in the check.
        Codex's sandbox config cannot deny a workspace path; the check says
        so instead of pretending a rule was seeded.
    7. Skills present in ``.claude/skills/``.
    8. Binding env vars (``STRATA_AGENT_SCOPE`` / ``_SKILL`` / ``_SESSION_ID``)
       set and valid against the fleet.
    9. Judge key (``JUDGE_API_KEY`` / ``ANTHROPIC_API_KEY``) resolvable —
       soft, like check 8's session-id half: never flips the exit code.
    9a. Background mode only (``strata register --no-strict``): whether a judge
        key is there for the Stop hook's background check to start — soft.
    9b. The judge in effect (model and endpoint, with why) and, when a key
        resolves, whether it answers — soft; failure prints the override lines.
    10. Refresh queue depth and oldest pending event (ADR 0014 D6, pin 4) —
        soft, purely informational: an unprocessed ``change_events`` row is
        an input change awaiting its refresh, never a judge outage.
    11. Structure emission (ADR 0014 D8) — soft. Lists every ``remove_edge``
        or ``reparent`` act for which ``unemitted_receivers`` is not ``[]``.
    12. Judge check — one informational line (meets, does not meet,
        incomplete, unmeasured, report not understood, or could not read
        the report). Soft and always passing: it never calls the judge and
        never changes the exit status.
    15. Summaries — soft. Warns of an active scope with accepted notes on record
        and no summary file; no line when there is none.
    """
    from strata.bootstrap import load_fleet_config
    from strata.fleet_config import FleetConfigError
    from strata.project_config import ProjectConfigError, resolve_storage_paths

    checks: list[Check] = []

    # -----------------------------------------------------------------------
    # 1. Project config resolvable.
    # -----------------------------------------------------------------------
    paths = None
    unregistered = False
    try:
        paths = resolve_storage_paths()
    except ProjectConfigError as exc:
        checks.append(
            Check(
                name="Project config",
                kind="hard",
                passed=False,
                message=(
                    f"{exc.message} — fix .strata/config.toml by hand, or remove it and "
                    "run 'strata register' to recreate it."
                ),
            )
        )
    else:
        if (
            paths.source == "env"
            and not Path(paths.fleet_yaml_path).exists()
            and not Path(paths.db_path).exists()
        ):
            unregistered = True
            paths = None
            checks.append(
                Check(
                    name="Project config",
                    kind="hard",
                    passed=False,
                    message=(
                        "this folder is not registered — run `strata register` "
                        "from your project root."
                    ),
                )
            )
        else:
            checks.append(
                Check(
                    name="Project config",
                    kind="hard",
                    passed=True,
                    message=f"resolved via {paths.source} ({paths.fleet_yaml_path})",
                )
            )

    skip_reason = (
        "skipped — run `strata register` first."
        if unregistered
        else "skipped — fix the project config check above first."
    )

    # -----------------------------------------------------------------------
    # 2. DB reachable and migrated. Read-only and diagnostic only — this must
    # never create or write to the DB it is inspecting. A doctor run in an
    # unregistered directory is exactly the scenario where a user wants to
    # find out what's wrong, not have ./strata.db silently materialize as a
    # side effect of asking. If the file is absent, report that and stop —
    # no connection is opened. If it exists, open it in SQLite's read-only
    # URI mode (never sqlite3.connect(path), which auto-creates) and compare
    # its applied-migrations table against the bundled migration files,
    # without applying anything.
    # -----------------------------------------------------------------------
    if paths is None:
        checks.append(
            Check(
                name="Database",
                kind="hard",
                passed=False,
                message=skip_reason,
                skipped=True,
            )
        )
    else:
        db_file = Path(paths.db_path)
        used = _traces_of_use(db_file, Path(paths.summaries_dir)) if not db_file.exists() else []
        if not db_file.exists() and used:
            checks.append(
                Check(
                    name="Database",
                    kind="hard",
                    passed=False,
                    message=(
                        f"no database at {db_file}, but this project has been used "
                        f"({', '.join(used)}): its memory may be lost. Restore the database "
                        "from a backup before you start an agent or `strata start`: either "
                        "would create an empty one."
                    ),
                )
            )
        elif not db_file.exists():
            checks.append(
                Check(
                    name="Database",
                    kind="hard",
                    passed=True,
                    message=(
                        "not created yet: it is created the first time `strata start` "
                        f"(or a memory command) runs ({db_file})."
                    ),
                )
            )
        else:
            from strata.migrator import _default_migrations_dir  # noqa: PLC0415

            conn: sqlite3.Connection | None = None
            try:
                conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
                try:
                    applied = {
                        row[0] for row in conn.execute("SELECT name FROM _migrations").fetchall()
                    }
                except sqlite3.OperationalError:
                    # No _migrations table yet — nothing has been applied.
                    applied = set()
                available = {p.name for p in _default_migrations_dir().glob("*.sql")}
                pending = sorted(available - applied)
            except sqlite3.Error as exc:
                checks.append(
                    Check(
                        name="Database",
                        kind="hard",
                        passed=False,
                        message=(
                            f"cannot open {db_file} read-only: {exc} — check it is a valid "
                            "Strata SQLite database."
                        ),
                    )
                )
            else:
                if pending:
                    checks.append(
                        Check(
                            name="Database",
                            kind="hard",
                            passed=False,
                            message=(
                                f"reachable but {len(pending)} migration(s) pending: "
                                f"{', '.join(pending)} — run 'strata migrate' or 'strata "
                                "start' to apply them."
                            ),
                        )
                    )
                else:
                    checks.append(
                        Check(
                            name="Database",
                            kind="hard",
                            passed=True,
                            message=f"reachable and migrated ({db_file})",
                        )
                    )
            finally:
                if conn is not None:
                    conn.close()

    # -----------------------------------------------------------------------
    # 3. fleet.yaml valid.
    # -----------------------------------------------------------------------
    fleet_config: FleetConfig | None = None
    if paths is None:
        checks.append(
            Check(
                name="Fleet config",
                kind="hard",
                passed=False,
                message=skip_reason,
                skipped=True,
            )
        )
    else:
        fleet_path = Path(paths.fleet_yaml_path)
        if not fleet_path.exists():
            checks.append(
                Check(
                    name="Fleet config",
                    kind="hard",
                    passed=False,
                    message=(
                        f"no fleet.yaml found at {fleet_path} — run 'strata register' to "
                        "seed one, or restore it from version control."
                    ),
                )
            )
        else:
            try:
                fleet_config = load_fleet_config(fleet_path)
            except (FleetConfigError, FileNotFoundError) as exc:
                checks.append(
                    Check(
                        name="Fleet config",
                        kind="hard",
                        passed=False,
                        message=f"invalid: {exc} — fix {fleet_path} and re-run.",
                    )
                )
            else:
                checks.append(
                    Check(
                        name="Fleet config",
                        kind="hard",
                        passed=True,
                        message=f"valid ({len(fleet_config.scopes)} scope(s))",
                    )
                )

    # -----------------------------------------------------------------------
    # Read .claude/settings.json once for checks 4 and 6.
    # -----------------------------------------------------------------------
    project_root = (
        paths.project_root if (paths is not None and paths.project_root is not None) else Path.cwd()
    )
    session_id = os.environ.get("STRATA_AGENT_SESSION_ID", "")

    if unregistered:
        for check_name in (
            "MCP server entry",
            "Stop hook",
            "Stop hook entry",
            "SessionStart hook",
            "SessionStart hook entry",
            "Store deny rules",
            "Skills",
            "Agent binding",
        ):
            checks.append(
                Check(
                    name=check_name,
                    kind="hard",
                    passed=False,
                    message=skip_reason,
                    skipped=True,
                )
            )
    else:
        settings_json = project_root / ".claude" / "settings.json"
        settings_data: dict = {}
        settings_error: str | None = None
        if settings_json.exists():
            try:
                loaded_settings_json = json.loads(settings_json.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                settings_error = f"not valid JSON ({exc})"
            else:
                # Valid JSON but not an object (e.g. `[]`, `null`, a bare string)
                # — .get()/settings lookups below assume a dict; route this
                # through the same "fix the file" message rather than crashing.
                if isinstance(loaded_settings_json, dict):
                    settings_data = loaded_settings_json
                else:
                    settings_error = (
                        f"not a JSON object (got {type(loaded_settings_json).__name__})"
                    )

        # -------------------------------------------------------------------
        # 4. MCP server entry present — checked in `.mcp.json`, the file
        # Claude Code actually reads for project-scoped MCP servers (not
        # `.claude/settings.json`, which has no `mcpServers` key in its schema).
        # -------------------------------------------------------------------
        mcp_json = project_root / ".mcp.json"
        mcp_json_data: dict = {}
        mcp_json_error: str | None = None
        if mcp_json.exists():
            try:
                loaded_mcp_json = json.loads(mcp_json.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                mcp_json_error = f"not valid JSON ({exc})"
            else:
                # Valid JSON but not an object (e.g. `[]`, `null`, a bare string)
                # — .get()/mcpServers lookups below assume a dict; route this
                # through the same "fix the file" message rather than crashing.
                if isinstance(loaded_mcp_json, dict):
                    mcp_json_data = loaded_mcp_json
                else:
                    mcp_json_error = f"not a JSON object (got {type(loaded_mcp_json).__name__})"

        legacy_mcp_servers = settings_data.get("mcpServers") if settings_error is None else None
        legacy_mcp_entry = (
            legacy_mcp_servers.get("strata") if isinstance(legacy_mcp_servers, dict) else None
        )
        legacy_mcp_entry_present = legacy_mcp_entry is not None
        # Only entries `strata register` would actually move automatically get
        # told "run register to migrate/clean it up" — a hand-edited legacy
        # entry is register's business to leave alone (see
        # `_mcp_entry_is_migratable`'s docstring), so doctor must not promise a
        # move that will never happen (MEDIUM 4, live incident: doctor's advice
        # was a dead end for exactly this case).
        legacy_mcp_entry_migratable = _mcp_entry_is_migratable(legacy_mcp_entry, project_root)

        if mcp_json_error is not None:
            checks.append(
                Check(
                    name="MCP server entry",
                    kind="hard",
                    passed=False,
                    message=(
                        f".mcp.json is {mcp_json_error} — fix the file, then "
                        "run 'strata register' to add the strata entry."
                    ),
                )
            )
        elif _mcp_server_present(mcp_json_data):
            message = "present in .mcp.json"
            if legacy_mcp_entry_present:
                # Both present — a half-migrated or re-registered-with-an-old-
                # release project (register itself sweeps this up as "stale
                # duplicate"; doctor surfaces it too rather than reporting a
                # silent clean pass).
                if legacy_mcp_entry_migratable:
                    message += (
                        "; a stale duplicate is also in .claude/settings.json mcpServers — run "
                        "'strata register' to clean it up"
                    )
                else:
                    message += (
                        "; an edited mcpServers.strata entry is also in .claude/settings.json — "
                        "harmless (Claude Code doesn't read it), but left in place — remove it "
                        "by hand if you want it gone"
                    )
            checks.append(
                Check(
                    name="MCP server entry",
                    kind="hard",
                    passed=True,
                    message=message,
                )
            )
        elif legacy_mcp_entry_present:
            if legacy_mcp_entry_migratable:
                message = (
                    "found only in .claude/settings.json mcpServers — that file is not read "
                    "by Claude Code for MCP servers; run 'strata register' to migrate it "
                    "into .mcp.json."
                )
            else:
                message = (
                    "found only in .claude/settings.json mcpServers, but it's been edited so "
                    "'strata register' will not move it automatically — left in place; remove "
                    "it by hand, then run 'strata register' to add the working entry to "
                    ".mcp.json."
                )
            checks.append(
                Check(
                    name="MCP server entry",
                    kind="hard",
                    passed=False,
                    message=message,
                )
            )
        else:
            checks.append(
                Check(
                    name="MCP server entry",
                    kind="hard",
                    passed=False,
                    message="missing from .mcp.json mcpServers — run 'strata register' to add it.",
                )
            )

        # -------------------------------------------------------------------
        # 5. Stop hook script present and matching shipped.
        # -------------------------------------------------------------------
        hook_script = project_root / ".claude" / "hooks" / _HOOK_SCRIPT_NAME
        if not hook_script.exists():
            checks.append(
                Check(
                    name="Stop hook",
                    kind="hard",
                    passed=False,
                    message="script missing — run 'strata register' to restore it.",
                )
            )
        else:
            # Three-state drift, not just matches/doesn't: a "stale" script (an
            # older shipped version the user never touched) gets pointed at
            # `strata register` to self-update it; a genuinely "edited" one
            # keeps the "restore or keep" wording, since overwriting it is a
            # real, deliberate choice for the operator to make.
            hook_status = _classify_hook_drift(hook_script)
            if hook_status == "stale":
                checks.append(
                    Check(
                        name="Stop hook",
                        kind="hard",
                        passed=False,
                        message=(
                            "script present but does not match the shipped version (an older "
                            "shipped version) — run 'strata register' to refresh it."
                        ),
                    )
                )
            elif hook_status == "edited":
                checks.append(
                    Check(
                        name="Stop hook",
                        kind="hard",
                        passed=False,
                        message=(
                            "script present but does not match the shipped version — run "
                            "'strata register' to restore it (or keep it if you edited it "
                            "intentionally)."
                        ),
                    )
                )
            else:
                note = "" if hook_status == "match" else " (shipped version unavailable to compare)"
                checks.append(
                    Check(
                        name="Stop hook",
                        kind="hard",
                        passed=True,
                        message=f"script present{note}",
                    )
                )

        # -------------------------------------------------------------------
        # 6. hooks.Stop entry present.
        # -------------------------------------------------------------------
        if settings_error is not None:
            checks.append(
                Check(
                    name="Stop hook entry",
                    kind="hard",
                    passed=False,
                    message=(
                        f".claude/settings.json is {settings_error} — fix the "
                        "file, then run 'strata register' to add the Stop hook entry."
                    ),
                )
            )
        elif _stop_hook_present(settings_data):
            checks.append(
                Check(
                    name="Stop hook entry",
                    kind="hard",
                    passed=True,
                    message="present in .claude/settings.json hooks.Stop",
                )
            )
        else:
            checks.append(
                Check(
                    name="Stop hook entry",
                    kind="hard",
                    passed=False,
                    message=(
                        "missing from .claude/settings.json hooks.Stop — run 'strata register' "
                        "to add it."
                    ),
                )
            )

        # -------------------------------------------------------------------
        # 6b. SessionStart hook script present and matching shipped — the
        # READ-side trigger, symmetric with check 5 above.
        # -------------------------------------------------------------------
        session_start_hook_script = (
            project_root / ".claude" / "hooks" / _HOOK_SCRIPT_NAME_SESSION_START
        )
        if not session_start_hook_script.exists():
            checks.append(
                Check(
                    name="SessionStart hook",
                    kind="hard",
                    passed=False,
                    message="script missing — run 'strata register' to restore it.",
                )
            )
        else:
            session_start_hook_status = _classify_hook_drift(
                session_start_hook_script, _HOOK_SCRIPT_NAME_SESSION_START
            )
            if session_start_hook_status == "stale":
                checks.append(
                    Check(
                        name="SessionStart hook",
                        kind="hard",
                        passed=False,
                        message=(
                            "script present but does not match the shipped version (an older "
                            "shipped version) — run 'strata register' to refresh it."
                        ),
                    )
                )
            elif session_start_hook_status == "edited":
                checks.append(
                    Check(
                        name="SessionStart hook",
                        kind="hard",
                        passed=False,
                        message=(
                            "script present but does not match the shipped version — run "
                            "'strata register' to restore it (or keep it if you edited it "
                            "intentionally)."
                        ),
                    )
                )
            else:
                note = (
                    ""
                    if session_start_hook_status == "match"
                    else " (shipped version unavailable to compare)"
                )
                checks.append(
                    Check(
                        name="SessionStart hook",
                        kind="hard",
                        passed=True,
                        message=f"script present{note}",
                    )
                )

        # -------------------------------------------------------------------
        # 6c. hooks.SessionStart entry present — symmetric with check 6 above.
        # -------------------------------------------------------------------
        if settings_error is not None:
            checks.append(
                Check(
                    name="SessionStart hook entry",
                    kind="hard",
                    passed=False,
                    message=(
                        f".claude/settings.json is {settings_error} — fix the "
                        "file, then run 'strata register' to add the SessionStart hook entry."
                    ),
                )
            )
        elif _session_start_hook_present(settings_data):
            checks.append(
                Check(
                    name="SessionStart hook entry",
                    kind="hard",
                    passed=True,
                    message="present in .claude/settings.json hooks.SessionStart",
                )
            )
        else:
            checks.append(
                Check(
                    name="SessionStart hook entry",
                    kind="hard",
                    passed=False,
                    message=(
                        "missing from .claude/settings.json hooks.SessionStart — run "
                        "'strata register' to add it."
                    ),
                )
            )

        # -------------------------------------------------------------------
        # 6d. Claude Code deny rules for the resolved store (ADR 0013 D6, #173).
        # The rules name whatever db / fleet / summaries config.toml resolves,
        # not a hardcoded `.strata/` when the store lives elsewhere. The Strata
        # server is a process: these rules bind the harness's tools, not the
        # server. Codex cannot express the same deny — reported here, not seeded.
        # -------------------------------------------------------------------
        store_deny = install.claude_store_deny_plan(project_root)
        store_deny_rules = store_deny.rules
        store_deny_text = ", ".join(store_deny_rules)
        store_deny_skipped = (
            " Not denied: " + "; ".join(store_deny.skipped) + "." if store_deny.skipped else ""
        )
        if settings_error is not None:
            checks.append(
                Check(
                    name="Store deny rules",
                    kind="hard",
                    passed=False,
                    message=(
                        f".claude/settings.json is {settings_error} — fix the file, then "
                        f"run 'strata register' to add the store deny rules ({store_deny_text}). "
                        f"{install.CODEX_WORKSPACE_DENY_GAP}.{store_deny_skipped}"
                    ),
                )
            )
        elif install.strata_deny_rules_present(settings_data, store_deny_rules):
            checks.append(
                Check(
                    name="Store deny rules",
                    kind="hard",
                    passed=True,
                    message=(
                        f"present in .claude/settings.json permissions.deny ({store_deny_text}). "
                        f"{install.CLAUDE_STRATA_DENY_COVERAGE}. "
                        f"{install.CODEX_WORKSPACE_DENY_GAP}.{store_deny_skipped}"
                    ),
                )
            )
        else:
            checks.append(
                Check(
                    name="Store deny rules",
                    kind="hard",
                    passed=False,
                    message=(
                        "missing from .claude/settings.json permissions.deny — run "
                        f"'strata register' to add {store_deny_text}. "
                        f"{install.CODEX_WORKSPACE_DENY_GAP}.{store_deny_skipped}"
                    ),
                )
            )

        # -------------------------------------------------------------------
        # 7. Skills present AND matching the shipped version (drift detection,
        # same three-state semantics as the Stop-hook check above: a
        # stale-but-never-edited skill (an older shipped version) points at
        # `strata register` to self-update it; a genuinely edited one keeps the
        # "compare with --diff before deciding" wording, since register never
        # overwrites it on its own. classify_skill_drift returning "unknown"
        # means the shipped reference couldn't be read, so — same conservative
        # "leave it" rule as before — that skill counts as a pass.
        # -------------------------------------------------------------------
        claude_skills_dir = project_root / ".claude" / "skills"
        missing_skills: list[str] = []
        stale_skills: list[str] = []
        mismatched_skills: list[str] = []
        for name in SKILL_NAMES:
            skill_md = claude_skills_dir / name / "Skill.md"
            if not skill_md.exists():
                missing_skills.append(name)
                continue
            skill_status = _classify_skill_drift(skill_md, name)
            if skill_status == "stale":
                stale_skills.append(name)
            elif skill_status == "edited":
                mismatched_skills.append(name)

        if missing_skills or stale_skills or mismatched_skills:
            problems = []
            if missing_skills:
                problems.append(f"missing: {', '.join(missing_skills)}")
            if stale_skills:
                problems.append(
                    f"stale (an older shipped version): {', '.join(stale_skills)} — run "
                    "'strata register' to refresh"
                )
            if mismatched_skills:
                problems.append(
                    f"stale (does not match the shipped version): {', '.join(mismatched_skills)}"
                )
            checks.append(
                Check(
                    name="Skills",
                    kind="hard",
                    passed=False,
                    message=(
                        "; ".join(problems)
                        + " — run 'strata register' to copy missing skills into "
                        ".claude/skills/, or 'strata register --diff' to see what changed in "
                        "the stale ones before deciding whether to restore them."
                    ),
                )
            )
        else:
            checks.append(
                Check(
                    name="Skills",
                    kind="hard",
                    passed=True,
                    message=f"all {len(SKILL_NAMES)} present and match the shipped version",
                )
            )

        # -------------------------------------------------------------------
        # 8. Binding env vars set and valid against the fleet.
        #
        # Single-scope auto-bind (mirrors strata.mcp.server._validate_binding):
        # an unset/empty STRATA_AGENT_SCOPE against a fleet with exactly one
        # active scope is not a failure here — it auto-binds, and the check
        # passes with a note saying so. Unset/empty against 2+ scopes (or no
        # fleet) keeps today's failure, naming the available scope IDs.
        # -------------------------------------------------------------------
        scope = os.environ.get("STRATA_AGENT_SCOPE", "")
        skill = os.environ.get("STRATA_AGENT_SKILL", "")
        binding_problems: list[str] = []
        auto_bind_note = ""

        if not scope and fleet_config is not None:
            sole = fleet_config.auto_bind_scope()
            if sole is not None:
                scope = sole.id
                auto_bind_note = f" (will auto-bind to {scope!r} — the fleet's only scope)"
                if not skill and sole.default_skill:
                    skill = sole.default_skill

        if not scope:
            available = ""
            if fleet_config is not None:
                ids = ", ".join(s.id for s in fleet_config.active_scopes())
                if ids:
                    available = f" (available: {ids})"
            binding_problems.append(f"STRATA_AGENT_SCOPE is not set{available}")

        scope_obj = None
        if fleet_config is not None and scope:
            from strata.mcp.server import _check_scope_exists

            scope_obj, exists_error = _check_scope_exists(fleet_config, scope, require_active=True)
            if exists_error is not None:
                binding_problems.append(exists_error)

        # A scope that declares no skills (no default_skill, no permitted_skills)
        # may bind skill-less — mirrors strata.mcp.server._validate_binding.
        scope_waives_skill = scope_obj is not None and not (
            scope_obj.default_skill or scope_obj.permitted_skills
        )
        if not skill and not scope_waives_skill:
            binding_problems.append("STRATA_AGENT_SKILL is not set")

        if scope_obj is not None and skill:
            permitted = scope_obj.permitted_skills or []
            if permitted and skill not in permitted:
                binding_problems.append(
                    f"skill {skill!r} is not permitted for scope {scope!r} "
                    f"(permitted: {', '.join(permitted)})"
                )

        if binding_problems:
            checks.append(
                Check(
                    name="Agent binding",
                    kind="hard",
                    passed=False,
                    message=(
                        "; ".join(binding_problems)
                        + " — export STRATA_AGENT_SCOPE / STRATA_AGENT_SKILL before launching, "
                        "matching fleet.yaml."
                    ),
                )
            )
        else:
            skill_note = f", STRATA_AGENT_SKILL={skill!r}" if skill else ""
            checks.append(
                Check(
                    name="Agent binding",
                    kind="hard",
                    passed=True,
                    message=f"STRATA_AGENT_SCOPE={scope!r} valid{skill_note}{auto_bind_note}",
                )
            )

        # A skill name the engine uses for its own writes binds, but is worth a warning (spec 03a).
        from strata.single_line import reserved_skill_warning  # noqa: PLC0415

        declared = [skill] if skill else []
        if fleet_config is not None:
            for declared_scope in fleet_config.active_scopes():
                declared += [declared_scope.default_skill] if declared_scope.default_skill else []
                declared += list(declared_scope.permitted_skills or [])
        reserved_warnings = sorted(
            {w for name in declared if (w := reserved_skill_warning(name)) is not None}
        )
        if reserved_warnings:
            checks.append(
                Check(
                    name="Reserved skill name",
                    kind="soft",
                    passed=False,
                    message=" ".join(reserved_warnings),
                )
            )

    # STRATA_AGENT_SESSION_ID should be left blank — the server and hooks derive
    # one per session automatically. Exporting it in the shell reaches the Stop
    # hook but not an MCP server that doesn't inherit shell env, splitting one
    # session in two, so warn ONLY when it IS set in the shell.
    if session_id:
        checks.append(
            Check(
                name="Agent session ID",
                kind="soft",
                passed=False,
                message=(
                    f"STRATA_AGENT_SESSION_ID={session_id!r} is set in the shell — leave it "
                    "blank; an exported id reaches the Stop hook but not the MCP server and "
                    "splits one session in two."
                ),
            )
        )
    else:
        checks.append(
            Check(
                name="Agent session ID",
                kind="soft",
                passed=True,
                message="STRATA_AGENT_SESSION_ID is unset (derived automatically per session)",
            )
        )

    # -----------------------------------------------------------------------
    # 9. Judge key resolvable. Soft — like the session-id check above: a
    # project can be fully wired and still have no judge key yet (the first
    # contribution just sits unjudged until one is set). Never flips the
    # exit code.
    # -----------------------------------------------------------------------
    # -----------------------------------------------------------------------
    # 8b. The `strata` on PATH is the install that registered this project.
    # Every registered hook calls bare `strata` (issue #207): if an older install
    # is first on PATH the hooks silently run old code. Hard failure when the
    # resolved executable is not the registering one; soft when register predates
    # the record (nothing to compare).
    # -----------------------------------------------------------------------
    if unregistered:
        checks.append(
            Check(
                name="strata on PATH",
                kind="hard",
                passed=False,
                message=skip_reason,
                skipped=True,
            )
        )
    else:
        checks.append(_check_strata_on_path(project_root))

    # -----------------------------------------------------------------------
    # 8b2. Ids that work but are outside the recommended form (ADR 0002 addendum D1). Soft.
    # -----------------------------------------------------------------------
    if fleet_config is not None:
        from strata.ids import unusual_id_warnings  # noqa: PLC0415

        id_warnings = unusual_id_warnings(fleet_config)
        if id_warnings:
            checks.append(
                Check(
                    name="Scope ids",
                    kind="soft",
                    passed=False,
                    message="\n    ".join(id_warnings),
                )
            )

    # -----------------------------------------------------------------------
    # 8c. Every active scope states its purpose (#210). Soft: a scope without a
    # description works, but the judge can only fall back to "the project's work"
    # and cannot tell what is irrelevant to it. One warning per scope (the scope's own
    # description only: an ancestor's is not inherited).
    # -----------------------------------------------------------------------
    if fleet_config is not None:
        from strata.scope_manager import (  # noqa: PLC0415
            IMPLIED_PURPOSE_MIN_WORDS,
            suggest_description,
        )
        from strata.summary_store import SummaryStore as _SummaryStore  # noqa: PLC0415

        for scope in fleet_config.active_scopes():
            # The scope's own memory only SUGGESTS a description; it is never a purpose.
            if not scope.description:
                suggestion = None
                if paths is not None:
                    try:
                        suggestion = suggest_description(
                            _SummaryStore(str(paths.summaries_dir)).read(scope.id),
                            IMPLIED_PURPOSE_MIN_WORDS,
                        )
                    except Exception:  # noqa: BLE001 — a hint must never abort doctor
                        suggestion = None
                message = (
                    "no description — the judge can't tell what's irrelevant to it; "
                    "add one in fleet.yaml (a `description:` line under the scope)."
                    if suggestion is None
                    else f"no description; your scope's memory suggests: {suggestion}"
                )
                checks.append(
                    Check(
                        name=f"Scope description ({scope.id})",
                        kind="soft",
                        passed=False,
                        message=message,
                    )
                )

    # A setting a scope overrides that is ignored, or large enough to cost something (#306).
    if fleet_config is not None:
        from strata.scope_settings import cautions, problems  # noqa: PLC0415

        for scope in fleet_config.active_scopes():
            found = problems(scope) + cautions(scope)
            if found:
                checks.append(
                    Check(
                        name=f"Scope settings ({scope.id})",
                        kind="soft",
                        passed=False,
                        message="; ".join(found),
                    )
                )

    if _judge_key_visible(project_root):
        checks.append(
            Check(
                name="Judge key",
                kind="soft",
                passed=True,
                message="resolved (JUDGE_API_KEY or ANTHROPIC_API_KEY)",
            )
        )
    else:
        from strata.settings import (  # noqa: PLC0415
            JUDGE_REASON_REFUSED,
            REFUSED_KEY_MESSAGE,
            Settings,
        )

        refused = (
            Settings(_env_file=project_root / ".env").resolved_judge.reason == JUDGE_REASON_REFUSED
        )
        checks.append(
            Check(
                name="Judge key",
                kind="soft",
                passed=False,
                message=(
                    f"{REFUSED_KEY_MESSAGE} Contributions wait unjudged until then."
                    if refused
                    else (
                        "no judge key found — add JUDGE_API_KEY=... to .env in this "
                        "project (or export it); contributions wait unjudged until "
                        "then. `strata register` offers to capture it."
                    )
                ),
            )
        )

    # 9a. Background mode only (#315): without a key the Stop hook starts no evaluator, and
    # says nothing. Same rule as the hook. Soft, and it never prints the key.
    if paths is not None and paths.source == "project":
        from strata.freshness import strict_enabled  # noqa: PLC0415

        if not strict_enabled(os.environ, project_root):
            checks.append(_check_background_key(project_root))

    # 9b. The judge that will actually be used — model and endpoint, in every
    # case — and, when a key resolves, whether it answers. Soft: never flips the
    # exit code. A stranger must never meet a bare judge error on first run.
    checks.append(_check_judge(project_root))

    # -----------------------------------------------------------------------
    # 10. Refresh queue (ADR 0014 D6, pin 4). Soft and purely informational —
    # never flips the exit code: an unprocessed change_events row is an input
    # change waiting for its refresh to run, NOT a judge outage, so it is
    # reported on its own line rather than folded into any pending/failed
    # judgment count. Read-only sqlite3 URI, exactly like check 2 — this must
    # never create the table it is reporting on.
    # -----------------------------------------------------------------------
    if paths is None:
        checks.append(
            Check(
                name="Refresh queue",
                kind="soft",
                passed=False,
                message=skip_reason,
                skipped=True,
            )
        )
    else:
        refresh_db_file = Path(paths.db_path)
        conn: sqlite3.Connection | None = None
        try:
            if not refresh_db_file.exists():
                raise sqlite3.OperationalError("no database file")
            conn = sqlite3.connect(f"file:{refresh_db_file}?mode=ro", uri=True)
            row = conn.execute(
                """
                SELECT COUNT(*), MIN(created_at)
                FROM change_events
                WHERE processed_at IS NULL
                """
            ).fetchone()
            depth, oldest_at = row[0], row[1]
            oldest_scope = None
            if depth:
                oldest_scope = conn.execute(
                    """
                    SELECT scope_id FROM change_events
                    WHERE processed_at IS NULL
                    ORDER BY created_at ASC, rowid ASC LIMIT 1
                    """
                ).fetchone()[0]
        except sqlite3.Error:
            # No database yet, unreachable, or change_events doesn't exist
            # (migration 0010 not applied) — the DB check above already
            # reports that; this check just has nothing to add rather than
            # repeating it.
            checks.append(
                Check(
                    name="Refresh queue",
                    kind="soft",
                    passed=False,
                    message="skipped — see the Database check above.",
                    skipped=True,
                )
            )
        else:
            if depth:
                checks.append(
                    Check(
                        name="Refresh queue",
                        kind="soft",
                        passed=True,
                        message=(
                            f"{depth} pending — oldest queued at {oldest_at} "
                            f"({oldest_scope}); a refresh has not yet processed it "
                            "(ADR 0014 D6 — not a judge outage)."
                        ),
                    )
                )
            else:
                checks.append(
                    Check(
                        name="Refresh queue",
                        kind="soft",
                        passed=True,
                        message="0 pending — no input change is waiting on a refresh.",
                    )
                )
        finally:
            if conn is not None:
                conn.close()

    # -----------------------------------------------------------------------
    # 11. Structure emission (ADR 0014 D8). Soft: an act with no change
    # events is waiting on emission, not a broken install. Read-only, like
    # the refresh queue — doctor never writes the events it is listing.
    # -----------------------------------------------------------------------
    checks.append(_check_structure_emission(paths))

    # 12. Judge-check measurement for this engine version and the configured
    # judge. Informational only: one line, never a failure, so it cannot
    # change this command's exit status and it never calls the judge.
    checks.append(_judge_check_status())
    from strata.config_report import batch_cap_notice

    notice = batch_cap_notice()
    if notice:
        checks.append(Check(name="Batches", kind="soft", passed=True, message=notice))

    # 13. Directives the record admitted that are missing from their summary with no retirement or
    # supersession on record (v1.22 P2). Report only: it repairs nothing and, as a passing soft
    # check, never changes this command's exit status.
    checks.append(_check_directive_integrity(paths))

    # 14. Amendment intents recovery marked suspect (a summary version ahead of the expected one).
    # only, like the line above.
    checks.append(_check_suspect_intents(paths))

    # 15. A scope whose record holds accepted notes but that has no summary file: the summaries
    # were lost, or a database was restored without them (#334).
    lost = _check_lost_summaries(paths)
    if lost is not None:
        checks.append(lost)
    if paths is not None:
        from strata.config_report import file_key_notes  # noqa: PLC0415

        notes = file_key_notes()
        if notes:
            message = "\n    ".join(notes)
            checks.append(Check(name="Config file", kind="soft", passed=True, message=message))

    return _run_preflight(checks)


def _check_suspect_intents(paths: object) -> Check:
    """One informational line: how many amendment intents recovery marked suspect. Always a
    passing soft check; it reports only and never changes doctor's exit status."""
    name = "Suspect intents"
    if paths is None or not Path(paths.db_path).exists():
        return Check(
            name=name,
            kind="soft",
            passed=False,
            message="skipped — see the checks above.",
            skipped=True,
        )
    from strata.record_store import RecordStore  # noqa: PLC0415

    store: RecordStore | None = None
    try:
        store = RecordStore(str(paths.db_path))
        suspect = store.list_amendment_intents(state="suspect")
    except Exception as exc:  # noqa: BLE001 — this line must not abort doctor
        return Check(
            name=name,
            kind="soft",
            passed=True,
            message=f"could not check ({type(exc).__name__}); nothing was changed.",
        )
    finally:
        if store is not None:
            store.close()
    if not suspect:
        return Check(name=name, kind="soft", passed=True, message="no amendment intent is suspect.")
    listed = ", ".join(f"{i.id} ({i.scope_id})" for i in suspect)
    return Check(
        name=name,
        kind="soft",
        passed=True,
        message=(
            f"{len(suspect)} amendment intents are suspect: {listed}. Each was found with the "
            "summary ahead of its expected version and was not replayed. Report only: nothing "
            "was changed, and this line does not change doctor's exit status."
        ),
    )


def _check_lost_summaries(paths: object) -> Check | None:
    """A warning naming the active scopes that have accepted notes on record and no summary file,
    else ``None``. ``None`` too with no database; when the reading fails, a line that says so."""
    if paths is None or not Path(paths.db_path).exists():
        return None
    from strata.fleet_config import FleetConfig  # noqa: PLC0415
    from strata.record_store import RecordStore  # noqa: PLC0415
    from strata.summary_store import SummaryStore  # noqa: PLC0415

    store: RecordStore | None = None
    try:
        store = RecordStore(str(paths.db_path))
        fleet = FleetConfig.load(Path(paths.fleet_yaml_path))
        summaries = SummaryStore(str(paths.summaries_dir))
        lost = [
            scope.id
            for scope in fleet.active_scopes()
            if not summaries.path_for(scope.id).exists()
            and any(state.accepted for state in store.list_contribution_states(scope_id=scope.id))
        ]
    except Exception as exc:  # noqa: BLE001 — this line must not abort doctor
        return Check(
            name="Summaries",
            kind="soft",
            passed=True,
            message=f"could not check ({type(exc).__name__}); nothing was changed.",
        )
    finally:
        if store is not None:
            store.close()
    if not lost:
        return None
    return Check(
        name="Summaries",
        kind="soft",
        passed=False,
        message=(
            f"accepted notes on record but no summary file in {paths.summaries_dir} for: "
            f"{', '.join(lost)}. What these scopes remember may be lost: restore their summaries "
            "from a backup before an agent writes to them."
        ),
    )


def _check_directive_integrity(paths: object) -> Check:
    """One informational line. Always a passing soft check; it never repairs anything."""
    name = "Directive integrity"
    if paths is None or not Path(paths.db_path).exists():
        return Check(
            name=name,
            kind="soft",
            passed=False,
            message="skipped — see the checks above.",
            skipped=True,
        )
    from strata.fleet_config import FleetConfig  # noqa: PLC0415
    from strata.integrity import missing_directives  # noqa: PLC0415
    from strata.record_store import RecordStore  # noqa: PLC0415
    from strata.summary_store import SummaryStore  # noqa: PLC0415

    store: RecordStore | None = None
    try:
        store = RecordStore(str(paths.db_path))
        fleet = FleetConfig.load(Path(paths.fleet_yaml_path))
        missing = missing_directives(
            fleet=fleet, record_store=store, summary_store=SummaryStore(str(paths.summaries_dir))
        )
    except Exception as exc:  # noqa: BLE001 — this line must not abort doctor
        return Check(
            name=name,
            kind="soft",
            passed=True,
            message=f"could not check ({type(exc).__name__}); nothing was changed.",
        )
    finally:
        if store is not None:
            store.close()
    if not missing:
        return Check(
            name=name,
            kind="soft",
            passed=True,
            message="no admitted directive is missing without a retirement or supersession.",
        )
    listed = ", ".join(f"{m.directive_id} ({m.scope_id})" for m in missing)
    return Check(
        name=name,
        kind="soft",
        passed=True,
        message=(
            f"directive missing with no retirement or supersession: {listed}. Report only: "
            "nothing was repaired, and this line does not change doctor's exit status."
        ),
    )


def _judge_check_status() -> Check:
    """One judge-check line. Always a passing soft check.

    A lookup exception names the exception class. A message that contains a
    newline is an unrecognised report, so it uses the report-not-understood
    line. Doctor's exit status is the other checks' alone.
    """
    from strata.judgecheck.report import (
        doctor_judge_check_message,
        report_not_understood_message,
    )

    try:
        message = doctor_judge_check_message()
    except Exception as exc:  # noqa: BLE001 — this line must not abort doctor
        message = f"could not read the report ({type(exc).__name__})"
    if "\n" in message or "\r" in message:
        message = report_not_understood_message()
    return Check(name="Judge check", kind="soft", passed=True, message=message)


# ---------------------------------------------------------------------------
# strata operator — the operator stratum's vanilla-Strata entry surface
# (ADR 0008 D1: "Strata must work fully locally"). Embedded reads/writes,
# same discipline as scopes/summary/record above.
# ---------------------------------------------------------------------------

# Set by _build_parser() so `strata operator` with no subcommand can print
# its own help (mirrors main()'s bare-`strata` behaviour, one level down).
_operator_parser: argparse.ArgumentParser | None = None


def cmd_operator_root(args: argparse.Namespace) -> int:
    """``strata operator`` with no subcommand — print the group's help."""
    if _operator_parser is not None:
        _operator_parser.print_help()
    return 0


def _ends_arg(args: argparse.Namespace) -> dict[str, str] | None:
    """``--until`` or ``--when`` as the engine's ``ends`` object, or ``None``."""
    until = getattr(args, "until", None)
    when = getattr(args, "when", None)
    if until is not None:
        return {"until": until}
    if when is not None:
        return {"when": when}
    return None


def _nothing_written(message: str) -> int:
    """A surface refusal that must not be followed by a write."""
    print(f"{message} Nothing was written.", file=sys.stderr)
    return 1


def _print_label_note(subject: str | None) -> None:
    """Say so when a subject was put on one line (spec 03a)."""
    from strata.single_line import collapse, note_for  # noqa: PLC0415

    if subject is not None and collapse(subject) != subject:
        print(note_for("subject"))


def cmd_operator_publish(args: argparse.Namespace) -> int:
    """``strata operator publish`` — publish a new operator memory item (ADR 0008 D1)."""
    from strata.operator import operator_publish
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        try:
            item = operator_publish(
                args.scope_id,
                args.content,
                args.subject,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summaries_dir=stores.summary_store.summaries_dir,
                ends=_ends_arg(args),
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"Published operator {item.kind} [{item.id}] attached at {args.scope_id!r}.")
        _print_label_note(args.subject)
    return 0


def cmd_operator_supersede(args: argparse.Namespace) -> int:
    """``strata operator supersede`` — routes by id prefix (ADR 0008 D1 vs. D4).

    ``op_`` ids supersede an operator-stratum item (capacity 1, not judged).
    ``c_`` ids correct a scope's own native directive in person (capacity 2,
    a judgment made by the operator). ``--until`` and ``--when`` apply only
    to an ``op_`` id; a ``c_`` id with either flag is refused before any write.
    """
    ends = _ends_arg(args)
    if ends is not None and not str(args.id).startswith("op_"):
        return _nothing_written(
            "An end condition on supersede applies only to an operator item (an op_ id)."
        )

    from strata.operator import (
        keep_replace_reason,
        operator_supersede,
        operator_supersede_item,
    )
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        item_id: str = args.id
        if item_id.startswith("op_"):
            try:
                item = operator_supersede_item(
                    args.scope_id,
                    item_id,
                    args.content,
                    args.subject,
                    fleet=stores.fleet_config,
                    record_store=stores.record_store,
                    summaries_dir=stores.summary_store.summaries_dir,
                    ends=ends,
                )
            except (KeyError, ValueError) as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(
                f"Superseded operator item {item_id} -> [{item.id}] attached at {args.scope_id!r}."
            )
            _print_label_note(args.subject)
            new_id = item.id
        elif item_id.startswith("c_"):
            try:
                new_directive = operator_supersede(
                    args.scope_id,
                    item_id,
                    args.content,
                    args.subject,
                    fleet=stores.fleet_config,
                    record_store=stores.record_store,
                    summary_store=stores.summary_store,
                )
            except (ValueError, KeyError) as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(
                f"Superseded directive {item_id} -> [{new_directive.id}] "
                f"in scope {args.scope_id!r} (operator correction)."
            )
            _print_label_note(args.subject)
            new_id = new_directive.id
        else:
            print(
                f"Unrecognized id {item_id!r} — expected an 'op_' operator item id "
                "(operator stratum) or a 'c_' directive id (scope correction).",
                file=sys.stderr,
            )
            return 1
        if not keep_replace_reason(
            stores.record_store, args.scope_id, item_id, new_id, args.reason
        ):
            print("It is replaced, but the reason could not be kept.", file=sys.stderr)
    return 0


def cmd_operator_clear_end(args: argparse.Namespace) -> int:
    """``strata operator clear-end`` — remove a directive's end condition; the rule stays."""
    from strata.operator import operator_clear_end
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        try:
            operator_clear_end(
                args.scope_id,
                args.id,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
            )
        except (ValueError, KeyError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(f"Cleared the end condition of {args.id} in scope {args.scope_id!r}; the rule stays.")
    return 0


def cmd_operator_retire(args: argparse.Namespace) -> int:
    """``strata operator retire`` — routes by id prefix (ADR 0008 D1 vs. D4).

    ``op_`` ids retire an operator-stratum item (capacity 1, not judged).
    ``c_`` ids retire a scope's own native directive in person without
    replacement (capacity 2 — appends a ``retirements`` event, never a
    fabricated contribution).
    """
    from strata.operator import operator_retire, operator_retire_item
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        item_id: str = args.id
        if item_id.startswith("op_"):
            try:
                act = operator_retire_item(
                    args.scope_id,
                    item_id,
                    fleet=stores.fleet_config,
                    record_store=stores.record_store,
                    summaries_dir=stores.summary_store.summaries_dir,
                )
            except KeyError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(f"Retired operator item {item_id} (act {act.id}) attached at {args.scope_id!r}.")
        elif item_id.startswith("c_"):
            try:
                retirement = operator_retire(
                    args.scope_id,
                    item_id,
                    args.reason,
                    fleet=stores.fleet_config,
                    record_store=stores.record_store,
                    summary_store=stores.summary_store,
                )
            except (ValueError, KeyError) as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(
                f"Retired directive {item_id} from scope {args.scope_id!r} "
                f"(retirement {retirement.id}, operator correction)."
            )
        else:
            print(
                f"Unrecognized id {item_id!r} — expected an 'op_' operator item id "
                "(operator stratum) or a 'c_' directive id (scope correction).",
                file=sys.stderr,
            )
            return 1
    return 0


def cmd_operator_restore_directive(args: argparse.Namespace) -> int:
    """``strata operator restore-directive <scope> <directive_id> --reason`` — bring a retired
    directive back under its original id and bytes. The retirement's readers are told. Not
    ``strata operator restore`` (that restores a publication)."""
    from strata.forgetting import RestoreRefused
    from strata.operator import operator_restore_directive
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        if stores.fleet_config.get_scope(args.scope_id) is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1
        try:
            done = operator_restore_directive(
                args.scope_id,
                args.directive_id,
                args.reason,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
            )
        except (RestoreRefused, ValueError, KeyError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(
            f"Restored directive {done.directive_id} to scope {args.scope_id!r} "
            f"(retirement {done.retirement_id}); its readers were told."
        )
    return 0


def cmd_operator_retire_item(args: argparse.Namespace) -> int:
    """``strata operator retire-item`` — retire an operator item, with an optional notice.

    ``--kind`` and ``--notice`` go together. One without the other is refused
    before any write. This is not ``strata operator retire``.
    """
    kind = args.kind
    notice = args.notice
    if (kind is None) != (notice is None):
        return _nothing_written("kind and notice go together: give both or neither.")

    from strata.operator import operator_retire_item
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        if stores.fleet_config.get_scope(args.scope_id) is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1
        try:
            act = operator_retire_item(
                args.scope_id,
                args.id,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summaries_dir=stores.summary_store.summaries_dir,
                kind=kind,
                notice=notice,
            )
        except (KeyError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"Retired operator item {args.id} (act {act.id}).")
    return 0


def cmd_operator_candidates(args: argparse.Namespace) -> int:
    """``strata operator candidates`` — open candidates on operator items only."""
    from strata.forgetting import operator_candidates
    from strata.forgetting_surface import present_candidate
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        if args.scope is not None and stores.fleet_config.get_scope(args.scope) is None:
            print(f"Scope not found: {args.scope}", file=sys.stderr)
            return 1
        rows = operator_candidates(stores.record_store, scope_id=args.scope)
        for row in rows:
            shown = present_candidate(row)
            print(f"{shown['id']}\t{shown['ground']}\t{shown['directive_id']}\t{shown['display']}")
    return 0


def cmd_operator_dismiss_candidate(args: argparse.Namespace) -> int:
    """``strata operator dismiss-candidate`` — snooze one operator-item candidate."""
    from strata.forgetting import dismiss_operator_candidate
    from strata.forgetting_surface import reject_dismiss_days
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        days = reject_dismiss_days(args.days)
    except ValueError as exc:
        return _nothing_written(str(exc))

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        try:
            dismiss_operator_candidate(
                args.id,
                reason=args.reason,
                days=days,
                record_store=stores.record_store,
            )
        except (KeyError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"Dismissed candidate {args.id} for {days} days.")
    return 0


def cmd_operator_dismiss_note(args: argparse.Namespace) -> int:
    """``strata operator dismiss-note`` — close a note that was never judged (#280)."""
    from strata.pending import PendingRefused, dismiss_unjudged
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        try:
            scope_id = dismiss_unjudged(
                stores.record_store,
                args.contribution_id,
                args.reason,
                by_scope=None,
                by_session=None,
            )
        except PendingRefused as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(f"Dismissed {args.contribution_id} in {scope_id}. It stays in the record, unjudged.")
    return 0


def cmd_operator_restore(args: argparse.Namespace) -> int:
    """``strata operator restore`` — restore a correction-withdrawn published
    item in person, under its original id and bytes, no judgment row."""
    from strata.publication import operator_restore
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        try:
            outcome = operator_restore(
                args.scope_id,
                args.item_id,
                args.reason,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summaries_dir=stores.summary_store.summaries_dir,
            )
        except (ValueError, KeyError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(
            f"Restored item {args.item_id} in scope {args.scope_id!r} "
            f"(act {outcome.act_id}, operator restore)."
        )
    return 0


def cmd_operator_show(args: argparse.Namespace) -> int:
    """``strata operator show`` — print operator layer(s) verbatim + the health signal.

    Without ``scope_id``: every attachment scope's operator memory plus
    fleet-wide totals. With ``scope_id``: that scope's operator layer plus
    its own item/word counts (ADR 0008 D6 — constitutional, not operational).
    """
    from strata.operator import operator_health, read_operator_layer
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        summaries_dir = stores.summary_store.summaries_dir
        health = operator_health(record_store=stores.record_store, summaries_dir=summaries_dir)

        if args.scope_id:
            scope = stores.fleet_config.get_scope(args.scope_id)
            if scope is None:
                print(f"Scope not found: {args.scope_id}", file=sys.stderr)
                return 1

            items = read_operator_layer(args.scope_id, summaries_dir=summaries_dir)
            print(f"Operator memory attached at {args.scope_id!r} ({len(items)} item(s)):")
            if not items:
                print("  _(none yet)_")
            for item in items:
                subject_part = f" — {item.subject}" if item.subject else ""
                print(f"  [{item.id}] {item.kind}{subject_part}  (at {item.created_at})")
                for line in item.content.splitlines():
                    print(f"      | {line}")
                # ADR 0017 P5: shown WITH the directive it concerns.
                unseen = [
                    e
                    for e in stores.record_store.list_operator_evidence(operator_item_id=item.id)
                    if e.seen_at is None
                ]
                if unseen:
                    print(f"      {len(unseen)} unseen evidence — see `strata operator evidence`")
            print()
            scope_health = health["per_scope"].get(args.scope_id, {"items": 0, "words": 0})
            print(f"Health: {scope_health['items']} item(s), {scope_health['words']} word(s).")
        else:
            print(
                f"Operator memory — {health['total_items']} item(s), "
                f"{health['total_words']} word(s) across "
                f"{len(health['per_scope'])} attachment scope(s):"
            )
            if not health["per_scope"]:
                print("  _(none yet)_")
            for scope_id, counts in sorted(health["per_scope"].items()):
                print(f"  {scope_id}: {counts['items']} item(s), {counts['words']} word(s)")

        print()
        print(
            f"Operator acts: {health['total_acts']} total, "
            f"{health['acts_last_N_days']} in the last {health['churn_window_days']} days."
        )
        print(
            "Doctrine (ADR 0008 D6): operator memory is constitutional, not operational — "
            "small, rare, and mostly stable."
        )
    return 0


_operator_evidence_parser: argparse.ArgumentParser | None = None


_operator_review_parser: argparse.ArgumentParser | None = None


def cmd_operator_review_root(args: argparse.Namespace) -> int:
    """``strata operator review`` with no subcommand: print the group's help."""
    if _operator_review_parser is not None:
        _operator_review_parser.print_help()
    return 0


def _format_age(seconds: float | None) -> str:
    if seconds is None:
        return "none"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes}m"
    hours, rest = divmod(minutes, 60)
    if hours < 48:
        return f"{hours}h{rest:02d}m"
    return f"{hours // 24}d"


def cmd_operator_review_list(args: argparse.Namespace) -> int:
    """``strata operator review list``: the held count and the age of the oldest (ADR 0018 D4)."""
    from strata.review import list_held
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        listing = list_held(record_store=stores.record_store, scope_id=args.scope)
    print(f"{listing.count} held, oldest {_format_age(listing.oldest_age_seconds)}")
    for item in listing.items:
        print(f"{item.id}\t{item.scope_id}\t{item.kind}\t{item.held_at}\t{item.summary}")
    return 0


def _review_scope_manager():  # noqa: ANN202
    """The judge, built only for a held-condense act (resolving one runs the verdict)."""
    from strata.scope_manager import ScopeManager
    from strata.settings import get_settings

    settings = get_settings()
    return ScopeManager(
        client=settings.build_judge_client(),
        model=settings.manager_model,
        judge_provider=settings.judge_provider,
        config_path=_memory_settings.project_config_path(),
    )


def _print_condense_outcomes(outcomes) -> None:  # noqa: ANN001
    for outcome in outcomes:
        if hasattr(outcome, "decision"):
            print(f"  verdict for {outcome.contribution_id}: {outcome.decision}")
        else:
            print(
                f"  verdict for {outcome.contribution_id}: FAILED ({outcome.error_class}); "
                "the contribution stays pending."
            )


def cmd_operator_review_show(args: argparse.Namespace) -> int:
    """``strata operator review show <id>``: a held condense's proposed text and drop list."""
    from strata.review import show_held
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            shown = show_held(args.id, record_store=stores.record_store)
        except KeyError as exc:
            print(f"Refused: {exc.args[0]}", file=sys.stderr)
            return 1
    print(
        f"{shown['id']} (condense, {shown['disposition']}) scope {shown['scope_id']}: "
        f"{shown['old_words']} -> {shown['new_words']} words. Held because: {shown['reason']}"
    )
    print(f"Waiting contributions: {', '.join(shown['contribution_ids'])}")
    print(f"Notes it dropped: {', '.join(shown['dropped_note_ids']) or 'none listed'}")
    print("Proposed context:")
    print(shown["proposed_context"])
    return 0


def cmd_operator_review_approve(args: argparse.Namespace) -> int:
    """``strata operator review approve <id>``: enact a held item, mechanically re-checked."""
    from strata.review import ReviewRefusal, approve
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            if args.id.startswith("hc_"):
                from strata.review import approve_held_condense
                from strata.settings import get_settings

                resolved = approve_held_condense(
                    args.id,
                    operator="operator",
                    fleet=stores.fleet_config,
                    record_store=stores.record_store,
                    summary_store=stores.summary_store,
                    scope_manager=_review_scope_manager(),
                    summary_max_words=get_settings().summary_max_words,
                )
                print(f"{args.id} approved (review act {resolved.act.id}); the context is written.")
                _print_condense_outcomes(resolved.outcomes)
                return 0
            act = approve(
                args.id,
                operator="operator",
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
            )
        except ReviewRefusal as exc:
            print(f"Refused: {exc}", file=sys.stderr)
            return 1
    outcome = "lapsed (nothing applied)" if act.action == "lapse" else "approved"
    print(f"{args.id} {outcome} (review act {act.id}).")
    if act.reason and "warning: " in act.reason:
        print("warning: " + act.reason.split("warning: ", 1)[1])
    return 0


def cmd_operator_review_reject(args: argparse.Namespace) -> int:
    """``strata operator review reject <id> --reason ...``: nothing enters; the reason is kept."""
    from strata.review import ReviewRefusal, reject
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        try:
            if args.id.startswith("hc_"):
                from strata.review import reject_held_condense
                from strata.settings import get_settings

                resolved = reject_held_condense(
                    args.id,
                    args.reason,
                    operator="operator",
                    fleet=stores.fleet_config,
                    record_store=stores.record_store,
                    summary_store=stores.summary_store,
                    scope_manager=_review_scope_manager(),
                    summary_max_words=get_settings().summary_max_words,
                )
                print(f"{args.id} retried (review act {resolved.act.id}); a fresh attempt ran.")
                _print_condense_outcomes(resolved.outcomes)
                return 0
            act = reject(
                args.id,
                args.reason,
                operator="operator",
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
            )
        except (ReviewRefusal, ValueError) as exc:
            print(f"Refused: {exc}", file=sys.stderr)
            return 1
    print(f"{args.id} rejected (review act {act.id}).")
    return 0


def cmd_operator_alerts(args: argparse.Namespace) -> int:
    """``strata operator alerts [--all] [--json]`` and ``... ack <id> --reason TEXT``.

    The pull side of the alerts (ADR 0020 D10). Reading evaluates the time triggers first, whatever
    the rate limit. Newest first; ``--all`` adds closed and acknowledged ones."""
    import json

    from strata import alerts as _alerts  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        if getattr(args, "alerts_command", None) == "ack":
            try:
                done = _alerts.ack(stores.record_store, args.alert_id, reason=args.reason)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(f"Acknowledged {done['id']} ({done['trigger']}): {done['ack_reason']}")
            return 0
        _alerts.evaluate_for_operator(stores.record_store, fleet=stores.fleet_config)
        _alerts.wait_for_commands()
        rows = _alerts.list_alerts(stores.record_store, include_closed=args.all)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("(no open alerts)")
        return 0
    for row in rows:
        print(
            f"{row['id']}  {row['state']}  {row['trigger']}  {row['scope_id'] or 'fleet'}  "
            f"x{row['count']}  first {row['first_seen']}  last {row['last_seen']}\n"
            f"    {row['text']}"
        )
    return 0


def cmd_operator_pending(args: argparse.Namespace) -> int:
    """``strata operator pending [--scope ID] [--json]`` — the pending items that escalated.

    Read-only. An item escalates when it stays open past ``pending_escalate_sessions`` distinct
    sessions shown it or ``pending_escalate_days`` days, whichever comes first (slice 3). The
    operator digest that will carry these arrives in slice 5; until then this is the surface."""
    import json

    from strata.pending import operator_pending  # noqa: PLC0415
    from strata.stores import EmbeddedStoreError, open_embedded_stores  # noqa: PLC0415

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    with stores:
        if args.scope is not None and stores.fleet_config.get_scope(args.scope) is None:
            print(f"Scope not found: {args.scope}", file=sys.stderr)
            return 1
        rows = operator_pending(stores.record_store, scope_id=args.scope)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("(no escalated pending items)")
        return 0
    for row in rows:
        print(
            f"{row['scope_id']}  {row['item_id']}  {row['kind']}  escalated {row['escalated_at']} "
            f"(by {row['reason']})  since {row['since']}"
        )
        if row.get("text"):
            print(f"    {row['text']}")
    return 0


def cmd_operator_evidence_root(args: argparse.Namespace) -> int:
    """``strata operator evidence`` with no subcommand — print the group's help."""
    if _operator_evidence_parser is not None:
        _operator_evidence_parser.print_help()
    return 0


def cmd_operator_evidence(args: argparse.Namespace) -> int:
    """``strata operator evidence list [scope_id]`` — list unseen operator_evidence rows.

    ADR 0017 P5: a `failed` outcome against an operator directive raises as an
    UNJUDGED evidence row, shown WITH the directive it concerns — never in a
    separate list divorced from context. Unseen by default (``--all`` for the
    full history); ``--scope`` narrows to one attachment scope's directives.
    """
    from strata.operator import read_operator_layer
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        summaries_dir = stores.summary_store.summaries_dir
        evidence_rows = stores.record_store.list_operator_evidence(unseen_only=not args.all)
        if args.scope_id:
            item_ids = {
                item.id for item in read_operator_layer(args.scope_id, summaries_dir=summaries_dir)
            }
            evidence_rows = [e for e in evidence_rows if e.operator_item_id in item_ids]

        if not evidence_rows:
            print("(no unseen evidence)" if not args.all else "(no evidence)")
            return 0

        # Grouped by directive, per the spec: "shown WITH the directive it concerns".
        by_item: dict[str, list] = {}
        for e in evidence_rows:
            by_item.setdefault(e.operator_item_id, []).append(e)

        directives_by_id: dict[str, object] = {}
        scopes = [args.scope_id] if args.scope_id else [s.id for s in stores.fleet_config.scopes]
        for scope_id in scopes:
            for item in read_operator_layer(scope_id, summaries_dir=summaries_dir):
                directives_by_id[item.id] = item

        for item_id, rows in by_item.items():
            directive = directives_by_id.get(item_id)
            if directive is not None:
                subject_part = f" — {directive.subject}" if directive.subject else ""
                print(f"[{item_id}]{subject_part}")
                for line in directive.content.splitlines():
                    print(f"    | {line}")
            else:
                print(f"[{item_id}] (directive no longer live)")
            for e in rows:
                seen_part = f"seen {e.seen_at}" if e.seen_at else "UNSEEN"
                print(f"  - {e.id}  ({seen_part}, from {e.reporter_scope_id}, {e.created_at})")
                for line in e.content.splitlines():
                    print(f"      | {line}")
            print()
    return 0


def cmd_operator_evidence_seen(args: argparse.Namespace) -> int:
    """``strata operator evidence seen <evidence_id>`` — mark evidence seen.

    An explicit operator act (ADR 0017 P5): ``seen_at`` is set only by this
    call, never by ``strata operator evidence``'s own read.
    """
    from datetime import UTC, datetime

    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        rows = stores.record_store.list_operator_evidence()
        if not any(e.id == args.evidence_id for e in rows):
            print(f"Evidence not found: {args.evidence_id}", file=sys.stderr)
            return 1
        stores.record_store.mark_operator_evidence_seen(
            args.evidence_id, seen_at=datetime.now(UTC).isoformat()
        )
        print(f"Marked seen: {args.evidence_id}")
    return 0


# ---------------------------------------------------------------------------
# strata publication — ADR 0007's local entry surface: show a scope's (or
# every scope's) publication artifact verbatim, or bootstrap a scope's
# initial publication (ADR 0007 D4). Embedded reads/writes, same discipline
# as the operator group above.
# ---------------------------------------------------------------------------

# Set by _build_parser() so `strata publication` with no subcommand can print
# its own help (mirrors the operator group's pattern).
_publication_parser: argparse.ArgumentParser | None = None


def cmd_publication_root(args: argparse.Namespace) -> int:
    """``strata publication`` with no subcommand — print the group's help."""
    if _publication_parser is not None:
        _publication_parser.print_help()
    return 0


def cmd_publication_show(args: argparse.Namespace) -> int:
    """``strata publication show [scope_id]`` — print publication artifact(s) verbatim.

    Without ``scope_id``: every scope that has published anything. With
    ``scope_id``: that scope's artifact (or a "published nothing yet"
    message when it has no publication file).
    """
    from strata.publication import list_scopes_with_publications, read_publication_text
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        summaries_dir = str(stores.summary_store.summaries_dir)

        if args.scope_id:
            scope = stores.fleet_config.get_scope(args.scope_id)
            if scope is None:
                print(f"Scope not found: {args.scope_id}", file=sys.stderr)
                return 1
            text = read_publication_text(args.scope_id, summaries_dir=summaries_dir)
            if text is None:
                print(f"Scope {args.scope_id!r} has published nothing yet.")
            else:
                print(text, end="" if text.endswith("\n") else "\n")
            return 0

        scope_ids = list_scopes_with_publications(summaries_dir)
        if not scope_ids:
            print("No scope has published anything yet.")
            return 0
        for sid in scope_ids:
            text = read_publication_text(sid, summaries_dir=summaries_dir) or ""
            print(f"=== {sid} ===")
            print(text, end="" if text.endswith("\n") else "\n")
            print()
    return 0


def cmd_publication_bootstrap(args: argparse.Namespace) -> int:
    """``strata publication bootstrap <scope_id>`` — bootstrap an initial publication (ADR 0007 D4).

    A one-shot, operator-initiated migration step: the scope-manager
    proposes an initial publication distilled from the scope's CURRENT
    summary, judged through the normal publication path. Requires
    ``JUDGE_API_KEY`` (or the deprecated ``ANTHROPIC_API_KEY`` /
    ``STRATA_ANTHROPIC_API_KEY`` names) — this is an LLM judgment, not a
    mechanical copy.
    """
    from strata.publication import bootstrap_publication
    from strata.scope_manager import ScopeManager
    from strata.settings import get_settings
    from strata.stores import EmbeddedStoreError, open_embedded_stores

    try:
        stores = open_embedded_stores()
    except EmbeddedStoreError as exc:
        print(exc.message, file=sys.stderr)
        return 1

    with stores:
        scope = stores.fleet_config.get_scope(args.scope_id)
        if scope is None:
            print(f"Scope not found: {args.scope_id}", file=sys.stderr)
            return 1

        settings = get_settings()
        manager = ScopeManager(
            client=settings.build_judge_client(),
            model=settings.manager_model,
            judge_provider=settings.judge_provider,
            config_path=_memory_settings.project_config_path(),
        )

        try:
            outcome = bootstrap_publication(
                args.scope_id,
                fleet=stores.fleet_config,
                record_store=stores.record_store,
                summary_store=stores.summary_store,
                scope_manager=manager,
                publication_max_words=settings.publication_max_words,
            )
        except (ValueError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr)
            return 1

        if outcome.decision == "decline" or not outcome.items:
            print(
                f"Scope-manager declined to bootstrap a publication for {args.scope_id!r}: "
                f"{outcome.reasoning}"
            )
            return 0

        print(
            f"Bootstrapped {len(outcome.items)} published item(s) for {args.scope_id!r}: "
            f"{outcome.reasoning}"
        )
        for item in outcome.items:
            print(f"  [{item.id}] {item.kind} anchors={item.anchors}")
    return 0


def cmd_export_fleet(args: argparse.Namespace) -> int:
    """Read V1 fleet tables and write fleet.yaml for V1.2.

    Reads ``strata``, ``scopes``, and ``edges`` from the V1 DB without running
    migrations, converts to the V1.2 schema, and writes a ``fleet.yaml`` that
    round-trips through :class:`FleetConfig.load`.
    """
    from strata.fleet_config import FleetConfigError, FleetFileLockUnavailable
    from strata.fleet_export import ExportResult, TablesAbsentError, export_fleet

    db_path = args.db or _db_path_default()
    out_path_str = args.out or _fleet_config_default()
    out_path = Path(out_path_str)

    try:
        result: ExportResult = export_fleet(db_path, out_path, force=args.force)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except TablesAbsentError:
        print(
            f"No V1 fleet tables found in {db_path} — nothing to export "
            "(already migrated to V1.2?)",
            file=sys.stderr,
        )
        return 1
    except FileExistsError:
        print(
            f"{out_path} already exists. Pass --force to overwrite, or choose a "
            "different path with --out.",
            file=sys.stderr,
        )
        return 1
    except FleetFileLockUnavailable as exc:
        # Subclass of FleetConfigError. Print the lock refusal itself, not
        # the validation wrapper, and never a traceback.
        print(exc.message, file=sys.stderr)
        return 1
    except FleetConfigError as exc:
        print(
            f"Exported data failed validation [{exc.kind}]: {exc.message}",
            file=sys.stderr,
        )
        return 1

    print(
        f"Exported {result.strata_count} strata, {result.scopes_count} scopes, "
        f"{result.edges_count} edges → {result.out_path}"
    )
    print("Now run `strata start` to apply migration 0002 and load the exported config.")
    return 0


def _refresh_scope(
    scope_id: str,
    *,
    fleet_config: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    manager: ScopeManager,
    summary_max_words: int,
    window_verbatim_tail: int | None = None,
    recency_window_size: int | None = None,
) -> None:
    """Refresh one scope by draining it — the same call the MCP read makes.

    ONE mechanism (ADR 0014 implementation pin 6): the refresh is
    :func:`strata.app.drain_scope`, and it is the input-change drain (ADR 0014
    D6). The mechanical parent-directive splice that used to run alongside it
    is gone with ADR 0015 D1 — a directive lives in its owner's summary and a
    descendant assembles it on read — and so is the version-comparison
    staleness detection this function once carried, which said only "the
    parent moved", a proxy for what the change events now say outright.

    What is left here is the CLI's share: resolving the scope, and reporting.

    Ancestors are NOT walked here — :func:`_run_manager_refresh` and
    :func:`cmd_refresh` do the root-first walk, so this refreshes exactly the
    scope it was given.

    Raises:
        DrainFailed: the refresh's judge call failed. Reported here, re-raised
            for the caller to decide: a launch swallows it, the operator's
            ``strata refresh`` reports a non-zero exit.
    """
    from strata.app import DrainFailed, drain_scope
    from strata.record_store import RECENCY_WINDOW_SIZE
    from strata.scope_manager import WINDOW_VERBATIM_TAIL

    # The engine defaults when the caller has no settings in hand (ADR 0011 D2).
    # Resolved here rather than in the signature: scope_manager owns the
    # verbatim-tail constant, and importing it eagerly would pull the Anthropic
    # SDK into every CLI start.
    if window_verbatim_tail is None:
        window_verbatim_tail = WINDOW_VERBATIM_TAIL
    if recency_window_size is None:
        recency_window_size = RECENCY_WINDOW_SIZE

    if fleet_config.get_scope(scope_id) is None:
        print(
            f"  [refresh] scope {scope_id!r} not found in fleet config — skipping",
            file=sys.stderr,
        )
        return

    from strata.safe_paths import ScopeFileConflict, ensure_scope_files_free  # noqa: PLC0415

    try:
        ensure_scope_files_free(fleet_config, scope_id, summary_store.summaries_dir, ("summary",))
    except ScopeFileConflict as exc:
        print(f"  [refresh] {scope_id}: {exc}", file=sys.stderr)
        return

    try:
        outcome = drain_scope(
            scope_id,
            fleet=fleet_config,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=manager,
            summary_max_words=summary_max_words,
            window_verbatim_tail=window_verbatim_tail,
            recency_window_size=recency_window_size,
        )
    except DrainFailed as exc:
        print(
            f"  [refresh] scope {scope_id!r}: judge unavailable ({exc.error_class}); "
            f"{exc.pending} input change(s) still pending",
            file=sys.stderr,
        )
        raise
    except RuntimeError as exc:
        # The scope resolves but its stratum does not — a fleet config a
        # launch should report rather than die on.
        print(f"  [refresh] scope {scope_id!r}: {exc}", file=sys.stderr)
        return

    if outcome.judged:
        print(
            f"  [refresh] scope {scope_id!r} refreshed "
            f"({outcome.events_processed} input change(s))",
            file=sys.stderr,
        )


def _refresh_order(fleet_config: FleetConfig) -> list[str]:
    """Every active scope, root-first: broader stratum before narrower.

    Stratum ordinal then scope id, so an ancestor is always refreshed before
    its descendants (a chain edge always crosses strata) and the order is
    stable for an operator reading the output.
    """
    ordinals = {s.id: s.ordinal for s in fleet_config.strata}
    return [
        scope.id
        for scope in sorted(
            fleet_config.active_scopes(),
            key=lambda s: (ordinals.get(s.stratum_id, 0), s.id),
        )
    ]


def _no_key_text(settings, why: str) -> str:  # noqa: ANN001
    """The "no judge key" line for a command; names the cause when a key was REFUSED."""
    from strata.settings import JUDGE_REASON_REFUSED, REFUSED_KEY_MESSAGE  # noqa: PLC0415

    if settings.resolved_judge.reason == JUDGE_REASON_REFUSED:
        return REFUSED_KEY_MESSAGE
    return f"JUDGE_API_KEY is not set — {why}."


def _refresh_stores(settings):  # noqa: ANN001, ANN201
    """Open the fleet, record store, summary store and judge for a refresh run."""
    from strata.fleet_config import FleetConfig
    from strata.locks import configure_lock_dir
    from strata.record_store import RecordStore
    from strata.scope_manager import ScopeManager
    from strata.summary_store import SummaryStore

    paths = _storage_paths()
    # ADR 0012: the same cross-process lock directory every other summary writer uses, set before
    # the stores are opened, so a refresh cannot overwrite a running session's summary
    configure_lock_dir(Path(paths.db_path).parent / ".locks")
    fleet_config = FleetConfig.load(Path(paths.fleet_yaml_path))
    record_store = RecordStore(paths.db_path)
    summary_store = SummaryStore(paths.summaries_dir)
    summary_store.attach_snapshots(record_store.snapshot_sink(None))  # 1.25 A2: delta reads
    summary_store.attach_directive_drops(record_store.directive_drop_sink())  # 1.25 B3
    manager = ScopeManager(
        client=settings.build_judge_client(),
        model=settings.manager_model,
        judge_provider=settings.judge_provider,
        config_path=_memory_settings.project_config_path(),
    )
    return fleet_config, record_store, summary_store, manager


def cmd_refresh(args: argparse.Namespace) -> int:
    """``strata refresh [SCOPE | --all]`` — drain pending input changes now (ADR 0014 D6).

    The queue is normally drained by the MCP server when a scope is bound or
    read, so the system is correct for a user who never runs a CLI command at
    all. This is the operator's way to drain on demand: one scope, or every
    scope in the fleet, root-first.

    Runs the SAME :func:`_refresh_scope` ``strata launch`` runs — one
    mechanism, not two (implementation pin 6).
    """
    from strata.app import DrainFailed
    from strata.settings import get_settings

    settings = get_settings()
    if not settings.effective_judge_key:
        print(
            _no_key_text(settings, "a refresh judges, so it cannot run without one"),
            file=sys.stderr,
        )
        return 1

    paths = _storage_paths()
    if not Path(paths.fleet_yaml_path).exists():
        print(f"Fleet config not found at {paths.fleet_yaml_path!r}.", file=sys.stderr)
        return 1

    fleet_config, record_store, summary_store, manager = _refresh_stores(settings)
    failed: list[str] = []

    with record_store:
        if getattr(args, "all", False):
            scope_ids = _refresh_order(fleet_config)
        else:
            scope_id = getattr(args, "scope", None)
            if not scope_id:
                print("Name a scope to refresh, or pass --all.", file=sys.stderr)
                return 1
            if fleet_config.get_scope(scope_id) is None:
                print(f"Scope {scope_id!r} not found in the fleet config.", file=sys.stderr)
                return 1
            scope_ids = [scope_id]

        for target in scope_ids:
            try:
                _refresh_scope(
                    target,
                    fleet_config=fleet_config,
                    record_store=record_store,
                    summary_store=summary_store,
                    manager=manager,
                    summary_max_words=settings.summary_max_words,
                    window_verbatim_tail=settings.window_verbatim_tail,
                    recency_window_size=settings.recency_window_size,
                )
            except DrainFailed:
                # Already reported by _refresh_scope. The events stay pending,
                # so --all keeps going and the operator retries.
                failed.append(target)

    if failed:
        print(
            f"Refresh incomplete for: {', '.join(failed)} — those input changes are "
            "still pending, so run it again once the scope-manager is available.",
            file=sys.stderr,
        )
        return 1
    return 0


def _run_manager_refresh(scope_id: str, *, skip: bool = False) -> None:
    """Run the pre-session refresh for *scope_id* and its ancestors.

    Walks the inter-stratum ancestor chain root-first and refreshes each scope,
    then *scope_id* itself — with no staleness test anywhere (implementation
    pin 6): :func:`_refresh_scope` drains what is actually pending, so a scope
    with nothing to do costs nothing.

    Skipped when:

    - ``skip`` is True (``--skip-refresh`` flag).
    - No judge API key is available (soft — prints a warning).
    - The fleet config is missing or unreadable (non-fatal warning).

    A judge outage is reported and swallowed: a launch must not be blocked by a
    refresh that could not run, and the pending events survive for the next
    attempt (ADR 0014 D6).

    The drain takes the scope lock (ADR 0012).
    """
    from strata.app import DrainFailed
    from strata.fleet_config import FleetConfig
    from strata.settings import get_settings

    if skip:
        return

    settings = get_settings()

    if not settings.effective_judge_key:
        cause = _no_key_text(settings, "").removesuffix(" — .")
        print(f"  [refresh] {cause} — skipping manager refresh", file=sys.stderr)
        return

    paths = _storage_paths()
    fleet_yaml = paths.fleet_yaml_path
    if not Path(fleet_yaml).exists():
        print(
            f"  [refresh] fleet config not found at {fleet_yaml!r} — skipping manager refresh",
            file=sys.stderr,
        )
        return

    try:
        FleetConfig.load(Path(fleet_yaml))
    except Exception as exc:
        print(
            f"  [refresh] cannot load fleet config: {exc} — skipping manager refresh",
            file=sys.stderr,
        )
        return

    fleet_config, record_store, summary_store, manager = _refresh_stores(settings)

    with record_store:
        # Root-first: every inter-stratum ancestor, then the target scope.
        chain = [*(a.id for a in fleet_config.inter_stratum_ancestors(scope_id)), scope_id]
        for target in chain:
            try:
                _refresh_scope(
                    target,
                    fleet_config=fleet_config,
                    record_store=record_store,
                    summary_store=summary_store,
                    manager=manager,
                    summary_max_words=settings.summary_max_words,
                    window_verbatim_tail=settings.window_verbatim_tail,
                    recency_window_size=settings.recency_window_size,
                )
            except DrainFailed:
                # Reported inside _refresh_scope. A launch is never blocked by
                # a judge outage; the events stay pending for the next attempt.
                continue


#: `strata launch` does not launch Codex: its MCP server is handed only the config's
#: env table, not the launching shell (verified, README "Using Strata with Codex CLI"),
#: so there is nothing to bind by exporting. It refuses and says so.
_CODEX_LAUNCH_NOT_WIRED_MESSAGE = (
    "Codex launch is not wired yet: Codex hands its MCP server only the "
    "[mcp_servers.strata.env] table from its own config, not your shell's "
    "environment, so there is nothing for `strata launch` to export (see README, "
    "'Using Strata with Codex CLI'). Start codex directly; its identity comes "
    "from that table."
)


def _resolve_launch_harness(args: argparse.Namespace, project_root: Path | None) -> str:
    """Resolve which harness ``strata launch`` should start (Task 5).

    Resolution order:

    1. An explicit ``--harness`` flag wins outright.
    2. Else the project's recorded default (``strata set-default-harness``),
       read via :func:`strata.project_config.read_default_harness` — only
       when it names a harness Strata actually knows (see below).
    3. Else, when exactly one harness is WIRED in this project (see
       :func:`_wired_harnesses` — the same marker check as ``strata
       unregister``'s default), that one.
    4. Else ``"claude-code"`` — today's behavior, unchanged.

    *project_root* is ``None`` when the project isn't registered via
    ``.strata/config.toml`` (e.g. env-var-driven ``STRATA_FLEET_CONFIG``
    dev usage) — falls back to the current working directory so steps 2–3
    still have somewhere to look; both degrade gracefully to "not found"
    when nothing is there, landing on claude-code exactly as before.

    A recorded default that names a harness outside
    :data:`install.KNOWN_HARNESSES` (a hand-edited ``config.toml``, or one
    written by a future Strata version this one predates) is not silently
    treated as claude-code — it prints a one-line notice to stderr naming
    the bad value and falls back to claude-code explicitly, so a typo in
    ``default_harness`` is visible instead of quietly launching the wrong
    thing with no explanation.
    """
    explicit: str | None = getattr(args, "harness", None)
    if explicit is not None:
        return explicit

    from strata.project_config import read_default_harness

    effective_root = project_root if project_root is not None else Path.cwd().resolve()

    default = read_default_harness(effective_root)
    if default is not None:
        if default in install.KNOWN_HARNESSES:
            return default
        print(
            f"default harness {default!r} in .strata/config.toml is not one of: "
            f"{', '.join(install.KNOWN_HARNESSES)} — launching claude-code",
            file=sys.stderr,
        )
        return "claude-code"

    wired = _wired_harnesses(effective_root)
    if len(wired) == 1:
        return wired[0]

    return "claude-code"


def _unsafe_session_message(session_id: str) -> str | None:
    """Why *session_id* can't be used (a file outside the sessions folder), or None."""
    from strata.safe_paths import UnsafeIdError, contained_path  # noqa: PLC0415

    try:
        contained_path("sessions", f"{session_id}.json")
        contained_path("sessions", f"{session_id}.binding")
    except UnsafeIdError:
        return (
            f"The session id {session_id!r} (from --session) would name a file outside the "
            "sessions folder. Use a plain id such as 'my-session'."
        )
    return None


def cmd_launch(args: argparse.Namespace) -> int:
    """Validate scope, resolve skill, and exec ``claude`` with STRATA_AGENT_* set.

    Steps (per ADR 0003 + ADR 0004 D1/D4 + issue #45; harness resolution —
    Task 5 — added as Step 0):
    0. Resolve which harness to start (see :func:`_resolve_launch_harness`).
       ``codex`` refuses honestly (exit 1) rather than handing off to a
       binding that isn't live-verified; ``claude-code`` continues below,
       unchanged.
    1. Preflight — prerequisite hygiene checks, reported in the same pass as
       fleet-resolution failures (all problems in one run, matching the MCP
       server's refuse-to-start style).
    2. Load active scopes from fleet.yaml directly (embedded mode — the
       backend is the Console UI only and is NOT required to launch).
    3. Determine target scope: positional arg > .strata-role discovery > picker.
    4. Resolve skill from scope declaration (ADR 0002 resolution table).
    5. Build session ID (auto-generated or --session override).
    5a. Manager-refresh step (ADR 0004 D4): refresh stale ancestor summaries,
        then refresh the scope itself.  Skipped with --skip-refresh.
    6. execvp("claude", ...) with STRATA_AGENT_* env vars.
    """
    from strata.fleet_config import FleetConfig, FleetConfigError

    # -----------------------------------------------------------------------
    # Step 0: Resolve harness (Task 5). Computed before preflight/fleet load
    # so an unwired codex refusal never depends on — or trips over — either.
    # -----------------------------------------------------------------------
    paths = _storage_paths()
    harness = _resolve_launch_harness(args, paths.project_root)
    if harness == "codex":
        print(_CODEX_LAUNCH_NOT_WIRED_MESSAGE, file=sys.stderr)
        return 1

    # -----------------------------------------------------------------------
    # Step 1: Preflight + fleet resolution — one pass, all failures reported.
    # -----------------------------------------------------------------------
    preflight_rc = 0
    if not args.skip_preflight:
        preflight_rc = _run_preflight(run_launch_preflight())

    # -----------------------------------------------------------------------
    # Step 2: Load active scopes from fleet.yaml (no backend required).
    # -----------------------------------------------------------------------
    fleet_path = Path(paths.fleet_yaml_path)
    fleet_error: str | None = None
    active_scopes: list[dict] = []
    if not fleet_path.exists():
        fleet_error = (
            f"No fleet config found at {fleet_path}.\n"
            "  In a registered project: run `strata register` from the project root.\n"
            "  In the Strata repo: run `strata register` from the repo root, "
            "or set STRATA_FLEET_CONFIG."
        )
    else:
        try:
            fleet = FleetConfig.load(fleet_path)
            active_scopes = [sc.model_dump() for sc in fleet.active_scopes()]
        except FleetConfigError as exc:
            fleet_error = f"Fleet config invalid [{exc.kind}]: {exc.message}"

    if fleet_error is not None:
        print(fleet_error, file=sys.stderr)
    if preflight_rc != 0 or fleet_error is not None:
        return 1

    interactive = is_interactive()
    valid_ids = [sc["id"] for sc in active_scopes]

    # -----------------------------------------------------------------------
    # Step 3: Determine target scope.
    # -----------------------------------------------------------------------
    scope_id_arg: str | None = args.scope_id  # may be None
    skill_from_role: str | None = None

    if scope_id_arg is not None:
        # Explicit positional arg — validate it.
        scope_data = next((sc for sc in active_scopes if sc["id"] == scope_id_arg), None)
        if scope_data is None:
            print(
                f"Unknown scope {scope_id_arg!r}. Valid scope IDs: {valid_ids}",
                file=sys.stderr,
            )
            return 1
    else:
        # Try .strata-role first.
        role_file = find_strata_role(Path.cwd())
        if role_file is not None:
            try:
                scope_id_from_role, skill_from_role = parse_strata_role(role_file)
            except StrataRoleParseError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            scope_data = next((sc for sc in active_scopes if sc["id"] == scope_id_from_role), None)
            if scope_data is None:
                print(
                    f"Scope {scope_id_from_role!r} (from {role_file}) is not an active scope. "
                    f"Valid scope IDs: {valid_ids}",
                    file=sys.stderr,
                )
                return 1
        elif (sole := fleet.auto_bind_scope()) is not None:
            # Single-scope fleet auto-bind (operator directive): with no
            # positional arg and no .strata-role, a fleet with exactly one
            # scope needs no picker — interactive or not — bind to it and
            # say so, mirroring the MCP server's own auto-bind notice. Routes
            # through FleetConfig.auto_bind_scope() — the single source of
            # truth for this rule — rather than re-deriving it from
            # active_scopes here.
            scope_data = sole.model_dump()
            print(f"Only one scope in the fleet — binding to {scope_data['id']!r}.")
        else:
            # No positional arg, no .strata-role, 2+ scopes — need the
            # interactive picker or fail.
            if not interactive:
                print(
                    f"No scope specified and no .strata-role found. Valid scope IDs: {valid_ids}",
                    file=sys.stderr,
                )
                return 1
            try:
                scope_data = prompt_scope(active_scopes)
            except SystemExit as exc:
                print(str(exc), file=sys.stderr)
                return 1

    # -----------------------------------------------------------------------
    # Step 4: Resolve skill.
    # -----------------------------------------------------------------------
    # --skill flag takes precedence over .strata-role skill (which in turn
    # falls through to the resolution table).
    requested_skill = args.skill if args.skill is not None else skill_from_role

    try:
        skill = resolve_skill(scope_data, requested_skill, interactive=interactive)
    except SkillResolutionError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    # -----------------------------------------------------------------------
    # Step 5: Build session ID.
    # -----------------------------------------------------------------------
    session_id: str = args.session if args.session else make_session_id(scope_data["id"], skill)
    unsafe_session = _unsafe_session_message(session_id)
    if unsafe_session is not None:
        print(unsafe_session, file=sys.stderr)
        return 1

    # -----------------------------------------------------------------------
    # Step 5a: Manager-refresh (ADR 0004 D4) — before execvp. A refresh
    # failure (API outage, bad key, malformed model output) must not abort
    # the launch: the session can still run on the existing summaries.
    # -----------------------------------------------------------------------
    try:
        _run_manager_refresh(
            scope_data["id"],
            skip=getattr(args, "skip_refresh", False),
        )
    except Exception as exc:  # noqa: BLE001 — deliberate: refresh is best-effort
        print(
            f"  [refresh] failed: {exc} — continuing with existing summaries "
            "(use --skip-refresh to skip this step entirely)",
            file=sys.stderr,
        )

    # -----------------------------------------------------------------------
    # Step 6: hand off to claude with STRATA_AGENT_* set.
    #
    # POSIX replaces this process image (execvpe); Windows spawns a
    # console-sharing child and propagates its exit code. Both raise
    # FileNotFoundError when claude is not on PATH — one message either way.
    # -----------------------------------------------------------------------
    env = os.environ.copy()
    env["STRATA_AGENT_SCOPE"] = scope_data["id"]
    # Skill is optional (issue #121): when the scope declares none and none was
    # requested, resolve_skill returns None — leave STRATA_AGENT_SKILL unset
    # rather than exporting an empty value, so the binding carries no skill.
    if skill is not None:
        env["STRATA_AGENT_SKILL"] = skill
    else:
        env.pop("STRATA_AGENT_SKILL", None)
    env["STRATA_AGENT_SESSION_ID"] = session_id

    try:
        return exec_claude(env)
    except FileNotFoundError:
        print(
            "Cannot find 'claude' on PATH. Install Claude Code and ensure it is on your PATH.",
            file=sys.stderr,
        )
        return 1


# ---------------------------------------------------------------------------
# strata register — brownfield install helper (ADR 0005 Decision 4)
# ---------------------------------------------------------------------------

#: Project root marker files — at least one must be present.
_PROJECT_MARKERS = (".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod")

# The additive-merge constants and machinery (_MCP_ENTRY, _GITIGNORE_MARKER,
# _GITIGNORE_BLOCK, _CONFIG_TOML, the settings merge, skill copy, and --diff
# rendering) live in strata.install — the documented public import surface
# (ADR 0009 D3). Imported at the top of this
# module; strata register below is built on them so the rules exist once.


def _self_install_spec() -> str | None:
    """Return a pip-installable spec for the *currently running* strata.

    Uses the PEP 610 ``direct_url.json`` metadata pip records for installs
    from a path or VCS URL. Returns None when no safe source can be
    determined (e.g. a hypothetical index install) — the caller must fail
    actionably rather than ``pip install strata``, which resolves to an
    unrelated PyPI package; this project publishes as ``strata-mem``
    (ADR 0009 D1; issue #49).
    """
    import importlib.metadata  # noqa: PLC0415

    try:
        dist = importlib.metadata.distribution(DISTRIBUTION_NAME)
    except importlib.metadata.PackageNotFoundError:
        return None
    try:
        raw = dist.read_text("direct_url.json")
    except OSError:
        raw = None
    if not raw:
        return None
    try:
        info = json.loads(raw)
    except json.JSONDecodeError:
        return None
    url = info.get("url", "")
    vcs_info = info.get("vcs_info")
    if vcs_info and url:
        vcs = vcs_info.get("vcs", "git")
        commit = vcs_info.get("commit_id", "")
        return f"{vcs}+{url}@{commit}" if commit else f"{vcs}+{url}"
    if url.startswith("file://"):
        return url.removeprefix("file://")
    return None


#: Printed instead of the interactive prompt whenever the judge key isn't
#: visible yet and `strata register` can't (or shouldn't) ask for it:
#: --yes, non-interactive, or the operator pressed Enter to skip. Kept as one
#: constant so every one of those paths — and their tests — say exactly the
#: same thing.
_JUDGE_KEY_LATER_NOTE = (
    "judge key: not set — add JUDGE_API_KEY=... to .env in this project "
    "(or export it) when ready; contributions wait unjudged until then. The default "
    "judge is qwen/qwen3-235b-a22b-2507 on OpenRouter, so that key must be an OpenRouter "
    "key; to judge with Anthropic instead, set ANTHROPIC_API_KEY."
)


def _judge_key_visible(project_root: Path) -> bool:
    """Return ``True`` if a judge/Anthropic API key already resolves for *project_root*.

    Builds a throwaway :class:`~strata.settings.Settings` scoped to this
    project's own ``.env`` rather than calling the cached
    ``get_settings()`` singleton directly: that singleton is constructed
    once per process and resolves its ``.env`` file relative to the
    process's cwd, which is wrong whenever `register --path` targets a
    directory other than cwd (and unworkable in tests that don't chdir).
    The precedence itself — ``JUDGE_API_KEY`` wins, ``ANTHROPIC_API_KEY`` is
    the fallback, either spelling, env or .env — is not reimplemented here;
    it stays exactly what ``Settings`` already resolves.
    """
    from strata.settings import Settings  # noqa: PLC0415

    settings = Settings(_env_file=project_root / ".env")
    return bool(settings.effective_judge_key)


def _check_background_key(project_root: Path) -> Check:
    """Doctor's line for a background-mode project: can the Stop hook's evaluator start?"""
    if _judge_key_visible(project_root):
        return Check(name="Background check", kind="soft", passed=True, message="judge key found")

    from strata.settings import (  # noqa: PLC0415
        JUDGE_REASON_REFUSED,
        REFUSED_KEY_MESSAGE,
        Settings,
    )

    resolved = Settings(_env_file=project_root / ".env").resolved_judge
    why = (
        REFUSED_KEY_MESSAGE
        if resolved.reason == JUDGE_REASON_REFUSED
        else ("no judge key found. Add JUDGE_API_KEY=... to .env in this project (or export it).")
    )
    return Check(
        name="Background check",
        kind="soft",
        passed=False,
        message=f"the background check can't start: {why}",
    )


_JUDGE_MEASURED_DATE = "2026-09-20"


def _judge_endpoint_label(base_url: str | None) -> str:
    """``https://openrouter.ai/api`` -> ``openrouter.ai/api``; ``None`` -> the Anthropic host."""
    if not base_url:
        return "api.anthropic.com"
    return base_url.split("://", 1)[-1].rstrip("/")


def _judge_line(resolved: object) -> str:
    """Which judge is in effect and why, for the doctor's ``Judge:`` line (no label of its own)."""
    from strata.settings import (  # noqa: PLC0415
        JUDGE_REASON_DEFAULT,
        JUDGE_REASON_KEPT,
    )

    head = f"{resolved.model} @ {_judge_endpoint_label(resolved.base_url)}"  # type: ignore[attr-defined]
    reason = resolved.reason  # type: ignore[attr-defined]
    if reason == JUDGE_REASON_DEFAULT:
        tail = f"(default, measured {_JUDGE_MEASURED_DATE})"
    elif reason == JUDGE_REASON_KEPT:
        tail = (
            "(kept: an Anthropic key is set and no JUDGE_MODEL/JUDGE_BASE_URL; measured "
            f'{_JUDGE_MEASURED_DATE} — see "Choosing a judge" in the README)'
        )
    else:
        tail = (
            "(configured via JUDGE_*; the README's measurements cover only the "
            'judges in its "Choosing a judge" table)'
        )
    return f"{head} {tail}{_judge_provider_suffix(resolved)}"


def _judge_provider_suffix(resolved: object) -> str:
    """#224: append the pin state to the doctor judge line, when a provider
    is configured at all — pinned and taking effect, or configured but
    ignored (never silent) on a non-OpenRouter endpoint, so a user who set
    JUDGE_PROVIDER against a bare Anthropic endpoint sees why it does
    nothing rather than wondering.
    """
    provider = getattr(resolved, "provider", None)
    if provider is None:
        return ""
    base_url = getattr(resolved, "base_url", None) or ""
    if "openrouter.ai" in base_url:
        return f" [pinned to {provider}]"
    return f" [JUDGE_PROVIDER={provider} configured, ignored: not an OpenRouter endpoint]"


def _build_probe_client(resolved: object):  # -> anthropic.Anthropic
    """A one-shot client for the doctor probe: short timeout, no retries."""
    from strata.settings import construct_judge_client  # noqa: PLC0415

    return construct_judge_client(
        api_key=resolved.api_key,  # type: ignore[attr-defined]
        base_url=resolved.base_url,  # type: ignore[attr-defined]
        max_retries=0,
        timeout=10.0,
    )


def _probe_judge_live(resolved: object) -> str | None:
    """Ask the resolved judge for one token. ``None`` if it answered, else why it did not.

    A ``messages.create(max_tokens=1)`` is the one call every Anthropic-Messages
    endpoint (a router, a gateway) is guaranteed to serve; a model listing is not.

    Sends the SAME provider pin (#224, ``resolved.provider``) the real
    judge calls would — via :func:`strata.judge_usage.metered_messages_create`,
    which applies :func:`strata.settings.apply_provider_pin` — so this
    probes the exact route a pinned run actually takes, never an unpinned
    one a pin would never use. A ``NotFoundError`` against a
    pinned probe is reported as the pinned provider rejecting the model,
    not a generic endpoint finding, since that is the more useful
    diagnosis once a provider is configured.
    """
    import anthropic  # noqa: PLC0415

    from strata.judge_usage import JudgeDailyCapReached, metered_messages_create  # noqa: PLC0415

    model = resolved.model  # type: ignore[attr-defined]
    provider = getattr(resolved, "provider", None)
    try:
        client = _build_probe_client(resolved)
        metered_messages_create(
            client,
            {
                "model": model,
                "max_tokens": 1,
                "messages": [{"role": "user", "content": "ping"}],
            },
            provider=provider,
        )
    except JudgeDailyCapReached as exc:
        return str(exc)
    except anthropic.APIConnectionError as exc:
        return f"the endpoint is unreachable ({type(exc).__name__})"
    except anthropic.NotFoundError:
        if provider is not None:
            return f"the pinned provider ({provider}) does not serve model id '{model}'"
        return f"the endpoint does not serve model id '{model}'"
    except anthropic.AuthenticationError:
        return "the endpoint rejected the key (wrong provider, or revoked?)"
    except anthropic.APIStatusError as exc:
        return f"the endpoint returned an error (HTTP {exc.status_code})"
    except Exception as exc:  # noqa: BLE001 — a diagnostic must never crash doctor
        return f"the judge could not be checked ({type(exc).__name__})"
    return None


def _probe_judge(resolved: object) -> str | None:
    """Indirection so tests never touch the network (see tests/conftest.py)."""
    return _probe_judge_live(resolved)


def _check_judge(project_root: Path) -> Check:
    """Doctor's judge line: what will judge, and (with a key) whether it answers.

    The line also names the daily token cap and today's recorded usage (#246).
    """
    from strata.judge_usage import cap_status_text  # noqa: PLC0415
    from strata.project_config import resolve_storage_paths  # noqa: PLC0415
    from strata.settings import (  # noqa: PLC0415
        JUDGE_REASON_REFUSED,
        REFUSED_KEY_MESSAGE,
        Settings,
        _base_url_host,
        _is_openrouter_host,
    )

    settings = Settings(_env_file=project_root / ".env")
    resolved = settings.resolved_judge
    try:
        db_path = resolve_storage_paths(settings, start=project_root).db_path
    except Exception:  # noqa: BLE001 — the cap line must not hide the judge check
        db_path = None
    line = (
        _judge_line(resolved)
        + "\n    "
        + cap_status_text(db_path, cap=settings.judge_daily_token_cap)
    )
    if not resolved.api_key:
        if resolved.reason == JUDGE_REASON_REFUSED:
            line += f"\n    {REFUSED_KEY_MESSAGE}"
        return Check(name="Judge", kind="soft", passed=True, message=line)
    host = _base_url_host(resolved.base_url)
    if host and host != "api.anthropic.com" and not _is_openrouter_host(host):
        # a company gateway may take an Anthropic key, so this is allowed: only named
        line += (
            f"\n    The judge endpoint is {host}, not api.anthropic.com or openrouter.ai: "
            "whatever key you set is sent there."
        )
    failure = _probe_judge(resolved)
    if failure is None:
        return Check(name="Judge", kind="soft", passed=True, message=line)
    return Check(
        name="Judge",
        kind="soft",
        passed=False,
        message=(
            f"{line}\n"
            f"    {failure}. Contributions wait unjudged until this is fixed. "
            "Set these in .env in this project (or export them):\n"
            "      JUDGE_API_KEY=<a key for that endpoint's provider>\n"
            f"      JUDGE_MODEL=<a model id that endpoint serves>   # now: {resolved.model}\n"
            "      JUDGE_BASE_URL=<any Anthropic-Messages endpoint>  "
            f"# now: {_judge_endpoint_label(resolved.base_url)}"
        ),
    )


def _interactive_terminal() -> bool:
    """Whether both ends of the terminal are interactive (a person is there to ask)."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _ask_scope_description(*, allowed: bool) -> str | None:
    """Ask for the first scope's description (#210); blank, EOF or a non-tty is fine.

    Never blocks a CI/non-interactive run: with ``allowed`` false (``--yes``), or no
    terminal, it does not ask. A blank answer means no description, which is the default.
    """
    if not allowed or not _interactive_terminal():
        return None
    try:
        answer = input(
            "What is this scope's memory for? One line — the judge uses it to tell what "
            "is irrelevant (Enter to skip): "
        )
    except (EOFError, OSError, KeyboardInterrupt):
        return None
    return answer.strip() or None


def _offer_judge_key_capture(project_root: Path, *, skip_prompt: bool) -> None:
    """End-of-register step: offer to capture the judge key (operator-directed).

    Motivated by a live failure — a project registered without a judge key,
    so its first contribution sat unjudged with no obvious next step. Runs
    only from the very end of a successful, non-diff `strata register`:

    - A key is already visible (env or this project's ``.env``) → print
      ``judge key: found`` and stop; nothing to ask.
    - Otherwise, when both ends of the terminal are interactive and
      ``--yes`` wasn't passed → prompt for the key with hidden input
      (:func:`getpass.getpass`, mirroring the markerless-register prompt's
      TTY check). A non-empty answer is written to this project's
      ``.env`` (creating, appending, or replacing an existing
      JUDGE_API_KEY/ANTHROPIC_API_KEY line — see
      :func:`strata.install.write_env_judge_key`); an empty answer, EOF
      (e.g. stdin closed mid-session), or Ctrl-C falls through to the
      how-to-add-it-later note below.
    - Non-interactive, or ``--yes`` → never prompts; prints the same note.

    Before any write, checks that this project's ``.gitignore`` actually
    covers ``.env`` (register's own GITIGNORE_BLOCK has covered it since
    this feature shipped — see :data:`strata.install.GITIGNORE_BLOCK` — but
    an already-registered project keeps whatever block it was seeded with,
    and a user can always edit their .gitignore by hand). If it doesn't,
    this warns loudly on stderr and still writes the key — skipping the
    write would strand the operator worse than the warning does.
    """
    if _judge_key_visible(project_root):
        print("judge key: found")
        return

    if skip_prompt or not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(_JUDGE_KEY_LATER_NOTE)
        return

    try:
        value = getpass.getpass(
            "Judge key — the LLM that reviews contributions. The default judge is "
            "qwen/qwen3-235b-a22b-2507 on OpenRouter, so paste an OpenRouter key "
            "(openrouter.ai/keys) to store it in .env; to use Anthropic instead, "
            "paste an Anthropic key, or press Enter to skip and set ANTHROPIC_API_KEY "
            "yourself (any other Messages-API endpoint: JUDGE_BASE_URL + JUDGE_MODEL). "
            "Paste key, or Enter to skip: "
        )
    except (EOFError, OSError, KeyboardInterrupt):
        value = ""

    value = value.strip()
    if not value:
        print(_JUDGE_KEY_LATER_NOTE)
        return

    gitignore_path = project_root / ".gitignore"
    gitignore_text = gitignore_path.read_text(encoding="utf-8") if gitignore_path.exists() else ""
    if not install.gitignore_covers_dotenv(gitignore_text):
        print(
            f"  {_glyph('fail')} WARNING: {gitignore_path} does not ignore `.env` — "
            "the judge key just written there could be committed to version "
            "control. Add a `.env` line to .gitignore.",
            file=sys.stderr,
        )

    env_path = project_root / ".env"
    action = install.write_env_judge_key(env_path, value)
    verb = {"created": "wrote", "replaced": "updated", "appended": "appended to"}[action]
    print(f"judge key: {verb} {env_path.relative_to(project_root)}")

    # Write the model and endpoint beside the key so the .env states what the key is for
    # — but only for a key that is not an Anthropic key: pairing an sk-ant- key with the
    # OpenRouter default would send it to the wrong provider. An Anthropic key alone
    # resolves to claude-haiku-4-5 on api.anthropic.com (settings.resolve_judge).
    if value.startswith("sk-ant-"):
        print(_judge_line_for_register("claude-haiku-4-5", None))
        return
    wrote = install.write_env_judge_defaults(env_path)
    if wrote:
        print(f"judge: wrote {', '.join(wrote)} beside the key — {_judge_line_for_register()}")
    else:
        print("judge: left your existing JUDGE_* lines as they are")


def _judge_line_for_register(
    model: str = "qwen/qwen3-235b-a22b-2507", base_url: str | None = "https://openrouter.ai/api"
) -> str:
    return f"judge: {model} @ {_judge_endpoint_label(base_url)}"


def _store_rel(path: Path, project_root: Path) -> str:
    """Render *path* as the project-relative string ``config.toml`` records."""
    try:
        return str(path.resolve().relative_to(project_root.resolve()))
    except ValueError:
        return str(path)


def _describe_store(candidate, project_root: Path) -> str:
    """One line naming a store and the evidence that it is one (issue #178).

    The operator picks between candidates on this line, so it carries what
    distinguishes them: where the fleet is, how many scopes it declares, and
    how much memory sits beside it.
    """
    where = _store_rel(candidate.fleet_yaml, project_root)
    bits = [f"{candidate.scopes} scope(s)"]
    if candidate.db_bytes:
        bits.append(f"{candidate.db_bytes // 1024}KB database")
    if candidate.summary_count:
        bits.append(f"{candidate.summary_count} summary file(s)")
    return f"{where} — {', '.join(bits)}"


def cmd_register(args: argparse.Namespace) -> int:
    """Idempotent brownfield installer — per ADR 0005 Decision 4.

    Walks the registration steps in order:
    1. Detect project root (require a project marker).
    2. Create .strata/ directory.
    3. Seed fleet.yaml (skip if it exists). A refusal here is said before
       .strata/config.toml is written, and a directory this run created is
       removed so a re-run is not blocked.
    4. Write .strata/config.toml (skip if exists).
    5. Update .gitignore (idempotent block with # Strata marker).
    6. Copy strata skills to .claude/skills/ (skip each if exists).
    7. Merge strata into .mcp.json mcpServers (skip if exists; migrates a
       legacy .claude/settings.json mcpServers.strata entry if found).
    8. Print next-steps or diff report.

    All writes are strictly additive (never overwrite existing user state).
    With --diff: read-only mode, prints what would differ.
    With --bootstrap-venv: creates .strata/.venv/ with strata installed.
    """
    import importlib.resources
    import json
    import subprocess
    import venv

    path_arg: str | None = getattr(args, "path", None)
    project_root = Path(path_arg).resolve() if path_arg else Path.cwd().resolve()
    diff_mode: bool = getattr(args, "diff", False)
    bootstrap_venv: bool = getattr(args, "bootstrap_venv", False)

    # -----------------------------------------------------------------------
    # Resolve which harness(es) to wire (Task 2, multi-harness parity):
    # explicit --harness flags win outright; otherwise detect what's
    # installed on this machine; if detection finds nothing, fall back to
    # claude-code (today's default) with a one-line notice so a bare CI
    # machine keeps working exactly as before.
    # -----------------------------------------------------------------------
    harness_flags: list[str] | None = getattr(args, "harness", None)
    no_harness_notice = False
    if harness_flags:
        resolved_harnesses: list[str] = list(dict.fromkeys(harness_flags))
    else:
        resolved_harnesses = install.detect_harnesses()
        if not resolved_harnesses:
            resolved_harnesses = ["claude-code"]
            no_harness_notice = True

    # -----------------------------------------------------------------------
    # Step 1: Require a project marker.
    # -----------------------------------------------------------------------
    if not any((project_root / m).exists() for m in _PROJECT_MARKERS):
        markers_str = ", ".join(_PROJECT_MARKERS)
        markers_prose = ", ".join(_PROJECT_MARKERS[:-1]) + f", or {_PROJECT_MARKERS[-1]}"
        refuse_message = (
            f"Not a project root — register from a directory containing one of: {markers_str}\n"
            f"(checked: {project_root})\n"
            f"Starting fresh? Run `git init` first — a project root is anything with "
            f"{markers_prose}."
        )
        skip_prompt: bool = getattr(args, "yes", False)
        if not skip_prompt:
            # Only ask when both ends of the terminal are interactive — a
            # script piping stdout (or driven by a non-tty stdin) gets the
            # unchanged refusal + hint instead of hanging on input().
            if sys.stdin.isatty() and sys.stdout.isatty():
                try:
                    answer = (
                        input(
                            f"This directory has no project marker ({markers_str}). "
                            f"Register here anyway? [y/N] "
                        )
                        .strip()
                        .lower()
                    )
                except EOFError:
                    answer = ""
                if answer not in ("y", "yes"):
                    print(refuse_message, file=sys.stderr)
                    return 1
                # else: fall through and register exactly as normal.
            else:
                print(refuse_message, file=sys.stderr)
                return 1

    # -----------------------------------------------------------------------
    # Step 1b: .strata/ sanity check (ADR 0005 Decision 4).
    #
    # Before any action, if .strata/ exists but lacks config.toml, refuse to
    # proceed.  Prevents silently writing into a foreign tool's directory and
    # prevents register from running against a half-initialised state from
    # an interrupted prior register.
    # -----------------------------------------------------------------------
    # Exception (issue #178): a `.strata/` that holds a real store — a
    # loadable fleet with memory beside it — is not a foreign directory or a
    # half-initialised register. It is a store that predates project config
    # (or whose config.toml was lost), and Step 1c below adopts it or asks
    # which store to use. Refusing here would send the operator to "remove or
    # rename it", i.e. to delete real memory.
    candidate_strata = project_root / ".strata"
    _strata_is_a_store = any(
        c.root.resolve() == candidate_strata.resolve()
        for c in install.find_existing_stores(project_root)
    )
    if (
        candidate_strata.exists()
        and not (candidate_strata / "config.toml").exists()
        and not _strata_is_a_store
    ):
        print(
            f"Existing .strata/ directory at {candidate_strata} does not look like a Strata "
            f"workspace (no config.toml).\n"
            f"Please remove or rename it before running `strata register`.",
            file=sys.stderr,
        )
        return 1

    # -----------------------------------------------------------------------
    # Helper: print action or diff line.
    # -----------------------------------------------------------------------
    def _rel(path: str | Path) -> Path:
        p = Path(path)
        if not p.is_absolute():
            return p
        try:
            return p.relative_to(project_root)
        except ValueError:
            # Outside the project tree (issue #184: a configured fleet_yaml
            # can point anywhere) — show the absolute path rather than
            # crashing on relative_to.
            return p

    seen_action_lines: set[str] = set()

    def _emit_action_line(line: str) -> None:
        if line not in seen_action_lines:
            seen_action_lines.add(line)
            print(line)

    def _act(action: str, path: str | Path, *, skipped: bool = False) -> None:
        _emit_action_line(
            render_action_line(action, _rel(path), diff_mode=diff_mode, skipped=skipped)
        )

    def _report_self_update(path: str | Path, status: str) -> None:
        """Print the register line for a managed artifact's self-update status.

        *status* is one of the three-state values ``strata.install``'s
        ``classify_*_drift``/``self_update_*`` functions return, restricted
        to the two register ever needs to report here (``"match"`` is
        handled by the ordinary ``_act("skip", ...)`` line, same as today):

        - ``"stale"``  — the installed copy matched an older shipped version
          and was never hand-edited; self-updated to current shipped content
          (or, in ``--diff`` mode, would be).
        - ``"edited"`` / ``"unknown"`` — left in place, same as a plain skip,
          plus a one-line note pointing at ``--diff`` so the operator can see
          what shipped content it's now behind.
        """
        rel = Path(path).relative_to(project_root) if Path(path).is_absolute() else Path(path)
        if status == "stale":
            if diff_mode:
                print(f"  [would update]  {rel} (shipped content changed)")
            else:
                print(f"  updated: {rel} (shipped content changed)")
        elif status == "edited":
            _act("kept", path, skipped=True)
            print("    (differs from shipped — see strata register --diff)")
        else:  # "unknown" — shipped reference unreadable; can't prove anything
            _act("skip", path, skipped=True)

    if diff_mode:
        print(f"strata register --diff  (dry-run, no writes)\nProject root: {project_root}")
    else:
        print(f"strata register\nProject root: {project_root}")
    if no_harness_notice:
        print("no harness detected on this machine — wiring claude-code (the default)")

    # -----------------------------------------------------------------------
    # Step 1c: Adopt an existing store rather than shadowing it (issue #178).
    #
    # Writing .strata/config.toml flips storage resolution from the env
    # fallback to the project branch, so seeding beside a store the project
    # already uses does not add a second store — it makes the first one
    # unreachable, silently. Detection runs only when this project is not
    # already registered: an existing config.toml IS the registration marker
    # (project_config.load_project_config walks up, first match wins), so
    # there is nothing to decide when one is present.
    # -----------------------------------------------------------------------
    adopted_store = None
    if not (project_root / ".strata" / "config.toml").exists() and not getattr(
        args, "fresh", False
    ):
        candidates = install.find_existing_stores(project_root)
        adopt_arg = getattr(args, "adopt", None)

        if adopt_arg:
            wanted = Path(adopt_arg).expanduser().resolve()
            adopted_store = next((c for c in candidates if c.root.resolve() == wanted), None)
            if adopted_store is None:
                print(f"--adopt: no Strata store found at {adopt_arg}")
                if candidates:
                    print("stores found in this project:")
                    for c in candidates:
                        print(f"  {_describe_store(c, project_root)}")
                else:
                    print(
                        "a store needs a loadable fleet.yaml and memory beside it "
                        "(a non-empty strata.db or a summaries/ directory with files)."
                    )
                return 1
        elif len(candidates) > 1:
            print("this project already has more than one Strata store:")
            for c in candidates:
                print(f"  {_describe_store(c, project_root)}")
            print(
                "\nregister will not choose for you — picking wrong would hide the "
                "other one.\n"
                "  strata register --adopt <path>   use that store\n"
                "  strata register --fresh          seed a new, empty store anyway"
            )
            return 1
        elif len(candidates) == 1:
            adopted_store = candidates[0]

    # -----------------------------------------------------------------------
    # Step 2: Create .strata/ directory.
    # -----------------------------------------------------------------------
    strata_dir = project_root / ".strata"
    strata_existed = strata_dir.exists()
    if not strata_existed:
        if not diff_mode:
            strata_dir.mkdir(parents=True)
        _act("created", strata_dir)

    # -----------------------------------------------------------------------
    # Step 3: Seed fleet.yaml before config.toml exists.
    #
    # config.toml is the registration marker. A refusal while seeding must
    # be said before that file is written. If this run created .strata/ and
    # then could not seed, remove that directory: step 1b would otherwise
    # refuse the re-run ("no config.toml") and the project would stay stuck.
    # A config.toml that was already there is left in place; the re-run
    # seeds the missing fleet and finishes.
    # -----------------------------------------------------------------------
    config_toml = strata_dir / "config.toml"
    config_toml_already_registered = config_toml.exists()
    if adopted_store is not None:
        fleet_yaml = adopted_store.fleet_yaml
    elif config_toml_already_registered:
        from strata.project_config import (  # noqa: PLC0415
            ProjectConfigError,
            load_project_config,
        )

        try:
            existing_project_config = load_project_config(project_root)
        except ProjectConfigError:
            # Malformed config.toml — not this step's problem to diagnose
            # (doctor covers that). Fall back to the default layout so
            # register can still finish the rest of its work.
            existing_project_config = None
        fleet_yaml = (
            existing_project_config.fleet_yaml
            if existing_project_config is not None
            else strata_dir / "fleet.yaml"
        )
    else:
        fleet_yaml = strata_dir / "fleet.yaml"
    minimal_template = _TEMPLATES_DIR / "minimal.yaml"
    try:
        if fleet_yaml.exists():
            _act("skip", fleet_yaml, skipped=True)
        else:
            # The first scope's description (#210): the flag, else ask when a person is
            # there to answer. Only ever for a fleet this run seeds; never in --diff.
            scope_description: str | None = None
            if not diff_mode:
                flagged = getattr(args, "description", None)
                scope_description = (
                    flagged.strip() or None
                    if flagged is not None
                    else _ask_scope_description(allowed=not getattr(args, "yes", False))
                )
            if not diff_mode:
                # The configured fleet path can point anywhere (issue #184),
                # including a directory that no longer exists — e.g. the
                # recovery path `strata start` documents ("fleet.yaml missing
                # ... Re-run `strata register` ... to re-seed it") must actually
                # work even when the parent directory was removed too.
                fleet_yaml.parent.mkdir(parents=True, exist_ok=True)
                from strata.fleet_config import create_fleet_file

                if minimal_template.exists():
                    seeded = minimal_template.read_bytes()
                else:
                    # Fallback: write a minimal inline template.
                    seeded = (
                        b"# TODO: replace with your team's structure\n"
                        b"strata:\n  - id: L0\n    name: root\n    ordinal: 0\n"
                        b"scopes:\n  - id: g_root\n    name: Root\n    stratum_id: L0\n"
                        b"edges: []\n"
                    )
                if scope_description:
                    seeded = install.seed_scope_description(
                        seeded.decode("utf-8"), scope_description
                    ).encode("utf-8")
                # Exclusive create, no flock. A file that landed first is left alone.
                if create_fleet_file(fleet_yaml, seeded):
                    _act("seeded", fleet_yaml)
                else:
                    _act("skip", fleet_yaml, skipped=True)
            else:
                _act("seeded", fleet_yaml)
    except Exception as exc:
        print(f"Refusing to register: {exc}", file=sys.stderr)
        if not strata_existed and strata_dir.exists() and not config_toml.exists():
            import shutil

            shutil.rmtree(strata_dir)
        return 1

    # -----------------------------------------------------------------------
    # Step 4: Write .strata/config.toml.
    # -----------------------------------------------------------------------
    if config_toml_already_registered:
        _act("skip", config_toml, skipped=True)
    else:
        if adopted_store is not None:
            body = install.config_toml_for(
                db=_store_rel(adopted_store.root / "strata.db", project_root),
                fleet_yaml=_store_rel(adopted_store.fleet_yaml, project_root),
                summaries_dir=_store_rel(adopted_store.root / "summaries", project_root),
                adopted=True,
            )
        else:
            body = _CONFIG_TOML
        if not diff_mode:
            config_toml.write_text(body, encoding="utf-8")
        _act("wrote", config_toml)
        if adopted_store is not None:
            described = _describe_store(adopted_store, project_root)
            print(f"    adopted the store already in this project: {described}")

    # Strict Stop-hook enforcement (M3): on by default, recorded in config.toml so
    # every harness's hook reads the same per-project answer. A plain re-register
    # adds the setting when absent but never undoes an existing opt-out;
    # `--no-strict` turns it off.
    current_config = (
        body if not config_toml_already_registered else config_toml.read_bytes().decode("utf-8")
    )
    current_strict = install.read_freshness_strict_from_text(current_config)
    if getattr(args, "no_strict", False):
        desired_strict = False
    else:
        desired_strict = True if current_strict is None else current_strict
    if desired_strict != current_strict:
        if not diff_mode:
            config_toml.write_bytes(
                install.set_freshness_strict(current_config, desired_strict).encode("utf-8")
            )
        _act(f"set freshness strict = {str(desired_strict).lower()} in", config_toml)

    # Record which strata install registered this project: the hooks call bare
    # `strata`, so `strata doctor` compares this with what resolves on PATH later.
    registering = install.registering_install()
    if registering is not None:
        current_config = (
            config_toml.read_bytes().decode("utf-8") if config_toml.exists() else current_config
        )
        if install.read_install_record_from_text(current_config) != registering:
            if not diff_mode:
                config_toml.write_bytes(
                    install.set_install_record(current_config, *registering).encode("utf-8")
                )
            _act(f"recorded the registering install ({registering[1]}) in", config_toml)

    # -----------------------------------------------------------------------
    # Step 5: Update .gitignore.
    # -----------------------------------------------------------------------
    gitignore = project_root / ".gitignore"
    existing_gitignore = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    if _GITIGNORE_MARKER in existing_gitignore:
        _act("skip", gitignore, skipped=True)
    else:
        if not diff_mode:
            with gitignore.open("a", encoding="utf-8") as f:
                if existing_gitignore and not existing_gitignore.endswith("\n"):
                    f.write("\n")
                f.write("\n")
                f.write(_GITIGNORE_BLOCK)
        _act("appended Strata block to", gitignore)

    def _seeded_binding_hint() -> tuple[bool, str]:
        """Return ``(single_scope, first_scope_id)`` for *fleet_yaml*.

        Loads via ``FleetConfig.load`` and routes the single/multi decision
        through ``FleetConfig.auto_bind_scope()`` — the same load path and
        the same source of truth as every other auto-bind call site (MCP
        server validation, the freshness evaluator, `strata doctor`, `strata
        launch`), so this can never drift from them by re-deriving its own
        active/archived status rule.

        Falls back to ``(True, "g_root")`` only when there is nothing to
        load: no file on disk (e.g. --diff on a project without a
        pre-existing fleet.yaml — nothing was actually written) or a load
        failure (a hand-edited fleet.yaml that fails validation must not
        crash the next-steps printing) — both the copied template and the
        inline fallback above seed exactly one scope, ``g_root``, so the
        fallback matches what would land on disk on a real (non-diff) run.
        """
        if not fleet_yaml.exists():
            return True, "g_root"
        try:
            from strata.fleet_config import FleetConfig  # noqa: PLC0415

            loaded = FleetConfig.load(fleet_yaml)
            sole = loaded.auto_bind_scope()
            if sole is not None:
                return True, sole.id
            active = loaded.active_scopes()
            return False, (active[0].id if active else "g_root")
        except Exception:  # noqa: BLE001
            return True, "g_root"

    settings_unreadable = False
    mcp_json_unreadable = False

    def _register_claude_code() -> None:
        nonlocal settings_unreadable, mcp_json_unreadable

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

    def _register_codex() -> None:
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
        existing_codex_text = (
            codex_config.read_bytes().decode("utf-8") if codex_config.exists() else ""
        )

        def _act_codex(action: str, *, skipped: bool) -> None:
            _emit_action_line(
                render_action_line(action, codex_config, diff_mode=diff_mode, skipped=skipped)
            )

        mcp_already = _codex_mcp_present(existing_codex_text)
        merged_text, mcp_added = _merge_codex_mcp_server(existing_codex_text)
        _act_codex("merged strata into" if mcp_added else "skip", skipped=not mcp_added)
        if mcp_already and not mcp_added:
            print(
                "    (an [mcp_servers.strata] table already exists in Codex's config — "
                "left untouched)"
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

    # -----------------------------------------------------------------------
    # Per-harness wiring loop (Task 2, multi-harness parity): runs the
    # extracted wiring block for every resolved harness, each announced with
    # a `== NAME ==` header so --diff / register output stays legible when
    # more than one harness is wired in a single run.
    # -----------------------------------------------------------------------
    for _harness in resolved_harnesses:
        print(f"\n== {_harness} ==")
        if _harness == "claude-code":
            _register_claude_code()
        elif _harness == "codex":
            _register_codex()

    # -----------------------------------------------------------------------
    # Step 8: bootstrap-venv (if requested; Claude-Code-only — updates
    # .claude/settings.json to point at the venv's strata-mcp). Codex has no
    # equivalent step (its config.toml `command` is resolved on PATH like
    # Claude Code's default, not pointed at a project-local venv), so make
    # the skip explicit rather than silently doing nothing.
    # -----------------------------------------------------------------------
    if bootstrap_venv and "codex" in resolved_harnesses:
        # Worded to stay accurate on a both-harness machine: --bootstrap-venv
        # as a whole is NOT skipped there — it still runs, just below, for
        # claude-code. Only the codex-specific step (there is no
        # codex-harness venv equivalent) is skipped (final fix wave, item 3:
        # the old "--bootstrap-venv skipped" phrasing read as if the whole
        # flag were a no-op even while the claude-code venv was created).
        print(
            "\n  --bootstrap-venv: codex has no venv-wiring equivalent yet — skipping "
            "that step for codex only (not the rest of --bootstrap-venv). It only "
            "wires .mcp.json for\n"
            "  Claude Code; install strata normally (pipx/pip) so `strata-mcp` and "
            "`strata` are on PATH for\n"
            "  the Codex config register wrote."
        )
    if bootstrap_venv and "claude-code" in resolved_harnesses:
        venv_dir = strata_dir / ".venv"
        venv_strata_mcp = venv_dir / "bin" / "strata-mcp"
        if diff_mode:
            print("  [would create] .strata/.venv/ and pip install strata into it")
        else:
            if venv_dir.exists():
                print("  .strata/.venv/ already exists — skipping venv creation")
            else:
                # Python discovery (ADR 0005 Decision 7).
                #
                # `python -m venv` itself requires a Python ≥ 3.11 interpreter.
                # Strata's own runtime is already ≥ 3.11 (per pyproject.toml's
                # requires-python), so sys.executable is the right default.
                # --python is the escape hatch for the rare case where the user
                # wants to seed the venv with a different interpreter than the
                # one running register.
                python_arg: str | None = getattr(args, "python", None)
                venv_python = python_arg if python_arg else sys.executable

                install_spec = _self_install_spec()
                if install_spec is None:
                    print(
                        f"  {_glyph('fail')} cannot determine a safe install source for "
                        f"strata: this process was not\n"
                        "    installed from a local path or VCS URL (PEP 610 direct_url.json "
                        "not found for the\n"
                        f"    `{DISTRIBUTION_NAME}` distribution). Install strata into\n"
                        f"    .strata/.venv/ manually (e.g. `pip install {DISTRIBUTION_NAME}`), "
                        "or re-run --bootstrap-venv\n"
                        "    from a path or VCS install (editable install, git clone, etc).",
                        file=sys.stderr,
                    )
                    return 1

                print(f"  creating .strata/.venv/ using {venv_python} ...")
                # Use the chosen Python to drive `venv` if it isn't us.
                if venv_python == sys.executable:
                    venv.create(str(venv_dir), with_pip=True, clear=False)
                else:
                    subprocess.check_call(
                        [venv_python, "-m", "venv", str(venv_dir)],
                    )
                pip = venv_dir / "bin" / "pip"
                subprocess.check_call(
                    [str(pip), "install", "--quiet", install_spec],
                )
                print("  installed strata into .strata/.venv/")

            if not venv_strata_mcp.exists():
                print(
                    f"  {_glyph('fail')} .strata/.venv/ exists but bin/strata-mcp is missing "
                    "— the venv looks half-built\n"
                    "    (interrupted install?). Remove .strata/.venv/ and re-run "
                    "`strata register --bootstrap-venv`.",
                    file=sys.stderr,
                )
                return 1

            # Update .mcp.json to point at the venv binary — that's the file
            # Claude Code actually reads for project-scoped MCP servers, same
            # as the plain-register merge above. Runs on every bootstrap-venv
            # invocation (not only when the venv was just created) so an
            # earlier interrupted run can be repaired by re-running. Merge,
            # never replace: a user-customised env block on the strata entry
            # is preserved.
            if mcp_json_unreadable:
                print(
                    f"  {_glyph('fail')} skipping .mcp.json venv update — fix the JSON "
                    "first (see above).",
                    file=sys.stderr,
                )
            else:
                mcp_json = project_root / ".mcp.json"
                mcp_json_data_venv: dict
                if mcp_json.exists():
                    try:
                        mcp_json_data_venv = json.loads(mcp_json.read_text(encoding="utf-8"))
                    except json.JSONDecodeError as exc:
                        print(
                            f"  {_glyph('fail')} .mcp.json is not valid JSON "
                            f"({exc}) — fix it, then re-run.",
                            file=sys.stderr,
                        )
                        return 1
                else:
                    mcp_json_data_venv = {}
                mcp_venv = mcp_json_data_venv.get("mcpServers", {})
                existing_entry = mcp_venv.get("strata")
                preserved_env = (
                    existing_entry.get("env", {}) if isinstance(existing_entry, dict) else {}
                )
                mcp_venv["strata"] = {
                    "command": str(venv_strata_mcp),
                    "env": preserved_env,
                }
                mcp_json_data_venv["mcpServers"] = mcp_venv
                mcp_json.write_text(
                    json.dumps(mcp_json_data_venv, indent=2) + "\n", encoding="utf-8"
                )
                print(f"  updated .mcp.json to use {venv_strata_mcp}")

    # -----------------------------------------------------------------------
    # Print next steps.
    # -----------------------------------------------------------------------
    if not diff_mode:
        single_scope, first_scope = _seeded_binding_hint()

        print()
        print("Done. Next steps:")
        print(f"  1. Edit {_rel(fleet_yaml)} for your team's structure")
        print()
        if single_scope:
            # Single-scope auto-bind (operator directive): a fresh install
            # must work with minimum friction — the seeded fleet has one
            # scope, so binding needs no export at all.
            print(
                f"  2. You're ready — open your harness; this session binds to "
                f"{first_scope!r} automatically."
            )
            print("     Export STRATA_AGENT_SCOPE only when the fleet grows past one scope.")
        else:
            print("  2. Bind your session — every agent works as one scope of the fleet:")
            print(f"       export STRATA_AGENT_SCOPE={first_scope}")
            print("       export STRATA_AGENT_SKILL=<your-skill>  # optional")
            print("     or run `strata launch` to be prompted interactively")
        print()
        next_step = 3
        if "claude-code" in resolved_harnesses:
            print(f"  {next_step}. Open Claude Code in this directory: claude")
            next_step += 1
        if "codex" in resolved_harnesses:
            if single_scope:
                print(
                    f"  {next_step}. Open Codex CLI in this directory: codex "
                    f"(env values in {_codex_config_path()} can stay empty for now)"
                )
            else:
                print(
                    f"  {next_step}. Fill in the env values in {_codex_config_path()}, "
                    "then open Codex CLI in this directory: codex"
                )
            next_step += 1

    # -----------------------------------------------------------------------
    # Step 9: offer to capture the judge key. Only at the very end of a
    # *successful* interactive register — --diff makes no writes, and a
    # settings.json merge failure below means this run didn't fully
    # succeed, so neither is "the end of a successful register".
    # -----------------------------------------------------------------------
    if not diff_mode and not settings_unreadable and not mcp_json_unreadable:
        print()
        _offer_judge_key_capture(project_root, skip_prompt=getattr(args, "yes", False))

    if settings_unreadable or mcp_json_unreadable:
        broken_paths = (
            (".claude/settings.json", settings_unreadable),
            (".mcp.json", mcp_json_unreadable),
        )
        broken = ", ".join(p for p, bad in broken_paths if bad)
        print(
            f"\nCompleted with 1 problem: {broken} could not be merged (invalid JSON — see above).",
            file=sys.stderr,
        )
        return 1
    return 0


# ---------------------------------------------------------------------------
# strata unregister — reverse the brownfield wiring (issue #53)
# ---------------------------------------------------------------------------
#
# Undoes exactly what `strata register` wired, honouring ADR 0005 Decision 6
# ("never delete or override user state") in reverse: every artifact is
# removed ONLY when it still byte-matches what register would have written.
# Anything the user has since edited is reported and left in place, and the
# run exits 1 so scripts can detect the partial case.
#
#   1. `.gitignore` managed block  — removed verbatim, other lines byte-stable.
#   2. `mcpServers.strata` entry    — removed from `.mcp.json` only if
#                                     identical to _MCP_ENTRY; a legacy
#                                     `.claude/settings.json` copy is cleaned
#                                     up the same way if still present.
#   3. the three vendored skills     — removed only if byte-identical to the
#                                     currently-shipped src/strata/_skills copy.
#   4. `.strata/` data               — memory, not wiring: left alone unless
#                                     --purge-data is passed.
#
# --dry-run prints every action with the same _glyph format and touches
# nothing.  Running against an already-clean project reports "nothing to do"
# per item and exits 0 (idempotent).


def _wired_harnesses(project_root: Path) -> list[str]:
    """Return every harness in :data:`install.KNOWN_HARNESSES` order that is
    currently WIRED in *project_root* — i.e. its markers are present in the
    files ``strata register`` writes, not merely installed on this machine.

    Shared by ``strata unregister``'s default harness resolution (Task 3) and
    ``strata launch``'s "exactly one harness wired" fallback (Task 5) — one
    definition of "wired" only.

    Codex is machine-scoped (``$CODEX_HOME/config.toml`` is shared by every
    project on the box), so its config alone is not project evidence: codex
    counts as WIRED here only when the machine config tables are present
    *and* this project's ``AGENTS.md`` carries the strata marker block
    (controller ruling, harness-parity final fix wave — see
    ``_codex_wired`` below).
    """
    import json  # noqa: PLC0415

    def _claude_code_wired() -> bool:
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
            _mcp_server_present(data)
            or _stop_hook_present(data)
            or _session_start_hook_present(data)
        )

    def _codex_wired() -> bool:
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

    checks = {"claude-code": _claude_code_wired, "codex": _codex_wired}
    return [h for h in install.KNOWN_HARNESSES if checks[h]()]


def cmd_unregister(args: argparse.Namespace) -> int:
    """Reverse `strata register`'s wiring — issue #53; harness-symmetric (Task 3).

    Removes each artifact register wired ONLY when it still byte-matches what
    the CURRENT or a known HISTORICAL release of register would have written
    (round-4 unregister fix, bug B — the same current-or-historical mechanism
    register's own self-update uses, so a project registered under an older
    Strata release is never misreported as "edited" just because a newer
    release ships different shipped content); genuinely user-edited
    artifacts are reported and left in place (ADR 0005 Decision 6, applied in
    reverse). Steps:

    1. `.gitignore` managed block     (removed verbatim, other lines untouched).
    2. per resolved harness: claude-code's `mcpServers.strata` entry + Stop
       hook, or codex's `[mcp_servers.strata]` table + Stop-hook block
       (each removed only if == the canonical entry it was merged with; for
       codex, removing the canonical `[mcp_servers.strata]` table also sweeps
       up any `[mcp_servers.strata.*]` subtables a third party — most notably
       the Codex CLI itself, writing per-tool approval state — appended
       after it, which are meaningless without the parent and otherwise
       orphan the entry and break Codex startup — round-4 unregister fix,
       bug A).
    3. the three vendored skills        (claude-code only; removed only if
       byte-identical to the current or a historical shipped version).
    4. `.strata/` data                  (left alone unless --purge-data).

    Harness resolution (symmetric with, but not identical to, register's):
    explicit `--harness` flags -> exactly those; no flags -> every harness
    whose wiring markers are currently present (what's WIRED, not what's
    installed/detected). A harness named explicitly but not wired prints a
    skip line and does not fail the run.

    --dry-run prints every action and touches nothing. Idempotent: an
    already-clean project reports "nothing to do" per item and exits 0.

    Exit code: 0 on success (including nothing-to-do); 1 when something the
    user asked to remove was left in place because it had been edited, so
    scripts can detect the partial case.
    """
    import json  # noqa: PLC0415

    path_arg: str | None = getattr(args, "path", None)
    project_root = Path(path_arg).resolve() if path_arg else Path.cwd().resolve()
    dry_run: bool = getattr(args, "dry_run", False)
    purge_data: bool = getattr(args, "purge_data", False)

    # -----------------------------------------------------------------------
    # Resolve which harness(es) to reverse (Task 3, multi-harness parity).
    # Unlike register (which defaults to everything *detected*), unregister
    # defaults to everything *wired* — what register's markers show is
    # actually present in this project, not what's installed on the machine.
    # Explicit --harness flags always win outright, even naming a harness
    # with nothing wired (that just prints a skip line below).
    # -----------------------------------------------------------------------
    harness_flags: list[str] | None = getattr(args, "harness", None)
    if harness_flags:
        resolved_harnesses: list[str] = list(dict.fromkeys(harness_flags))
    else:
        resolved_harnesses = _wired_harnesses(project_root)

    # Tracks whether any artifact the user asked to remove was left in place
    # (edited/modified) — drives the exit-1 partial-completion signal.
    left_in_place = False

    def _ok(message: str) -> None:
        print(f"  {_glyph('pass')} {message}")

    def _left(message: str) -> None:
        nonlocal left_in_place
        left_in_place = True
        print(f"  {_glyph('warn')} {message}", file=sys.stderr)

    def _would(present: str, past: str) -> str:
        return f"would {present}" if dry_run else past

    header = "strata unregister --dry-run  (no writes)" if dry_run else "strata unregister"
    print(f"{header}\nProject root: {project_root}")
    print()

    # -----------------------------------------------------------------------
    # Step 1: `.gitignore` managed block.
    # -----------------------------------------------------------------------
    gitignore = project_root / ".gitignore"
    if not gitignore.exists():
        _ok(".gitignore: nothing to do (no .gitignore)")
    else:
        original = gitignore.read_text(encoding="utf-8")
        new_text, status = _remove_gitignore_block(original)
        if status == "removed":
            if new_text.strip() == "":
                # The file is now empty. Register creates `.gitignore` when it
                # is absent, but that origin is not detectable from content
                # alone, so we leave the (now-empty) file rather than risk
                # deleting a file the user created. (design item 1)
                if not dry_run:
                    gitignore.write_text(new_text, encoding="utf-8")
                _ok(
                    f".gitignore: {_would('remove', 'removed')} managed Strata block "
                    "(file now empty — left in place; register's authorship is not detectable)"
                )
            else:
                if not dry_run:
                    gitignore.write_text(new_text, encoding="utf-8")
                _ok(f".gitignore: {_would('remove', 'removed')} managed Strata block")
        elif status == "edited":
            _left(
                ".gitignore: managed Strata block was edited — left in place "
                "(remove it by hand if you meant to)"
            )
        else:  # absent
            _ok(".gitignore: nothing to do (no managed Strata block)")

    def _unregister_claude_code() -> None:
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
                    legacy_mcp_servers.get("strata")
                    if isinstance(legacy_mcp_servers, dict)
                    else None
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
                    f"hook {_HOOK_SCRIPT_NAME}: {_would('remove', 'removed')} "
                    "(matched shipped version)"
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

    def _unregister_codex() -> None:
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
        agents_md = project_root / "AGENTS.md"
        if not agents_md.exists():
            _ok(f"{agents_md}: nothing to do (no AGENTS.md)")
        else:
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

    # -----------------------------------------------------------------------
    # Per-harness reversal loop (Task 3, multi-harness parity): mirrors
    # register's per-harness loop, one `== NAME ==` header per resolved
    # harness. Every resolved harness's helper runs unconditionally — the
    # marker gate (_WIRED_CHECK, above) only decides *resolution* on the
    # no-flags path (which harnesses to include at all); it is deliberately
    # NOT re-checked here. An explicitly-named harness must still be
    # reversible even when its settings.json/config.toml entries were
    # hand-deleted but its skills/hook script remain — the per-harness
    # helpers already print their own per-artifact "nothing to do" lines,
    # which is what satisfies a named-but-unwired harness's "skip line".
    # -----------------------------------------------------------------------
    _UNREGISTER_STEP = {
        "claude-code": _unregister_claude_code,
        "codex": _unregister_codex,
    }
    for _harness in resolved_harnesses:
        print(f"\n== {_harness} ==")
        _UNREGISTER_STEP[_harness]()

    # -----------------------------------------------------------------------
    # Step 4: `.strata/` data — memory, not wiring.
    # -----------------------------------------------------------------------
    strata_dir = project_root / ".strata"
    if not strata_dir.exists():
        _ok(".strata/: nothing to do (no workspace)")
    elif purge_data:
        if not dry_run:
            shutil.rmtree(strata_dir)
        verb = _would("purge", "purged")
        _ok(f".strata/: {verb} project memory (config, fleet.yaml, DB, summaries)")
    else:
        _ok(
            ".strata/: left in place — memory, not wiring "
            "(config, fleet.yaml, DB, summaries; pass --purge-data to remove)"
        )

    print()
    if left_in_place:
        print(
            "Completed with items left in place (edited artifacts were not removed — see above). "
            "Exit code 1.",
            file=sys.stderr,
        )
        return 1
    print("Done." if not dry_run else "Dry run complete — nothing was changed.")
    return 0


def _rmdir_if_empty(directory: Path) -> None:
    """Remove *directory* only when it exists and is empty. Never touches files."""
    try:
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# strata set-default-harness (Task 4) — records what `strata launch` starts.
# ---------------------------------------------------------------------------


def cmd_set_default_harness(args: argparse.Namespace) -> int:
    """Write ``default_harness`` under ``[launch]`` in ``.strata/config.toml``.

    Validates *args.harness_name* against :data:`install.KNOWN_HARNESSES`
    (exit 2 + the valid list otherwise) and requires a registered workspace
    (exit 1 + "run 'strata register' first" otherwise). The write is a
    textual read-modify-write (:func:`install.set_default_harness`): every
    other line in ``config.toml`` — including a pre-existing ``[launch]``
    table's other keys — survives byte-for-byte; a re-run replaces the value
    in place rather than duplicating the table.
    """
    name: str = args.harness_name
    if name not in install.KNOWN_HARNESSES:
        print(
            f"Unknown harness {name!r}. Valid harnesses: {', '.join(install.KNOWN_HARNESSES)}",
            file=sys.stderr,
        )
        return 2

    path_arg: str | None = getattr(args, "path", None)
    project_root = Path(path_arg).resolve() if path_arg else Path.cwd().resolve()
    config_path = project_root / ".strata" / "config.toml"
    if not config_path.exists():
        print(
            f"No .strata/config.toml found at {project_root} — run 'strata register' first.",
            file=sys.stderr,
        )
        return 1

    # read_bytes/write_bytes, not read_text/write_text: text-mode I/O does
    # universal-newline translation, which strips \r out of a CRLF file
    # before set_default_harness's CRLF-aware regexes ever see it — silently
    # neutering the CRLF preservation those regexes are built for (final fix
    # wave, item 2).
    current_text = config_path.read_bytes().decode("utf-8")
    new_text = install.set_default_harness(current_text, name)
    config_path.write_bytes(new_text.encode("utf-8"))

    print(f"default harness: {name} (used by 'strata launch')")
    return 0


# ---------------------------------------------------------------------------
# strata freshness-hook / freshness-evaluator — the turn-boundary contribution
# Stop-hook and its detached background evaluator (issue #112, WP3). Hidden
# subcommands: they are the engine the installed `.claude/hooks/strata-stop-hook`
# wrapper and its spawned child invoke, not commands a user runs by hand.
# ---------------------------------------------------------------------------


def cmd_freshness_hook(args: argparse.Namespace) -> int:
    """Run the Stop hook from Claude Code's stdin payload (issue #112).

    Reads the hook JSON on stdin, consults the session's #110 asymmetry
    counters, and either spawns a detached background evaluator (default) or
    emits the strict-mode block JSON on stdout. Always exits 0 — a broken hook
    must never break the user's session — so the return code is fixed at 0 and
    any strict-mode decision rides on stdout.
    """
    from strata.freshness import run_stop_hook  # noqa: PLC0415
    from strata.safe_paths import UnsafeIdError  # noqa: PLC0415

    stdin_text = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        run_stop_hook(stdin_text, out=sys.stdout)
    except UnsafeIdError as exc:
        # never break or block the session: say why nothing was recorded, and exit 0
        print(
            f"strata: the Stop hook did nothing: the session id is not safe ({exc})",
            file=sys.stderr,
        )
    return 0


def cmd_freshness_evaluator(args: argparse.Namespace) -> int:
    """Run the detached background evaluator for one stale session (issue #112).

    Reads the session transcript tail, drafts a possible contribution via the
    evaluator model, and either submits it through the judged contribute path or
    records a mechanical decline — resetting the session's asymmetry counters
    either way. Spawned detached by the Stop hook; always exits 0.
    """
    from strata.freshness import run_evaluator  # noqa: PLC0415

    run_evaluator(session_id=args.session_id, transcript_path=args.transcript_path)
    return 0


# ---------------------------------------------------------------------------
# strata session-start-hook — the READ-side trigger, symmetric with
# freshness-hook above. Hidden subcommand: it is the engine the installed
# `.claude/hooks/strata-session-start-hook` wrapper invokes, not a command a
# user runs by hand.
# ---------------------------------------------------------------------------


def _check_structure_emission(paths: object) -> Check:
    """Report ``remove_edge`` and ``reparent`` acts that still owe a receiver.

    An act is emitted when ``unemitted_receivers`` returns ``[]``.
    """
    if paths is None:
        return Check(
            name="Structure emission",
            kind="soft",
            passed=False,
            message="skipped — fix the project config check above first.",
            skipped=True,
        )
    db_file = Path(paths.db_path)
    if not db_file.exists():
        return Check(
            name="Structure emission",
            kind="soft",
            passed=False,
            message="skipped — see the Database check above.",
            skipped=True,
        )
    from strata.fleet_changes import unemitted_structure_acts  # noqa: PLC0415
    from strata.record_store import RecordStore  # noqa: PLC0415

    store: RecordStore | None = None
    missing: list[tuple[str, str]] | None = None
    try:
        store = RecordStore(str(db_file))
        missing = unemitted_structure_acts(store)
    except sqlite3.Error:
        missing = None
    finally:
        if store is not None:
            store.close()
    if missing is None:
        return Check(
            name="Structure emission",
            kind="soft",
            passed=False,
            message="skipped — see the Database check above.",
            skipped=True,
        )
    if not missing:
        return Check(
            name="Structure emission",
            kind="soft",
            passed=True,
            message="no remove_edge or reparent act is missing its change events.",
        )
    listed = ", ".join(f"{act_id} ({change_type})" for act_id, change_type in missing)
    return Check(
        name="Structure emission",
        kind="soft",
        passed=False,
        message=(
            f"{listed} — no change event carries this act. "
            "`strata fleet reemit <act_id>` emits for one act."
        ),
    )


def cmd_fleet(args: argparse.Namespace) -> int:
    """``strata fleet`` — apply or review fleet structure changes as the operator."""
    from strata.fleet_changes import cli_fleet

    # #210: ask a person for a new scope's purpose. --description, even blank, is the answer.
    if args.fleet_command == "add-scope" and args.description is None and _interactive_terminal():
        try:
            answer = input(
                "What is this scope's memory for? One line (Enter to skip). Without a "
                "description, the judge can't decline off-purpose notes.\n> "
            )
        except (EOFError, OSError):
            answer = ""
        except KeyboardInterrupt:
            print("\nCancelled; no scope added.", file=sys.stderr)  # on its own line, after ^C
            return 130
        args.description = answer.strip() or None

    return cli_fleet(args)


def cmd_session_start_hook(args: argparse.Namespace) -> int:
    """Print the SessionStart hook's read-side trigger instruction.

    Reads (and discards) the hook JSON on stdin — mirroring
    ``cmd_freshness_hook``'s stdin handling, though nothing here is
    load-bearing for what gets printed, unlike the Stop hook's asymmetry
    gate. Always exits 0 — a broken hook must never break the session.
    """
    if not sys.stdin.isatty():
        sys.stdin.read()

    from strata.session_start import run_session_start_hook  # noqa: PLC0415

    run_session_start_hook(out=sys.stdout)
    return 0


# ---------------------------------------------------------------------------
# Parser construction
# ---------------------------------------------------------------------------


def cmd_config_show(args: argparse.Namespace) -> int:
    """``strata config show [--json]``: every setting in effect and where it comes from."""
    from strata import config_report  # noqa: PLC0415
    from strata.project_config import ProjectConfigError  # noqa: PLC0415

    try:
        table = config_report.rows()
    except ProjectConfigError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    print(json.dumps({"settings": table}, indent=2) if args.json else
          config_report.format_rows(table))  # fmt: skip
    notice = config_report.batch_cap_notice()
    if notice:  # stderr beside --json, so the output stays one JSON document
        print(notice, file=sys.stderr if args.json else sys.stdout)
    return 0


def _setting_line(row: dict) -> str:
    line = f"{row['key']} = {row['value']}  ({row['source']})"
    if row["ignored"]:
        line += f"; ignored: {row['ignored']}"
    if row["restart"]:
        line += "; a change takes effect after restart"
    return line


def cmd_config_get(args: argparse.Namespace) -> int:
    """``strata config get KEY``."""
    from strata.config_write import normalise_key  # noqa: PLC0415
    from strata.settings_view import view  # noqa: PLC0415

    key = normalise_key(args.key)
    row = next((r for r in view() if r["key"] == key), None)
    if row is None:
        print(f"There is no setting {key!r}. `strata config show` lists them.", file=sys.stderr)
        return 1
    print(_setting_line(row))
    return 0


def _config_written(args: argparse.Namespace, write) -> int:  # noqa: ANN001
    from strata.config_write import ConfigWriteError, normalise_key  # noqa: PLC0415
    from strata.settings import get_settings  # noqa: PLC0415
    from strata.settings_view import view  # noqa: PLC0415

    key = normalise_key(args.key)
    try:
        path = write(key)
    except ConfigWriteError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    get_settings.cache_clear()
    row = next(r for r in view() if r["key"] == key)
    print(f"{path}: {_setting_line(row).replace('a change takes', 'takes')}")
    return 0


def cmd_config_set(args: argparse.Namespace) -> int:
    """``strata config set KEY VALUE`` or ``KEY --from-environment``."""
    from strata.config_write import copy_from_environment, set_setting  # noqa: PLC0415

    if (args.value is None) != args.from_environment:
        print("Give a value or --from-environment, not both.", file=sys.stderr)
        return 1
    if args.from_environment:
        return _config_written(args, copy_from_environment)
    return _config_written(args, lambda key: set_setting(key, args.value))


def cmd_config_unset(args: argparse.Namespace) -> int:
    """``strata config unset KEY``."""
    from strata.config_write import unset_setting  # noqa: PLC0415

    return _config_written(args, unset_setting)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="strata",
        description="Strata — shared memory for agent fleets.",
    )
    parser.add_argument("--version", action="version", version=f"strata {__version__}")

    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p_start = sub.add_parser("start", help="Migrate, auto-seed fleet.yaml, and run the backend.")
    p_start.add_argument("--host", default="127.0.0.1")
    p_start.add_argument("--port", type=int, default=8000)
    p_start.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload.")
    p_start.add_argument(
        "--require-token",
        action="store_true",
        help=(
            "Make a random token for this run, print a link that carries it, and require it on "
            "every API route. Also settable as require_token under [console] in "
            ".strata/config.toml; nothing turns it off except editing that file."
        ),
    )
    p_start.add_argument(
        "--accept-network-risk",
        action="store_true",
        help=(
            "Shorten the warning for a non-loopback --host to one line. It never hides the "
            "warning and changes no check. Also settable under [console] in config.toml."
        ),
    )
    p_start.add_argument(
        "--allowed-host",
        action="append",
        default=[],
        metavar="NAME",
        help=(
            "Accept this Host name as this Console's own (for example a proxy's name). Repeatable."
        ),
    )
    p_start.add_argument("--db", help=f"DB path (default: {_default_hint(_db_path_default)}).")
    p_start.add_argument(
        "--skip-upgrade-check",
        action="store_true",
        help=(
            "Bypass the V1→V1.2 upgrade guard. Use only after you have already "
            "run `strata export-fleet`, or on a fresh install."
        ),
    )
    p_start.add_argument(
        "--skip-preflight",
        action="store_true",
        dest="skip_preflight",
        help="Bypass all preflight prerequisite checks.",
    )
    p_start.set_defaults(func=cmd_start)

    p_migrate = sub.add_parser("migrate", help="Apply pending SQLite migrations.")
    p_migrate.add_argument("--db", help=f"DB path (default: {_default_hint(_db_path_default)}).")
    p_migrate.set_defaults(func=cmd_migrate)

    p_bootstrap = sub.add_parser("bootstrap", help="Validate fleet.yaml (no DB writes).")
    p_bootstrap.add_argument(
        "--config", help=f"Config path (default: {_default_hint(_fleet_config_default)})."
    )
    p_bootstrap.add_argument("--db", help="Ignored (kept for backward compatibility).")
    p_bootstrap.set_defaults(func=cmd_bootstrap)

    p_scopes = sub.add_parser("scopes", help="List the fleet's active scopes.")
    p_scopes.add_argument(
        "--json", action="store_true", help="Print what the Console gets, with counts per scope."
    )
    p_scopes.set_defaults(func=cmd_scopes)

    p_summary = sub.add_parser("summary", help="Print a scope's curated summary.")
    p_summary.add_argument("scope_id")
    p_summary.set_defaults(func=cmd_summary)

    p_record = sub.add_parser(
        "record", help="Print a page of a scope's record (contributions + judgments)."
    )
    p_record.add_argument("scope_id")
    p_record.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Contributions per page (default: STRATA_RECORD_PAGE_SIZE).",
    )
    p_record.add_argument(
        "--before",
        default=None,
        help="Cursor: show contributions older than this contribution id.",
    )
    p_record.add_argument(
        "--swept",
        action="store_true",
        help=(
            "Print the scope's correction withdrawals instead (every withdrawal "
            "a correction sweep made, newest first, with its claim/correcting "
            "text, how it was withdrawn, and whether it's been restored)."
        ),
    )
    p_record.add_argument(
        "--admitted-not-in-summary",
        action="store_true",
        dest="admitted_not_in_summary",
        help=(
            "Show only admitted contributions that are no longer in the scope's current "
            "summary (judged from the stored lineage, not from the text)."
        ),
    )
    p_record.set_defaults(func=cmd_record)

    p_contribution = sub.add_parser(
        "contribution",
        help="Print one contribution by id: its state, verdict and note status.",
    )
    p_contribution.add_argument("contribution_id", help="A contribution id (c_...).")
    p_contribution.add_argument(
        "--json",
        action="store_true",
        help="Print the keys strata_read_contribution returns, as JSON.",
    )
    p_contribution.set_defaults(func=cmd_contribution)

    p_attention = sub.add_parser(
        "attention", help="List what needs you: faults, and decisions that wait for you."
    )
    p_attention.add_argument("--scope", default=None, help="One scope (default: every scope).")
    p_attention.add_argument(
        "--settled", action="store_true", help="List what you marked as handled instead."
    )
    p_attention.add_argument("--json", action="store_true", help="Print as JSON.")
    p_attention.set_defaults(func=cmd_attention)

    p_knowledge = sub.add_parser("knowledge", help="What a scope holds, grouped by subject.")
    p_knowledge.add_argument("scope", help="The scope id.")
    p_knowledge.add_argument("--json", action="store_true", help="Print as JSON.")
    p_knowledge.set_defaults(func=cmd_knowledge)

    p_search = sub.add_parser(
        "search", help="Search what scopes hold, what they read from others, and the record."
    )
    p_search.add_argument("q", metavar="text", help="What to look for, 2 to 200 characters.")
    p_search.add_argument("--scope", default=None, help="One scope (default: every scope).")
    p_search.add_argument(
        "--limit",
        type=int,
        default=100,
        help="How many results each group gives, the newest first (default 100, at most 500).",
    )
    p_search.add_argument("--json", action="store_true", help="Print as JSON.")
    p_search.set_defaults(func=cmd_search)

    p_binds = sub.add_parser("binds", help="The scopes that receive a directive.")
    p_binds.add_argument("id", help="A directive's id (c_..., or op_... for the operator's).")
    p_binds.add_argument("--json", action="store_true", help="Print as JSON.")
    p_binds.set_defaults(func=cmd_binds)

    p_perspective = sub.add_parser("perspective", help="How big what a scope's agents read is.")
    p_perspective.add_argument("scope", help="The scope id.")
    p_perspective.add_argument(
        "--sizes",
        action="store_true",
        required=True,
        help="Words, bytes and estimated tokens of each part, and the total.",
    )
    p_perspective.add_argument("--json", action="store_true", help="Print as JSON.")
    p_perspective.set_defaults(func=cmd_perspective)

    p_removals = sub.add_parser(
        "removals", help="List what left memory: directives and context lines, with the cause."
    )
    p_removals.add_argument("--scope", default=None, help="One scope (default: every scope).")
    p_removals.add_argument("--since", default=None, help="From this date, YYYY-MM-DD.")
    p_removals.add_argument("--until", default=None, help="Up to this date, YYYY-MM-DD.")
    p_removals.add_argument("--json", action="store_true", help="Print as JSON.")
    p_removals.set_defaults(func=cmd_removals)

    p_left = sub.add_parser(
        "left-memory", help="List what left memory or never got in, newest first, with the cause."
    )
    p_left.add_argument("--scope", default=None, help="One scope (default: every scope).")
    p_left.add_argument("--since", default=None, help="From this date, YYYY-MM-DD.")
    p_left.add_argument("--until", default=None, help="Up to this date, YYYY-MM-DD.")
    p_left.add_argument(
        "--states",
        default=None,
        help="Only these, with commas between: removed, declined, rejected, lapsed, "
        "judge_failed, dismissed (default: all).",
    )
    p_left.add_argument(
        "--limit", type=int, default=50, help="How many to list (default 50, at most 500)."
    )
    p_left.add_argument(
        "--before", default=None, help="Go on from here: the next_before of the page before."
    )
    p_left.add_argument("--json", action="store_true", help="Print as JSON.")
    p_left.set_defaults(func=cmd_left_memory)

    p_history = sub.add_parser("history", help="What happened to one note or directive.")
    p_history.add_argument("item_id", help="A contribution or directive id (c_...).")
    p_history.add_argument("--json", action="store_true", help="Print as JSON.")
    p_history.set_defaults(func=cmd_history)

    p_starts = sub.add_parser("scope-starts", help="When each scope started.")
    p_starts.add_argument("--json", action="store_true", help="Print as JSON.")
    p_starts.set_defaults(func=cmd_scope_starts)

    p_config = sub.add_parser("config", help="The settings in effect.")
    config_sub = p_config.add_subparsers(dest="config_command", required=True)
    p_config_show = config_sub.add_parser(
        "show", help="Every setting, its value and where it comes from."
    )
    p_config_show.add_argument("--json", action="store_true", help="Print as JSON.")
    p_config_show.set_defaults(func=cmd_config_show)
    p_config_get = config_sub.add_parser("get", help="One setting and where it comes from.")
    p_config_get.add_argument("key", help='As `config show` names it, or "section.name".')
    p_config_get.set_defaults(func=cmd_config_get)
    p_config_set = config_sub.add_parser("set", help="Write a setting into .strata/config.toml.")
    p_config_set.add_argument("key")
    p_config_set.add_argument("value", nargs="?")
    p_config_set.add_argument(
        "--from-environment",
        action="store_true",
        help="Copy the value the environment or .env gives into the file.",
    )
    p_config_set.set_defaults(func=cmd_config_set)
    p_config_unset = config_sub.add_parser("unset", help="Take a setting out of the file.")
    p_config_unset.add_argument("key")
    p_config_unset.set_defaults(func=cmd_config_unset)

    p_status = sub.add_parser(
        "status",
        help="Show per-scope memory-freshness (read-vs-contribute staleness).",
    )
    p_status.add_argument(
        "--window-days",
        type=int,
        default=None,
        dest="window_days",
        help="Recency window in days for the staleness metric (default: 30).",
    )
    p_status.set_defaults(func=cmd_status)

    global _stats_parser
    p_stats = sub.add_parser("stats", help="Engine metrics computed from session state.")
    _stats_parser = p_stats
    p_stats.set_defaults(func=cmd_stats_root)
    stats_sub = p_stats.add_subparsers(dest="stats_command", metavar="<stats-command>")
    p_stats_wb = stats_sub.add_parser(
        "writeback",
        help="Write-back rate: sessions with at least one contribution, by harness.",
    )
    p_stats_wb.add_argument(
        "--since",
        default=None,
        metavar="ISO",
        help="Only sessions that connected at or after this ISO 8601 date/time.",
    )
    p_stats_wb.add_argument(
        "--include-open",
        action="store_true",
        help="Also count sessions that have not ended (default: ended sessions only).",
    )
    p_stats_wb.add_argument(
        "--idle-window",
        default=None,
        metavar="DURATION",
        help=(
            "A session with no recorded end counts as ended once idle this long "
            "(e.g. 30m, 24h, 2d, 90s; default 24h, or STRATA_SESSION_IDLE_WINDOW_SECONDS)."
        ),
    )
    p_stats_wb.add_argument("--json", action="store_true", help="Print the report as JSON.")
    p_stats_wb.add_argument(
        "--export",
        default=None,
        metavar="PATH",
        help="Write one JSON line per session ({session_id, harness, outcome, accepted_count}).",
    )
    p_stats_wb.set_defaults(func=cmd_stats_writeback)

    p_stats_judge = stats_sub.add_parser(
        "judge",
        help="Judge calls, tokens, and cost by scope, call kind, and day.",
    )
    p_stats_judge.add_argument(
        "--since",
        default=None,
        metavar="ISO",
        help="Only calls at or after this ISO 8601 date or time.",
    )
    p_stats_judge.add_argument(
        "--scope",
        default=None,
        metavar="SCOPE",
        help="Only calls recorded for this scope id.",
    )
    p_stats_judge.add_argument("--json", action="store_true", help="Print the report as JSON.")
    p_stats_judge.set_defaults(func=cmd_stats_judge)

    p_stats_forget = stats_sub.add_parser(
        "forgetting",
        help="Scope retirements and candidates. Operator items are left out.",
    )
    p_stats_forget.add_argument(
        "--scope",
        default=None,
        metavar="SCOPE",
        help="Only this scope. Omit for every active scope.",
    )
    p_stats_forget.add_argument("--json", action="store_true", help="Print the report as JSON.")
    p_stats_forget.set_defaults(func=cmd_stats_forgetting)

    p_stats_memory = stats_sub.add_parser(
        "memory",
        help="Memory metrics (counters, rule changes, inherited words) and open size alerts.",
    )
    p_stats_memory.add_argument(
        "--since",
        type=int,
        default=30,
        metavar="DAYS",
        help="Window in days (default: 30).",
    )
    p_stats_memory.add_argument(
        "--scope", default=None, metavar="SCOPE", help="Only this scope. Omit for every scope."
    )
    p_stats_memory.add_argument("--json", action="store_true", help="Print the report as JSON.")
    p_stats_memory.set_defaults(func=cmd_stats_memory)

    p_review = sub.add_parser(
        "review-pass",
        help="Audit the store and report (never deletes); 'enable', 'disable', 'status' switch it.",
    )
    p_review.add_argument("--scope", action="append", help="Only this scope (repeatable).")
    p_review.add_argument("--no-judge", action="store_true", help="SQL checks only: no model call.")
    p_review.add_argument("--json", action="store_true", help="Print JSON.")
    p_review.add_argument("--trigger", choices=["manual", "counter"], default="manual")
    p_review.add_argument("--pass-id", default=None, help=argparse.SUPPRESS)
    p_review.set_defaults(func=cmd_review_pass)
    review_sub = p_review.add_subparsers(dest="review_pass_command", metavar="<switch>")
    p_rp_enable = review_sub.add_parser("enable", help="Turn the counter trigger on.")
    p_rp_enable.add_argument("--every", type=int, default=None, help="Judgments between passes.")
    p_rp_enable.set_defaults(func=cmd_review_pass)
    review_sub.add_parser("disable", help="Turn the counter trigger off.").set_defaults(
        func=cmd_review_pass
    )
    p_rp_reports = review_sub.add_parser("reports", help="Handle the reports a pass delivered.")
    reports_sub = p_rp_reports.add_subparsers(dest="reports_command", required=True)
    p_rp_dismiss = reports_sub.add_parser("dismiss", help="Close an open report, with a reason.")
    p_rp_dismiss.add_argument("report_id")
    p_rp_dismiss.add_argument("--reason", required=True, help="Why it is closed.")
    p_rp_dismiss.set_defaults(func=cmd_review_pass)
    p_rp_status = review_sub.add_parser(
        "status", help="Show the switch and the next trigger point."
    )
    p_rp_status.add_argument("--json", action="store_true")
    p_rp_status.set_defaults(func=cmd_review_pass)

    p_skills = sub.add_parser("skills", help="Show or edit a skill's text (operator).")
    skills_sub = p_skills.add_subparsers(dest="skills_command", required=True)
    p_skills_show = skills_sub.add_parser("show", help="Print a skill file.")
    p_skills_show.add_argument("name")
    p_skills_show.set_defaults(func=cmd_skills)
    p_skills_edit = skills_sub.add_parser(
        "edit", help="Replace a skill file, or make one with --new. The old text is backed up."
    )
    p_skills_edit.add_argument("name")
    p_skills_edit.add_argument("--new", action="store_true", help="Make a new skill.")
    p_skills_edit.add_argument("--from-file", required=True, help="The whole new SKILL.md.")
    p_skills_edit.add_argument("--reason", required=True, help="Why; it is recorded.")
    p_skills_edit.set_defaults(func=cmd_skills)

    p_health = sub.add_parser(
        "health",
        help="Notes, judge use and sessions per day, and since when each scope learned nothing.",
        description="Notes, judge use and sessions per UTC day, and since when each scope learned "
        "nothing. Reads only.",
    )
    p_health.add_argument("--since", help="First day, YYYY-MM-DD (default: 30 days back).")
    p_health.add_argument("--until", help="Last day, YYYY-MM-DD (default: today).")
    p_health.add_argument("--scope", help="One scope only.")
    p_health.add_argument("--json", action="store_true", help="Print what GET /health answers.")
    p_health.add_argument(
        "--compare-version", help="Compare before and from when a version was first seen."
    )
    p_health.add_argument("--compare-date", help="Compare before and from a day, YYYY-MM-DD.")
    p_health.add_argument("--days", type=int, default=14, help="Days on each side of a comparison.")
    p_health.set_defaults(func=cmd_health)

    p_digest = sub.add_parser(
        "digest",
        help="One read-only report for the operator: what changed, what waits, scope health.",
    )
    p_digest.add_argument(
        "--since", default=None, help="Start of the window, YYYY-MM-DD (default: digest_days)."
    )
    p_digest.add_argument("--json", action="store_true", help="Print the report as JSON.")
    p_digest.set_defaults(func=cmd_digest)

    p_doctor = sub.add_parser(
        "doctor",
        help="Diagnose a project's Strata wiring: config, DB, fleet, install, binding.",
    )
    p_doctor.set_defaults(func=cmd_doctor)

    p_judge_check = sub.add_parser(
        "judge-check",
        help=(
            "Measure the configured judge against the frozen judge-check set. "
            "Prints the engine's cost estimate and asks y/N unless --yes."
        ),
    )
    p_judge_check.add_argument(
        "--reps",
        type=int,
        default=3,
        help="Repetitions of each item (default: 3).",
    )
    p_judge_check.add_argument(
        "--max-usd",
        type=float,
        default=None,
        dest="max_usd",
        help="Stop the run when the next call would pass this many dollars.",
    )
    p_judge_check.add_argument(
        "--price",
        default=None,
        help=(
            "Input,output[,cache read] dollars per million tokens "
            "(for example 0.22,0.88). Wins over the provider listing."
        ),
    )
    p_judge_check.add_argument(
        "--yes",
        action="store_true",
        help="Run without asking y/N.",
    )
    p_judge_check.add_argument(
        "--out",
        default=None,
        help="Also write the JSON report to this path.",
    )
    p_judge_check.add_argument(
        "--compare",
        default=None,
        metavar="REPORT",
        help=(
            "Compare this run with a saved report using the strict flags "
            "already stored on each per_item. Does not re-grade that report."
        ),
    )
    from strata.judgecheck.cli import cmd_judge_check

    p_judge_check.set_defaults(func=cmd_judge_check)

    # -------------------------------------------------------------------
    # strata operator — ADR 0008 D1's local entry surface: publish/supersede/
    # retire operator memory, or (via a 'c_' id) correct a scope's native
    # memory in person.
    # -------------------------------------------------------------------
    global _operator_parser
    p_operator = sub.add_parser(
        "operator",
        help=(
            "Operator stratum: publish/supersede/retire operator memory, or "
            "correct a scope's native memory in person."
        ),
    )
    _operator_parser = p_operator
    p_operator.set_defaults(func=cmd_operator_root)
    operator_sub = p_operator.add_subparsers(dest="operator_command", metavar="<operator-command>")

    p_op_publish = operator_sub.add_parser(
        "publish", help="Publish a new operator memory item attached at a scope."
    )
    p_op_publish.add_argument("scope_id")
    p_op_publish.add_argument("--content", required=True, help="Verbatim operator memory text.")
    p_op_publish.add_argument("--subject", default=None, help="Optional short subject line.")
    publish_ends = p_op_publish.add_mutually_exclusive_group()
    publish_ends.add_argument("--until", default=None, metavar="DATE", help="End date, YYYY-MM-DD.")
    publish_ends.add_argument("--when", default=None, metavar="TEXT", help="Judged end condition.")
    p_op_publish.set_defaults(func=cmd_operator_publish)

    p_op_supersede = operator_sub.add_parser(
        "supersede",
        help=(
            "Supersede an operator item ('op_' id) or a scope's native "
            "directive ('c_' id) in person."
        ),
    )
    p_op_supersede.add_argument("scope_id")
    p_op_supersede.add_argument(
        "id", help="An 'op_...' operator item id or a 'c_...' directive id."
    )
    p_op_supersede.add_argument("--content", required=True, help="Verbatim replacement content.")
    p_op_supersede.add_argument("--subject", default=None, help="Optional short subject line.")
    supersede_ends = p_op_supersede.add_mutually_exclusive_group()
    supersede_ends.add_argument(
        "--until", default=None, metavar="DATE", help="End date, only for an op_ id."
    )
    supersede_ends.add_argument(
        "--when", default=None, metavar="TEXT", help="Judged end condition, only for an op_ id."
    )
    p_op_supersede.add_argument(
        "--reason", default=None, metavar="TEXT", help="Optional; kept in the history of both ids."
    )
    p_op_supersede.set_defaults(func=cmd_operator_supersede)

    p_op_retire = operator_sub.add_parser(
        "retire",
        help=(
            "Retire an operator item ('op_' id) or a scope's native directive "
            "('c_' id) in person, without replacement."
        ),
    )
    p_op_retire.add_argument("scope_id")
    p_op_retire.add_argument("id", help="An 'op_...' operator item id or a 'c_...' directive id.")
    p_op_retire.add_argument("--reason", default=None, help="Optional free-text rationale.")
    p_op_retire.set_defaults(func=cmd_operator_retire)

    p_op_clear_end = operator_sub.add_parser(
        "clear-end", help="Remove a directive's end condition; the directive stays."
    )
    p_op_clear_end.add_argument("scope_id")
    p_op_clear_end.add_argument("id", help="The 'c_...' directive id.")
    p_op_clear_end.set_defaults(func=cmd_operator_clear_end)

    p_op_dismiss_note = operator_sub.add_parser(
        "dismiss-note", help="Close a note that was never judged. It stays in the record."
    )
    p_op_dismiss_note.add_argument("contribution_id")
    p_op_dismiss_note.add_argument("--reason", required=True)
    p_op_dismiss_note.set_defaults(func=cmd_operator_dismiss_note)

    p_op_restore_directive = operator_sub.add_parser(
        "restore-directive",
        help="Restore a retired directive under its original id and bytes (operator).",
    )
    p_op_restore_directive.add_argument("scope_id")
    p_op_restore_directive.add_argument("directive_id")
    p_op_restore_directive.add_argument("--reason", required=True, help="Why it is restored.")
    p_op_restore_directive.set_defaults(func=cmd_operator_restore_directive)

    p_op_retire_item = operator_sub.add_parser(
        "retire-item",
        help="Retire an operator item, optionally as a release or a retraction.",
    )
    p_op_retire_item.add_argument("scope_id")
    p_op_retire_item.add_argument("id", help="An 'op_...' operator item id.")
    p_op_retire_item.add_argument(
        "--kind",
        choices=("currency", "correction"),
        default=None,
        help="currency (a release) or correction (a retraction). Requires --notice.",
    )
    p_op_retire_item.add_argument(
        "--notice",
        default=None,
        help="Notice readers get. Requires --kind.",
    )
    p_op_retire_item.set_defaults(func=cmd_operator_retire_item)

    p_op_candidates = operator_sub.add_parser(
        "candidates",
        help="List open candidates on operator items.",
    )
    p_op_candidates.add_argument(
        "--scope",
        default=None,
        metavar="S",
        help="Only candidates attached at this scope.",
    )
    p_op_candidates.set_defaults(func=cmd_operator_candidates)

    p_op_dismiss = operator_sub.add_parser(
        "dismiss-candidate",
        help="Snooze one operator-item candidate.",
    )
    p_op_dismiss.add_argument("id", help="The candidate id.")
    p_op_dismiss.add_argument("--reason", required=True, help="Why it is snoozed.")
    p_op_dismiss.add_argument(
        "--days",
        type=int,
        required=True,
        help="Snooze length, an integer from 1 to 365.",
    )
    p_op_dismiss.set_defaults(func=cmd_operator_dismiss_candidate)

    p_op_restore = operator_sub.add_parser(
        "restore",
        help=(
            "Restore a published item a correction sweep wrongly withdrew, "
            "under its original id and bytes — unjudged: the operator decides; "
            "the Console shows the refuted claim beside the item."
        ),
    )
    p_op_restore.add_argument("scope_id")
    p_op_restore.add_argument("item_id", help="The 'pub_...' id of the withdrawn item to restore.")
    p_op_restore.add_argument("--reason", default=None, help="Optional free-text rationale.")
    p_op_restore.set_defaults(func=cmd_operator_restore)

    p_op_show = operator_sub.add_parser(
        "show", help="Print operator memory verbatim, plus the health signal."
    )
    p_op_show.add_argument(
        "scope_id",
        nargs="?",
        default=None,
        help="Attachment scope to show. Omit to show every attachment scope + totals.",
    )
    p_op_show.set_defaults(func=cmd_operator_show)

    global _operator_review_parser
    p_op_review = operator_sub.add_parser(
        "review",
        help="Dispose of the directive changes a human-review scope holds.",
    )
    _operator_review_parser = p_op_review
    p_op_review.set_defaults(func=cmd_operator_review_root)
    review_sub = p_op_review.add_subparsers(dest="review_command", metavar="<review-command>")
    p_op_review_list = review_sub.add_parser(
        "list", help="Show the held count and the age of the oldest held item."
    )
    p_op_review_list.add_argument("--scope", default=None, help="Only this scope's held items.")
    p_op_review_list.set_defaults(func=cmd_operator_review_list)
    p_op_review_show = review_sub.add_parser(
        "show", help="Show a held condense: its proposed text and the notes it dropped."
    )
    p_op_review_show.add_argument("id")
    p_op_review_show.set_defaults(func=cmd_operator_review_show)
    p_op_review_approve = review_sub.add_parser(
        "approve",
        help="Enact a held item (the judge's ops unchanged, after a mechanical re-check).",
    )
    p_op_review_approve.add_argument(
        "id", help="A held contribution id (c_...) or request (rr_...)."
    )
    p_op_review_approve.set_defaults(func=cmd_operator_review_approve)
    p_op_review_reject = review_sub.add_parser(
        "reject", help="Reject a held item. The reason is recorded and reaches the scope."
    )
    p_op_review_reject.add_argument("id")
    p_op_review_reject.add_argument("--reason", required=True)
    p_op_review_reject.set_defaults(func=cmd_operator_review_reject)

    global _operator_evidence_parser
    p_op_alerts = operator_sub.add_parser(
        "alerts",
        help="List the open alerts, newest first ('alerts ack <id> --reason TEXT' acknowledges).",
    )
    p_op_alerts.add_argument("--all", action="store_true", help="Include closed and acknowledged.")
    p_op_alerts.add_argument("--json", action="store_true", help="Print JSON.")
    p_op_alerts.set_defaults(func=cmd_operator_alerts)
    alerts_sub = p_op_alerts.add_subparsers(dest="alerts_command", metavar="<alerts-command>")
    p_op_alerts_ack = alerts_sub.add_parser("ack", help="Acknowledge an open alert, with a reason.")
    p_op_alerts_ack.add_argument("alert_id")
    p_op_alerts_ack.add_argument("--reason", required=True)
    p_op_alerts_ack.set_defaults(func=cmd_operator_alerts)

    p_op_attention = operator_sub.add_parser(
        "attention", help="Mark an entry of 'strata attention' as handled."
    )
    op_attention_sub = p_op_attention.add_subparsers(
        dest="attention_command", metavar="<attention-command>", required=True
    )
    p_op_settle = op_attention_sub.add_parser(
        "settle", help="Take an entry off the list, with a reason. Memory stays as it is."
    )
    p_op_settle.add_argument("id", help="The id in the command 'strata attention' prints.")
    p_op_settle.add_argument("--reason", required=True)
    p_op_settle.set_defaults(func=cmd_operator_attention_settle)

    p_op_rejudge = operator_sub.add_parser(
        "rejudge", help="Have a note judged again that has no verdict because the judge failed."
    )
    p_op_rejudge.add_argument("id", help="The note's id (c_...).")
    p_op_rejudge.set_defaults(func=cmd_operator_rejudge)

    p_op_pending = operator_sub.add_parser(
        "pending",
        help="List the pending items that escalated (a scope left them open too long).",
    )
    p_op_pending.add_argument("--scope", default=None, help="Only this scope's items.")
    p_op_pending.add_argument("--json", action="store_true", help="Print JSON.")
    p_op_pending.set_defaults(func=cmd_operator_pending)

    p_op_evidence = operator_sub.add_parser(
        "evidence",
        help="List operator_evidence rows, shown with the directive each concerns.",
    )
    _operator_evidence_parser = p_op_evidence
    p_op_evidence.set_defaults(func=cmd_operator_evidence_root)
    evidence_sub = p_op_evidence.add_subparsers(
        dest="evidence_command", metavar="<evidence-command>"
    )

    p_op_evidence_list = evidence_sub.add_parser(
        "list", help="List operator_evidence rows (default: unseen only)."
    )
    p_op_evidence_list.add_argument(
        "scope_id",
        nargs="?",
        default=None,
        help="Attachment scope to filter to. Omit to show every attachment scope.",
    )
    p_op_evidence_list.add_argument(
        "--all", action="store_true", help="Include already-seen evidence, not just unseen."
    )
    p_op_evidence_list.set_defaults(func=cmd_operator_evidence)

    p_op_evidence_seen = evidence_sub.add_parser(
        "seen", help="Mark one evidence row seen — an explicit operator act, never a bare read."
    )
    p_op_evidence_seen.add_argument("evidence_id")
    p_op_evidence_seen.set_defaults(func=cmd_operator_evidence_seen)

    # -------------------------------------------------------------------
    # strata publication — ADR 0007's local entry surface: show a scope's
    # (or every scope's) publication artifact verbatim, or bootstrap a
    # scope's initial publication (ADR 0007 D4).
    # -------------------------------------------------------------------
    global _publication_parser
    p_publication = sub.add_parser(
        "publication",
        help=("Show a scope's publication artifact, or bootstrap its initial publication."),
    )
    _publication_parser = p_publication
    p_publication.set_defaults(func=cmd_publication_root)
    publication_sub = p_publication.add_subparsers(
        dest="publication_command", metavar="<publication-command>"
    )

    p_pub_show = publication_sub.add_parser(
        "show",
        help="Print a scope's publication artifact verbatim (or every scope that publishes).",
    )
    p_pub_show.add_argument(
        "scope_id",
        nargs="?",
        default=None,
        help="Scope whose publication to show. Omit to show every scope that publishes.",
    )
    p_pub_show.set_defaults(func=cmd_publication_show)

    p_pub_bootstrap = publication_sub.add_parser(
        "bootstrap",
        help="Bootstrap a scope's initial publication from its current summary.",
    )
    p_pub_bootstrap.add_argument("scope_id")
    p_pub_bootstrap.set_defaults(func=cmd_publication_bootstrap)

    p_launch = sub.add_parser(
        "launch",
        help="Resolve scope/skill binding and exec claude with STRATA_AGENT_* set.",
    )
    p_launch.add_argument(
        "scope_id",
        nargs="?",
        help="Target scope ID. Omit to use .strata-role or interactive picker.",
    )
    p_launch.add_argument(
        "--skill",
        help="Override resolved skill (must be in permitted_skills when that list is set).",
    )
    p_launch.add_argument(
        "--session",
        help="Override auto-generated session ID.",
    )
    p_launch.add_argument(
        "--skip-refresh",
        action="store_true",
        dest="skip_refresh",
        help=(
            "Skip the pre-session manager-refresh step. "
            "Use when the API key is unavailable or for debugging."
        ),
    )
    p_launch.add_argument(
        "--skip-preflight",
        action="store_true",
        dest="skip_preflight",
        help="Bypass all preflight prerequisite checks.",
    )
    p_launch.add_argument(
        "--harness",
        dest="harness",
        choices=install.KNOWN_HARNESSES,
        default=None,
        help=(
            "Harness to start. Default: the project's recorded default "
            "(`strata set-default-harness`); else the single harness wired in "
            "this project, if exactly one is; else claude-code. 'codex' "
            "currently exits 1 — `strata launch` cannot bind Codex, whose MCP server "
            "does not inherit your shell (see README 'Using Strata with Codex CLI')."
        ),
    )
    p_launch.set_defaults(func=cmd_launch)

    p_refresh = sub.add_parser(
        "refresh",
        help=(
            "Judge a scope's pending input changes now (normally drained by the "
            "MCP server on bind or read)."
        ),
    )
    p_refresh.add_argument(
        "scope",
        nargs="?",
        help="The scope to refresh. Omit and pass --all to refresh the whole fleet.",
    )
    p_refresh.add_argument(
        "--all",
        action="store_true",
        help="Refresh every active scope, root-first (broader strata before narrower).",
    )
    p_refresh.set_defaults(func=cmd_refresh)

    p_export = sub.add_parser(
        "export-fleet",
        help="Export V1 fleet tables to fleet.yaml for V1.2 upgrade.",
    )
    p_export.add_argument("--db", help=f"V1 DB path (default: {_default_hint(_db_path_default)}).")
    p_export.add_argument(
        "--out",
        help=f"Output fleet.yaml path (default: {_default_hint(_fleet_config_default)}).",
    )
    p_export.add_argument(
        "--force",
        action="store_true",
        help="Overwrite --out if it already exists.",
    )
    p_export.set_defaults(func=cmd_export_fleet)

    p_register = sub.add_parser(
        "register",
        help=(
            "Idempotent brownfield installer — create .strata/config.toml, "
            "seed fleet.yaml, copy skills, merge MCP entry."
        ),
    )
    p_register.add_argument(
        "--description",
        dest="description",
        default=None,
        metavar="TEXT",
        help=(
            "What the first scope's memory is for — written to the seeded fleet.yaml. "
            "The judge measures relevance against it. Without the flag, an interactive "
            "run asks once (blank is fine); a non-interactive run never asks."
        ),
    )
    p_register.add_argument(
        "--no-strict",
        dest="no_strict",
        action="store_true",
        help=(
            "Turn off strict Stop-hook enforcement (on by default): a silent "
            "session is no longer blocked once at its end; a background "
            "evaluator drafts a contribution instead."
        ),
    )
    p_register.add_argument(
        "--adopt",
        dest="adopt",
        default=None,
        metavar="PATH",
        help=(
            "Use the existing Strata store at PATH instead of creating one. "
            "Only needed when this project has more than one store and "
            "register cannot tell which is yours — with a single store it is "
            "adopted automatically."
        ),
    )
    p_register.add_argument(
        "--fresh",
        dest="fresh",
        action="store_true",
        help=(
            "Create a new, empty store even though this project already has "
            "one. The existing store is left on disk but stops being the one "
            "this project reads and writes."
        ),
    )
    p_register.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Project root directory (default: current working directory).",
    )
    p_register.add_argument(
        "--yes",
        dest="yes",
        action="store_true",
        help=(
            "Skip the confirmation prompt when the directory has no project marker "
            "(.git, pyproject.toml, package.json, Cargo.toml, go.mod) and register anyway. "
            "Required for scripts/CI registering a markerless directory on purpose; "
            "has no effect when a marker is already present."
        ),
    )
    p_register.add_argument(
        "--diff",
        action="store_true",
        help=(
            "Read-only mode: show what would differ between current state and canonical "
            "without writing anything. Useful after `pipx upgrade strata`."
        ),
    )
    p_register.add_argument(
        "--bootstrap-venv",
        action="store_true",
        dest="bootstrap_venv",
        help=(
            "Create .strata/.venv/ with strata installed and update "
            ".mcp.json to use the absolute venv path. "
            "Use when pipx is not available or strata-mcp is not on PATH."
        ),
    )
    p_register.add_argument(
        "--python",
        dest="python",
        default=None,
        help=(
            "Path to a Python ≥ 3.11 interpreter used to seed the bootstrap venv. "
            "Only relevant with --bootstrap-venv. Defaults to the running "
            "interpreter when it is itself ≥ 3.11; otherwise the user must "
            "supply this flag explicitly. Strata cannot create a 3.11 venv from a "
            "3.10 interpreter."
        ),
    )
    p_register.add_argument(
        "--harness",
        dest="harness",
        action="append",
        choices=install.KNOWN_HARNESSES,
        default=None,
        help=(
            "Harness to wire (repeatable). Default: every harness detected on "
            "this machine (claude-code and/or codex); if none are detected, "
            "claude-code is wired anyway with a one-line notice. 'codex' merges "
            "Strata's [mcp_servers.strata] table and freshness Stop-hook block "
            "into the Codex CLI's own config.toml instead of "
            ".mcp.json; the Stop-hook wiring is schema-verified "
            "only (see README 'Using Strata with Codex CLI')."
        ),
    )
    p_register.set_defaults(func=cmd_register)

    p_unregister = sub.add_parser(
        "unregister",
        help=(
            "Reverse `strata register` — remove the .gitignore block, the "
            "mcpServers.strata entry, and the vendored skills (only when "
            "unmodified). Leaves .strata/ data unless --purge-data."
        ),
        description=(
            "Reverse the wiring `strata register` added, honouring the "
            "strict-additive contract in reverse: each artifact is removed only "
            "when it still byte-matches what register wrote. Artifacts you have "
            "since edited (the .gitignore block, the mcpServers.strata entry, a "
            "vendored skill) are reported and left in place. Your project's "
            "memory under .strata/ (fleet.yaml, DB, summaries, config.toml) is "
            "left untouched unless you pass --purge-data. With no --harness flag, "
            "every harness that is actually wired is reversed (see --harness); "
            "a harness named explicitly but not wired just prints a skip line. "
            "Exit code: 0 on success including nothing-to-do; 1 when something "
            "you asked to remove was left in place because it had been edited, "
            "so scripts can detect the partial case."
        ),
    )
    p_unregister.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Project root directory (default: current working directory).",
    )
    p_unregister.add_argument(
        "--dry-run",
        action="store_true",
        dest="dry_run",
        help="Show every action in the same format without writing anything.",
    )
    p_unregister.add_argument(
        "--purge-data",
        action="store_true",
        dest="purge_data",
        help=(
            "Also delete the .strata/ workspace (fleet.yaml, DB, summaries, "
            "config.toml). Off by default — that data is memory, not wiring. "
            "Combine with --dry-run to preview what would be purged."
        ),
    )
    p_unregister.add_argument(
        "--harness",
        dest="harness",
        action="append",
        choices=install.KNOWN_HARNESSES,
        default=None,
        help=(
            "Harness to reverse (repeatable). Default: every harness that is "
            "actually WIRED in this project (not every harness installed on "
            "this machine — see `strata register`'s default) — a harness "
            "named explicitly but not wired just prints a skip line. 'codex' "
            "removes the [mcp_servers.strata] table and freshness Stop-hook "
            "block from the Codex CLI's config.toml instead of "
            ".mcp.json — only when they still byte-match what "
            "`strata register --harness codex` wrote."
        ),
    )
    p_unregister.set_defaults(func=cmd_unregister)

    p_set_default_harness = sub.add_parser(
        "set-default-harness",
        help="Record which harness `strata launch` starts by default.",
        description=(
            "Write default_harness under [launch] in .strata/config.toml, so "
            "`strata launch` knows which harness to start without a --harness "
            "flag every time. Requires a registered workspace "
            "(`strata register` first)."
        ),
    )
    p_set_default_harness.add_argument(
        "harness_name",
        metavar="NAME",
        help=f"Harness to make the default. One of: {', '.join(install.KNOWN_HARNESSES)}.",
    )
    p_set_default_harness.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Project root directory (default: current working directory).",
    )
    p_set_default_harness.set_defaults(func=cmd_set_default_harness)

    # -------------------------------------------------------------------
    # fleet — structure changes (#247). The operator applies directly.
    # A bound scope proposes through the MCP tools instead.
    # -------------------------------------------------------------------
    p_fleet = sub.add_parser(
        "fleet",
        help="Apply or review fleet structure changes (operator).",
    )
    p_fleet.add_argument("--db", default=None, help="Record-store database path.")
    p_fleet.add_argument(
        "--fleet",
        dest="fleet_path",
        default=None,
        help="fleet.yaml path (default: the resolved project fleet).",
    )
    fleet_sub = p_fleet.add_subparsers(dest="fleet_command", required=True)

    p_fleet_pending = fleet_sub.add_parser("pending", help="List changes waiting for approval.")
    p_fleet_pending.set_defaults(func=cmd_fleet)

    p_fleet_apply = fleet_sub.add_parser("apply", help="Apply a pending change as the operator.")
    p_fleet_apply.add_argument("change_id")
    p_fleet_apply.set_defaults(func=cmd_fleet)

    p_fleet_reject = fleet_sub.add_parser("reject", help="Reject a pending change as the operator.")
    p_fleet_reject.add_argument("change_id")
    p_fleet_reject.set_defaults(func=cmd_fleet)

    p_fleet_add = fleet_sub.add_parser("add-scope", help="Add a scope and its chain edge.")
    p_fleet_add.add_argument("--id", dest="scope_id", required=True)
    p_fleet_add.add_argument("--name", required=True)
    p_fleet_add.add_argument("--stratum", dest="stratum_id", required=True)
    p_fleet_add.add_argument("--parent", dest="parent_id", default=None)
    p_fleet_add.add_argument("--description", default=None)
    p_fleet_add.add_argument(
        "--reference",
        action="append",
        default=None,
        help="Published scope the new scope reads. Repeatable.",
    )
    p_fleet_add.set_defaults(func=cmd_fleet)

    p_fleet_remove = fleet_sub.add_parser(
        "remove-scope",
        help="Remove a scope that has no children and no reference edges. Memory is kept.",
    )
    p_fleet_remove.add_argument("scope_id")
    p_fleet_remove.set_defaults(func=cmd_fleet)

    p_fleet_reparent = fleet_sub.add_parser("reparent", help="Give a scope a new chain parent.")
    p_fleet_reparent.add_argument("scope_id")
    p_fleet_reparent.add_argument("--parent", dest="new_parent_id", required=True)
    p_fleet_reparent.set_defaults(func=cmd_fleet)

    p_fleet_add_edge = fleet_sub.add_parser(
        "add-edge",
        help="Add a reference edge (FROM reads TO).",
    )
    p_fleet_add_edge.add_argument("edge_from")
    p_fleet_add_edge.add_argument("edge_to")
    p_fleet_add_edge.set_defaults(func=cmd_fleet)

    p_fleet_remove_edge = fleet_sub.add_parser("remove-edge", help="Remove a reference edge.")
    p_fleet_remove_edge.add_argument("edge_from")
    p_fleet_remove_edge.add_argument("edge_to")
    p_fleet_remove_edge.set_defaults(func=cmd_fleet)

    p_fleet_show = fleet_sub.add_parser(
        "show", help="Show the fleet's automation level and each scope's effective level."
    )
    p_fleet_show.set_defaults(func=cmd_fleet)
    p_fleet_automation = fleet_sub.add_parser(
        "set-automation", help="Set the fleet automation level (auto, supervised, manual)."
    )
    p_fleet_automation.add_argument("level", choices=["auto", "supervised", "manual"])
    p_fleet_automation.set_defaults(func=cmd_fleet)
    p_fleet_set = fleet_sub.add_parser(
        "set", help="Set a setting for one scope (summary_max_words)."
    )
    p_fleet_set.add_argument("scope_id")
    p_fleet_set.add_argument("key")
    p_fleet_set.add_argument("value", nargs="?")
    p_fleet_set.add_argument(
        "--unset", action="store_true", help="Go back to the fleet-wide value."
    )
    p_fleet_set.set_defaults(func=cmd_fleet)
    p_fleet_describe = fleet_sub.add_parser("describe", help="Set a scope's description.")
    p_fleet_describe.add_argument("scope_id")
    p_fleet_describe.add_argument("--description", required=True)
    p_fleet_describe.set_defaults(func=cmd_fleet)

    p_fleet_rename = fleet_sub.add_parser("rename", help="Give a scope another name.")
    p_fleet_rename.add_argument("scope_id")
    p_fleet_rename.add_argument("--name", required=True)
    p_fleet_rename.set_defaults(func=cmd_fleet)

    p_fleet_skills = fleet_sub.add_parser("set-skills", help="Replace a scope's skills.")
    p_fleet_skills.add_argument("scope_id")
    p_fleet_skills.add_argument(
        "--permitted", default=None, help="Comma-separated; left out, any skill is allowed."
    )
    p_fleet_skills.add_argument("--default", default=None, help="Left out, there is none.")
    p_fleet_skills.set_defaults(func=cmd_fleet)

    p_fleet_layer = fleet_sub.add_parser("set-layer", help="Move a scope to another layer.")
    p_fleet_layer.add_argument("scope_id")
    p_fleet_layer.add_argument("stratum_id")
    p_fleet_layer.add_argument("--name", default=None, help="Only for a new layer.")
    p_fleet_layer.add_argument("--ordinal", type=int, default=None, help="Only for a new layer.")
    p_fleet_layer.set_defaults(func=cmd_fleet)

    p_fleet_skills_list = fleet_sub.add_parser(
        "skills", help="List the project's skills and which scopes use each."
    )
    p_fleet_skills_list.add_argument("--json", action="store_true")
    p_fleet_skills_list.set_defaults(func=cmd_fleet)

    p_fleet_reemit = fleet_sub.add_parser(
        "reemit",
        help="Emit change events for one applied structure act (operator). Idempotent.",
    )
    p_fleet_reemit.add_argument("act_id")
    p_fleet_reemit.set_defaults(func=cmd_fleet)

    # -------------------------------------------------------------------
    # Hidden engine subcommands for the freshness Stop-hook (issue #112).
    # No help=, which keeps a command out of the list (help=SUPPRESS printed it
    # as "==SUPPRESS=="): invoked by the installed hook wrapper and its spawned
    # evaluator, not by users. Kept on the `strata` CLI so PATH resolution
    # matches the installed engine (`strata-mcp`) and there is one shipped
    # implementation for every installer to point at.
    # -------------------------------------------------------------------
    p_fresh_hook = sub.add_parser("freshness-hook")
    p_fresh_hook.set_defaults(func=cmd_freshness_hook)

    p_fresh_eval = sub.add_parser("freshness-evaluator")
    p_fresh_eval.add_argument("--session-id", dest="session_id", required=True)
    p_fresh_eval.add_argument("--transcript-path", dest="transcript_path", required=True)
    p_fresh_eval.set_defaults(func=cmd_freshness_evaluator)

    p_session_start_hook = sub.add_parser("session-start-hook")
    p_session_start_hook.set_defaults(func=cmd_session_start_hook)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    from strata.migrator import MigrationLockTimeout  # noqa: PLC0415

    try:
        return args.func(args)
    except MigrationLockTimeout as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
