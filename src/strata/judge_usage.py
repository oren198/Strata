"""Judge usage metering (#246).

One row per judge call, recorded from the single choke point
(:func:`metered_messages_create`). The call kind is derived from the request
(tool name, and whether the conversation is a follow-up). Tokens come from
the response's ``usage``. A failure to record is logged and never raised.

The optional daily cap (``STRATA_JUDGE_DAILY_TOKEN_CAP``) is checked only
before a judgment's first call and before standalone calls. A follow-up of
a judgment that has already started is not checked: that judgment finishes.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strata import alerts as _alerts
from strata import set_aside as _set_aside

_logger = logging.getLogger(__name__)

_OVERFLOW_MARK = "over the BUDGET"

#: How a judge_usage row's ``created_at`` is written (UTC, ISO form, whole seconds). The record
#: store's own rows use SQLite's ``YYYY-MM-DD HH:MM:SS`` instead.
_STAMP = "%Y-%m-%dT%H:%M:%S+00:00"

# The cap applies only to these. Every other kind is ungated, including a
# tool name this module does not know: a judgment that has started always
# finishes, and a new re-ask cannot be stranded on the cap by being unmapped.
_GATED_KINDS = frozenset(
    {
        "judgment",
        "batch_judgment",
        "carrier_check",
        "publication",
        "bootstrap",
        "drafter",
        "condense",
        "doctor_probe",
    }
)

_FIRST_KIND = {
    "submit_judgment": "judgment",
    "submit_batch_judgment": "batch_judgment",
    "classify_interior_assertion": "targeted_reask",
    "recheck_attribution": "attribution_recheck",
    "recheck_relation": "relation_recheck",
    "classify_inherited_relation": "inherited_relation_recheck",
    "classify_own_directive_relation": "own_directive_relation",
    "classify_directive_relation": "directive_relation_recheck",
    "compare_rule_strength": "rule_strength_check",
    "check_set_aside": "set_aside_check",
    "classify_claim_carriers": "carrier_check",
    "submit_publication_judgment": "publication",
    "submit_bootstrap_publication": "bootstrap",
    "record_freshness_verdict": "drafter",
    "submit_condensed_context": "condense",
    "submit_review_findings": "review_pass",
}

_RELATION_TOOLS = ("classify_inherited_relation", "classify_own_directive_relation")

_FOLLOW_KIND = {
    "submit_judgment": "corrective_reask",
    "submit_batch_judgment": "batch_corrective_reask",
}

_NOTHING_STORED_MARK = "You admitted this contribution but your answer stores nothing"
_INVENTED_REASK_MARK = "You attributed this to "
_CITED_REASK_MARK = "so it is not uncited. Judge it as usual"
_ECHO_MATCH_MARK = "The engine matched the admitted text to operator directive"
_CITED_MARK = "Your reasoning cites operator directive"
#: The end of the line appended to a relation call asked again for a quote (#295).
OCCURRENCE_REASK_TAIL = (
    "is not in the text. Copy it exactly from the text, or set names_specific_occurrence to false."
)
#: The end of the line appended to a set-aside check asked again for its quote (#322).
SET_ASIDE_REASK_TAIL = _set_aside.QUOTE_REASK_TAIL
#: The end of the line appended to a judgment asked again over a duplicate claim (#279).
DUPLICATE_REASK_TAIL = "A duplicate must repeat an admitted row. Judge it on its merits."
_SCOPE_MARK = "SCOPE: "
_CONTRIBUTION_MARK = "NEW CONTRIBUTION TO JUDGE:\n- id: "

_bound_db: str | None = None
#: set while a note is judged again from the start (#279): the request says nothing about it
_judging_again: ContextVar[bool] = ContextVar("strata_judging_again", default=False)


@contextlib.contextmanager
def duplicate_rejudge() -> Iterator[None]:
    """Count the judgment calls made inside as ``duplicate_reask``."""
    token = _judging_again.set(True)
    try:
        yield
    finally:
        _judging_again.reset(token)


class JudgeDailyCapReached(RuntimeError):
    """Today's judge tokens are already at the configured cap.

    Raised before the model is called. Callers treat it the same way they
    treat an unreachable judge: the contribution stays unjudged, the attempt
    is recorded, and a later re-judge can send it.
    """

    def __init__(self, used: int, cap: int) -> None:
        super().__init__(
            f"Judge daily token cap reached ({used} of {cap} tokens used today). "
            "This call was not sent."
        )
        self.used = used
        self.cap = cap


def parse_daily_token_cap(value: object) -> int | None:
    """``None`` when the cap is unset, blank, or not a non-negative integer.

    A value that is not a usable cap turns the cap off. It is never treated
    as zero, which would refuse every call.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        text = value.strip().strip('"').strip("'")
        if not text:
            return None
        try:
            parsed = int(text)
        except ValueError:
            return None
        return parsed if parsed >= 0 else None
    return None


