# CLI reference

Every visible `strata` command and option, generated from `src/strata/__main__.py`.

## `strata`

Strata — shared memory for agent fleets.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--version` | — | show program's version number and exit |

## `strata start`

Migrate, auto-seed fleet.yaml, and run the backend.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--host HOST` | `127.0.0.1` | — |
| `--port PORT` | `8000` | — |
| `--reload` | `False` | Enable uvicorn auto-reload. |
| `--require-token` | `False` | Make a random token for this run, print a link that carries it, and require it on every API route. Also settable as require_token under [console] in .strata/config.toml; nothing turns it off except editing that file. |
| `--accept-network-risk` | `False` | Shorten the warning for a non-loopback --host to one line. It never hides the warning and changes no check. Also settable under [console] in config.toml. |
| `--allowed-host NAME` | `[]` | Accept this Host name as this Console's own (for example a proxy's name). Repeatable. |
| `--db DB` | — | DB path (default: ./strata.db). |
| `--skip-upgrade-check` | `False` | Bypass the V1→V1.2 upgrade guard. Use only after you have already run `strata export-fleet`, or on a fresh install. |
| `--skip-preflight` | `False` | Bypass all preflight prerequisite checks. |

## `strata migrate`

Apply pending SQLite migrations.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--db DB` | — | DB path (default: ./strata.db). |

## `strata bootstrap`

Validate fleet.yaml (no DB writes).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--config CONFIG` | — | Config path (default: ./fleet.yaml). |
| `--db DB` | — | Ignored (kept for backward compatibility). |

## `strata scopes`

List the fleet's active scopes.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--json` | `False` | Print what the Console gets, with counts per scope. |

## `strata summary`

Print a scope's curated summary.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |

## `strata record`

Print a page of a scope's record (contributions + judgments).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `--limit LIMIT` | — | Contributions per page (default: STRATA_RECORD_PAGE_SIZE). |
| `--before BEFORE` | — | Cursor: show contributions older than this contribution id. |
| `--swept` | `False` | Print the scope's correction withdrawals instead (every withdrawal a correction sweep made, newest first, with its claim/correcting text, how it was withdrawn, and whether it's been restored). |
| `--admitted-not-in-summary` | `False` | Show only admitted contributions that are no longer in the scope's current summary (judged from the stored lineage, not from the text). |

## `strata contribution`

Print one contribution by id: its state, verdict and note status.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `contribution_id` | — | A contribution id (c_...). |
| `--json` | `False` | Print the keys strata_read_contribution returns, as JSON. |

## `strata attention`

List what needs you: faults, and decisions that wait for you.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | One scope (default: every scope). |
| `--settled` | `False` | List what you marked as handled instead. |
| `--json` | `False` | Print as JSON. |

## `strata knowledge`

What a scope holds, grouped by subject.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope` | — | The scope id. |
| `--json` | `False` | Print as JSON. |

## `strata search`

Search what scopes hold, what they read from others, and the record.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `text` | — | What to look for, 2 to 200 characters. |
| `--scope SCOPE` | — | One scope (default: every scope). |
| `--limit LIMIT` | `100` | How many results each group gives, the newest first (default 100, at most 500). |
| `--json` | `False` | Print as JSON. |

## `strata binds`

The scopes that receive a directive.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | A directive's id (c_..., or op_... for the operator's). |
| `--json` | `False` | Print as JSON. |

## `strata perspective`

How big what a scope's agents read is.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope` | — | The scope id. |
| `--sizes` | `False` | Words, bytes and estimated tokens of each part, and the total. Required. |
| `--json` | `False` | Print as JSON. |

## `strata removals`

List what left memory: directives and context lines, with the cause.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | One scope (default: every scope). |
| `--since SINCE` | — | From this date, YYYY-MM-DD. |
| `--until UNTIL` | — | Up to this date, YYYY-MM-DD. |
| `--json` | `False` | Print as JSON. |

## `strata left-memory`

