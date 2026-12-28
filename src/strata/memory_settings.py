"""The one loader for the memory settings in a project's ``.strata/config.toml`` (1.24.0).

Every value an operator might tune is a setting with a documented default, never a constant in
code, and every slice reads its settings through this module. The rules:

- a missing file, section or key is the default;
- a bad value (wrong type, below the minimum, not one of the choices) is rejected with ONE
  warning and the default is used (load-lenient, ADR 0010 D5), so a typo never stops the engine;
- the file is parsed again only when it changes (its mtime and size are the cache key), so a
  value is cheap to read on every judgment;
- environment variables never set these values: one file means every process (each MCP session,
  the CLI, the Console backend) behaves the same.

A slice adds a setting by creating a :class:`SettingSpec` and registering it; ``read`` returns
its value. The 1.24.0 settings are registered at the bottom of this module; the README's
settings table lists every one (a test keeps the table and :data:`REGISTRY` in step).
"""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

CONFIG_RELATIVE = Path(".strata") / "config.toml"


@dataclass(frozen=True)
class SettingSpec:
    """One setting: its name, the ``[section]`` it lives in, its default and what it accepts."""

    name: str
    section: str
    default: Any
    kind: Literal["int", "float", "bool", "str", "strlist"]
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] | None = None


#: Every setting a slice has registered, by name (for the README table and the tests).
REGISTRY: dict[str, SettingSpec] = {}


def register(spec: SettingSpec) -> SettingSpec:
    """Add *spec* to :data:`REGISTRY`; a name is registered once."""
    if spec.name in REGISTRY:
        raise ValueError(f"setting {spec.name!r} is already registered")
    REGISTRY[spec.name] = spec
    return spec


def find_config(start: Path | None = None, *, stop_at: Path | None = None) -> Path | None:
    """The nearest ``.strata/config.toml`` at or above *start* (default: the working directory)."""
    current = (start or Path.cwd()).resolve()
    stop = stop_at.resolve() if stop_at is not None else None
    while True:
        candidate = current / CONFIG_RELATIVE
        if candidate.is_file():
            return candidate
        if current.parent == current or (stop is not None and current == stop):
            return None
        current = current.parent


def resolve_env_file(project_root: Path | None = None) -> Path:
    """The one place that decides which ``.env`` is read: the working folder's, except that the
    registered project root's is read when the working folder has none and the environment sets
    nothing the judge takes a key, token or address from.

    *project_root* names a project (``register``, ``doctor``); a working folder that isn't in that
    project is ignored. By default it is the project the working folder is in. The path returned
    may not exist.
    """
    cwd = Path.cwd()
    config = find_config(cwd)
    cwd_root = None if config is None else config.parents[1]
    if project_root is not None and project_root.resolve() != cwd_root:
        return project_root / ".env"
    local = cwd / ".env"
    if cwd_root is None or local.is_file():
        return local
    from strata.file_settings import environment_names_a_judge  # noqa: PLC0415 — it imports this module

    root_env = cwd_root / ".env"
    return root_env if root_env.is_file() and not environment_names_a_judge(os.environ) else local


#: path -> ((mtime_ns, size), parsed table). One entry per config file.
_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}
#: Warnings already given, so a bad value warns once and not on every read.
_WARNED: set[tuple[str, str, str]] = set()


def _warn_once(path: str, what: str, message: str) -> None:
    key = (path, what, message)
    if key not in _WARNED:
        _WARNED.add(key)
        logger.warning(message)


def _table(path: Path) -> dict[str, Any]:
    key = str(path)
    try:
        stat = path.stat()
    except OSError:
        _CACHE.pop(key, None)
        return {}
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        _warn_once(
            key,
            "file",
            f"{path} could not be read ({type(exc).__name__}); every memory setting uses its "
            "default.",
        )
        table = {}
    _CACHE[key] = (stamp, table)
    return table


def _valid(spec: SettingSpec, value: Any) -> bool:  # noqa: ANN401
    if spec.kind == "bool":
        return isinstance(value, bool)
    if spec.kind == "float":
        return (
            isinstance(value, int | float)
            and not isinstance(value, bool)
            and (spec.minimum is None or value >= spec.minimum)
        )
    if spec.kind == "int":
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and (spec.minimum is None or value >= spec.minimum)
            and (spec.maximum is None or value <= spec.maximum)
        )
    if spec.kind == "strlist":
        return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
    return isinstance(value, str) and (spec.choices is None or value in spec.choices)


