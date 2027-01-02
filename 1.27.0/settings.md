# Settings

Every operator setting, generated directly from `src/strata/settings.py`, `src/strata/file_settings.py`, `src/strata/memory_settings.py`, and `src/strata/scope_settings.py`.

Where both exist, `.strata/config.toml` takes precedence over environment variables and `.env`, except for API keys (environment/`.env` only) and `[judge] base_url` when a judge API key is set in the environment.

## Judge

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `model` | `.strata/config.toml` `[judge]` | `qwen/qwen3-235b-a22b-2507` | `STRATA_MANAGER_MODEL`, `JUDGE_MODEL` | Model [type: str; restart required] |
| `base_url` | `.strata/config.toml` `[judge]` | `https://openrouter.ai/api` | `STRATA_JUDGE_BASE_URL`, `JUDGE_BASE_URL` | Address [type: str; restart required] |
| `judge_api_key` | environment / `.env` | not set | `STRATA_JUDGE_API_KEY`, `JUDGE_API_KEY` | API key |
| `anthropic_api_key` | environment / `.env` | not set | `STRATA_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY` | Anthropic API key |
| `provider` | `.strata/config.toml` `[judge]` | — | `STRATA_JUDGE_PROVIDER`, `JUDGE_PROVIDER` | Use only this provider [type: str; restart required] |
| `daily_token_cap` | `.strata/config.toml` `[judge]` | `none (no limit)` | `STRATA_JUDGE_DAILY_TOKEN_CAP` | Daily token limit (tokens) [type: cap; min: 0] |
| `price_table` | `.strata/config.toml` `[judge]` | not set | `STRATA_JUDGE_PRICE_TABLE` | File with prices per model, for the cost column [type: str] |
| `batch_cap` | `.strata/config.toml` `[judge]` | `1` | `STRATA_JUDGMENT_BATCH_CAP` | Notes judged together [type: int; min: 1] |
| `judge_max_tokens` | `.strata/config.toml` `[judge]` | `4096` | — | Longest answer (tokens) [type: int; min: 256] |
| `judge_retry_max_tokens` | `.strata/config.toml` `[judge]` | `8192` | — | Longest answer when one was cut off (tokens) [type: int; min: 0] |
| `condense_max_tokens` | `.strata/config.toml` `[judge]` | `8192` | — | Longest answer when shortening (tokens) [type: int; min: 1] |
| `attribution_reask` | `.strata/config.toml` `[judge]` | `1` | — | Ask again when it credits you with words you did not say [type: int; min: 0] |
| `occurrence_reask` | `.strata/config.toml` `[judge]` | `1` | — | Ask again when its quote of an event is missing [type: int; min: 0] |
| `first_quote_checks` | `.strata/config.toml` `[judge]` | `1` | — | Check the first answer's quotes [type: int; min: 0] |
| `duplicate_reask` | `.strata/config.toml` `[judge]` | `1` | — | Ask again when a repeat names a note not in memory [type: int; min: 0] |
| `follow_report_admit` | `.strata/config.toml` `[judge]` | `1` | — | Keep a past report that follows a rule [type: int; min: 0] |
| `weaker_tightening_check` | `.strata/config.toml` `[judge]` | `1` | — | Check that a tighter rule is not weaker than yours [type: int; min: 0] |
| `restore_meaning_check` | `.strata/config.toml` `[judge]` | `1` | — | Check a restored rule for meaning [type: int; min: 0] |
| `structure_confirm_max` | `.strata/config.toml` `[judge]` | `10` | — | Conflicts after a structure change judged per run [type: int; min: 0] |
| `near_copy_threshold` | `.strata/config.toml` `[judge]` | `0.8` | — | How alike a note and your directive must be to be a copy [type: float; min: 0.1; max: 1.0] |