def configured_daily_token_cap() -> int | None:
    """The process cap: the project file's, else an explicit environment value, else the cached
    settings."""
    from strata import file_settings  # noqa: PLC0415

    present, value = file_settings.config_value("judge_daily_token_cap")
    if present:
        return value
    if "STRATA_JUDGE_DAILY_TOKEN_CAP" in os.environ:
        return parse_daily_token_cap(os.environ.get("STRATA_JUDGE_DAILY_TOKEN_CAP"))
    try:
        from strata.settings import get_settings  # noqa: PLC0415

        return get_settings().judge_daily_token_cap
    except Exception:  # noqa: BLE001 — a settings failure must not block a judgment
        _logger.warning("judge daily cap could not be read", exc_info=True)
        return None


def bind_usage_db(path: str | None) -> str | None:
    """Record usage to *path* for this process. Returns the previous binding."""
    global _bound_db
    previous = _bound_db
    _bound_db = path
    return previous


def unbind_usage_db(previous: str | None) -> None:
    global _bound_db
    _bound_db = previous


#: The review pass whose judge calls are being made now (recorded in ``review_pass_usage``).
_review_pass_id: ContextVar[str | None] = ContextVar("strata_review_pass_id", default=None)


@contextlib.contextmanager
def review_pass_usage(pass_id: str) -> Iterator[None]:
    """Record the review calls made inside this block as *pass_id*'s own."""
    token = _review_pass_id.set(pass_id)
    try:
        yield
    finally:
        _review_pass_id.reset(token)


def current_usage_db() -> str | None:
    """The database usage rows are written to, or ``None`` when there is no store yet."""
    if _bound_db and Path(_bound_db).is_file():
        return _bound_db
    try:
        from strata.project_config import resolve_storage_paths  # noqa: PLC0415
        from strata.settings import get_settings  # noqa: PLC0415

        path = resolve_storage_paths(get_settings()).db_path
    except Exception:  # noqa: BLE001 — resolving storage must not block a judgment
        return None
    if path and Path(path).is_file():
        return path
    return None


def kind_is_gated(kind: str) -> bool:
    """True when this call is checked against the daily cap.

    Only a judgment's first call and the known standalone calls are gated.
    A follow-up, a targeted re-ask, and any tool name that is not mapped are
    not: a judgment that has started always finishes.
    """
    return kind in _GATED_KINDS


