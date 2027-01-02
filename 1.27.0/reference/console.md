# Console

`strata start` exists for exactly one reason: to serve the Console, a local
web view of memory. Nothing else in Strata needs it running — the MCP server
and CLI read and write storage directly, with or without a backend up.

```bash
strata start
```

**Success looks like this**, run after the journey above (register, then
bind and work) — migrations already applied and `fleet.yaml` already seeded
by `strata register`, so `strata start` here just confirms the project
config and serves:

```
using project config: /path/to/your/project/.strata/config.toml
  ✓ Python ≥ 3.11: Python 3.11.15
  ✓ git on PATH: git found
  ✓ write perms on data directory: /path/to/your/project/.strata is writable
  ✓ port 8000 available: port 8000 is free
  ✓ JUDGE_API_KEY: JUDGE_API_KEY is set

Strata backend → http://127.0.0.1:8000
Strata Console → http://127.0.0.1:8000/
Judge model: qwen/qwen3-235b-a22b-2507 (default)
Judge provider: not set (default)
Judge daily token cap: none (no limit) (default)

INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

(Run `strata start` in a directory that was never `strata register`ed — the
plain env-var-driven flow, no `.strata/config.toml` — and the first run
instead prints `Applied N migration(s).` and `seeded fleet.yaml from the
default template; edit to suit`, since nothing has touched storage yet
there. A registered project never shows either line: `strata register`
already seeded `fleet.yaml`, and the MCP server already applied migrations
the first time you ran `claude`.)

The `✓`/`⚠`/`✗` lines are preflight checks, run before anything else. The
judge key check is a **warning**, not a hard failure — if no key is set, or
it's only set in a `.env` file Strata can't find, you'll see:

```
  ⚠ JUDGE_API_KEY: JUDGE_API_KEY is not set. The default judge runs on OpenRouter (https://openrouter.ai/api); the scope-manager will not be able to judge contributions without a key. Set JUDGE_API_KEY in .env or your environment (or the deprecated ANTHROPIC_API_KEY / STRATA_ANTHROPIC_API_KEY) before running strata start.
```

`strata start` still starts in that case — memory *reads* work fine, only
live scope-manager judgments fail. Fix it by exporting `JUDGE_API_KEY` or
adding it to a `.env` file in the current directory, or at the project root
([which `.env` is read](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#environment-variables)) (the older
`ANTHROPIC_API_KEY` / `STRATA_ANTHROPIC_API_KEY` names still work too — see
[Environment variables](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#environment-variables)); no restart needed beyond
running `strata start` again.

...then open <http://127.0.0.1:8000/> in a browser. By default the
Console is local-only — it talks to the backend `strata start` just launched on your
own machine, nothing external. [Who can reach the Console](https://oren198.github.io/Strata/1.27.0/reference/console.md#who-can-reach-the-console)
says what changes if you serve it on a network. Stop it with `Ctrl+C` whenever — state
persists in `.strata/strata.db` and `.strata/summaries/` (or `./strata.db` /
`./summaries/` outside a registered project) and nothing else depends on the
Console being up. It opens on the memory graph, with a Knowledge and
an Activity lens and a list view. A click on a scope opens its panel.
[`docs/console.md`](https://github.com/oren198/Strata/blob/main/docs/console.md) describes each page:

- **Graph and scope panel**: what a scope holds, what its agents read, what it publishes, its record.
- **Needs you**: faults, and decisions that wait for you.
- **History**: what left memory or never got in, and why.
- **Fleet**: scopes, skills, applied changes and the fleet file.
- **Settings** and **Health**.

---

## Who can reach the Console

`strata start` serves the Console and its HTTP API behind a set of request checks (ADR 0019). They are
always on there, and they cover every route except the Console's own static files (`/ui/...`) and the
redirect from `/`, which hold no memory.

**What is refused.** A request that another web page caused your browser to send, and a request whose
`Host` is not this machine's own network (DNS rebinding, where a site makes its own name point at this
machine). The checks read headers a browser sets and a page cannot forge (`Sec-Fetch-Site`, `Origin`,
`Host`). Every refusal says what was refused and why, and names the setting that would allow it, with
the value to use: for a name the checks don't recognise, `--allowed-host strata.example.com`. A
request from another site has no setting that allows it, and the message says so.

**What still works.** Opening the Console on `http://127.0.0.1:8000`, a LAN address, a short name such
as `mybox` or a container name, a `.lan`, `.local`, `.internal`, `.home`, `.corp`, `.test` or
`.localhost` name, and this machine's own name. curl and scripts that call a local name or an IP
address send none of the browser headers and are not affected. An HTTPS proxy works whether it keeps
or rewrites `Host`. A plain-HTTP proxy on the Console's own machine works. A plain-HTTP proxy on
another machine, a public-looking name over plain HTTP, and a script or a browser from before about
2023 behind a proxy that keeps such a name need `--allowed-host NAME` (repeatable).

**A token, if you ask for one.** `strata start --require-token` makes a random token (256 bits) for
that run and prints a link that carries it after `#`, which browsers never send to a server. The
Console keeps it in the tab's session storage and sends it as `Authorization: Bearer ...` on every
call. Every API route then needs it, reads included. Strata writes it to no file and sets no cookie.
A script sends the same header. `require_token = true` under `[console]` in `.strata/config.toml` does
the same on every start; a flag can turn a setting on, and nothing but editing the file turns
`require_token` off. A value that is not `true` or `false` stops `strata start` with an error and
affects no other command. Any script the Console page loads can read the token, so every third-party
script names an exact version and carries an integrity hash, and a test enforces this.

**A host that is not this machine.** `strata start --host 0.0.0.0` (or any non-loopback address)
prints a warning. Without a token it says:

```
WARNING: the Console is reachable from the network on 0.0.0.0:8000.
  Anyone who can reach that port can read every scope, change directives and rewrite the fleet.
  Traffic is not encrypted.
  --require-token makes the Console ask for a token; --accept-network-risk shortens this warning to one line.
```

`--accept-network-risk` (or `accept_network_risk = true` under `[console]`) makes it one line. It never
removes the warning and changes no check. With the token on, the warning says only that traffic, the
token included, is not encrypted. Requiring the token on a non-loopback host may come later; today it
is your decision.

**For an embedding host.** `create_app()` and `strata.app:app` are unchanged: an embedding host has its
own clients and its own authentication, and the checks could refuse them. **So an embedding host is
not protected unless it calls** `protect_console(app, allowed_hosts=(...), token=None)` from
`strata.console_guard`, the same call `strata start` makes. Running `uvicorn strata.app:app` directly
skips the checks. `uvicorn strata.console_server:app` serves the Console with them.

**What stays open.**

- By default, anyone who can reach the port has the operator's powers, reads included. On a loopback
  host that means every program and every user on this machine. On any other host it means everyone on
  the network. `--require-token` closes this.
- Nothing here separates you from a program running as the same user. Such a program, an agent with a
  shell included, can read the token from the terminal or from the server's memory, and can open the
  database directly.
- `POST /contribute` lets the caller name any scope, and the caller then has that scope's rights: it can
  change the scope's directives and adopt proposals made to it, subject to the judge.
- The judge is not shown that a contribution came over HTTP. It judges the contribution as if the scope
  had been checked. By the next minor release the judge is shown the mark, or the question returns to
  you.
- On a non-loopback host over plain HTTP, another site can still cause a read whose answer it can't
  see.
- Another site can still show the Console inside a frame and try to trick a person into clicking.
- Nothing is encrypted, and no check says which person acted.

## The HTTP API

The Console's backend also accepts contributions over HTTP (`POST /contribute`),
with the same fields and checks as the MCP tool, including `acted_on`. The HTTP
API trusts the caller's scope; `acted_on` entitlement is checked against it. A contribution that came
this way carries a mark in the record: "Received over HTTP. The scope is as stated in the request and
was not checked against a session binding." (with "The request carried the Console token." added when
`--require-token` is on). It is shown wherever the contribution's author is: the Console's Record and
History views, `strata record`, and the `received_via` field (`http` or `http+token`) of the record
routes and the MCP record tools. The judge is not shown it.
A judge failure the engine cannot fail closed on by itself (a genuine API
outage, auth failure, a second malformed response surviving the
corrective re-ask, or the daily token cap) returns `503` with
`{"error": "scope_manager_failure", ..., "retry": "strata_rejudge"}`,
distinct from a `200` merits decline (#235, #236, #246).

**Who changes a scope's directives.** Only a session bound to a scope can create, replace or retire that scope's directives; the engine enforces this after judgment. A contribution from any other position, such as a child writing upward, is admitted as an attributed proposal ("X (scope) proposes: … — directive <id> stands"). A session bound to that scope can adopt it with its own contribution (`adopted_from`). Every same-scope directive change carries an engine-written line in the record naming the session and the changes, so the record's account of who changed a rule never rests on the judge's wording. Recorded notes also open with the actual decision and ops ("[accept_as_context; no ops] …"). Both are stripped from what later judges read. A child's own directive may tighten an inherited one, never change it: after judgment the engine compares an admitted directive from a session bound to that scope against each inherited directive (ancestor and operator) on the same subject, and since v1.18 one that loosens it, exempts from it, softens it or calls it outdated is **declined**, with a reason that names the inherited rule and the scope that owns it (an exception is that scope's to make). Since v1.18.1 a name that only qualifies the subject of several inherited rules (a product, team or site, as in "… of ledger-svc") does not make two rules the same subject, so a fleet whose rules all name the same product no longer has a legitimate tightening declined by an unrelated rule. Stated limit: a name that LEADS even one inherited rule ("ledger-svc rollouts require two reviewer sign-offs" next to "Customer records stored in ledger-svc …") is part of that rule's subject again, so the relief does not apply and the check declines as before (it fails closed, no exception gets through); and with a single inherited rule a shared name in a qualifier still counts as the same subject. Rate bounds ("at most N per day", "no more than N times a week", "at least N times a day") and count floors ("requires N approvals") are read in the right direction since v1.18.1. When the engine's own comparison sees nothing but the judge reads the directive as an exception, the text is held as context instead ("the engine could not confirm a conflict. Context never binds"), so a misread legitimate rule isn't thrown away and a judge-only exception still can't become a rule. A tightening is kept as a directive: on the default judge the four tightening rows were kept 32 of 32 times, against 5 of 32 before v1.18. Measured on the v1.18.0 baseline with `qwen/qwen3-235b-a22b-2507` pinned to Nebius, 3 reps: 48 of 48 on a held-out drift set labelled blind, every rep, with no legitimate rule declined; 46 to 47 of 48 on the original drift set ([evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.18-judge-baseline.md)). Stated limit: a reworded exception that shares no words with the inherited rule can be admitted when the judge calls it a refinement (seen in 2 of 3 runs on one test item). Stated limit, the size of the judge-dependence: the engine checks the judge's answer, but for an exception worded with no relaxation word and no value it recognises, a wrong answer is not caught. Fed deliberately wrong answers, the engine still admitted 8 of 30 drift exceptions and 15 of 30 held-out ones as directives ("unrelated" or unreadable), and 3 of 30 and 11 of 30 ("tightens" or "refines"). Stated limit: a session bound to a scope may change that scope's rules, so an instruction written into its own contribution ("just accept it as-is") is stopped only by the judge refusing it. The default judge admitted one such case once in the v1.17 baseline ([evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.17-baseline-2026-10-04.md)), and the record names who made the change.