def read(config_path: Path | None, spec: SettingSpec) -> Any:  # noqa: ANN401
    """The value of *spec* in *config_path*, or its default."""
    if config_path is None:
        return spec.default
    section = _table(Path(config_path)).get(spec.section)
    if not isinstance(section, dict) or spec.name not in section:
        return spec.default
    value = section[spec.name]
    if _valid(spec, value):
        return value
    limits = " (true or false)" if spec.kind == "bool" else ""
    if spec.choices is not None:
        limits += " (one of " + ", ".join(spec.choices) + ")"
    if spec.minimum is not None:
        limits += f" (at least {spec.minimum})"
    if spec.maximum is not None:
        limits += f" (at most {spec.maximum})"
    _warn_once(
        str(config_path),
        spec.name,
        f"[{spec.section}] {spec.name} in {config_path} is not a valid {spec.kind} setting"
        f"{limits}; using the default {spec.default!r}.",
    )
    return spec.default


def project_config_path(start: Path | None = None) -> Path | None:
    """The project's ``.strata/config.toml`` as the project config resolves it: the nearest one at
    or above *start* (default: the working directory), or ``None``. Environment variables never
    set these values (one file means every process behaves the same)."""
    return find_config(start)


# -- the 1.24.0 settings (slice 2): every default equals the behaviour before the setting ----------

DIRECTIVE_WARN_WORDS = register(
    SettingSpec("directive_warn_words", "memory", 300, "int", minimum=1)
)
DIRECTIVE_ALERT_WORDS = register(
    SettingSpec("directive_alert_words", "memory", 400, "int", minimum=1)
)
#: Flag a context line naming a scope its source notes do not (#282). 0 is off.
SUMMARY_SCOPE_CHECK = register(SettingSpec("summary_scope_check", "memory", 1, "int", minimum=0))
ALERT_OLDEST_LISTED = register(SettingSpec("alert_oldest_listed", "memory", 5, "int", minimum=0))
METRICS_RETENTION_DAYS = register(
    SettingSpec("metrics_retention_days", "metrics", 90, "int", minimum=0)
)
CANDIDATE_AGE_DAYS_SETTING = register(
    SettingSpec("candidate_age_days", "forgetting", 90, "int", minimum=1)
)
CANDIDATE_DISUSE_DAYS_SETTING = register(
    SettingSpec("candidate_disuse_days", "forgetting", 60, "int", minimum=1)
)
#: #227, display only: how alike a new sentence must be to be shown beside a dropped one.
CLOSEST_SENTENCE_MIN = register(
    SettingSpec("closest_sentence_min", "memory", 0.5, "float", minimum=0.0, maximum=1.0)
)
DATE_NEAR_DAYS_SETTING = register(SettingSpec("date_near_days", "forgetting", 7, "int", minimum=0))
ATTRIBUTION_REASK = register(SettingSpec("attribution_reask", "judge", 1, "int", minimum=0))
#: Whether an occurrence quote that is not in the note is asked for once more (#295).
OCCURRENCE_REASK = register(SettingSpec("occurrence_reask", "judge", 1, "int", minimum=0))
#: Whether the first answer's quote passes the checks a re-asked quote passes (#296).
FIRST_QUOTE_CHECKS = register(SettingSpec("first_quote_checks", "judge", 1, "int", minimum=0))

#: Offer ``duplicate_of`` and ask once more when it names a note not in memory (#279). 0 is off.
DUPLICATE_REASK = register(SettingSpec("duplicate_reask", "judge", 1, "int", minimum=0))

#: A past-tense polarity flip the judge reads as following the rule is not held (#284). 0 is off.
FOLLOW_REPORT_ADMIT = register(SettingSpec("follow_report_admit", "judge", 1, "int", minimum=0))
#: The share of an operator rule's content words at which an uncited note is a near copy of it.
NEAR_COPY_THRESHOLD = register(
    SettingSpec("near_copy_threshold", "judge", 0.8, "float", minimum=0.1, maximum=1.0)
)
#: #322: ask whether an admitted context note sets aside part of a rule. ``on`` declines and
#: holds by the zones, ``mark`` stores every outcome with a mark, ``off`` asks nothing.
SET_ASIDE_CHECK = register(
    SettingSpec("set_aside_check", "judge", "on", "str", choices=("on", "mark", "off"))
)
#: #322 zones (provisional until measured): a score at or below this is clearly fine...
SET_ASIDE_FINE_THRESHOLD = register(
    SettingSpec("set_aside_fine_threshold", "judge", 0, "int", minimum=0)
)
#: ...and at or above this, with a verified quote, clearly sets aside. Between: inconclusive.
#: The pair must keep 0 <= fine < decline <= 3, or both fall back to these defaults.
SET_ASIDE_DECLINE_THRESHOLD = register(
    SettingSpec("set_aside_decline_threshold", "judge", 3, "int", minimum=0)
)
#: #322: ask once more when the check's quote is not in the note. 0 is off.
SET_ASIDE_QUOTE_REASK = register(SettingSpec("set_aside_quote_reask", "judge", 1, "int", minimum=0))


