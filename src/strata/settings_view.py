"""Every setting as ``strata config get`` and the Console's Settings page show it (#298, #306).

The values and sources are :func:`strata.config_report.rows`; this adds the plain name, group,
default, whether it can be written, and when a change takes effect.
"""

from __future__ import annotations

import ast
from typing import Any

from strata import config_report, file_settings, memory_settings
from strata.config_report import NO_LIMIT, _shown
from strata.settings import Settings

#: key -> (group, plain name, unit)
TITLES: dict[str, tuple[str, str, str]] = {}


def _group(group: str, *entries: tuple[str, str] | tuple[str, str, str]) -> None:
    for entry in entries:
        key, title, unit = (*entry, "") if len(entry) == 2 else entry
        TITLES[key] = (group, title, unit)


_group(
    "Judge",
    ("[judge] model", "Model"),
    ("[judge] base_url", "Address"),
    ("judge API key", "API key"),
    ("Anthropic API key", "Anthropic API key"),
    ("[judge] provider", "Use only this provider"),
    ("[judge] daily_token_cap", "Daily token limit", "tokens"),
    ("[judge] price_table", "File with prices per model, for the cost column"),
    ("[judge] batch_cap", "Notes judged together"),
    ("[judge] judge_max_tokens", "Longest answer", "tokens"),
    ("[judge] judge_retry_max_tokens", "Longest answer when one was cut off", "tokens"),
    ("[judge] condense_max_tokens", "Longest answer when shortening", "tokens"),
    ("[judge] attribution_reask", "Ask again when it credits you with words you did not say"),
    ("[judge] occurrence_reask", "Ask again when its quote of an event is missing"),
    ("[judge] first_quote_checks", "Check the first answer's quotes"),
    ("[judge] duplicate_reask", "Ask again when a repeat names a note not in memory"),
    ("[judge] follow_report_admit", "Keep a past report that follows a rule"),
    ("[judge] near_copy_threshold", "How alike a note and your directive must be to be a copy"),
    ("[judge] set_aside_check", "Check whether a note sets aside part of a rule (on, mark, off)"),
    ("[judge] set_aside_fine_threshold", "Score up to which a note is clearly fine (0 to 3)"),
    ("[judge] set_aside_decline_threshold", "Score from which a note clearly sets aside (0 to 3)"),
    ("[judge] set_aside_quote_reask", "Ask again when the set-aside quote is not in the note"),
)
_group(
    "Memory size",
    ("[memory] summary_max_words", "Size limit of a scope's memory", "words"),
    ("[memory] publication_max_words", "Size limit of what a scope publishes", "words"),
    ("[memory] window_verbatim_tail", "Recent notes the judge sees in full"),
    ("[memory] recency_window_size", "Recent notes the judge sees at all"),
    ("[memory] directive_warn_words", "Warn when directives pass", "words"),
    ("[memory] directive_alert_words", "Alert when directives pass", "words"),
    ("[memory] alert_oldest_listed", "Oldest directives named in that alert"),
    ("[memory] context_loss_floor", "Hold a rewrite that keeps less than this share"),
    ("[memory] context_loss_min_words", "…and loses at least", "words"),
    ("[memory] delta_history_versions", "Past versions kept"),
    ("[memory] closest_sentence_min", "How alike a sentence must be to show as its new wording"),
    ("[memory] summary_scope_check", "Flag a memory line that names a scope its note does not"),
    ("[memory] condense_enabled", "Shorten a full memory before judging"),
    ("[memory] condense_target_ratio", "Shorten to this share of the limit"),
    ("[memory] condense_loss_floor", "Hold a shortening below this share"),
    ("[memory] condense_partial_min_shrink", "Keep a partial shortening of at least this share"),
    ("[memory] condense_notice_markers", "Words that protect a line from shortening"),
    ("[memory] d14_reason_max_edit_distance", "Spelling difference allowed in a quoted reason"),
    ("[memory] implied_purpose_min_words", "Suggest a description once memory has", "words"),
)
_group(
    "Forgetting",
    ("[forgetting] candidate_age_days", "Ask about a directive older than", "days"),
    ("[forgetting] candidate_disuse_days", "Ask about a directive not used for", "days"),
    ("[forgetting] date_near_days", "Remind before an end date", "days"),
)
_group(
    "Waiting items",
    ("[pending] pending_shown_max", "Items shown to an agent at the start"),
    ("[pending] pending_escalate_sessions", "Escalate after this many sessions saw it"),
    ("[pending] pending_escalate_days", "Escalate after", "days"),
    ("[pending] memory_health_failures", "Tell the scope after this many failures in a row"),
)
_group(
    "Alerts",
    ("[alerts] alert_failures_in_row", "Judge failures in a row"),
    ("[alerts] alert_no_success_hours", "A note has waited", "hours"),
    ("[alerts] alert_over_budget_after_reask", "Writes in a row over the size limit"),
    ("[alerts] alert_condense_partial_streak", "Partial shortenings in a row"),
    ("[alerts] alert_context_loss_hold", "A rewrite was held"),
    ("[alerts] alert_daily_token_cap", "The daily token limit was reached"),
    ("[alerts] alert_review_findings", "A review found problems"),
    ("[alerts] alert_list_hit", "An accepted note looks like an exception"),
    ("[alerts] alert_set_aside", "A note was stored marked, or declined, by the set-aside check"),
    ("[alerts] undelivered_notice_hours", "A removal notice not yet delivered after", "hours"),
    ("[alerts] decline_run_count", "Declines in a row from one sender"),
    ("[alerts] decline_run_hours", "…counted within", "hours"),
    ("[alerts] alert_banner_scopes", "Scopes whose agents see alerts"),
    ("[alerts] alert_eval_min_interval_s", "Check at most every", "seconds"),
    ("[alerts] alert_command", "Command that sends alerts out"),
    ("[alerts] alert_command_env_pass", "Variables that command may read"),
    ("[alerts] alert_command_timeout_s", "Stop that command after", "seconds"),
)
_group(
    "Review pass",
    ("[review_pass] enabled", "Review the memory regularly"),
    ("[review_pass] every", "Review after this many decisions"),
    ("[review_pass] max_judge_calls", "Most judge calls in one review (0 is no limit)"),
    ("[review_pass] stuck_after_minutes", "Report a note never tried after", "minutes"),
    ("[review_pass] lock_stale_minutes", "Treat a review as stopped after", "minutes"),
)
_group(
    "Sessions and records",
    ("[freshness] strict", "Remind agents to write back before they finish"),
    ("[freshness] evaluator_model", "Model that drafts that reminder's note"),
    ("[freshness] idle_window_seconds", "Count a silent session as ended after", "seconds"),
    ("[notices] acknowledgements", "Record who was told about a removal"),
    ("[metrics] metrics_retention_days", "Keep measurements for", "days"),
    ("[digest] digest_days", "Period a digest covers", "days"),
    ("[console] record_page_size", "Record entries per page"),
    ("[console] read_window_days", "Count sessions that read a scope in the last", "days"),
)
_group(
    "Access and launch",
    ("[console] require_token", "Ask for a token to open this Console"),
    ("[console] accept_network_risk", "Allow opening it from other machines"),
    ("[console] allowed_hosts", "Other host names it answers to"),
    ("[launch] default_harness", "Agent app to start"),
)
_group(
    "Files",
    ("db", "Database"),
    ("summaries_dir", "Summaries"),
    ("fleet_yaml", "Fleet file"),
    ("[store] migration_lock_timeout_s", "Wait for a busy database", "seconds"),
)