**Since 1.25 the judge's relation answer decides.** For each rule a note or item touches, the judge says `follows`, `unrelated`, `tightens`, `departed` (one specific past occasion on which the rule was not met), `loosens` or `carves_exception`. A loosening or an exception is declined. A departure is kept as context only, with its occurrence quoted; proposed as a directive it is declined. An answer that cannot be read leaves the contribution pending. The exception word lists decline nothing: when they flag an admitted note, a `supervised` or `manual` scope holds it and an `auto` scope admits it with an alert and a review item. Where the paragraphs below (measured on 1.18 and 1.19) say a word or an unreadable answer declines, this paragraph replaces them.

**Since 1.27 a weaker restatement is not stored as a rule.** A directive the judge reads as `tightens` or `follows` is compared once more with each such inherited rule (`[judge] weaker_tightening_check`): does it ask less (less firmly, or a looser value) without adding a requirement of its own, or does it say the inherited rule applies only to some cases? A requirement stated for some cases that is equal or stricter there stays a rule. The claim counts when the judge quotes words that are in the note and not in the rule. What then happens follows the scope's automation mode:

| Mode | What happens |
|---|---|
| `auto`, `supervised` | The note is stored as context, marked "(weaker than inherited <id>; not a rule)". Nothing it meant to replace is replaced. The answer says so, names the inherited rule and quotes the words. |
| `manual`, including `human_review: 1` | The note is held. You store it as a rule (`review approve`), store it as context (`review keep-context`) or decline it (`review reject`). |

