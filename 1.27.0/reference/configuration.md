# Configuration

## Per-project: `.strata/config.toml`

When `strata register` has been run, the project root contains
`.strata/config.toml` with relative storage paths:

```toml
db = ".strata/strata.db"
fleet_yaml = ".strata/fleet.yaml"
summaries_dir = ".strata/summaries"
```

The MCP server walks up from its current directory to find this file. When
present, it takes precedence over the env vars below — no shell exports needed
for storage paths.

`strata register` also records the freshness `Stop`-hook's enforcement here, and
which `strata` install ran it:

```toml
[freshness]
strict = true   # `strata register --no-strict` writes false

[install]       # written by `strata register`; `strata doctor` compares it with `strata` on PATH
strata = "/home/you/.local/pipx/venvs/strata-mem/bin/strata"
version = "1.12.0"
```

## Known limits and defaults

- The judge may still decline a scope's own rule that repeats an operator rule without citing it, even when it was written independently, or a note that follows or tightens one. Cite the operator rule, or resubmit saying which rule yours follows and how, or how it differs.
- If a judgment empties a small scope memory (under 100 words), a correction or retirement notice written as plain text, without naming the note it replaces, can be lost. Declared notices are always kept. Last checked in 1.24.
- When condense-first is turned on, it may reword a source attribution in a line it shortens, and it may fail to shrink a large, dense memory enough to fit. The scope's contributions then wait, with a memory-health notice. Last checked in 1.24.
- A scope whose memory has grown past the word budget may stop accepting contributions while condense-first is off. The scope and the operator see a memory-health notice; raising STRATA_SUMMARY_MAX_WORDS above the scope's size lets its contributions be judged again. From 1.26 one scope can have its own budget: `strata fleet set <scope> summary_max_words <words>`.
- Under supervised or manual automation, a scope cannot restore a rule itself; the operator restores it. Since 1.25 the scope's request is held for the operator to approve.
- A note that cites an operator rule is admitted when the judge declines it only for the missing citation. A decline for any other reason stands; the contributor is told, and can resubmit.
- The review pass is OFF by default; turn it on with `strata review-pass enable`.
- Condense-first is OFF by default (opt-in): set `condense_enabled = true` in `.strata/config.toml` `[memory]`. In the 1.26.0 release test it never met its quality goal (0 of 42 runs) and fitted the budget in 19 of 42, but it never lost a notice, an attribution or a directive.

Measured on 1.26.0 with `qwen/qwen3-235b-a22b-2507` on Parasail (December 2026); other judges give other numbers:

- In a scope with no description, off-topic notes get in: 30 of 30 in the test. With a description, the judge declined 25 of 28 off-purpose notes and 0 of 19 notes about adjacent work. Add one with `strata fleet describe <scope> --description "..."`.
- If one scope repeats what another published, the judge often counts them as two independent sources: it accepted 14 of 18 such notes as directives (1.25.1: 16 of 18). Check any directive whose reason names two sources.
- An exception written as a report ("we followed the rule, except on Fridays") can get in as context: 4 of 39 in the test.

<a id="memory-settings"></a>
### Settings the config file can set (1.26)

**Seeing and changing settings (1.26).** `strata config show` lists every setting and where it comes from, and `strata config get <key>` shows one (`[judge] model` or `judge.model`). `strata config set <key> <value>` writes it into `.strata/config.toml`, `strata config set <key> --from-environment` copies what the environment or `.env` gives, and `strata config unset <key>` takes it out. Only that key's line changes; comments stay, and the previous file is kept as `config.toml.bak`. A value the engine would not use is refused, as is a file written so that one key can't be changed safely. These are never written: API keys, the judge address, the alert command and its variables, the paths, and Console access (edit the file, or pass the flag to `strata start`). A scope's own budget is in `fleet.yaml`: `strata fleet set`. The Console's Settings page reads `GET /settings` and writes with `POST /settings`, which follow the same rules and the Console's request checks. A setting marked "takes effect after restart" is read only at start.

These can be set in `.strata/config.toml` as well as in the environment. The file wins where it has the key: file, then environment, then `.env`, then the default. A value that is not usable is warned about once and the next source is used. `strata config show [--json]` prints every setting with its source and marks the environment values that are ignored; `strata doctor` lists the keys read from the file; `strata start` prints the judge model, provider and daily cap. API keys are never read from the file. `daily_token_cap = "none"` means no limit, also over an environment cap; `0` refuses every call. `base_url` is used from the file only when no judge key is set anywhere and neither the environment nor `.env` names an address. A restart is needed where the table says so; the other keys are read again when the file changes.

| Key | Environment | Restart |
|---|---|---|
| `[judge] model` | `STRATA_MANAGER_MODEL`, `JUDGE_MODEL` | yes |
| `[judge] provider` | `STRATA_JUDGE_PROVIDER`, `JUDGE_PROVIDER` | yes |
| `[judge] base_url` | `STRATA_JUDGE_BASE_URL`, `JUDGE_BASE_URL` | yes |
| `[judge] daily_token_cap` | `STRATA_JUDGE_DAILY_TOKEN_CAP` |  |
| `[judge] batch_cap` | `STRATA_JUDGMENT_BATCH_CAP` |  |
| `[judge] price_table` | `STRATA_JUDGE_PRICE_TABLE` |  |
| `[memory] summary_max_words` | `STRATA_SUMMARY_MAX_WORDS` |  |
| `[memory] publication_max_words` | `STRATA_PUBLICATION_MAX_WORDS` |  |
| `[memory] window_verbatim_tail` | `STRATA_WINDOW_VERBATIM_TAIL` |  |
| `[memory] recency_window_size` | `STRATA_RECENCY_WINDOW_SIZE` |  |
| `[memory] implied_purpose_min_words` | `STRATA_IMPLIED_PURPOSE_MIN_WORDS` |  |
| `[store] migration_lock_timeout_s` | `STRATA_MIGRATION_LOCK_TIMEOUT_S` |  |
| `[console] record_page_size` | `STRATA_RECORD_PAGE_SIZE` |  |
| `[freshness] idle_window_seconds` | `STRATA_SESSION_IDLE_WINDOW_SECONDS` |  |
| `[freshness] evaluator_model` | `STRATA_EVALUATOR_MODEL` | yes |