def call_kind_from_request(kwargs: dict[str, Any]) -> str:
    """Name the call from its tool and whether it continues a judgment already started."""
    tool = _tool_name(kwargs)
    messages = _messages(kwargs)
    if tool is None:
        return "doctor_probe"
    if _is_follow_up(messages) and tool in _FOLLOW_KIND:
        if _is_overflow(messages):
            return "condensation" if tool == "submit_judgment" else "batch_condensation"
        if _last_user_has(messages, _NOTHING_STORED_MARK):
            return "admit_nothing_stored_reask"
        if _last_user_has(messages, _INVENTED_REASK_MARK):
            return "invented_attribution_reask"
        if _is_echo_only_recheck(messages):
            return "attribution_echo_recheck"
        return _FOLLOW_KIND[tool]
    if tool in _RELATION_TOOLS and _last_user_ends(messages, OCCURRENCE_REASK_TAIL):
        return "occurrence_reask"
    if tool == "check_set_aside" and _last_user_ends(messages, SET_ASIDE_REASK_TAIL):
        return "set_aside_quote_reask"
    if tool in ("submit_judgment", "submit_batch_judgment") and _last_user_ends(
        messages, DUPLICATE_REASK_TAIL
    ):
        return "duplicate_reask"
    if tool == "submit_judgment" and _judging_again.get():
        return "duplicate_reask"
    return _FIRST_KIND.get(tool, tool)


def metered_messages_create(
    client: Any,
    kwargs: dict[str, Any],
    *,
    provider: str | None,
    retry_max_tokens: int | None = None,
    events: list[Any] | None = None,
    scope_id: str | None = None,
    call_log: list[dict[str, Any]] | None = None,
) -> Any:
    """Pin, enforce the cap, call the model, and record usage.

    *kwargs* is the request the caller already built. This function does not
    add a field to it. The provider pin is the only mutation, and only when
    a pin applies — the same as :func:`strata.settings.apply_provider_pin`.

    With *retry_max_tokens* given (every judge call; ``strata doctor``'s one-token probe omits it
    and is exempt) a response cut off at the output limit (``stop_reason == "max_tokens"``) is
    repeated ONCE with that limit, the same request otherwise; a second cut-off, or a request
    already at the limit (or a limit of 0), raises :class:`JudgeOutputTruncated`. *events*
    collects the ``judge_output_truncated`` / ``judge_retry_higher_limit`` metric rows.
    """
    from strata.metrics import MetricEvent  # noqa: PLC0415
    from strata.settings import apply_provider_pin  # noqa: PLC0415

    apply_provider_pin(kwargs, provider=provider, client=client)
    kind = call_kind_from_request(kwargs)

    def once(request: dict[str, Any]) -> Any:
        if kind_is_gated(kind):
            _enforce_daily_cap(request)
        started = time.perf_counter()
        try:
            response = client.messages.create(**request)
        except Exception:
            _safe_record(request, kind, response=None, latency_ms=_elapsed_ms(started))
            if call_log is not None:
                call_log.append({"input_tokens": 0, "output_tokens": 0, "stop_reason": "error"})
            raise
        _safe_record(request, kind, response=response, latency_ms=_elapsed_ms(started))
        if call_log is not None:
            stop = getattr(response, "stop_reason", None)
            call_log.append(
                {
                    "input_tokens": _usage_tokens(response, "input_tokens") or 0,
                    "output_tokens": _usage_tokens(response, "output_tokens") or 0,
                    "stop_reason": stop if isinstance(stop, str) else None,
                }
            )
        return response

    response = once(kwargs)
    if retry_max_tokens is None or not response_truncated(response):
        return response

    asked = int(kwargs.get("max_tokens") or 0)
    retry = retry_max_tokens > 0 and asked < retry_max_tokens

    def note(kind_: str, **detail: Any) -> None:
        if events is not None:
            events.append(MetricEvent(kind_, scope_id=scope_id, detail=detail))

    note(
        "judge_output_truncated",
        call_kind=kind,
        max_tokens=asked,
        output_tokens=_usage_tokens(response, "output_tokens"),
        input_tokens=_usage_tokens(response, "input_tokens"),
        retried=retry,
    )
    if not retry:
        raise JudgeOutputTruncated(asked)
    second = once({**kwargs, "max_tokens": retry_max_tokens})
    cut_again = response_truncated(second)
    note(
        "judge_retry_higher_limit",
        call_kind=kind,
        max_tokens=retry_max_tokens,
        succeeded=not cut_again,
    )
    if cut_again:
        raise JudgeOutputTruncated(retry_max_tokens)
    return second