List what left memory or never got in, newest first, with the cause.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | One scope (default: every scope). |
| `--since SINCE` | — | From this date, YYYY-MM-DD. |
| `--until UNTIL` | — | Up to this date, YYYY-MM-DD. |
| `--states STATES` | — | Only these, with commas between: removed, declined, rejected, lapsed, judge_failed, dismissed (default: all). |
| `--limit LIMIT` | `50` | How many to list (default 50, at most 500). |
| `--before BEFORE` | — | Go on from here: the next_before of the page before. |
| `--json` | `False` | Print as JSON. |

## `strata history`

What happened to one note or directive.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `item_id` | — | A contribution or directive id (c_...). |
| `--json` | `False` | Print as JSON. |

## `strata scope-starts`

When each scope started.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--json` | `False` | Print as JSON. |

## `strata config`

The settings in effect.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata config show`

Every setting, its value and where it comes from.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--json` | `False` | Print as JSON. |

## `strata config get`

One setting and where it comes from.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `key` | — | As `config show` names it, or "section.name". |

## `strata config set`

Write a setting into .strata/config.toml.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `key` | — | — |
| `value` | — | — |
| `--from-environment` | `False` | Copy the value the environment or .env gives into the file. |

## `strata config unset`

Take a setting out of the file.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `key` | — | — |

## `strata status`

Show per-scope memory-freshness (read-vs-contribute staleness).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--window-days WINDOW_DAYS` | — | Recency window in days for the staleness metric (default: 30). |

## `strata stats`

Engine metrics computed from session state.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata stats writeback`

Write-back rate: sessions with at least one contribution, by harness.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--since ISO` | — | Only sessions that connected at or after this ISO 8601 date/time. |
| `--include-open` | `False` | Also count sessions that have not ended (default: ended sessions only). |
| `--idle-window DURATION` | — | A session with no recorded end counts as ended once idle this long (e.g. 30m, 24h, 2d, 90s; default 24h, or STRATA_SESSION_IDLE_WINDOW_SECONDS). |
| `--json` | `False` | Print the report as JSON. |
| `--export PATH` | — | Write one JSON line per session ({session_id, harness, outcome, accepted_count}). |

## `strata stats judge`

Judge calls, tokens, and cost by scope, call kind, and day.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--since ISO` | — | Only calls at or after this ISO 8601 date or time. |
| `--scope SCOPE` | — | Only calls recorded for this scope id. |
| `--json` | `False` | Print the report as JSON. |

## `strata stats forgetting`

Scope retirements and candidates. Operator items are left out.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | Only this scope. Omit for every active scope. |
| `--json` | `False` | Print the report as JSON. |

## `strata stats memory`

Memory metrics (counters, rule changes, inherited words) and open size alerts.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--since DAYS` | `30` | Window in days (default: 30). |
| `--scope SCOPE` | — | Only this scope. Omit for every scope. |
| `--json` | `False` | Print the report as JSON. |

## `strata review-pass`

Audit the store and report (never deletes); 'enable', 'disable', 'status' switch it.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | Only this scope (repeatable). |
| `--no-judge` | `False` | SQL checks only: no model call. |
| `--json` | `False` | Print JSON. |
| `--trigger TRIGGER` | `manual` | Choices: `manual`, `counter`. |

## `strata review-pass enable`

Turn the counter trigger on.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--every EVERY` | — | Judgments between passes. |

## `strata review-pass disable`

Turn the counter trigger off.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata review-pass reports`

Handle the reports a pass delivered.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata review-pass reports dismiss`

Close an open report, with a reason.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `report_id` | — | — |
| `--reason REASON` | — | Why it is closed. Required. |

## `strata review-pass status`

Show the switch and the next trigger point.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--json` | `False` | — |

## `strata skills`

Show or edit a skill's text (operator).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata skills show`

Print a skill file.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `name` | — | — |

## `strata skills edit`