## Memory size

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `summary_max_words` | `.strata/config.toml` `[memory]` | `500` | `STRATA_SUMMARY_MAX_WORDS` | Size limit of a scope's memory (words) [type: int; min: 1] |
| `publication_max_words` | `.strata/config.toml` `[memory]` | `500` | `STRATA_PUBLICATION_MAX_WORDS` | Size limit of what a scope publishes (words) [type: int; min: 1] |
| `window_verbatim_tail` | `.strata/config.toml` `[memory]` | `3` | `STRATA_WINDOW_VERBATIM_TAIL` | Recent notes the judge sees in full [type: int; min: 0] |
| `recency_window_size` | `.strata/config.toml` `[memory]` | `20` | `STRATA_RECENCY_WINDOW_SIZE` | Recent notes the judge sees at all [type: int; min: 1] |
| `directive_warn_words` | `.strata/config.toml` `[memory]` | `300` | — | Warn when directives pass (words) [type: int; min: 1] |
| `directive_alert_words` | `.strata/config.toml` `[memory]` | `400` | — | Alert when directives pass (words) [type: int; min: 1] |
| `alert_oldest_listed` | `.strata/config.toml` `[memory]` | `5` | — | Oldest directives named in that alert [type: int; min: 0] |
| `context_loss_floor` | `.strata/config.toml` `[memory]` | `0.5` | — | Hold a rewrite that keeps less than this share [type: float; min: 0.0; max: 1.0] |
| `context_loss_min_words` | `.strata/config.toml` `[memory]` | `100` | — | …and loses at least (words) [type: int; min: 0] |
| `delta_history_versions` | `.strata/config.toml` `[memory]` | `20` | — | Past versions kept [type: int; min: 1] |
| `closest_sentence_min` | `.strata/config.toml` `[memory]` | `0.5` | — | How alike a sentence must be to show as its new wording [type: float; min: 0.0; max: 1.0] |
| `summary_scope_check` | `.strata/config.toml` `[memory]` | `1` | — | Flag a memory line that names a scope its note does not [type: int; min: 0] |
| `condense_enabled` | `.strata/config.toml` `[memory]` | `False` | — | Shorten a full memory before judging [type: bool] |
| `condense_target_ratio` | `.strata/config.toml` `[memory]` | `0.8` | — | Shorten to this share of the limit [type: float; min: 0.1; max: 1.0] |
| `condense_loss_floor` | `.strata/config.toml` `[memory]` | `0.05` | — | Hold a shortening below this share [type: float; min: 0.0; max: 1.0] |
| `condense_partial_min_shrink` | `.strata/config.toml` `[memory]` | `0.25` | — | Keep a partial shortening of at least this share [type: float; min: 0.0; max: 1.0] |
| `condense_notice_markers` | `.strata/config.toml` `[memory]` | `["retired", "withdrawn", "withdrawal", "correction", "was wrong", "superseded by", "no longer applies"]` | — | Words that protect a line from shortening [type: strlist] |
| `d14_reason_max_edit_distance` | `.strata/config.toml` `[memory]` | `2` | — | Spelling difference allowed in a quoted reason [type: int; min: 0] |
| `implied_purpose_min_words` | `.strata/config.toml` `[memory]` | `50` | `STRATA_IMPLIED_PURPOSE_MIN_WORDS` | Suggest a description once memory has (words) [type: int; min: 1] |

## Forgetting

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `candidate_age_days` | `.strata/config.toml` `[forgetting]` | `90` | — | Ask about a directive older than (days) [type: int; min: 1] |
| `candidate_disuse_days` | `.strata/config.toml` `[forgetting]` | `60` | — | Ask about a directive not used for (days) [type: int; min: 1] |
| `date_near_days` | `.strata/config.toml` `[forgetting]` | `7` | — | Remind before an end date (days) [type: int; min: 0] |

## Waiting items

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `pending_shown_max` | `.strata/config.toml` `[pending]` | `20` | — | Items shown to an agent at the start [type: int; min: 0] |
| `pending_escalate_sessions` | `.strata/config.toml` `[pending]` | `3` | — | Escalate after this many sessions saw it [type: int; min: 0] |
| `pending_escalate_days` | `.strata/config.toml` `[pending]` | `7` | — | Escalate after (days) [type: int; min: 0] |
| `memory_health_failures` | `.strata/config.toml` `[pending]` | `3` | — | Tell the scope after this many failures in a row [type: int; min: 1] |

## Alerts

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `alert_failures_in_row` | `.strata/config.toml` `[alerts]` | `3` | — | Judge failures in a row [type: int; min: 1] |
| `alert_no_success_hours` | `.strata/config.toml` `[alerts]` | `24` | — | A note has waited (hours) [type: int; min: 1] |
| `alert_over_budget_after_reask` | `.strata/config.toml` `[alerts]` | `3` | — | Writes in a row over the size limit [type: int; min: 1] |
| `alert_condense_partial_streak` | `.strata/config.toml` `[alerts]` | `3` | — | Partial shortenings in a row [type: int; min: 1] |
| `alert_context_loss_hold` | `.strata/config.toml` `[alerts]` | `True` | — | A rewrite was held [type: bool] |
| `alert_daily_token_cap` | `.strata/config.toml` `[alerts]` | `True` | — | The daily token limit was reached [type: bool] |
| `alert_review_findings` | `.strata/config.toml` `[alerts]` | `True` | — | Alert me when a pass finds problems [type: bool] |
| `alert_list_hit` | `.strata/config.toml` `[alerts]` | `True` | — | An accepted note looks like an exception [type: bool] |
| `alert_weaker_unverified` | `.strata/config.toml` `[alerts]` | `True` | — | A new rule may be weaker than one above it [type: bool] |
| `undelivered_notice_hours` | `.strata/config.toml` `[alerts]` | `24` | — | A removal notice not yet delivered after (hours) [type: int; min: 1] |
| `decline_run_count` | `.strata/config.toml` `[alerts]` | `3` | — | Declines in a row from one sender [type: int; min: 1] |
| `decline_run_hours` | `.strata/config.toml` `[alerts]` | `24` | — | …counted within (hours) [type: int; min: 1] |
| `alert_banner_scopes` | `.strata/config.toml` `[alerts]` | `[]` | — | Scopes whose agents see alerts [type: strlist] |
| `alert_eval_min_interval_s` | `.strata/config.toml` `[alerts]` | `600` | — | Check at most every (seconds) [type: int; min: 0] |
| `alert_command` | `.strata/config.toml` `[alerts]` | `[]` | — | Command that sends alerts out [type: strlist] |
| `alert_command_env_pass` | `.strata/config.toml` `[alerts]` | `[]` | — | Variables that command may read [type: strlist] |
| `alert_command_timeout_s` | `.strata/config.toml` `[alerts]` | `10` | — | Stop that command after (seconds) [type: int; min: 1] |