def create_with_truncation_retry(
    client: Any,
    kwargs: dict[str, Any],
    *,
    provider: str | None,
    retry_max_tokens: int,
    events: list[Any] | None = None,
    scope_id: str | None = None,
    call_log: list[dict[str, Any]] | None = None,
) -> Any:
    """:func:`metered_messages_create` with the truncation retry on (see there)."""
    return metered_messages_create(
        client,
        kwargs,
        provider=provider,
        retry_max_tokens=retry_max_tokens,
        events=events,
        scope_id=scope_id,
        call_log=call_log,
    )


class JudgeOutputTruncated(Exception):
    """The judge's answer was cut off at the output limit, also after one retry at the higher
    limit (or no retry applies). Deliberately NOT a ``ValueError``: no parse or protocol re-ask
    catches it, so a half-written answer is never read as one. The contribution stays pending."""

    def __init__(self, max_tokens: int) -> None:
        self.max_tokens = max_tokens
        super().__init__(
            f"The judge's answer was cut off at the output limit ({max_tokens} tokens) twice; "
            "nothing was applied."
        )


def response_truncated(response: Any) -> bool:
    """Whether *response* stopped because it hit the output limit (``stop_reason == "max_tokens"``).
    Native Anthropic and OpenRouter-served responses both report it through the SDK."""
    return getattr(response, "stop_reason", None) == "max_tokens"


def _usage_tokens(response: Any, name: str) -> int | None:
    value = getattr(getattr(response, "usage", None), name, None)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def judge_usage_report(
    db_path: str | None,
    *,
    since: str | None = None,
    scope_id: str | None = None,
    cap: int | None = None,
) -> dict[str, Any]:
    """Calls, tokens, and cost grouped by day, scope, and call kind.

    *cap* defaults to the configured cap. Cost is filled only from the price
    table. A missing price leaves the cost unset.
    """
    if cap is None:
        cap = configured_daily_token_cap()
    prices, price_note = load_price_table()
    rows = _load_rows(db_path, since=since, scope_id=scope_id)
    grouped = _group_rows(rows, prices)
    today = tokens_today(db_path)
    total = today["input_tokens"] + today["output_tokens"]
    return {
        "cap": cap,
        "over_cap": cap is not None and total >= cap,
        "today": today,
        "price_note": price_note,
        "rows": grouped,
    }