Replace a skill file, or make one with --new. The old text is backed up.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `name` | — | — |
| `--new` | `False` | Make a new skill. |
| `--from-file FROM_FILE` | — | The whole new SKILL.md. Required. |
| `--reason REASON` | — | Why; it is recorded. Required. |

## `strata health`

Notes, judge use and sessions per UTC day, and since when each scope learned nothing. Reads only.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--since SINCE` | — | First day, YYYY-MM-DD (default: 30 days back). |
| `--until UNTIL` | — | Last day, YYYY-MM-DD (default: today). |
| `--scope SCOPE` | — | One scope only. |
| `--json` | `False` | Print what GET /health answers. |
| `--compare-version COMPARE_VERSION` | — | Compare before and from when a version was first seen. |
| `--compare-date COMPARE_DATE` | — | Compare before and from a day, YYYY-MM-DD. |
| `--days DAYS` | `14` | Days on each side of a comparison. |

## `strata digest`

One read-only report for the operator: what changed, what waits, scope health.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--since SINCE` | — | Start of the window, YYYY-MM-DD (default: digest_days). |
| `--json` | `False` | Print the report as JSON. |

## `strata doctor`

Diagnose a project's Strata wiring: config, DB, fleet, install, binding.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata judge-check`

Measure the configured judge against the frozen judge-check set. Prints the engine's cost estimate and asks y/N unless --yes.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--reps REPS` | `3` | Repetitions of each item (default: 3). |
| `--max-usd MAX_USD` | — | Stop the run when the next call would pass this many dollars. |
| `--price PRICE` | — | Input,output[,cache read] dollars per million tokens (for example 0.22,0.88). Wins over the provider listing. |
| `--yes` | `False` | Run without asking y/N. |
| `--out OUT` | — | Also write the JSON report to this path. |
| `--compare REPORT` | — | Compare this run with a saved report using the strict flags already stored on each per_item. Does not re-grade that report. |

## `strata operator`

Operator stratum: publish/supersede/retire operator memory, or correct a scope's native memory in person.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata operator publish`

Publish a new operator memory item attached at a scope.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `--content CONTENT` | — | Verbatim operator memory text. Required. |
| `--subject SUBJECT` | — | Optional short subject line. |
| `--until DATE` | — | End date, YYYY-MM-DD. |
| `--when TEXT` | — | Judged end condition. |

## `strata operator supersede`

Supersede an operator item ('op_' id) or a scope's native directive ('c_' id) in person.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `id` | — | An 'op_...' operator item id or a 'c_...' directive id. |
| `--content CONTENT` | — | Verbatim replacement content. Required. |
| `--subject SUBJECT` | — | Optional short subject line. |
| `--until DATE` | — | End date, only for an op_ id. |
| `--when TEXT` | — | Judged end condition, only for an op_ id. |
| `--reason TEXT` | — | Optional; kept in the history of both ids. |

## `strata operator retire`

Retire an operator item ('op_' id) or a scope's native directive ('c_' id) in person, without replacement.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `id` | — | An 'op_...' operator item id or a 'c_...' directive id. |
| `--reason REASON` | — | Optional free-text rationale. |

## `strata operator clear-end`

Remove a directive's end condition; the directive stays.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `id` | — | The 'c_...' directive id. |

## `strata operator dismiss-note`

Close a note that was never judged. It stays in the record.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `contribution_id` | — | — |
| `--reason REASON` | — | Required. |

## `strata operator restore-directive`

Restore a retired directive under its original id and bytes (operator).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `directive_id` | — | — |
| `--reason REASON` | — | Why it is restored. Required. |
| `--despite-conflict` | `False` | Restore it although the meaning check found a conflict or could not be made. |

## `strata operator confirm-conflicts`

Have the judge confirm a scope's unjudged structure-change wording pairs.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |

## `strata operator retire-item`

Retire an operator item, optionally as a release or a retraction.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `id` | — | An 'op_...' operator item id. |
| `--kind KIND` | — | currency (a release) or correction (a retraction). Requires --notice. Choices: `currency`, `correction`. |
| `--notice NOTICE` | — | Notice readers get. Requires --kind. |