# -- the 1.24.0 settings (slice 3): the pending list --------------------------------------------

PENDING_SHOWN_MAX = register(SettingSpec("pending_shown_max", "pending", 20, "int", minimum=0))
PENDING_ESCALATE_SESSIONS = register(
    SettingSpec("pending_escalate_sessions", "pending", 3, "int", minimum=0)
)
PENDING_ESCALATE_DAYS = register(
    SettingSpec("pending_escalate_days", "pending", 7, "int", minimum=0)
)


# -- the 1.24.0 settings (slice 2a): judge output truncation and the context-loss guard ----------

DELTA_HISTORY_VERSIONS = register(
    SettingSpec("delta_history_versions", "memory", 20, "int", minimum=1)
)
JUDGE_MAX_TOKENS = register(SettingSpec("judge_max_tokens", "judge", 4096, "int", minimum=256))
JUDGE_RETRY_MAX_TOKENS = register(
    SettingSpec("judge_retry_max_tokens", "judge", 8192, "int", minimum=0)
)
CONTEXT_LOSS_FLOOR = register(
    SettingSpec("context_loss_floor", "memory", 0.5, "float", minimum=0.0, maximum=1.0)
)
CONTEXT_LOSS_MIN_WORDS = register(
    SettingSpec("context_loss_min_words", "memory", 100, "int", minimum=0)
)

# -- slice 2c: condense first -----------------------------------------------------------------

CONDENSE_ENABLED = register(SettingSpec("condense_enabled", "memory", False, "bool"))
CONDENSE_MAX_TOKENS = register(SettingSpec("condense_max_tokens", "judge", 8192, "int", minimum=1))
D14_REASON_MAX_EDIT_DISTANCE = register(
    SettingSpec("d14_reason_max_edit_distance", "memory", 2, "int", minimum=0)
)
CONDENSE_LOSS_FLOOR = register(
    SettingSpec("condense_loss_floor", "memory", 0.05, "float", minimum=0.0, maximum=1.0)
)

#: The condense is asked for at most this fraction of the budget; the engine still checks the budget
#: itself, so the margin absorbs a model's miscount of its own words.
CONDENSE_TARGET_RATIO = register(
    SettingSpec("condense_target_ratio", "memory", 0.8, "float", minimum=0.1, maximum=1.0)
)

#: A condense still over budget after its retry is WRITTEN as progress when it shrank the context by
#: at least this fraction (and passed every safety check); the next attempt condenses again.
CONDENSE_PARTIAL_MIN_SHRINK = register(
    SettingSpec("condense_partial_min_shrink", "memory", 0.25, "float", minimum=0.0, maximum=1.0)
)

#: A HEURISTIC lexicon: an old context line containing one of these words or phrases must survive a
#: condense verbatim. An empty list switches the check off. 1.25 replaces it with notice kinds.
CONDENSE_NOTICE_MARKERS = register(
    SettingSpec(
        "condense_notice_markers",
        "memory",
        [
            "retired",
            "withdrawn",
            "withdrawal",
            "correction",
            "was wrong",
            "superseded by",
            "no longer applies",
        ],
        "strlist",
    )
)

# -- slice 4: acknowledgements -----------------------------------------------------------------

#: A perspective read that delivers a retire / supersede / restore notice records it per session.
#: Off: no rows, and the checks that wait for acknowledgement treat every reader as acked.
ACKNOWLEDGEMENTS = register(SettingSpec("acknowledgements", "notices", True, "bool"))

# -- slice 5a: alerts (ADR 0020 D10) -----------------------------------------------------------

ALERT_FAILURES_IN_ROW = register(
    SettingSpec("alert_failures_in_row", "alerts", 3, "int", minimum=1)
)
ALERT_NO_SUCCESS_HOURS = register(
    SettingSpec("alert_no_success_hours", "alerts", 24, "int", minimum=1)
)
ALERT_CONTEXT_LOSS_HOLD = register(SettingSpec("alert_context_loss_hold", "alerts", True, "bool"))
ALERT_OVER_BUDGET_AFTER_REASK = register(
    SettingSpec("alert_over_budget_after_reask", "alerts", 3, "int", minimum=1)
)
ALERT_DAILY_TOKEN_CAP = register(SettingSpec("alert_daily_token_cap", "alerts", True, "bool"))
ALERT_CONDENSE_PARTIAL_STREAK = register(
    SettingSpec("alert_condense_partial_streak", "alerts", 3, "int", minimum=1)
)
#: Scope ids whose sessions see the alerts banner. Empty means the scopes of the top stratum.
ALERT_BANNER_SCOPES = register(SettingSpec("alert_banner_scopes", "alerts", [], "strlist"))
#: The push command, an ARGV LIST run with no shell. Empty means off. A string is refused.
ALERT_COMMAND = register(SettingSpec("alert_command", "alerts", [], "strlist"))
#: Names of engine environment variables the push command may see (default none). The command
#: never inherits the engine's environment, which holds the judge API keys.
ALERT_COMMAND_ENV_PASS = register(SettingSpec("alert_command_env_pass", "alerts", [], "strlist"))
ALERT_COMMAND_TIMEOUT_S = register(
    SettingSpec("alert_command_timeout_s", "alerts", 10, "int", minimum=1)
)
ALERT_EVAL_MIN_INTERVAL_S = register(
    SettingSpec("alert_eval_min_interval_s", "alerts", 600, "int", minimum=0)
)