def tokens_today(db_path: str | None) -> dict[str, int]:
    """Input and output tokens recorded since UTC midnight. Missing store is zero."""
    empty = {"input_tokens": 0, "output_tokens": 0}
    if not db_path or not Path(db_path).is_file():
        return empty
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    try:
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0)
                FROM judge_usage
                WHERE created_at >= ?
                """,
                (day,),
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        _logger.warning("judge usage for today could not be read", exc_info=True)
        return empty
    if row is None:
        return empty
    return {"input_tokens": int(row[0]), "output_tokens": int(row[1])}


def cap_status_text(db_path: str | None, *, cap: int | None = None) -> str:
    """One sentence for ``strata doctor`` and the stats header."""
    if cap is None:
        cap = configured_daily_token_cap()
    today = tokens_today(db_path)
    total = today["input_tokens"] + today["output_tokens"]
    usage = f"today {total} tokens ({today['input_tokens']} input, {today['output_tokens']} output)"
    if cap is None:
        return f"daily token cap off; {usage}"
    if total >= cap:
        return (
            f"daily token cap {cap} reached ({usage}); "
            "new judgments are refused until the cap resets"
        )
    return f"daily token cap {cap}; {usage}"


def load_price_table() -> tuple[dict[str, tuple[float, float]] | None, str]:
    """Prices per model, per million tokens. ``None`` when no table is configured."""
    from strata import file_settings, memory_settings  # noqa: PLC0415

    config = memory_settings.project_config_path()
    present, path = file_settings.config_value("price_table", config)
    if present:  # a relative path is relative to the project root, as the other paths are
        path = str(config.parent.parent / path)
    else:
        path = os.environ.get("STRATA_JUDGE_PRICE_TABLE")
    if not path or not path.strip():
        return None, "No price table is set (STRATA_JUDGE_PRICE_TABLE); tokens only."
    file = Path(path)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, f"Price table {path} could not be read; tokens only."
    if not isinstance(data, dict):
        return None, f"Price table {path} is not an object; tokens only."
    prices: dict[str, tuple[float, float]] = {}
    for model, entry in data.items():
        if not isinstance(model, str) or not isinstance(entry, dict):
            continue
        incoming = _price_number(entry.get("input_per_million"))
        outgoing = _price_number(entry.get("output_per_million"))
        if incoming is None or outgoing is None:
            continue
        prices[model] = (incoming, outgoing)
    return prices, f"Price table: {path}"


def format_judge_usage_report(report: dict[str, Any]) -> str:
    """The text form of :func:`judge_usage_report`."""
    lines = [
        "Judge usage",
        report["price_note"],
        _header_cap(report),
        "",
    ]
    rows = report["rows"]
    if not rows:
        lines.append("No judge calls in this window.")
        return "\n".join(lines)
    header = (
        f"  {'day':<10}  {'scope':<16}  {'call kind':<24}  "
        f"{'calls':>5}  {'input':>8}  {'output':>8}  cost"
    )
    lines.append(header)
    for row in rows:
        scope = row["scope_id"] or "(no scope)"
        cost = _format_cost(row)
        lines.append(
            f"  {row['day']:<10}  {scope:<16}  {row['call_kind']:<24}  "
            f"{row['calls']:>5}  {row['input_tokens']:>8}  {row['output_tokens']:>8}  {cost}"
        )
    return "\n".join(lines)


def _header_cap(report: dict[str, Any]) -> str:
    today = report["today"]
    total = today["input_tokens"] + today["output_tokens"]
    usage = (
        f"Today: {total} tokens ({today['input_tokens']} input, {today['output_tokens']} output)."
    )
    cap = report["cap"]
    if cap is None:
        return f"Daily token cap: off. {usage}"
    if report["over_cap"]:
        return f"Daily token cap: {cap}, reached. {usage} New judgments are refused."
    return f"Daily token cap: {cap}. {usage}"


def _format_cost(row: dict[str, Any]) -> str:
    if row["unpriced_calls"]:
        return "no price set"
    cost = row["cost"]
    if cost is None:
        return "no price set"
    return f"{cost:.6f}"


def _group_rows(
    rows: list[sqlite3.Row], prices: dict[str, tuple[float, float]] | None
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str | None, str], dict[str, Any]] = {}
    for row in rows:
        day = str(row["created_at"])[:10]
        key = (day, row["scope_id"], row["call_kind"])
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {
                "day": day,
                "scope_id": row["scope_id"],
                "call_kind": row["call_kind"],
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost": 0.0,
                "unpriced_calls": 0,
            }
            grouped[key] = bucket
        bucket["calls"] += 1
        bucket["input_tokens"] += row["input_tokens"] or 0
        bucket["output_tokens"] += row["output_tokens"] or 0
        price = None if prices is None or row["model"] is None else prices.get(row["model"])
        if price is None or row["input_tokens"] is None or row["output_tokens"] is None:
            bucket["unpriced_calls"] += 1
        else:
            incoming, outgoing = price
            bucket["cost"] += (row["input_tokens"] / 1_000_000) * incoming
            bucket["cost"] += (row["output_tokens"] / 1_000_000) * outgoing
    result = []
    for bucket in grouped.values():
        if bucket["unpriced_calls"]:
            bucket["cost"] = None
        result.append(bucket)
    result.sort(key=lambda item: (item["day"], item["scope_id"] or "", item["call_kind"]))
    return result


def _since_stamp(since: str) -> str:
    """*since* written the way ``created_at`` is (:data:`_STAMP`), so the two compare as times.

    ``--since`` and ``?since=`` take any ISO 8601 date or time: the record store's own
    ``2026-12-20 12:00:00``, a ``Z``, an offset. As strings these misorder against
    ``2026-12-20T12:00:00+00:00`` (``' '`` sorts before ``'T'``, ``'+'`` before ``'Z'``, and an
    offset is not converted). A value with no offset is UTC, like every Strata stamp. A value
    that does not parse is compared as given, as before.
    """
    try:
        parsed = datetime.fromisoformat(since.strip())
    except ValueError:
        return since
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime(_STAMP)


def _load_rows(
    db_path: str | None, *, since: str | None, scope_id: str | None
) -> list[sqlite3.Row]:
    if not db_path or not Path(db_path).is_file():
        return []
    clauses = ["1 = 1"]
    params: list[str] = []
    if since:
        clauses.append("created_at >= ?")
        params.append(_since_stamp(since))
    if scope_id:
        clauses.append("scope_id = ?")
        params.append(scope_id)
    sql = (
        "SELECT created_at, scope_id, call_kind, model, input_tokens, output_tokens "
        "FROM judge_usage WHERE " + " AND ".join(clauses) + " ORDER BY created_at"
    )
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            return list(conn.execute(sql, params).fetchall())
        finally:
            conn.close()
    except sqlite3.Error:
        _logger.warning("judge usage could not be read", exc_info=True)
        return []


def _enforce_daily_cap(request: dict[str, Any] | None = None) -> None:
    cap = configured_daily_token_cap()
    if cap is None:
        return
    db_path = current_usage_db()
    today = tokens_today(db_path)
    used = today["input_tokens"] + today["output_tokens"]
    if used >= cap:
        _record_cap_reached(db_path, request, used, cap)
        raise JudgeDailyCapReached(used, cap)


def _record_cap_reached(
    db_path: str | None, request: dict[str, Any] | None, used: int, cap: int
) -> None:
    """One ``daily_token_cap_reached`` row (slice 2b). Fleet-wide: it never counts toward a scope's
    memory_health. Best-effort: recording never changes the refusal."""
    if not db_path:
        return
    try:
        scope_id = _scope_and_contribution(request)[0] if request else None
        conn = sqlite3.connect(db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO metrics_events (kind, scope_id, value, detail) "
                    "VALUES (?, ?, 1, ?)",
                    ("daily_token_cap_reached", scope_id, json.dumps({"used": used, "cap": cap})),
                )
            _alerts.on_daily_cap(conn, used, cap)  # one fleet-wide operator alert
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — a metric never changes the refusal
        _logger.warning("daily_token_cap_reached row was not recorded", exc_info=True)


def _safe_record(
    kwargs: dict[str, Any],
    kind: str,
    *,
    response: Any,
    latency_ms: int,
) -> None:
    db_path = current_usage_db()
    if db_path is None:
        return
    try:
        _insert(db_path, kwargs, kind, response=response, latency_ms=latency_ms)
    except Exception:  # noqa: BLE001 — recording never fails a judgment
        _logger.warning("judge usage was not recorded", exc_info=True)


def _insert(
    db_path: str,
    kwargs: dict[str, Any],
    kind: str,
    *,
    response: Any,
    latency_ms: int,
) -> None:
    scope_id, contribution_id = _scope_and_contribution(kwargs)
    usage = getattr(response, "usage", None) if response is not None else None
    model = _response_model(response) or _request_model(kwargs)
    provider = _response_provider(response)
    pass_id = _review_pass_id.get() if kind == "review_pass" else None
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        row_id = f"jus_{secrets.token_hex(8)}"
        conn.execute(
            """
            INSERT INTO judge_usage (
                id, created_at, scope_id, call_kind, contribution_id,
                model, provider, latency_ms, input_tokens, output_tokens
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_id,
                datetime.now(UTC).strftime(_STAMP),
                scope_id,
                kind,
                contribution_id,
                model,
                provider,
                latency_ms,
                _token_count(usage, "input_tokens"),
                _token_count(usage, "output_tokens"),
            ),
        )
        if pass_id is not None:
            conn.execute(
                "INSERT INTO review_pass_usage (usage_id, pass_id) VALUES (?, ?)", (row_id, pass_id)
            )
        conn.commit()
    finally:
        conn.close()