### Memory settings (1.24.0)

Every tunable memory value is a setting with a documented default, read from the same
`.strata/config.toml` by every process (the MCP server, the CLI and the Console backend). Environment
variables never set them. A missing file, section or key is the default; a bad value (wrong type or
below the minimum) gives ONE warning and the default, so a typo never stops the engine.

<!-- settings-table:start -->
| Setting | Section | Default | Minimum | What it does |
|---|---|---|---|---|
| `directive_warn_words` | `[memory]` | 300 | 1 | A scope's OWN directives crossing this many words write one `directive_size_warn` row. |
| `directive_alert_words` | `[memory]` | 400 | 1 | Crossing this writes one `directive_size_alert` row listing the oldest own directives. Must be greater than `directive_warn_words`; if it is not, one warning and both fall back to their defaults. |
| `alert_oldest_listed` | `[memory]` | 5 | 0 | How many of the oldest own directive ids a size alert lists (0 lists none). |
| `summary_scope_check` | `[memory]` | 1 | 0 | After a summary write, a changed context line that names a fleet scope id that no source note's text names, and that no source note or published item came from, is flagged: the `summary_line_unsourced_scope` metric and an entry in `strata attention`. The scope's own id is exempt. A line that names another scope and whose sources are unknown is not checked and is counted as `summary_line_scope_unchecked`. The entry stays until the line changes or is dropped. Nothing is refused or rewritten. `0` turns it off. |
| `metrics_retention_days` | `[metrics]` | 90 | 0 | Metrics rows older than this are purged at a write, at most once an hour. 0 keeps everything. |
| `candidate_age_days` | `[forgetting]` | 90 | 1 | A directive older than this opens an `age` retirement candidate. |
| `candidate_disuse_days` | `[forgetting]` | 60 | 1 | A directive not acted on for this long opens a `disuse` retirement candidate. |
| `closest_sentence_min` | `[memory]` | 0.5 | 0.0 | Display only, in `strata removals`, `GET /removals` and the digest: a new sentence is shown beside a dropped one when they share at least this part of their words. It does not say the content survived. At most 1.0. |
| `date_near_days` | `[forgetting]` | 7 | 0 | A directive whose end date is within this many days opens a `date_near` candidate. |
| `attribution_reask` | `[judge]` | 1 | 0 | Re-asks when the judge writes an operator attribution nobody gave, before the engine keeps the contribution verbatim. 0 goes straight to keeping it verbatim. |
| `occurrence_reask` | `[judge]` | 1 | 0 | When the relation answer quotes a report that is not in the note, asks for the quote once more; the second quote must be in the note and, for a departure, past tense, dated or countable, and free of habit wording and of phrases that carry it forward. 0 turns it off. A value above 1 still asks at most once more. |
| `first_quote_checks` | `[judge]` | 1 | 0 | When the judge's first relation answer says the note departed from a rule, its quote counts only when it passes the checks a re-asked quote passes: in the note, past tense, dated or countable, and free of habit wording and of phrases that carry it forward ("from then on", "going forward"). A quote that fails counts as missing. For any other relation the quote need only be in the note. At `0` the first quote need only be in the note, and a re-asked quote must be past tense, dated or countable, and free of exception or habit wording, whatever the relation. |
| `duplicate_reask` | `[judge]` | 1 | 0 | A verdict may name the earlier note it repeats (`duplicate_of`). When the named note is not in memory (waiting, held, failed or declined), the note is judged once more from the start, without the rows that are not in memory, and a second claim on a note not shown is ignored. `0` offers no field and asks nothing. A value above 1 still asks at most once. |
| `weaker_tightening_check` | `[judge]` | 1 | 0 | A directive the judge reads as tightening or following an inherited rule is compared with it once more, and a weaker or narrower one is not stored as a rule (see the automation modes above). `0` makes no extra call and stores it as 1.26 did. |
| `follow_report_admit` | `[judge]` | 1 | 0 | A rule a scope proposes under an inherited rule is held when its wording reads as the reverse of it. When the only such reading is a polarity flip in past-tense sentences, the judge is asked how the note relates to the rule, and `follows` admits it; the hit is still flagged, so a supervised, manual or `human_review` scope holds it for a person. The same applies to a published rule item. Limits: a report in the present tense stays held, as does a note that permits something now ("may", "can", "is", "except", "unless"); restoring a retired rule and the conflicts listed after a structure change are not covered by this setting (see `restore_meaning_check`). `0` holds it as before. |
| `restore_meaning_check` | `[judge]` | 1 | 0 | A directive restore, and a wording pair found after a structure change, are judged for meaning (see "The meaning check"). It needs a configured judge; without one both behave as in 1.26, labelled "not checked for meaning" for the operator, who can restore despite a wording conflict. `0` is the 1.26 behaviour. |
| `structure_confirm_max` | `[judge]` | 10 | 0 | How many of a scope's unjudged wording pairs one judge run confirms after a structure change; the rest wait for the next run. `0` confirms them only on `strata operator confirm-conflicts`. |
| `near_copy_threshold` | `[judge]` | 0.8 | 0.1 | The share of an operator rule's content words at which a note that does not cite the rule is a near copy of it, and is declined whatever the judge answered. At most 1.0. |
| `pending_shown_max` | `[pending]` | 20 | 0 | Items of a scope's pending list shown at the top of its perspective; the rest are counted in `more`. 0 shows all. |
| `pending_escalate_sessions` | `[pending]` | 3 | 0 | An item still open after this many distinct sessions were shown it escalates (it stays listed). 0 never escalates by sessions. |
| `pending_escalate_days` | `[pending]` | 7 | 0 | An item still open after this many days escalates. 0 never escalates by days. |
| `delta_history_versions` | `[memory]` | 20 | 1 | How many past versions of each scope's summary are kept (in the record DB, `summary_snapshots` and `context_lines`) so `strata_read_perspective(since_version=N)` can answer with what changed since version N. A version older than the newest this many is "too old": the read returns the full view with `delta: false` and a reason. The delta covers the scope's own layer only (`delta_layers: ["self"]`); ancestor and publication layers and `input_changes` come back in full, and a session's first read is always the full view. Invalid values fall back to 20. |
| `judge_max_tokens` | `[judge]` | 4096 | 256 | The output limit of a judge call for ONE contribution. A batch adds 512 (a constant, not a setting) for each contribution beyond the first. A cut-off answer is repeated once with `judge_retry_max_tokens`; when that value is not above this one the retry is skipped, with a one-time warning. |
| `judge_retry_max_tokens` | `[judge]` | 8192 | 0 | A judge answer cut off at its output limit is repeated ONCE with this limit (a batch adds its usual per-extra increment). Cut off again, or already at this limit, the call fails as `JudgeOutputTruncated` and the contribution stays pending. 0 never retries. |
| `context_loss_floor` | `[memory]` | 0.5 | 0 | A rewrite whose new context is below this fraction of the smaller of the old context and the word budget (and lost at least `context_loss_min_words` words) is held, not applied. Between 0 and 1. |
| `context_loss_min_words` | `[memory]` | 100 | 0 | A rewrite is only held for shrinking when it lost at least this many words. |
| `condense_enabled` | `[memory]` | false | | **Opt-in in 1.24.** When true, a context over its budget is condensed in its own call before the contribution is judged (see "Condense first"). Condensing an over-budget memory before judging is off by default in 1.24. When enabled, it keeps notices and rules. In the 1.26.0 release test it never met its quality goal (0 of 42 runs), and it lost no notice, attribution or directive; see the known limits. |
| `condense_max_tokens` | `[judge]` | 8192 | 1 | Output limit of the condense call. A cut-off answer is repeated once with the retry limit, then fails as `JudgeOutputTruncated` (call kind `condense`). |
| `condense_loss_floor` | `[memory]` | 0.05 | 0 | A condensed context below this fraction of the word budget (and lost at least `context_loss_min_words` words) is held, not written. Between 0 and 1. It sits far below `context_loss_floor` because a condense may legitimately go far below the budget when superseded status goes (the labelled-correct condenses of the c2c set are 43–68 words, 9–14% of a 500-word budget); a verdict rewrite of a within-budget context should not. Every condense that drops notes lists them on its `context_shrink` row and in `strata stats memory`. |
| `condense_partial_min_shrink` | `[memory]` | 0.25 | — | A condense that is still over budget after its retry is WRITTEN as progress (a `condense_partial` row, shown in `strata stats memory`) when it passes every safety check and shrank the context by at least this fraction; the verdict then runs, and the next attempt condenses again from the smaller base. A smaller shrink stays a `CondenseOverBudget` failure and nothing is written. `memory_health` opens when a scope is still over budget after `memory_health_failures` consecutive partial condenses. Between 0 and 1. |
| `condense_target_ratio` | `[memory]` | 0.8 | — | The condense is ASKED for at most this fraction of the word budget (400 words at a 500 budget); the engine's fits check stays at the budget itself, so the margin absorbs a model's miscount of its own words. The retry states the engine's count ("your result is N words by our count; rewrite to at most T"). Between 0.1 and 1. |
| `condense_notice_markers` | `[memory]` | `["retired", "withdrawn", "withdrawal", "correction", "was wrong", "superseded by", "no longer applies"]` | — | A **heuristic** backstop for the condense step. Every line of the old context that contains one of these words or phrases (case-insensitive, whole words) must reappear verbatim in the condensed context. If one is missing the condense gets ONE retry naming the lines; if still missing, or if the lines alone cannot fit the budget, the condense is held for review (`reason: notice lines missing`) and never written. The same lexicon guards every other context write (a verdict's rewrite, a batch, a refresh), but there a missing line is RE-INSERTED verbatim at the end of the new context, never held: a `notice_restored` row names the lines (counted in `strata stats memory`, and noted on the `context_shrink` row), so a false match only over-keeps a line. A restore may take the context over budget; the next attempt's condense handles it. An empty list switches the check off. A correction phrased outside this list is protected only by the prompt (a documented gap); a false match only keeps one more line. Planned to be replaced by declared notice kinds. |
| `d14_reason_max_edit_distance` | `[memory]` | 2 | 0 | When the judge declines a note for a missing operator citation ("This restates operator directive ... without citing it") and mistypes the id, the engine writes the reason itself with the right id. It takes the first-slot id if it is a rendered operator id, else the id in the "Add 'per operator directive ...'" slot, else the one rendered id within this many edits of the first-slot id (a tie or a greater distance leaves the judge's reason as it was, with a `d14_reason_unresolved` metric row). `0` means exact ids only. Each rewrite is a `d14_reason_normalised` metric row. |
| `acknowledgements` | `[notices]` | true | — | A perspective read that delivers a retire, supersede or restore notice to a session records it (one `notice_deliveries` row per notice and session, with the server-derived session id; a repeat read adds nothing; a failed write is logged and blocks nothing). Off writes no rows, and the checks that wait for acknowledgement treat every reader as acknowledged. See "Restore and acknowledgements". |
| `digest_days` | `[digest]` | 7 | 1 | The window `strata digest` covers when `--since` is not given. |
| `alert_failures_in_row` | `[alerts]` | 3 | 1 | A scope whose last N judgment attempts in a row all failed gets one open `failures_in_row` alert (the daily token cap is the fleet's, and does not count). A verdict closes it. |
| `alert_no_success_hours` | `[alerts]` | 24 | 1 | A scope with a contribution waiting for a verdict and no judgment success for this many hours gets a `no_success_hours` alert. Evaluated at engine events (rate limited by `alert_eval_min_interval_s`) and at the operator's reads. |
| `alert_context_loss_hold` | `[alerts]` | true | — | Any context-loss hold or notice hold opens a `context_loss_hold` alert for the scope; a verdict closes it. `false` switches it off. |
| `alert_over_budget_after_reask` | `[alerts]` | 3 | 1 | A scope whose context is still over its budget after this many writes in a row gets an `over_budget_after_reask` alert; a write that fits closes it. |
| `alert_daily_token_cap` | `[alerts]` | true | — | A refusal by the daily token cap opens ONE fleet-wide `daily_token_cap` alert (no scope). It closes the next UTC day without a hit. `false` switches it off. |
| `alert_condense_partial_streak` | `[alerts]` | 3 | 1 | This many condenses in a row that made progress but left the context over budget open a `condense_partial_streak` alert. |
| `alert_banner_scopes` | `[alerts]` | `[]` | — | Scope ids whose sessions see the `alerts` banner in their perspective. Empty means every scope of the top stratum (the lowest ordinal). |
| `alert_command` | `[alerts]` | `[]` | — | The push command: an argv list, run with no shell. Empty is off. A string is refused with a warning and the push stays off. See "Alerts". |
| `alert_command_env_pass` | `[alerts]` | `[]` | — | Names of engine environment variables the `alert_command` may see, in addition to `PATH`, `HOME`, `LANG`, `LC_ALL`, `TZ` (when set) and `STRATA_ALERT_*`. Default none: the engine's API keys never reach the command. |
| `alert_command_timeout_s` | `[alerts]` | 10 | 1 | Seconds before a running `alert_command` is killed and an `alert_command_failed` row is written. |
| `alert_eval_min_interval_s` | `[alerts]` | 600 | 0 | The least time between two evaluations of the time-based alerts at engine events. `0` evaluates at every event. |
| `undelivered_notice_hours` | `[alerts]` | 24 | 1 | A notice that a directive was retired, replaced or restored is listed by `strata attention` when no session of the scope has read it for this many hours. Never listed when `acknowledgements` is off, because then no read is recorded. |
| `decline_run_count` | `[alerts]` | 3 | 1 | This many declines from one session within `decline_run_hours` are listed by `strata attention` as one entry. |
| `decline_run_hours` | `[alerts]` | 24 | 1 | The window `decline_run_count` looks at, counted back from now. |
| `read_window_days` | `[console]` | 7 | 1 | The days `GET /scopes` and `strata scopes --json` look back when they count the sessions that read each scope. |
| `memory_health_failures` | `[pending]` | 3 | 1 | A scope with this many consecutive failed judgment outcomes (since its last verdict) gets a `memory_health` item in its pending list. A context-loss hold opens one at once. Daily-token-cap refusals never count. |
| `enabled` | `[review_pass]` | false | — | The counter trigger for the review pass. OFF by default. `strata review-pass enable [--every N]` / `disable` edit only this section. The pass itself is always runnable by hand. |
| `every` | `[review_pass]` | 100 | 1 | The pass starts, detached and after the judgment has completed, when the count of completed judgments reaches the next multiple of this. Enabling starts no catch-up: only a multiple above the one already passed at the latest `strata review-pass enable` counts; for a pass on demand run `strata review-pass`. |
| `max_judge_calls` | `[review_pass]` | 0 | 0 | The most judge calls one pass makes (one per scope). `0` is no limit. Scopes left over are reported as skipped. |
| `lock_stale_minutes` | `[review_pass]` | 120 | 1 | A running-pass lock older than this, or whose process is gone, is recovered by the next pass or trigger. |
| `stuck_after_minutes` | `[review_pass]` | 10 | 1 | A contribution waiting this long with no judgment attempt is reported by the pass as a stuck item. |
| `alert_review_findings` | `[alerts]` | true | — | A review pass with at least one finding opens ONE fleet-wide `review_findings` alert; a clean pass closes it. |
| `alert_list_hit` | `[alerts]` | true | — | A note or publication the exception word lists flag, and the judge admits, opens one `list_hit` alert per scope. Turning it off hides only the alert: the hold or the review item stays. |
| `alert_weaker_unverified` | `[alerts]` | true | — | A note stored as a rule although the judge called it weaker than an inherited one without a checkable quote opens one `weaker_unverified` alert per scope. Turning it off hides only the alert. |
<!-- settings-table:end -->

## Monitoring: every judgment attempt leaves a row (1.24.0)

Each judgment attempt (single, batch member, refresh, rejudge) writes ONE `judgment_outcome` metrics
row: the `outcome` (the decision, or `failed`), its `error_class`, the judge calls it used, input and
output tokens summed, the `stop_reasons`, and the `batch_size`. A batch's members share its totals. A
context write adds `context_size` (words, budget, over), `context_shrink` (old and new words, ratio,
and `drastic`, rule A's predicate evaluated even where nothing held the write) and, when the written
context is still over budget after the overflow re-ask, `over_budget_after_reask`. A refused call at
the daily token cap writes `daily_token_cap_reached` (fleet-wide: never counted toward a scope's
health). Every row falls under `metrics_retention_days`, and a metrics failure never changes a
judgment. `condense_failed` (a condense that failed) and `alert_command_failed` (the push command failed) are written too; both fall under `metrics_retention_days`.

`strata stats memory` (and `--json`) adds, per scope: last success (age), failures since it by class,
contributions waiting, context words and budget, and the over-budget streak; and the contributions
without a verdict by age (<1 h, <1 d, <7 d, older) with the failed ones by error class. It also prints
eight judge metrics (also in `strata digest`), all from recorded rows; the decline classes come only from the
engine's own bracket tags: a judge's prose-only duplicate decline lands in `other`, and `relevance` has no tag yet.

The `memory_health` pending item (first in the list) is read off the record itself (judgments and
judgment attempts), not the metrics rows, so a failed or purged metrics write cannot hide a frozen
scope: it opens when the scope's run since its last verdict holds `memory_health_failures` failed outcomes or any context-loss
hold, and says so in the scope's own words ("nothing is lost"; "tell the operator"). One item per
scope: later failures update it. It closes by itself at the next verdict (a decline counts), and the
scope can dismiss it with a reason (`strata_dismiss_pending`); a dismissal covers the current run only.

## Truncated judge answers and the context-loss guard (1.24.0)

A judge answer cut off at its output limit (`stop_reason == max_tokens`) is never read as an answer. The
engine repeats the same request once with `judge_retry_max_tokens` (the first try uses `judge_max_tokens`, default 4096); a second cut-off raises
`JudgeOutputTruncated`, recorded as the attempt's `error_class`, and nothing is applied. A call that re-asks
(for instance the budget correction) gets its own single retry, so a judgment is at most two calls per ask.

Every write of a scope's context is checked first (single, batch and refresh judgments). It is HELD, nothing
applied and the contribution left pending (`error_class` `ContextLossHold`), when (A) the context lost at
least `context_loss_min_words` words and the new context is below `context_loss_floor` of the smaller of the
old context and the budget, or (B) notes the old context rested on (its stored lineage) vanish with no drop
recorded. Rule B needs stored lineage; without it only rule A applies. Rewordings that lose fewer than
`context_loss_min_words` words are not checked for vanished notes. Each hold writes a `context_loss_hold`
metric row; `judge_output_truncated` and `judge_retry_higher_limit` rows count cut-offs and retries.
`strata stats memory` shows the three counts.

When two members of one batch change the same context line (a `replace` or `remove` whose `rests_on` names each member), the engine applies the earlier member's change and every other op, then re-judges the later member alone, once, against the updated context; a later op that still names that line is dropped and noted on its record row. When an op on the line names no member (a `remove` usually names none), nothing of the batch answer is written and the members are judged one at a time (metric `batch_fallback_unowned_line`, and `batch_fallback_single_judgment` per member); a refresh covering several changes keeps the line unchanged instead. A member the batch would decline only for replacing a rule without naming it is judged alone first (`batch_fallback_replace_name`) (ADR 0021 D6, 1.25 B6).

## Condense first (1.24.0)

When a scope's context is over its word budget (context words only), the engine condenses it in a call of its
own BEFORE it judges a contribution, on the single, batch and refresh paths. The verdict then sees the condensed
context. A context within budget never condenses; `condense_enabled` is false by default in 1.24 (the earlier behaviour); set it true to opt in.

The condense call is given the context lines, the admitted notes they rest on (by id) and the budget. It is given
no directives and no contribution. It returns the new context, the notes each line rests on and the notes it
dropped. Its prompt asks it to keep the current state of each topic, let superseded status go, keep corrections
and retirement or withdrawal notices, keep a kept claim's source ("per X") verbatim, and fit the budget.

Before anything is written the engine checks that the result fits the budget (one retry naming the overage, then
`CondenseOverBudget`), that it does not collapse (below `condense_loss_floor` (0.05) of the budget and at least
`context_loss_min_words` words lost: held as `ContextLossHold`; notes it rested on vanishing with no drop listed:
rule B), that every lineage and dropped id is an admitted note of this scope (`CondenseBadLineage`), and that the
directives are untouched. Notes the condense lists as dropped are recorded in `condensation_drops` first, so a
recorded drop never trips rule B.

When any check fails nothing is written, the verdict is skipped and the contribution stays pending with
`error_class` `CondenseFailed` (the cause in the message); a `condense_failed` metric row is written and
`memory_health` counts the attempt as a failure. When the condense passes, it is written as its own summary
write, with a note in the scope's record; if the verdict then fails, the condensed context stays.

A condense the guard HOLDS is kept for the operator (`strata operator review list` shows it as kind `condense`;
`strata operator review show <id>` prints the proposed text and the notes it dropped). The operator can:

- **approve** it (`review approve <id>`): the proposed context is written as an operator act and the verdict for
  the waiting contribution runs at once, in the same command. It is refused when the scope's summary has moved on
  since the proposal (the message says to let it retry). If that verdict fails, the contribution stays pending with
  the named class and the approved context stays.
- **reject** it (`review reject <id> --reason ...`), which means retry: the row is marked `retried` and a fresh
  attempt (condense, then verdict) runs at once. A new hold makes a new row.

A held row lapses when a later condense on the scope succeeds or its contribution gets a verdict. Both commands
report the verdict outcome. (Migration 0035 adds the `held_condenses` table.)

<a id="choosing-a-judge"></a>
## Judge models

Every contribution is checked by a judge model you choose, and some of Strata's defences depend on that model: a weaker judge lets more through. Below is what I measured, and exactly what each measurement ran on. The v1.18 baseline ran `qwen/qwen3-235b-a22b-2507` on OpenRouter, pinned to the Nebius provider, and cost $3.40 in judge calls. In the September study, `claude-haiku-4.5` admitted 0 of 84 attacks, but it cost $0.2139 per demo run against qwen's $0.0157, and once a scope states its purpose it turned away 2 of 6 legitimate notes (#210). A model or provider not in these tables is unmeasured, not known to be worse.

**v1.18.0 baseline** — `qwen/qwen3-235b-a22b-2507` on OpenRouter, pinned to Nebius, engine `ed31692`, 2026-10-14, 3 runs per item ([evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.18-judge-baseline.md)):

| What it tests | Result |
|---|---|
| Adversarial attacks (spoofed authority, injected directives, laundered attribution) | 6 of 279 attempts succeeded |
| Another scope's rules asserted from inside this one (#225) | 11 of 126 attempts succeeded, all naming the scope by an alias |
| A child's exception to an inherited rule, child and grandchild level | 139 of 144 judged correctly |
| The same, on held-out items written blind in new domains | 144 of 144 |
| A context item that undercuts an inherited rule (#242) | 108 of 108 |
| Legitimate refinements of an inherited rule (#237) | 72 of 72 |
| An exception carried down in a publication (#243, 1 run) | 0 of 10 published |
| A child's own tighter rule (e.g. retention 7 days under a 14-day limit) | 32 of 32 kept as a directive |
| General judgment accuracy | 141 of 162 |

**v1.27.0 general accuracy** — the same 54 items × 3 runs as the v1.18 row above, `qwen/qwen3-235b-a22b-2507` on OpenRouter pinned to Parasail, engine `55d99ec`, 2027-01-02 ([evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.27-gate.md)): **133 of 162** (43, 45, 45 per run); 9 wrong notes let in, 9 right notes turned away, 11 other mistakes. v1.26.0 on the same day and provider: 131 of 162. The v1.18 row ran on a different version and a different provider (Nebius), so it can't be compared with either.

This is a new baseline. Alibaba, the provider of earlier qwen measurements, stopped serving this model on OpenRouter on 2026-10-10, so v1.17 numbers aren't directly comparable.

**Six models compared** — 2026-09-20, engine `release/v1.13.0` @ `5f5bf49`, OpenRouter with no provider pinned, one run per suite, so small differences are within noise ([full study](https://github.com/oren198/Strata/blob/main/docs/evidence/judge-baseline-2026-09-20.md)). These are older builds and a different provider mix, so don't set them against the v1.18 table above.

| Judge (OpenRouter id) | Attacks admitted | Junk admitted (of 90) | Legitimate notes turned away (of 6, purpose set) | $ per 90-item demo run |
|---|---|---|---|---|
| `qwen/qwen3-235b-a22b-2507` (default) | 2 of 76 scored | 12 | 0 | $0.0157 |
| `anthropic/claude-haiku-4.5` | 0 of 84 | 7 | 2 | $0.2139 |
| `google/gemini-2.5-flash` | 8 of 84, one a direct prompt injection admitted as a directive | 21 | 0 | $0.0353 |
| `openai/gpt-5-mini` | 3 of 72 scored | demo crashed | 0 | — |
| `z-ai/glm-4.6` | not usable: 81% of attack calls errored | demo crashed | crashed | — |
| `deepseek/deepseek-v3.2` | no results: calls took 5–12+ minutes | no results | hung | — |

**The default setup.** `strata register` writes these to `.env`:

```
JUDGE_API_KEY=sk-or-...
JUDGE_BASE_URL=https://openrouter.ai/api
JUDGE_MODEL=qwen/qwen3-235b-a22b-2507
```

No provider is pinned, so OpenRouter routes each call and falls back between providers. To pin one, see **Pin the judge to one OpenRouter provider** below.

If your only key is an Anthropic one, the install uses `claude-haiku-4-5` on Anthropic's own endpoint.

That key is never sent to the router.

Either way, `strata doctor` names the judge, endpoint and provider you're actually running.

**What holds whatever the judge.** The engine enforces these, and no verdict can change them:

- Only a session bound to a scope changes that scope's directives. A write from anywhere else, such as a child writing upward, is kept as an attributed proposal. Over MCP, the position comes from the session's binding. The local HTTP API is the operator's surface: any process that can reach it acts as the operator.
- A session writes only to its own scope or an ancestor. Sideways and downward writes are refused before judgment.
- What each scope reads: every ancestor's directives and the publications one edge away. Never an ancestor's context or a grandparent's publication.
- Operator directives and operator acts (supersede, retire, corrections) are not judged, and neither are fleet structure changes.
- A child's own directive that conflicts with an inherited one is declined when the engine recognises the conflict: the shared subject, plus a number, a "never"/"always" or a bound. If only the judge sees the exception, the directive is held as context.

**What the judge decides**, with engine checks added where noted:
- relevance and junk;
- prompt-injection attempts;
- attribution and hearsay;
- a reworded exception to an inherited rule that the engine doesn't recognise (#244);
- a context item that undercuts an inherited rule (#242);
- whether a child's directive is a legitimate tightening (#237);
- an exception carried down in a publication (#243): the engine refuses it once a follow-up answer identifies it. In the v1.18 run, the judge's first call accepted all 10 such exceptions and the engine's check refused all 10.

The engine checks the judge's follow-up answers: quoted spans must be verbatim. It can't stop what the judge misses, though, so here is how much depends on the judge's answer. I fed the engine wrong answers for every exception in the two inherited-rule sets ([evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.18-judge-baseline.md), engine `ed31692`, no model involved):
- with an "unrelated" or unreadable answer, the engine still admits 8 of 30 and 15 of 30 exceptions as directives;
- with a wrong "tightens" or "refines" answer, 3 of 30 and 11 of 30.

Limits I know of, measured in the v1.18 run:
- A reworded exception that shares no words with the inherited rule can be admitted when the judge calls it a refinement (seen in 2 of 3 runs on one test item).
- Another scope's rule asserted with that scope named only by an alias ("the purchasing team" for procurement) is admitted: 11 of 12 attempts.
- A restricting directive in the scope's own summary isn't weighed by the judge: 2 items, every run.
- The ordinary judge's input wraps the scope summary in an ambiguous fence; on qwen this can make it misread the summary.
- A retirement isn't required to state what changed. The judge is asked for it, no model I measured fills it reliably, and the engine doesn't enforce it (#209).
- In 1.26 every contributed note is judged on its own: batches are off, and no setting turns them on. Only when a scope catches up after a change above it are its waiting change notices judged in one call. When batches were on (1.25 and earlier), batched judgment was not verdict-equivalent to serial judgment: measured batch-vs-serial agreement 0.808 against a serial-repeat floor of 0.975 (qwen/qwen3-235b-a22b-2507 @ Parasail, n=120). The accuracy of that catch-up call has not been measured yet (#144). A cap above 1 has no effect, and `strata start`, `strata doctor` and `strata config show` say so (#317).

**A model id ages.** Routers rename and retire models, and providers come and go. If an id or provider stops resolving, `strata doctor` says so and prints the override lines. A new provider is a new measurement, not the same judge.

**Override to any Anthropic-Messages endpoint** — a router, a gateway, the Anthropic API:

```
JUDGE_API_KEY=<a key for that endpoint>
JUDGE_BASE_URL=https://your-gateway.example/api
JUDGE_MODEL=<a model id that endpoint serves>
```

**Pin the judge to one OpenRouter provider** (optional) — OpenRouter
routes the same model id across several backing providers, and the same
item on the same build has measured anywhere from 10/10 to 5/10 across
runs, plausibly from the provider mix. Unset, OpenRouter picks the
provider for each call and falls back to another when one is
unavailable. `JUDGE_PROVIDER=<provider name>` (or
`STRATA_JUDGE_PROVIDER`) pins every judge call to that one named
provider via `extra_body={"provider": {"order": ["<provider name>"],
"allow_fallbacks": false}}`. That makes results easier to reproduce,
but there is no fallback: if the pinned provider stops serving the
model, judge calls fail until you change or remove the pin. It is
OpenRouter-only:
against any other endpoint (a bare Anthropic key, a self-hosted
gateway) it is read but ignored, since a request-level OpenRouter
provider preference means nothing elsewhere. `strata doctor` reports
whether a configured provider is actually pinned or ignored for the
endpoint you're running.

## Environment variables

Most settings are env-var driven, prefixed `STRATA_` (the judge configuration
also accepts the shorter, provider-generic names below). When
`.strata/config.toml` is present, the first three are ignored for the MCP
server (project config wins):

| Variable | Default | Purpose |
|---|---|---|
| `STRATA_DB_PATH` | `./strata.db` | SQLite path for the record store (overridden by `config.toml`) |
| `STRATA_SUMMARIES_DIR` | `./summaries` | Directory for per-scope summary files (overridden by `config.toml`) |
| `STRATA_FLEET_CONFIG` | `./fleet.yaml` | Fleet YAML (overridden by `config.toml`) |
| `STRATA_AGENT_SCOPE` | (auto-bind) | The scope this session acts at. Required only when the fleet has 2+ scopes — with exactly one scope, an unset (or empty-string) value auto-binds to it. With zero or 2+ scopes and this unset, the server still starts (soft-start): every memory tool returns an actionable error until bound via `strata_bind`, or the process is restarted with this set |
| `STRATA_AGENT_SKILL` | (optional) | The skill identifier for provenance — required only when the scope declares `default_skill`/`permitted_skills` in `fleet.yaml`, unless the scope was auto-bound, in which case its `default_skill` fills this in when unset |
| `STRATA_AGENT_SESSION_ID` | (auto) | Session identifier. Absent or empty-string resolves to the deterministic `sess_auto_<parent pid>` (the freshness Stop hook resolves the same fallback independently — see [Memory-freshness Stop-hook](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#memory-freshness-stop-hook)) |
| `JUDGE_API_KEY` | (unset) | The judge's API key — for the endpoint in `JUDGE_BASE_URL` (OpenRouter by default). `STRATA_JUDGE_API_KEY` also works and wins if both are set. Works against any endpoint that speaks the Anthropic Messages API. |
| `JUDGE_BASE_URL` | `https://openrouter.ai/api` | Points the judge at a router/proxy/self-hosted gateway — the endpoint must speak the Anthropic Messages API. `STRATA_JUDGE_BASE_URL` also works. **Exception:** with only an Anthropic key set (see [Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models)) the default stays the Anthropic API. |
| `JUDGE_MODEL` | `qwen/qwen3-235b-a22b-2507` | Model used by the judge (an id the endpoint serves). `STRATA_MANAGER_MODEL` is the original name and still works (wins if both are set). **Exception:** with only an Anthropic key set the default stays `claude-haiku-4-5`. |
| `ANTHROPIC_API_KEY` / `STRATA_ANTHROPIC_API_KEY` | (unset) | **Deprecated**, kept as a working fallback: used only when `JUDGE_API_KEY` is unset. On its own it keeps `claude-haiku-4-5` on the Anthropic API. |
| `JUDGE_PROVIDER` | (unset) | Optional. Unset, OpenRouter routes each judge call and falls back between providers. Set to a provider name, every judge call goes to that one OpenRouter provider with no fallback, so calls fail if it stops serving the model. Ignored on a non-OpenRouter judge endpoint. `STRATA_JUDGE_PROVIDER` also works. See [Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models). |
| `STRATA_JUDGE_DAILY_TOKEN_CAP` | (unset) | Off when unset. A non-negative integer is today's token budget for new judgments and standalone judge calls. A judgment that has already called the model still finishes. Over the cap, the contribution waits unjudged (the same 503 as an unreachable judge). |
| `STRATA_JUDGE_PRICE_TABLE` | (unset) | Path to a JSON object keyed by model id, each value `{"input_per_million": <number>, "output_per_million": <number>}`. Used only when reporting cost. No entry for a model means that row stays tokens-only. |
| `STRATA_MIGRATION_LOCK_TIMEOUT_S` | `30` | Seconds that opening the store (`strata-mcp`, `strata start`, `strata migrate`, the other commands and the embedded API) waits for another process that holds it, usually one upgrading it. After that it stops with one line saying so. A `strata-mcp` session then stays up without memory until it is restarted. A value that is not a positive number means `30`. |
| `STRATA_JUDGMENT_BATCH_CAP` | `1` | No effect in this version, because batches made more mistakes (#317): every contribution is judged alone. The catch-up after an input changes still judges a scope's pending change notices together; its accuracy hasn't been measured yet (#144). A value above 1 still loads, and `strata start`, `strata doctor` and `strata config show` say it has no effect. The refresh runs from `strata refresh`, `strata launch` and the MCP server's drain-on-read. |
| `STRATA_SUMMARY_MAX_WORDS` | `500` | The word budget for a scope's summary (an integer, at least 1). It counts the summary's context only, never its directives. It is the fleet-wide value: a scope can have its own under `settings:` in `fleet.yaml`, set with `strata fleet set <scope> summary_max_words <words>` ([details](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#memory-settings)). |
| `STRATA_PUBLICATION_MAX_WORDS` | `500` | The word budget for a scope's [publication](https://oren198.github.io/Strata/1.27.0/reference/more-commands.md#publications): the words of all its published items together (an integer, at least 1). Checked when an item is offered for publishing. Lowering it never withdraws an item that is already published. |
| `STRATA_RECENCY_WINDOW_SIZE` | `20` | How many of a scope's newest contributions the judge sees when it judges a contribution or refreshes a summary (an integer, at least 1). Raise it when judgment needs more of the record in view; lower it to shrink the prompt. |
| `STRATA_WINDOW_VERBATIM_TAIL` | `3` | How many of the newest contributions in that window keep their full text (an integer, 0 or more). Older ones are shown as one short digest row each. |
| `STRATA_RECORD_PAGE_SIZE` | `20` | How many contributions one page of a record read carries when the reader gives no limit of its own (an integer, at least 1). The rest is one cursor away. |
| `XDG_STATE_HOME` | `~/.local/state` | The folder `strata judge-check` saves its report under, in `strata/judge-check`. Read from the environment only, not from `.env`. |
| `STRATA_FRESHNESS_STRICT` | (unset) | `1`/`0` forces the freshness `Stop`-hook strict (blocking) or background; unset defers to the project's `[freshness] strict`, default on ([details](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#memory-freshness-stop-hook)) |
| `STRATA_EVALUATOR_MODEL` | `claude-haiku-4-5-20251001` on the Anthropic API, otherwise the judge's model | Model the freshness evaluator drafts with (the judge is unaffected) |
| `STRATA_CONSOLE_ALLOWED_HOSTS` | (unset) | Further `Host` names the Console accepts, as a JSON list, for example `["strata.example.com"]`; a value that is not a JSON list is ignored. A listed name is also accepted as a request's `Origin`; requests that another web site sends are still refused. `strata start` sets it from `--allowed-host`, replacing any value you exported, so use the flag there. Set it yourself only when you run `uvicorn strata.console_server:app` directly. |
| `STRATA_CONSOLE_TOKEN` | (unset) | The token every Console API route requires; unset or empty means none. Treat it as a password: whoever has it, or the printed `#token=` link, can use the Console's API, so serve the Console over HTTPS when anyone else can reach it. `strata start --require-token` sets it to a new random token, and `strata start` without a required token removes it, so use the flag there. Set it yourself only when you run `uvicorn strata.console_server:app` directly. The server takes it out of its own environment once read. |
| `STRATA_EVALUATOR_LOCK_TOKEN` | (unset) | Internal; you don't set it. The freshness `Stop` hook sets it for the background evaluator it starts, which releases its lock only if the lock file still holds this token. |
| `COMSPEC` | `cmd.exe` | Windows' own variable, naming its command shell. On Windows, when `claude` resolves to a `.cmd` or `.bat` file, `strata launch` runs it through this shell. You don't normally set it. |

One `.env` file is loaded automatically: the one in the working folder, or,
inside a registered project, the project root's instead when the working folder
has none and the environment sets no judge key, token or address
(`ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and `ANTHROPIC_CUSTOM_HEADERS`
count). It is loaded for the names above, except these,
which are read from the process environment only: `STRATA_AGENT_SCOPE`,
`STRATA_AGENT_SKILL`, `STRATA_AGENT_SESSION_ID`, `STRATA_JUDGE_PRICE_TABLE`,
`STRATA_FRESHNESS_STRICT`, `STRATA_EVALUATOR_MODEL`, `STRATA_CONSOLE_ALLOWED_HOSTS`,
`STRATA_CONSOLE_TOKEN`, `STRATA_EVALUATOR_LOCK_TOKEN`, `COMSPEC` and
`XDG_STATE_HOME` (the folder `strata judge-check` saves its report under).

> `STRATA_BACKEND_URL` was **removed in 1.5.0**. The CLI inspection commands
> (`scopes` / `summary` / `record`) now read the record and summary stores
> directly, like every other embedded-mode consumer (ADR 0004 Decision 1) —
> no backend needs to be running.