## Review pass

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `enabled` | `.strata/config.toml` `[review_pass]` | `False` | — | Review the memory regularly [type: bool] |
| `every` | `.strata/config.toml` `[review_pass]` | `100` | — | Review after this many judge decisions [type: int; min: 1] |
| `max_judge_calls` | `.strata/config.toml` `[review_pass]` | `0` | — | Most judge calls in one pass (0 is no limit) [type: int; min: 0] |
| `stuck_after_minutes` | `.strata/config.toml` `[review_pass]` | `10` | — | Report a note never tried after (minutes) [type: int; min: 1] |
| `lock_stale_minutes` | `.strata/config.toml` `[review_pass]` | `120` | — | Treat a review as stopped after (minutes) [type: int; min: 1] |

## Sessions and records

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `strict` | `.strata/config.toml` `[freshness]` | `True` | — | Remind agents to write back before they finish |
| `evaluator_model` | `.strata/config.toml` `[freshness]` | not set | `STRATA_EVALUATOR_MODEL` | Model that drafts that reminder's note [type: str; restart required] |
| `idle_window_seconds` | `.strata/config.toml` `[freshness]` | `86400` | `STRATA_SESSION_IDLE_WINDOW_SECONDS` | Count a silent session as ended after (seconds) [type: int; min: 1] |
| `acknowledgements` | `.strata/config.toml` `[notices]` | `True` | — | Record who was told about a removal [type: bool] |
| `metrics_retention_days` | `.strata/config.toml` `[metrics]` | `90` | — | Keep measurements for (days) [type: int; min: 0] |
| `digest_days` | `.strata/config.toml` `[digest]` | `7` | — | Period a digest covers (days) [type: int; min: 1] |
| `record_page_size` | `.strata/config.toml` `[console]` | `20` | `STRATA_RECORD_PAGE_SIZE` | Record entries per page [type: int; min: 1] |
| `read_window_days` | `.strata/config.toml` `[console]` | `7` | — | Count sessions that read a scope in the last (days) [type: int; min: 1] |

## Access and launch

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `require_token` | `.strata/config.toml` `[console]` | `False` | — | Ask for a token to open this Console |
| `accept_network_risk` | `.strata/config.toml` `[console]` | `False` | — | Allow opening it from other machines |
| `allowed_hosts` | `.strata/config.toml` `[console]` | this machine | `STRATA_CONSOLE_ALLOWED_HOSTS` | Other host names it answers to |
| `default_harness` | `.strata/config.toml` `[launch]` | not set | — | Agent app to start |

## Files

| Setting | File / section | Default | Environment | Description |
| --- | --- | --- | --- | --- |
| `db` | `.strata/config.toml` (top level) | `./strata.db` | `STRATA_DB_PATH` | Database |
| `summaries_dir` | `.strata/config.toml` (top level) | `./summaries` | `STRATA_SUMMARIES_DIR` | Summaries |
| `fleet_yaml` | `.strata/config.toml` (top level) | `./fleet.yaml` | `STRATA_FLEET_CONFIG` | Fleet file |
| `migration_lock_timeout_s` | `.strata/config.toml` `[store]` | `30.0` | `STRATA_MIGRATION_LOCK_TIMEOUT_S` | Wait for a busy database (seconds) [type: seconds; min: 0] |

## Per-scope overrides

Settings a scope may override in `fleet.yaml` under `scopes[].settings` (`src/strata/scope_settings.py`, `OVERRIDABLE`).

| Setting | File / section | Minimum | Warn above | Description |
| --- | --- | --- | --- | --- |
| `summary_max_words` | `fleet.yaml` `scopes[].settings` | `1` | `5000` | Size limit of a scope's memory (words) |
| `automation` | `fleet.yaml` `scopes[].settings` | `1` | `None` | automation |
| `directive_warn_words` | `fleet.yaml` `scopes[].settings` | `1` | `None` | Warn when directives pass (words) |
| `directive_alert_words` | `fleet.yaml` `scopes[].settings` | `1` | `None` | Alert when directives pass (words) |
| `candidate_age_days` | `fleet.yaml` `scopes[].settings` | `1` | `None` | candidate_age_days |
| `candidate_disuse_days` | `fleet.yaml` `scopes[].settings` | `1` | `None` | candidate_disuse_days |