def _token_count(usage: Any, name: str) -> int | None:
    if usage is None:
        return None
    value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _response_model(response: Any) -> str | None:
    if response is None:
        return None
    model = getattr(response, "model", None)
    return model if isinstance(model, str) and model else None


def _request_model(kwargs: dict[str, Any]) -> str | None:
    model = kwargs.get("model")
    return model if isinstance(model, str) and model else None


def _response_provider(response: Any) -> str | None:
    """The provider only when the endpoint itself returned one."""
    if response is None:
        return None
    provider = getattr(response, "provider", None)
    return provider if isinstance(provider, str) and provider else None


def _scope_and_contribution(kwargs: dict[str, Any]) -> tuple[str | None, str | None]:
    text = ""
    for message in _messages(kwargs):
        if isinstance(message, dict) and message.get("role") == "user":
            text = _content_text(message.get("content"))
            break
    scope_id = None
    marker = text.find(_SCOPE_MARK)
    if marker >= 0:
        rest = text[marker + len(_SCOPE_MARK) :]
        ident = rest.find("(id=")
        if ident >= 0:
            end = rest.find(")", ident)
            if end > ident + 4:
                scope_id = rest[ident + 4 : end]
    contribution_id = None
    contrib = text.find(_CONTRIBUTION_MARK)
    if contrib >= 0:
        rest = text[contrib + len(_CONTRIBUTION_MARK) :]
        line = rest.splitlines()[0].strip() if rest else ""
        contribution_id = line or None
    return scope_id, contribution_id