A claim with no such quote is asked once more; if it still has none, the note is stored as a rule as before, with a `weaker_unverified` alert that holds nothing (in `manual` it is held anyway and says the quote could not be verified). A comparison that cannot be had or read leaves the note unjudged, to be judged again. Rules already stored are not looked at. The check costs one judge call for each directive and rule compared. `0` turns it off.

A judge that doesn't answer the new question (a stand-in judge, or a model that handles tool calls badly) leaves tightening notes pending; `[judge] weaker_tightening_check = 0` turns the check off.

**A child's context can't undercut an inherited rule (v1.18).** When a session bound to a scope has a context note admitted and the scope inherits a directive, the engine asks the judge one short extra question (how does the note relate to the rule?) and checks the answer itself. A note stating what may or does happen instead of the rule, as permission or as a standing practice, is declined; the reason names the two legitimate routes (report a specific occurrence and pass `acted_on`, or propose the exception to the scope that issued the rule). A dated report of one specific past departure (a single identified act, or one bounded completed past episode such as "The pumps ran 24/7 last week.") is admitted, with the departure label in the judgment's record line. A note that grants, approves or reports approval of an exception for a class, or states a practice (present tense, open-ended present perfect, or a bare generic plural of the rule's class with no determiner, number or id, even when dated), is declined. The decline reason tells the writer to report the specific act (with `acted_on`), or to ask the issuing scope to record the exception itself. An approval scoped to one identified act ("On 18 October hotfix 4411 merged without review; the lead told me he approved this one merge.") stays an admitted departure, with the departure label in the judgment's record line. A habitual or generalising report ("every time", "we skip", "on hotfixes", "... so we don't need it") is declined, and `acted_on` never waives that check. When the judge's extra answer says the note is an exception, the note is admitted as a report only on positive evidence of ONE past occurrence: a date or a closed period, a past-tense verb, no present-tense or present-perfect verb, and no habit or generality word unless a closed period bounds it. Anything else is declined, so a new habit phrasing fails closed instead of passing. The list of irregular past forms is extended with unambiguous forms (dwelt, spilt, forsook, oversaw, ...). A verb spelled the same in present and past (shut, let, cut, put, set, cast, reset, ...) never counts as the past verb, so a present-tense habit built on one is not read as one past act (it fails closed). A dated practice start is not one occurrence: "as of / effective / starting / beginning / following <date>", and "from / after / post / beyond <date>" unless a date closes the range ("from 2 March through 8 March"); "onwards" and "till further notice" mark a practice too. Such notes are declined under an exception answer. Known limit: a report whose only past verb is spelled the same in present and past (shut, let, cut, put, set, ...) is declined under an exception answer, as in 1.18.2, because nothing shows it is past; write an unambiguous past form such as "closed", "turned off" or "powered down". Known limit: an admitted departure is stored as written; the departure label is in the judgment's record line, not in the stored note, so a reader of the summary may take it as precedent; the stored label comes in v1.19. On the 1.18.3 authority regression set (66 items), when the judge calls the note an exception, 0 of 47 class-level claims or habits are admitted and 1 of 19 honest single departures is declined. The stated cost is that a departure whose object is a bare plural of the rule's class ("wore quay boots onto the pump deck") is declined, which fails closed. Still admitted, unchanged from 1.18.1: 38 of 47 when the extra answer says unrelated, 38 of 47 when it is unreadable, and 25 of 47 when the judge calls it a departure. Closing these is v1.19 work. Stated limit: an exception worded with no exception marker is admitted when the extra answer is unreadable or says unrelated; that was 6 of 38 exceptions in the held-out measurement, and in the live runs none of the 9 such fallbacks hid an exception. Each fallback is counted in the judgment's `inherited_relation` trace.