#: Never written by `strata config set` or the Console: what a write could use to send the key or
#: the notes elsewhere, run a command, or open the Console wider. API keys are never in the file.
READ_ONLY: dict[str, str] = {
    "judge API key": "set it in the environment or .env",
    "Anthropic API key": "set it in the environment or .env",
}
for _key in (
    "[judge] base_url",
    "[alerts] alert_command",
    "[alerts] alert_command_env_pass",
    "db",
    "fleet_yaml",
    "summaries_dir",
):
    READ_ONLY[_key] = "edit .strata/config.toml for this one"
for _key in ("[console] require_token", "[console] accept_network_risk"):
    READ_ONLY[_key] = "edit .strata/config.toml for this one, or pass the flag to strata start"
READ_ONLY["[console] allowed_hosts"] = "pass --allowed-host to strata start"
READ_ONLY["[judge] batch_cap"] = "No effect in 1.26: every note is judged on its own."
_RESTART_AT_START = ("[console] require_token", "[console] accept_network_risk")


def _default(key: str) -> str:
    for spec in file_settings.FILE_KEYS:
        if spec.dotted == key:
            if spec.kind == "cap":
                return NO_LIMIT
            if not spec.field:
                return "not set"
            return _shown(Settings.model_fields[spec.name].default)
    for name, spec in memory_settings.REGISTRY.items():
        if f"[{spec.section}] {name}" == key:
            return _shown(spec.default)
    return {
        "[freshness] strict": "True",
        "[console] require_token": "False",
        "[console] accept_network_risk": "False",
    }.get(key, "not set")


def _joined(text: str) -> str:
    """A list as the page shows and takes it, ``a, b``; as it is when an item holds a comma."""
    try:
        items = [str(item) for item in ast.literal_eval(text)]
    except (ValueError, SyntaxError, TypeError):
        return text
    return text if any("," in item for item in items) else ", ".join(items)


def view() -> list[dict[str, Any]]:
    """One row per setting and per scope budget, for the project of the working directory."""
    import os  # noqa: PLC0415

    restart = {spec.dotted for spec in file_settings.FILE_KEYS if spec.restart}
    restart.update(_RESTART_AT_START)
    lists = {
        f"[{spec.section}] {name}"
        for name, spec in memory_settings.REGISTRY.items()
        if spec.kind == "strlist"
    }
    out = config_report.rows()
    hosts = os.environ.get("STRATA_CONSOLE_ALLOWED_HOSTS")
    out.append(
        {
            "key": "[console] allowed_hosts",
            "value": hosts or "this machine",
            "source": "strata start" if hosts else "default",
            "ignored": None,
        }
    )
    for row in out:
        key = row["key"]
        row.setdefault("note", None)
        if " [scope " in key:
            scope = key.split(" [scope ", 1)[1][:-1]
            row.update(
                group="Memory size",
                title=f"Size limit of {scope}'s memory",
                unit="words",
                default=_default("[memory] summary_max_words"),
                changed=row["source"] == "scope",
                editable=False,
                how=f"strata fleet set {scope} summary_max_words <words>",
                restart=False,
                can_copy=False,
            )
            continue
        group, title, unit = TITLES.get(key, ("Other", key, ""))
        editable = key not in READ_ONLY
        from_env = row["source"].startswith(("environment ", ".env "))
        row.update(
            group=group,
            title=title,
            unit=unit,
            default=_default(key) if key != "[console] allowed_hosts" else "this machine",
            changed=row["source"] not in ("default", "not set"),
            editable=editable,
            how=READ_ONLY.get(key),
            restart=key in restart,
            # only a file key has an environment spelling the writer can copy
            can_copy=editable
            and from_env
            and "name" in row
            and not row["value"].startswith(config_report.HIDDEN),
        )
        if key in lists:
            row.update(page_value=_joined(row["value"]), page_default=_joined(row["default"]))
    return out