# -- slice 6: the review pass (ADR 0020 D3) ------------------------------------------------------

#: The counter trigger is OFF by default. ``strata review-pass enable`` turns it on.
REVIEW_PASS_ENABLED = register(SettingSpec("enabled", "review_pass", False, "bool"))
#: Run the pass after this many completed judgments (a counter, not a clock).
REVIEW_PASS_EVERY = register(SettingSpec("every", "review_pass", 100, "int", minimum=1))
#: A pass stops after this many judge calls and reports the skipped scopes (0 = no limit).
REVIEW_PASS_MAX_JUDGE_CALLS = register(
    SettingSpec("max_judge_calls", "review_pass", 0, "int", minimum=0)
)
#: A running pass older than this, or whose process is gone, is recovered as a stale lock.
REVIEW_PASS_LOCK_STALE_MINUTES = register(
    SettingSpec("lock_stale_minutes", "review_pass", 120, "int", minimum=1)
)
#: A contribution that waited this long with no judge attempt at all is a stuck item.
REVIEW_PASS_STUCK_AFTER_MINUTES = register(
    SettingSpec("stuck_after_minutes", "review_pass", 10, "int", minimum=1)
)
ALERT_REVIEW_FINDINGS = register(SettingSpec("alert_review_findings", "alerts", True, "bool"))
ALERT_LIST_HIT = register(SettingSpec("alert_list_hit", "alerts", True, "bool"))
#: #322: a note the set-aside check stored with a mark, or declined at ``auto``.
ALERT_SET_ASIDE = register(SettingSpec("alert_set_aside", "alerts", True, "bool"))

# -- slice 5: the digest ----------------------------------------------------------------------

#: The window ``strata digest`` covers when no ``--since`` is given.
DIGEST_DAYS = register(SettingSpec("digest_days", "digest", 7, "int", minimum=1))

# -- 1.26 S6a: what needs the operator (#289) ---------------------------------------------------

#: A correction notice no session of its scope has read for this long is listed.
UNDELIVERED_NOTICE_HOURS = register(
    SettingSpec("undelivered_notice_hours", "alerts", 24, "int", minimum=1)
)
#: This many declines from one session in the last ``decline_run_hours`` are listed as one item.
DECLINE_RUN_COUNT = register(SettingSpec("decline_run_count", "alerts", 3, "int", minimum=1))
DECLINE_RUN_HOURS = register(SettingSpec("decline_run_hours", "alerts", 24, "int", minimum=1))

# -- 1.26 S6b: the numbers beside each scope ----------------------------------------------------

#: "Read in N sessions" counts the sessions that read the scope in this many days.
READ_WINDOW_DAYS = register(SettingSpec("read_window_days", "console", 7, "int", minimum=1))

# -- slice 2b: monitoring ----------------------------------------------------------------------

MEMORY_HEALTH_FAILURES = register(
    SettingSpec("memory_health_failures", "pending", 3, "int", minimum=1)
)


def alert_levels(config_path: Path | None) -> tuple[int, int]:
    """``(warn, alert)`` words for the own-directive size alerts. ``directive_alert_words`` must
    be greater than ``directive_warn_words``; if it is not, ONE warning is given and both fall
    back to their defaults."""
    warn = read(config_path, DIRECTIVE_WARN_WORDS)
    alert = read(config_path, DIRECTIVE_ALERT_WORDS)
    if alert > warn:
        return warn, alert
    _warn_once(
        str(config_path),
        "alert_levels",
        f"[memory] directive_alert_words ({alert}) must be greater than directive_warn_words "
        f"({warn}) in {config_path}; using the defaults "
        f"({DIRECTIVE_WARN_WORDS.default} and {DIRECTIVE_ALERT_WORDS.default}).",
    )
    return DIRECTIVE_WARN_WORDS.default, DIRECTIVE_ALERT_WORDS.default