## `strata operator candidates`

List open candidates on operator items.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope S` | — | Only candidates attached at this scope. |

## `strata operator dismiss-candidate`

Snooze one operator-item candidate.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | The candidate id. |
| `--reason REASON` | — | Why it is snoozed. Required. |
| `--days DAYS` | — | Snooze length, an integer from 1 to 365. Required. |

## `strata operator restore`

Restore a published item a correction sweep wrongly withdrew, under its original id and bytes — unjudged: the operator decides; the Console shows the refuted claim beside the item.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `item_id` | — | The 'pub_...' id of the withdrawn item to restore. |
| `--reason REASON` | — | Optional free-text rationale. |

## `strata operator show`

Print operator memory verbatim, plus the health signal.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | Attachment scope to show. Omit to show every attachment scope + totals. |

## `strata operator review`

Dispose of the directive changes a human-review scope holds.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata operator review list`

Show the held count and the age of the oldest held item.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | Only this scope's held items. |

## `strata operator review show`

Show a held condense: its proposed text and the notes it dropped.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | — |

## `strata operator review approve`

Enact a held item (the judge's ops unchanged, after a mechanical re-check).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | A held contribution id (c_...) or request (rr_...). |

## `strata operator review keep-context`

Store a held note found weaker than an inherited rule as context, not as a rule.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | — |

## `strata operator review reject`

Reject a held item. The reason is recorded and reaches the scope.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | — |
| `--reason REASON` | — | Required. |

## `strata operator alerts`

List the open alerts, newest first ('alerts ack <id> --reason TEXT' acknowledges).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--all` | `False` | Include closed and acknowledged. |
| `--json` | `False` | Print JSON. |

## `strata operator alerts ack`

Acknowledge an open alert, with a reason.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `alert_id` | — | — |
| `--reason REASON` | — | Required. |

## `strata operator attention`

Mark an entry of 'strata attention' as handled.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata operator attention settle`

Take an entry off the list, with a reason. Memory stays as it is.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | The id in the command 'strata attention' prints. |
| `--reason REASON` | — | Required. |

## `strata operator rejudge`

Have a note judged again that has no verdict because the judge failed.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `id` | — | The note's id (c_...). |

## `strata operator pending`

List the pending items that escalated (a scope left them open too long).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--scope SCOPE` | — | Only this scope's items. |
| `--json` | `False` | Print JSON. |

## `strata operator evidence`

List operator_evidence rows, shown with the directive each concerns.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata operator evidence list`

List operator_evidence rows (default: unseen only).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | Attachment scope to filter to. Omit to show every attachment scope. |
| `--all` | `False` | Include already-seen evidence, not just unseen. |

## `strata operator evidence seen`

Mark one evidence row seen — an explicit operator act, never a bare read.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `evidence_id` | — | — |

## `strata publication`

Show a scope's publication artifact, or bootstrap its initial publication.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata publication show`

Print a scope's publication artifact verbatim (or every scope that publishes).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | Scope whose publication to show. Omit to show every scope that publishes. |

## `strata publication bootstrap`

Bootstrap a scope's initial publication from its current summary.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |

## `strata launch`

Resolve scope/skill binding and exec claude with STRATA_AGENT_* set.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | Target scope ID. Omit to use .strata-role or interactive picker. |
| `--skill SKILL` | — | Override resolved skill (must be in permitted_skills when that list is set). |
| `--session SESSION` | — | Override auto-generated session ID. |
| `--skip-refresh` | `False` | Skip the pre-session manager-refresh step. Use when the API key is unavailable or for debugging. |
| `--skip-preflight` | `False` | Bypass all preflight prerequisite checks. |
| `--harness HARNESS` | — | Harness to start. Default: the project's recorded default (`strata set-default-harness`); else the single harness wired in this project, if exactly one is; else claude-code. 'codex' currently exits 1 — `strata launch` cannot bind Codex, whose MCP server does not inherit your shell (see README 'Using Strata with Codex CLI'). 'opencode' runs `opencode --standalone`, whose private server passes the binding on to its MCP server. Choices: `claude-code`, `codex`, `opencode`. |

## `strata refresh`

Judge a scope's pending input changes now (normally drained by the MCP server on bind or read).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope` | — | The scope to refresh. Omit and pass --all to refresh the whole fleet. |
| `--all` | `False` | Refresh every active scope, root-first (broader strata before narrower). |

## `strata export-fleet`

Export V1 fleet tables to fleet.yaml for V1.2 upgrade.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--db DB` | — | V1 DB path (default: ./strata.db). |
| `--out OUT` | — | Output fleet.yaml path (default: ./fleet.yaml). |
| `--force` | `False` | Overwrite --out if it already exists. |

## `strata register`

Idempotent brownfield installer — create .strata/config.toml, seed fleet.yaml, copy skills, merge MCP entry.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--description TEXT` | — | What the first scope's memory is for — written to the seeded fleet.yaml. The judge measures relevance against it. Without the flag, an interactive run asks once (blank is fine); a non-interactive run never asks. |
| `--no-strict` | `False` | Turn off strict Stop-hook enforcement (on by default): a silent session is no longer blocked once at its end; a background evaluator drafts a contribution instead. |
| `--adopt PATH` | — | Use the existing Strata store at PATH instead of creating one. Only needed when this project has more than one store and register cannot tell which is yours — with a single store it is adopted automatically. |
| `--fresh` | `False` | Create a new, empty store even though this project already has one. The existing store is left on disk but stops being the one this project reads and writes. |
| `path` | — | Project root directory (default: current working directory). |
| `--yes` | `False` | Skip the confirmation prompt when the directory has no project marker (.git, pyproject.toml, package.json, Cargo.toml, go.mod) and register anyway. Required for scripts/CI registering a markerless directory on purpose; has no effect when a marker is already present. |
| `--diff` | `False` | Read-only mode: show what would differ between current state and canonical without writing anything. Useful after `pipx upgrade strata`. |
| `--bootstrap-venv` | `False` | Create .strata/.venv/ with strata installed and update .mcp.json to use the absolute venv path. Use when pipx is not available or strata-mcp is not on PATH. |
| `--python PYTHON` | — | Path to a Python ≥ 3.11 interpreter used to seed the bootstrap venv. Only relevant with --bootstrap-venv. Defaults to the running interpreter when it is itself ≥ 3.11; otherwise the user must supply this flag explicitly. Strata cannot create a 3.11 venv from a 3.10 interpreter. |
| `--harness HARNESS` | — | Harness to wire (repeatable). Default: every harness detected on this machine (claude-code and/or codex); if none are detected, claude-code is wired anyway with a one-line notice. 'codex' merges Strata's [mcp_servers.strata] table and freshness Stop-hook block into the Codex CLI's own config.toml instead of .mcp.json; the Stop-hook wiring is schema-verified only (see README 'Using Strata with Codex CLI'). 'opencode' (wired only when named; a detected OpenCode gets a one-line hint) merges strata into the project's opencode.json, copies the write-back plugin into .opencode/plugins/strata/ and adds the Strata block to AGENTS.md. Choices: `claude-code`, `codex`, `opencode`. |

## `strata unregister`

Reverse the wiring `strata register` added, honouring the strict-additive contract in reverse: each artifact is removed only when it still byte-matches what register wrote. Artifacts you have since edited (the .gitignore block, the mcpServers.strata entry, a vendored skill) are reported and left in place. Your project's memory under .strata/ (fleet.yaml, DB, summaries, config.toml) is left untouched unless you pass --purge-data. With no --harness flag, every harness that is actually wired is reversed (see --harness); a harness named explicitly but not wired just prints a skip line. Exit code: 0 on success including nothing-to-do; 1 when something you asked to remove was left in place because it had been edited, so scripts can detect the partial case.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `path` | — | Project root directory (default: current working directory). |
| `--dry-run` | `False` | Show every action in the same format without writing anything. |
| `--purge-data` | `False` | Also delete the .strata/ workspace (fleet.yaml, DB, summaries, config.toml). Off by default — that data is memory, not wiring. Combine with --dry-run to preview what would be purged. |
| `--harness HARNESS` | — | Harness to reverse (repeatable). Default: every harness that is actually WIRED in this project (not every harness installed on this machine — see `strata register`'s default) — a harness named explicitly but not wired just prints a skip line. 'codex' removes the [mcp_servers.strata] table and freshness Stop-hook block from the Codex CLI's config.toml instead of .mcp.json — only when they still byte-match what `strata register --harness codex` wrote. 'opencode' does the same for opencode.json's mcp.servers.strata entry and .opencode/plugins/strata/. Choices: `claude-code`, `codex`, `opencode`. |

## `strata set-default-harness`

Write default_harness under [launch] in .strata/config.toml, so `strata launch` knows which harness to start without a --harness flag every time. Requires a registered workspace (`strata register` first).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `NAME` | — | Harness to make the default. One of: claude-code, codex, opencode. |
| `path` | — | Project root directory (default: current working directory). |

## `strata fleet`

Apply or review fleet structure changes (operator).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--db DB` | — | Record-store database path. |
| `--fleet FLEET_PATH` | — | fleet.yaml path (default: the resolved project fleet). |

## `strata fleet pending`

List changes waiting for approval.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata fleet apply`

Apply a pending change as the operator.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `change_id` | — | — |

## `strata fleet reject`

Reject a pending change as the operator.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `change_id` | — | — |

## `strata fleet add-scope`

Add a scope and its chain edge.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--id SCOPE_ID` | — | Required. |
| `--name NAME` | — | Required. |
| `--stratum STRATUM_ID` | — | Required. |
| `--parent PARENT_ID` | — | — |
| `--description DESCRIPTION` | — | — |
| `--reference REFERENCE` | — | Published scope the new scope reads. Repeatable. |

## `strata fleet remove-scope`

Remove a scope that has no children and no reference edges. Memory is kept.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |

## `strata fleet reparent`

Give a scope a new chain parent.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `--parent NEW_PARENT_ID` | — | Required. |

## `strata fleet add-edge`

Add a reference edge (FROM reads TO).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `edge_from` | — | — |
| `edge_to` | — | — |

## `strata fleet remove-edge`

Remove a reference edge.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `edge_from` | — | — |
| `edge_to` | — | — |

## `strata fleet show`

Show the fleet's automation level and each scope's effective level.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |

## `strata fleet set-automation`

Set the fleet automation level (auto, supervised, manual).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `level` | — | Choices: `auto`, `supervised`, `manual`. |

## `strata fleet set`

Set a setting for one scope (summary_max_words, automation, directive_warn_words, directive_alert_words, candidate_age_days, candidate_disuse_days).

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `key` | — | — |
| `value` | — | — |
| `--unset` | `False` | Go back to the fleet-wide value. |

## `strata fleet describe`

Set a scope's description.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `--description DESCRIPTION` | — | Required. |

## `strata fleet rename`

Give a scope another name.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `--name NAME` | — | Required. |

## `strata fleet set-skills`

Replace a scope's skills.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `--permitted PERMITTED` | — | Comma-separated; left out, any skill is allowed. |
| `--default DEFAULT` | — | Left out, there is none. |

## `strata fleet set-layer`

Move a scope to another layer.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `scope_id` | — | — |
| `stratum_id` | — | — |
| `--name NAME` | — | Only for a new layer. |
| `--ordinal ORDINAL` | — | Only for a new layer. |

## `strata fleet skills`

List the project's skills and which scopes use each.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `--json` | `False` | — |

## `strata fleet reemit`

Emit change events for one applied structure act (operator). Idempotent.

| Option / argument | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | show this help message and exit |
| `act_id` | — | — |