def _tool_name(kwargs: dict[str, Any]) -> str | None:
    choice = kwargs.get("tool_choice")
    if isinstance(choice, dict):
        name = choice.get("name")
        if isinstance(name, str) and name:
            return name
    return None


def _messages(kwargs: dict[str, Any]) -> list[Any]:
    messages = kwargs.get("messages")
    return messages if isinstance(messages, list) else []


def _is_follow_up(messages: list[Any]) -> bool:
    if len(messages) > 1:
        return True
    return any(
        isinstance(message, dict) and message.get("role") == "assistant" for message in messages
    )


def _is_echo_only_recheck(messages: list[Any]) -> bool:
    """The RULE 2 re-ask fired ONLY because the engine matched an echo (#138): the judge's own
    reasoning cited no operator directive, so the message lacks the "Your reasoning cites"
    opening."""
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            text = _content_text(message.get("content"))
            return _ECHO_MATCH_MARK in text and _CITED_MARK not in text
    return False


def _last_user_has(messages: list[Any], mark: str) -> bool:
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            return mark in _content_text(message.get("content"))
    return False


def _last_user_ends(messages: list[Any], tail: str) -> bool:
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            return _content_text(message.get("content")).endswith(tail)
    return False


def _is_overflow(messages: list[Any]) -> bool:
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            return _OVERFLOW_MARK in _content_text(message.get("content"))
    return False


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "\n".join(parts)


def _price_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    return float(value)


def _elapsed_ms(started: float) -> int:
    return int(round((time.perf_counter() - started) * 1000))