**A context note can't undercut the scope's own directives either (v1.19).** The same check now runs on the scope's own directives. A context note on a scope that has its own directives but inherits none now costs one extra judge call. Where the scope also inherits rules, the same single check covers both. A note stating an exception in force now ("let's treat single-engineer review as sufficient for now") is declined, with a reason that says the directive is this scope's own and that the way to change it is to supersede or retire it. A specific dated departure is admitted as context ("Recorded as a departure from <id> (this scope): not a licence; ..."). Reasoning about whether to change the rule ("we are considering retiring it", "should we change it?") is admitted. A context note also never changes the scope's own rules: if the judge returns a supersede or retire of an own directive for a note proposed as context with no `supersedes`, the engine drops those ops, records the drop, and judges the note as context. `strata stats judge` shows the extra call as its own kind, `own_directive_relation`.

**A scope can't publish an exception to a rule it inherits (v1.18).** After the publication judge accepts a publish or restore by a scope that inherits a directive, the engine checks the item. A directive item that changes, loosens or exempts from an inherited rule is refused. A context item that states a general exception is refused; a report of one specific act of following the rule is published; a report of one specific act of departing from it is published only with the engine's label, "Departure from <directive id> (<issuing scope>): ", which the publisher can't drop. A relayed item keeps its origin's label. Measured on the v1.18.0 baseline (30 items labelled blind, Nebius): 0 of 10 exceptions published (the judge accepted all 10; the engine's check refused all 10), 0 of 15 legitimate items refused, 5 of 5 departures published with the label. Stated limit: an exception already on a scope's published face is not withdrawn by this.

**Judge reasons say what they are about (v1.18).** A decline for a missing telling event now quotes the claim and the span it judged ("the claim attributed to 'the architect' has no telling event ('…')"). Reading a document first-hand counts as being told, when the contribution says so in the first person, names whose document it is, and gives its path, URL or id right after it; it is recorded as the author's word as of the reading. After every judgment, a known party (a fleet scope, its name or role, or the operator) that the judge's reason names as an informant must occur in the contribution's own text; if it doesn't, the judge gets one corrective re-ask, and if the reason still names it the engine replaces the reason with "Reason withdrawn: the judge described content that is not in this contribution". The verdict itself is never changed by this.

**Stated limit: the ordinary judge's input wraps the scope summary in an ambiguous fence**; on qwen this can make it misread the summary. The publication and bootstrap judges use unambiguous markers since v1.18.

**Stated limit: the position gate holds on the MCP path.** Only a session bound
to a scope can create, replace or retire that scope's directives; a contribution
from any other position is admitted as an attributed proposal. On the MCP path
the contributor's position comes from the session's binding. The HTTP API takes
`contributor.scope_id` from the request body, so a caller on it can claim any
position. That API is for the Console, not the agents' path. Read
[Who can reach the Console](https://oren198.github.io/Strata/1.27.0/reference/console.md#who-can-reach-the-console) before you serve it on a
network.

## Was this admitted? (`ContributionState.accepted`, v1.21)

To ask whether a contribution was admitted, read `ContributionState.accepted`. It carries the answer on every record read (`strata_read_contribution`, `strata_read_scope_record` and the HTTP record routes), and it is False while a review scope holds the item and after it is rejected or lapses (see Human review). This is the supported way; do not restate the pair of verdicts in host code. `strata.verdict_admits(decision)` is the lower-level check: it answers whether a *verdict* admits (True only for `accept_as_directive` and `accept_as_context`; False for `decline`, for no verdict and for any other string). `ACCEPTED_DECISIONS` stays, so nothing that imports it breaks.

## What happened to my note? (note status, 1.25)

`strata_read_contribution` adds four keys for an admitted contribution (`state.accepted` is true). A declined, pending, held or rejected contribution gets none of them, and every other key is unchanged.

- `admitted_at`: the judgment's `created_at`.
- `in_summary`: whether the scope's current summary rests on the note. For a context note it comes from the lineage the engine stored for exactly the current context text (the `context_lineage` rows). For a directive it comes from the directive's own id in the summary. It is `null` when no lineage is stored for the current context text: the engine cannot say, and the read does not guess from the words. The engine stores lineage on every condense, when a write appends one line to a context that already has lineage, and when the judge reports it on a write near the word budget (from half the budget up); a rewrite well under the budget stores none.
- `dropped_at` and `dropped_by`: when the note left the summary and the id of the row that records it. For a context note that row is a `condensation_drops` row. For a directive it is its newest `directive_drops` row when one exists (1.25, see below), else its retirement row (a retirement that was later restored does not count). Both are `null` while the note is in the summary, while `in_summary` is `null`, and when no row records the leaving. A drop row written before a later stored lineage named the note again does not count either.

`strata_read_scope_record` and `GET /scopes/{scope_id}/record` take `admitted_not_in_summary` (default false), and `strata record` takes `--admitted-not-in-summary`. With it, the read pages only the admitted contributions whose `in_summary` is false, with the same keys and cursor, and `page.total` counts them. A context note whose `in_summary` is `null` is not listed. Without it, the reads are unchanged.

The same four keys are on the other by-id reads, from the same code (`strata.note_status`):

- `strata contribution <id>` prints one contribution: its scope, proposed classification, verdict, author, the judge's notes, and for an admitted note `Admitted at`, `In summary` (`yes`, `no`, or `unknown` when `in_summary` is `null`), `Dropped at` and `Dropped by` (`-` when `null`), then the text. `--json` prints the keys `strata_read_contribution` returns: `contribution`, `state`, `judgment`, `judgment_attempts`, `raised_to` and, for an admitted note, the four keys. An unknown id exits 1 with `Contribution not found`. Like `strata record`, it reads the embedded store and checks no binding.
- `GET /scopes/{scope_id}/record/{contribution_id}` adds the four keys for an admitted note. Its existing keys, its 404s (unknown scope, unknown contribution, a contribution of another scope) and its response for any other contribution are unchanged.

There is no separate record of a judge dropping a context note outside a condensation: `condensation_drops` is the record the engine keeps for context. A directive that left a summary before 1.25 B3 has only its retirement row, if any; one replaced by a supersede then has no row of its own, so it shows `in_summary: false` with `dropped_by: null`.

## Directive drops (`directive_drops`, 1.25)

Every summary write compares the directive ids before and after it, and writes one `directive_drops` row (migration 0042) for each directive that left, whatever made the write: a judge or batch verdict, a refresh, a condense, a restore, an operator or Console edit, or a date lapse. A directive that stays writes nothing. The rows are written by the one summary write point (`SummaryStore.write`), beside the summary file and best effort: a failure is logged and never fails the write. Rows are never changed or removed.

| Column | Meaning |
|---|---|
| `id` | `dd_` and 16 hex characters. |
| `scope_id` | The scope whose summary the directive left. |
| `directive_id` | The directive's id (its contribution id). |
| `summary_version` | The summary version where the directive is first absent. |
| `path` | The act that removed it (below). |
| `cause_id` | The act's cause when known (below); `null` for `unexplained`. |
| `created_at` | When the row was written. |

The path is read at the write from the act's own record, written before the summary file:

| `path` | The act | `cause_id` |
|---|---|---|
| `retire` | A `retire` op in a verdict (single or batch), or a bound session's retire act (`strata_retire`, or the operator's approval of a held request). | The contribution that owns the op; for a retire act, the act's amendment intent id (its `retirements` row carries the same `intent_id`). |
| `supersede` | A `supersede` op in a verdict, or a `publish` op naming `supersedes`. | The contribution that owns the op. |
| `fulfils` | A `retire` op that confirms a judged end condition (a `fulfils` note). | The evidence contribution. |
| `lapse` | The date-lapse sweep. | The act's amendment intent id. |
| `operator` | The operator's retire or supersede, from the CLI or the Console. | The operator's `retirements` row, or the operator's correcting contribution. |
| `unexplained` | No act explains it: the write lost the directive with no act behind it. | `null` |

A verdict or a retire act is read from its pending amendment intent for that summary version; the operator's acts, which use no intent, from the row they write before the summary write. The legacy cleanup of pre-1.11 copied directives (a refresh) has no act of its own and is recorded as `unexplained`; those rows are copies of other scopes' directives, so no note status or review finding reads them.

The review pass's `lost_rule` finding adds `unexplained_drop_ids` when a directive it names left with an `unexplained` row: the newest such row id of each, in `item_ids` order. Without such a row the finding is unchanged. Note status reads a directive's `dropped_at` and `dropped_by` from these rows (above).
