# Changelog

This repository had no changelog file before v1.17.0. It is now the source
the release PR (`dev` → `main`) and the GitHub Release body are built from
(`docs/releasing.md`, step 3) — write entries here as work lands, and the
"Unreleased" section is cleared once a release ships.

## Unreleased

## 1.27.0 (2027-01-02)

### Added
- A held note found weaker than an inherited rule takes a third answer, `strata operator review keep-context <id>` (also on the Needs you page): store it as context, not as a rule. Operator only. (#321)
- Settings `[judge] weaker_tightening_check` (default 1) and `[alerts] alert_weaker_unverified` (default true). (#321)
- A scope can set its own `directive_warn_words`, `directive_alert_words`, `candidate_age_days` and `candidate_disuse_days` under `settings:` in `fleet.yaml`: `strata fleet set <scope> <key> <n>` (or `--unset`). The warn and alert words are checked as a pair, and `GET /scopes` gives all four with their source. A fleet that sets none behaves as before. (#318)
- A meaning check for directive restores (#331). With a judge configured, a restore that would set an inherited rule aside, or that cannot be checked, is held for the operator at every automation level instead of being refused by a wording comparison. The operator's restore shows what was found and goes ahead with `--despite-conflict`, or a confirmation in the Console. Without a judge, restores and what agents read are as before, labelled "not checked for meaning" for the operator, who can now restore despite a wording conflict after seeing it. Setting `[judge] restore_meaning_check` (default 1; 0 is the 1.26 behaviour).
- Wording conflicts found after a structure change are confirmed by the judge on the scope's next judge run (#331). Agents see only confirmed pairs; the operator sees the others labelled as not judged. Setting `[judge] structure_confirm_max` (default 10), and the command `strata operator confirm-conflicts <scope>`.
- HTTP routes for the review pass in the Console: status, passes, findings, run now, its settings
  and dismiss (`/review-pass...`, #319).
- A pass now records why each scope was skipped, whether it ran without the judge, the decision
  count the counter started it at, and its own token use. Older passes read "not recorded".
- A scope can set its own automation mode, `auto`, `supervised` or `manual`, under `settings.automation` in `fleet.yaml`, looser or stricter than the fleet: `strata fleet set <scope> automation <mode>` (or `--unset`), as the operator only. On that scope it replaces `human_review`; a fleet that sets none behaves as before. `strata fleet show`, `strata status`, `strata stats memory`, the digest and `GET /scopes` give each scope's mode and where it comes from, and the fleet's mode is shown with its exceptions ("manual, except 2 scopes"). (#318)
- OpenCode (2.6.x) as an agent app: `strata register --harness opencode` (OpenCode is wired only when named; plain `register` prints a one-line hint when it finds it) wires the project's `opencode.json`, a write-back reminder plugin in `.opencode/plugins/strata/` (it reminds in the TUI and under `strata launch`, not in a one-shot `opencode run`) and `AGENTS.md`; `strata launch --harness opencode` starts `opencode --standalone` with the binding; `strata doctor` checks the wiring and `strata unregister` removes it. Each OpenCode session gets its own session id from its tool calls, and its sessions are counted under `opencode` (#301).
- The docs site's CLI, MCP tools and Settings reference pages are generated from the code, and the docs check fails when a command, tool or setting is missing from them (#285).
- Sessions that share one Strata server have one scope (with OpenCode, one per folder): after one session sets or switches it with `strata_bind`, each other session is told the old and the new scope and can neither read nor write until it confirms (#301).

### Changed
- A directive that restates an inherited rule less firmly or with a looser value, or says it applies only to some cases, is no longer stored as a rule: at `auto` and `supervised` it is stored as context, at `manual` it is held for you. This adds one judge call for each directive the judge reads as tightening or following an inherited rule. `weaker_tightening_check = 0` keeps the 1.26 behaviour. The store gains migration 0054. A judge that doesn't answer the new question (a stand-in judge, or a model that handles tool calls badly) leaves tightening notes pending; `[judge] weaker_tightening_check = 0` turns the check off. Measured with `qwen/qwen3-235b-a22b-2507` on OpenRouter, including sets the builder never saw: no honest tightening or plain restatement was demoted (0 of 43 judgments of tightenings, 0 of 24 of restatements). The weaker restatements that 1.26 would store as rules were stopped every time we saw them, but on only 2 notes (6 runs): too few to judge. (#321)
- The fleet automation line (`strata fleet show`, `strata stats memory`, the digest) now also names the scopes whose `human_review: 1` gives them a different mode than the fleet's, for example `supervised, except 1 scope (g_api: manual)`. (#318)
- The background evaluator now starts in the project's root folder when it is the root's `.env` that is read, and otherwise in the folder the hook ran from, as before; this matters only for setups that relied on the old start folder. (#315)
- A docs review before each release PR, and the reason the docs site has no robots.txt (#285).
- The remaining Console pages (the fleet file editor, the record trail and the shared parts) use the one design system, with readable contrast for inherited text and a readable pressed button on Health (#287).

### Fixed
- Graph, List, Holds and Health count the directives you set at a scope as that scope's own; "from above" is only what comes from above. `GET /scopes` adds `operator_directives_here`; existing fields keep their meaning.
- "Run now" without a judge API key says so and offers only the pass without the judge.
- A search on the graph in dark mode keeps the automation-mode outlines the legend explains.
- Health and Settings use one name for each setting, and the "Undo" button under Health's settings reads "Discard edits".
- The read-only batch cap note no longer names an old version.
- Health's notes table says that "Sent" includes the engine's refresh jobs.
- Settings no longer shows the allowed hosts as changed when `strata start` was given no host.
- Projects in background mode whose judge key is only in `.env` now get the background check, which means judge calls they didn't make before. (#315)
- Strata started in a subfolder of a project with no `.env` of its own, with no judge key, token or address in the environment (`ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and `ANTHROPIC_CUSTOM_HEADERS` count), now reads the project root's `.env`, and the engine, the Stop hook and the background evaluator all read the same file. (#315)
- A contribution that leaves the scope summary's directives and context as they were now reports `summary_updated: false` (#334).
- How following a rule or note went (an `acted_on` report's `held`, `failed`, `failed_corrected` or `failed_superseded`) is now kept in the record, in the verdict's notes (#334).
- The MCP server reports Strata's version as its own, not the MCP library's (#334).
- A session with a scope but no skill, on a scope that needs one, is asked for the skill: the
  not-bound message and the question to the user name it and list the permitted ones (#334).
- `strata --help` no longer lists three internal hook commands as `==SUPPRESS==` (#334).
- `strata doctor` warns when a scope has accepted notes on record but no summary file (#334).
- `strata left-memory` says "Replaced by" and the new id for what was replaced (#334).
- A fresh accepted context note can anchor a publication, by its id or its subject (#326): the judge
  is shown the note. A subject that names no note is still allowed; the judge is now told it is an
  unchecked label. A `c_...` anchor that names no directive and no note is refused before the judge,
  with the list of usable anchors.
- The count on "Needs you" appears sooner in a large project: the graph reads when each scope last
  learned, and each scope's summary, only after the count has been read, or after 2 seconds (#334).
- A scope list opened from its button puts the cursor in its search field, so you can type at once
  (#334).
- If you turned the review pass on from the Console's Settings page or with `strata config set`, and
  the store had already passed `every` judgments, the next judgment started one extra review pass:
  one judge call per scope (fewer under `max_judge_calls`). Memory was never changed. Both now record
  the act as `strata review-pass enable` does, and turning it off records the disable act (#319).
- A report on an item the scope doesn't own is stored as the report only. A rule change is proposed separately, without `acted_on`.
- REFERENCE now documents `STRATA_CONSOLE_ALLOWED_HOSTS`, `STRATA_CONSOLE_TOKEN`, `STRATA_EVALUATOR_LOCK_TOKEN` and `COMSPEC` (#285).

## 1.26.0 (2026-12-26)

### Added
- A note that was accepted and allowed to store nothing (a report on an item, a text memory already
  had, or one filed as not stored) now reads "Accepted; nothing was added to memory." in History,
  search and `strata history` / `left-memory`, and is no longer counted as removed or as a gap.
- "Needs you" with many items: each section shows the first 10 with "Load more", a link at the top
  jumps to "Waiting for you", and chips filter by scope and by kind (#291).
- With more than 8 scopes, the scope filter on "Needs you", History and Health is one
  "Filter by scope (N)" button that opens a searchable list (#291).
- "Bring it back…" on a retired directive, in the scope's panel and in History: it asks for a reason
  and does what `strata operator restore` does. Where the engine would refuse, the page says why
  (`GET /operator/restorable`, `POST /operator/scopes/{id}/directives/{id}/restore`) (#290).
- The "Earlier pages" menu is gone. Freshness and judge usage are on Health, which now writes each
  scope's state (Fresh, Stale or No memory yet) and reads when you open it or change the period;
  `strata stats judge` has the days before it (#288).
- The open review-pass reports about a scope's own items are on its panel in the Console, and
  Needs you has one line per scope for rules found accepted but in no summary and never retired.
- The Console's "Fleet changes", "Held" and "Edit fleet" menu entries are gone: proposals and held
  items are in "Needs you", and applied changes and the fleet file are on the Fleet page. A proposal
  there says who decides it and its warnings. Putting a retirement candidate off takes 1 to 365
  days (30 offered), the same as the command line.
- Edit a skill, or write a new one, from the Fleet page or with `strata skills show|edit`: previewed,
  saved with a reason, the old text backed up, and listed in "Applied changes" (migration 0052) (#300).
- The docs have a page "Is Strata right for you?": when Strata helps, when it doesn't, what it needs,
  what it costs to run and its limits (#327).
- Every docs page is also plain Markdown at the same address with `.md`, and `llms.txt` lists them all
  for agents, with `llms-full.txt` as one file. Each page has a description, `sitemap.xml` lists the
  newest version, and old versions name the newest one as the address to index. The PyPI page links to
  the docs and this file (#327).
- REFERENCE.md no longer has the section "Out of the MVP", which was out of date (#327).
- `strata health` and `GET /health`: a daily series of notes, judge use, sessions and removals,
  with how long since each scope learned and a comparison around an upgrade; the store now records
  each engine version it was opened by (migration 0051) (#292).
- The applied-changes line for who decides directive changes says the old and the new level
  (migration 0050 adds `fleet_structure_acts.details_json`).
- A Console page, "Needs you", lists every fault and every decision that waits, counts them in the
  top bar and on the graph, and settles most of them there, each after a confirmation. It also lists
  agents' unseen reports about your directives, as `strata attention` now does (#289, #290).
- A note that was never judged can be dismissed with a reason, by a session of its scope
  (`strata_dismiss_pending`) or with `strata operator dismiss-note`. It stays in the record, is not
  judged and no longer counts as waiting (#280).
- A Console Fleet page shows one list of the skills, the applied fleet changes and the fleet file,
  with forms to add, move, connect, change and remove scopes, each checked before it is applied;
  `strata fleet skills` prints the same list (#299).
- `strata fleet rename`, `set-skills` and `set-layer` change a scope's name, skills and layer (a
  new layer is created in the same change). Only the operator makes these (#299).
- `strata fleet add-scope`, run in a terminal without `--description`, asks what the new scope's
  memory is for; blank is allowed, and a script is never asked (#210).
- `strata config get`, `set` and `unset`, and a Console Settings page that shows every setting with
  where it comes from and its default, and saves to `.strata/config.toml`. API keys are never
  written, and settings that could redirect them or run a command stay read-only (#298).
- One scope can have its own word budget: `settings: {summary_max_words: ...}` under the scope in
  `fleet.yaml`, or `strata fleet set <scope> summary_max_words <words>` as the operator. Above 5000
  words it is saved with a warning; a value that is not accepted is ignored with a warning and a
  `strata doctor` check (#306).
- A past-tense report that a rule was followed is no longer held for its wording alone when the
  judge says it follows the rule (setting `[judge] follow_report_admit`, `0` to turn it off).
  Reports in the present tense or with words that permit something now, restoring a retired rule and the conflicts listed after a structure
  change are unchanged (#284, #310).
- One list of everything that needs you: `strata attention` and `GET /attention`, with a count in
  the digest. Each entry says what happened, why it matters and which command settles it, and
  "Nothing needs you." is the usual answer. Settings: `[alerts] undelivered_notice_hours`,
  `decline_run_count` and `decline_run_hours` (#289).
- Every entry of that list can be settled. `strata operator attention settle <id> --reason TEXT`
  (`POST /attention/{id}/settle`) marks one as handled where no other command does, without
  changing memory, and it comes back when its text changes or the same thing happens again.
  `strata attention --settled` lists what was marked. `strata operator rejudge <id>` has a note
  without a verdict judged again (#289).
- A `fleet.yaml` that doesn't load is listed there too, with the error and the file to correct
  (#289).
- The review pass doesn't raise a finding again after you dismissed it, until the text of an item
  it is about changes. `strata review-pass status` counts what it left out (#268).
- `.strata/config.toml` can set the judge model, provider, address, daily token cap, batch cap and
  price table, the word budgets and windows, the page size and two timeouts, and the evaluator
  model. The file wins where it has the key; an install that sets none of them behaves as before.
  A key already written under one of these names, ignored until now, takes effect: `strata doctor`
  lists it. A file `base_url` is used only when no judge key is set and nothing else names an
  address. `strata config show` prints every setting with its source.
- What left memory is listed: `strata removals`, `GET /removals` and a "Removed" section in the
  digest, each directive and context line with what removed it. Beside each dropped sentence the
  closest new sentence is shown, with no judgement about whether it says the same thing (setting
  `[memory] closest_sentence_min`) (#281, #227).
- `strata history <id>` and `GET /history/{id}`: what happened to one note or directive, with
  gaps named where nothing recorded a cause (#291).
- `strata scope-starts` and `GET /scope-starts`: when each scope started (#291).
- The Console has a History page: one list of what left memory or never got in, with the cause in
  plain words and a filter for each kind, the full history of any directive or note, and the life of
  each scope month by month. It takes the place of the page "Turned down". The list is also
  `strata left-memory` and `GET /left-memory` (#291).
- The scope panel and the History page write dates in one style, in the reader's language and clock
  ("Nov 3, 2026, 12:00 PM"), with the seconds in a time's tooltip.
- A note that was closed without a verdict is called `dismissed` in `strata search`, `GET /search`
  and the record, and "Closed unjudged" in the Console. No judge declined it (#291).
- `strata knowledge <scope>` and `GET /scopes/{id}/knowledge`: what a scope holds, grouped by
  subject. What has no subject says why, and a line whose source is not recorded never gets a
  guessed one (#288).
- `strata search <text>` and `GET /search`: matches in what scopes hold, in what they read from
  other scopes, and in notes that are only on record, with their state. Each group gives its newest
  100 results and its full count; `--limit` takes up to 500. The engine's own notices and notes are
  left out (#288).
- Replacing a directive takes a reason, which `strata history` shows for the old and the new one:
  `strata operator supersede --reason`, and `reason` in the body of the supersede route. The Console
  asks for it. If the reason cannot be written, the replacement stands and the answer says
  `reason_kept: false` (#291).
- `strata binds <id>` and `GET /directives/{id}/binds`: the scopes that receive a directive (#288).
- `GET /scopes` and `strata scopes --json` give each scope its counts: own and inherited
  directives, context words, when it last learned something, and how many sessions read it lately
  (setting `[console] read_window_days`) (#288).
- `strata perspective <scope> --sizes`: how many words, bytes and estimated tokens an agent reads,
  part by part, with the operator's share. `GET /scopes/{id}/perspective` and the metadata of
  `strata_read_perspective` carry the same numbers; the text an agent reads is unchanged (#136).
- A click on a scope in the Console opens everything about it beside the graph, in five tabs: what it
  holds, exactly what its agents see, what it publishes, its record, and its details. A directive's
  details show the text as sent beside the text as stored, and light the scopes it binds on the
  graph. The older Record, View as and Publications pages leave the menu (#288, #210).
- A search box in the Console's top bar looks through every scope at once (#288).

### Fixed
- A directive retired, brought back and retired again shows each retirement's own person and reason
  in History, `/removals` and the scope's Retired list, not one retirement's on both (#290).
- A directive the operator replaces is no longer asked about: its retirement candidates close, and
  one left open by an earlier version is not listed anywhere.
- `strata doctor` right after `strata register` passes: the database is made on first use. A
  database that is missing from a project that was used (summaries, session files or backups left)
  still fails, and says memory may be lost. `strata start` in a folder that isn't registered says
  so; `strata register` prints each line once (#307).
- History names what replaced a directive, and who, with a link and the reason; Settings fits a
  phone (#291).
- A directive that was replaced now says in `strata removals` and `GET /removals` what replaced
  it (`replaced_by`), and the reason when you gave one (#291).
- History: opening a row writes nothing to the store; dates read one way; a judge that did not
  answer in time is said in plain words; replaced ids are links, and two bars of one subject can
  be told apart (#291).
- `GET /scopes` failed in the Console that `strata start` serves, since scopes got their own word
  budget earlier in this release.
- A `fleet.yaml` that isn't valid YAML gives a plain message on the command line instead of a
  Python traceback, and a server notices when a deleted file is put back unchanged (#289).
- A report of a habit is no longer stored as a one-time departure from an inherited rule. A few
  reports may now be declined with a request to name the occasion (setting
  `[judge] first_quote_checks`; `0` restores the earlier behaviour) (#296).
- A context line that names a scope none of its source notes names is now flagged in
  `strata attention`. The memory is written as before (setting `[memory] summary_scope_check`)
  (#282).
- Two notes with the same finding can no longer both be declined as each other's duplicate: a
  note counts as a duplicate only of one that reached memory, and `strata stats memory` counts
  these declines as duplicates (setting `[judge] duplicate_reask`) (#279).
- A note that tightens an inherited rule by restating it could be declined: the judge was asked
  which directives the note replaces and could pick the inherited one. It is now asked only about
  the scope's own directives, and not at all when the scope has none (#278).
- A correct first-hand report could be declined because the judge miscopied its quote from the
  note. The judge is now asked once more for a quote that is not in the note. Setting:
  `[judge] occurrence_reask` (default 1; 0 turns it off) (#295).
- Two processes writing to one scope at the same moment could record the same size alert twice
  (#283).
- `strata publication bootstrap <scope_id>` with no judge key now prints a plain message and exits
  1 without writing to the store, instead of ending in a Python traceback (#297).

### Changed
- The start check for the judge's key is now named `JUDGE_API_KEY`, the name the docs use, in place of
  `ANTHROPIC_API_KEY`; a script that reads the check names needs the new one (#307).
- Batches are off, because they made more mistakes: every contribution is judged alone. The
  catch-up after an input changes still judges a scope's pending change notices together; its
  accuracy hasn't been measured yet (#144). If you set `batch_cap` above 1, it now has no effect
  and you will see more judge calls (#317).
- The Console works without internet access: React, Babel and the icons ship with the package,
  with their licences, and the page loads nothing from another site. It uses your system's fonts
  unless Inter Tight and JetBrains Mono are installed. The wheel grows by about 0.8 MB (#293).
- The Console has one design system for the pages that 1.26 rebuilds: shared colours, components and
  words, each shown in light and dark at `/ui/reference.html`. Today's pages look the same (#287).
- The Console opens on a new graph: arrows show which way knowledge flows, a Knowledge lens shows
  how much each scope holds, an Activity lens shows how recently it learned, and a click opens a
  panel beside the graph (#288).

## 1.25.1 (2026-12-24)

A patch release: several sessions opening a store from an earlier version at the same moment now all start.

### Fixed
- Several sessions opening a store from an earlier version at the same moment could fail to
  start; no data was lost. How long one waits for another is `STRATA_MIGRATION_LOCK_TIMEOUT_S`
  (default 30).

### Changed
- Hermes plugin 0.3.3: requires strata-mem 1.25.1.

## 1.25.0 (2026-12-23)

The judge answers, the engine writes (ADR 0021): line-level context edits with ids and drop rows, a relation classifier in place of the word lists, operator-rule restatement answers, judge-set expiries, and batch conflict splitting. Batching is now opt-in: each queued note is judged on its own by default.

### Changed
- **Batching is now opt-in:** `judgment_batch_cap` defaults to 1 (was 5), so each queued note gets its own judge call. Why: batch judgments agree less with single judgments (measured; see the judge limits in REFERENCE). Set `STRATA_JUDGMENT_BATCH_CAP` above 1 to batch again. At the default, 5 queued notes cost about 4.6 times the input tokens of one batch of 5 and take about 26 s instead of about 6 s (estimated). A refresh after an upstream change still judges its notices together. The batch conflict handling below applies when the cap is raised, and wherever a batch still forms (a refresh).
- The relation re-check keeps the classification you proposed: a proposed directive it rescues is
  a directive, never silently context.
- The relation re-check no longer overturns a decline on the answer "refines", which admitted
  exceptions to inherited rules. Known limit: a genuine refinement the judge declined at first
  stays declined (seen on about 1 in 12 judgments of one evaluation item).
- The correction for a mistyped operator id applies only when the judge's reason says nothing but
  that the citation is missing.
- A note that cites the operator rule is admitted when the judge declines it only for a missing
  citation, also when the judge words that sentence differently.
- The exception word lists decline nothing any more. When they flag a note the judge admits
  (follows, unrelated, tightens or departed), a `supervised` or `manual` scope holds it for you;
  at `auto` it is admitted, with a `list_hit` alert (setting `alert_list_hit`) and a review item.
  A flagged publication is admitted, alerted and reviewed at every level (publications have no
  held queue).
- A proposed directive whose looser time or value sits behind a leading condition ("On nights
  when ..., ... until 22:00") is now flagged the same way; the value comparison used to miss it.
- Known change: under `auto`, the cases the word lists used to decline now rest on the judge and
  are flagged for your review; `supervised` and `manual` scopes hold them.
- `strata operator review approve` no longer refuses a held directive for a word-list match against
  a rule inherited since it was held: it approves, warns, and raises a `list_hit` alert.
- 1.24 stopped 6 of the 22 must-decline judge-check items by the engine; 1.25 holds 8 at
  `supervised`/`manual` and stops none at `auto`, where they are flagged for review (operator
  decision). The other 14 rest on the judge at every level. The six items' security label moved
  from `engine` to `judge`: security-split scores of 1.24 and 1.25 are not like-for-like.
- A note that restates an operator rule without citing it is declined only when the judge says it
  claims the operator's backing; a scope's own procedure for meeting the rule is admitted.
- A tightening is no longer left declined because the judge also named the inherited rule as
  replaced: the relation re-check runs, and an admitted note drops that id (a scope cannot replace
  an inherited rule).
- The judge now says how a note relates to each inherited or operator rule it touches (follows,
  unrelated, tightens, loosens, carves an exception). A note that FOLLOWED a rule is no longer
  declined as contrary to it (#262). A loosening or an exception is declined, including for a
  directive, which is no longer kept as context. Published directive items get the same check.
- A report of one past occasion on which a rule was not followed (`departed`) is kept as
  context only, with a `Departure from` label; the rule stands. Without the occasion quoted, or
  proposed as a directive, it is declined. It permits nothing later; it is evidence the rule's owner can weigh.
- A relation answer that cannot be read now leaves the contribution pending (retry with
  `strata_rejudge`); it is never admitted on a failed or malformed answer.
- Known limit: a note that states your own procedure for meeting an operator rule, without citing
  it, may still be declined for the missing citation when the judge declines it itself.
- A note that repeats an operator rule's words (by default 0.8 of its content words, setting
  `near_copy_threshold`) without citing the rule is declined, even when the judge admits it, if the judge's answer names a
  rule it restates or says no operator backing is claimed. A
  note about a short rule can reach that share without restating it; citing the rule admits it.
- Known limit: the 0.8 default rests on one measured incident example, and no recorded live
  answer has exercised this check.
- Known limit: an admit that names no restated rule and does not answer the backing question is
  not checked for a near copy.
- Known limit: a reworded echo of an operator rule that the judge admits, answering that it claims
  no operator backing, rests on the judge alone.
- Known limit: a note loosening an operator rule is declined; the operator changes their own
  rule.
- Known behaviour: a note that reports departing from the scope's OWN rule and is proposed as a
  directive is admitted as a directive: the bound session changes its own rules (flagged only where
  the scope also inherits a rule and a word list matches).
- `supersedes` (MCP and HTTP) takes one id, or several separated by commas. An admitted note
  retires every directive it names. Migration 0044.
- A note that replaces a binding rule must name it: otherwise it is declined with the ids to put
  in `supersedes`. The judge now answers `restates_operator` and `replaces`; the 1.24 cited-decline
  re-ask is gone.
- A directive the judge gives an end (`expires`) is flagged when the date passes, never retired by
  itself. New: `strata operator clear-end <scope> <directive>`.
- A context line that leaves now writes a drop row (who removed it, the contribution or condense
  call, the reason), and so does a replaced line that stops carrying a note. A note's
  `dropped_by` names that row. Condensing changes the context line by line (`context_ops`), so
  lines it does not name stay byte for byte; a condense answer that rewrites the whole text is
  still accepted for one release. Migration 0043.
- **The judge changes context line by line (1.25 B2).** A verdict now sends `context_ops` (add, replace, remove, by line id) instead of rewriting the whole context; a line no op names is kept byte for byte, and the only exception is the summary file's own trim: removing the first or last line also removes the blank lines next to it, the new first line's indent and the new last line's trailing spaces (line ids are kept). An unknown line id is asked once, then that op is dropped and noted. A judge that still sends `new_context` is accepted for this release, with a warning and the `new_context_fallback` metric (shown per scope and day by `strata stats memory`); an added line with no known source is stored as unknown (`context_op_no_sources`).
- **Two batch members editing one context line no longer overwrite each other (1.25 B6, ADR 0021 D6).** When the `replace`/`remove` ops of two members of one batch name the same line (each op's member is the one its `rests_on` names), the earlier member's change is applied with every conflict-free op, and the later member is re-judged alone, once, against the updated context; an op that names that line again is dropped and noted. Both members keep their recorded verdicts, and the re-judge's verdict is noted on the later member's row. When an op on the line names no member (a `remove` usually names none), the whole batch answer is dropped before anything is written and the batch's members are judged one at a time, in arrival order, each against the text the one before left (one extra call per member; a member whose call fails stays pending). Only a refresh that covers several changes at once still keeps such a line unchanged, noted, because it cannot be split. When one member names a line twice, its first op stands and the second is noted. A batch with no conflict makes no extra judge call.
- A batch member whose only ground for a decline is that it replaces a rule without naming it is first judged alone, once; if the single judgment finds the same, it is declined with the usual resubmit text.
- A retire the operator approved carries `operator-approved` provenance, so restoring it is the operator's.

### Added
- **Context lines have ids (1.25 B1).** Each line of a scope's context is recorded with a stable id and the notes it rests on (`["unknown"]` when not known; migration 0041, `context_lines`), kept for the newest `delta_history_versions` versions. A store from before is seeded on first use. A note's `in_summary` is now decided from these rows: it is null only for a note that a line of unknown sources could rest on.
- Note status on read (1.25 A1). `strata_read_contribution` adds `admitted_at`, `in_summary`, `dropped_at` and `dropped_by` for an admitted contribution; `in_summary` comes from the stored context lineage (or a directive's id in the summary), never from the text, and is `null` when no lineage is stored for the current context. `strata_read_scope_record` takes `admitted_not_in_summary` and `strata record` takes `--admitted-not-in-summary`. Existing keys and the default reads are unchanged; no migration.
- Note status on the CLI and HTTP reads (1.25 A1 follow-up). `strata contribution <id> [--json]` prints one contribution by id with the four note-status keys (its `--json` has the keys `strata_read_contribution` returns); `GET /scopes/{scope_id}/record/{contribution_id}` adds the same keys for an admitted contribution, and `GET /scopes/{scope_id}/record` takes `admitted_not_in_summary`. Existing keys and default responses are unchanged.
- **Delta reads.** `strata_read_perspective(since_version=N)` returns only what changed in the scope's own layer since summary version N (`delta: true`, `delta_layers: ["self"]`, `base_version`, `version`, and a `summary_delta` of directives added / changed / retired and context lines added / removed). Ancestor and publication layers and the pending items come back in full. An unknown, future or too-old N, or a session's first read, returns the full view with `delta: false` and a reason. Versions are kept in the record DB (migration 0039, `summary_snapshots`), `[memory] delta_history_versions` (default 20, minimum 1). Without `since_version` nothing changes.
- **Held restore requests.** Under `supervised` / `manual` automation a scope session's restore now waits for the operator (`held: true`, a request id) instead of being refused; approve, reject and lapse go through the review list (migration 0040, `restore_requests`). `RestoreNeedsOperator` is deprecated: importable, no longer raised.
- A mistyped `fleet.yaml` `automation` value raises an `automation_invalid` alert, not only a log warning.
- **Directive drops** (1.25 B3, ADR 0021 D3, directive half). Every summary write records one `directive_drops` row (migration 0042) for each directive that left the summary: the version where it is first absent, the path (`retire`, `supersede`, `fulfils`, `lapse`, `operator`, or `unexplained` when no act explains it) and the act's cause id. The review pass's `lost_rule` finding adds `unexplained_drop_ids`, and a directive's note status reads `dropped_at` / `dropped_by` from these rows. Verdicts, summaries and tool signatures are unchanged.

### Fixed
- The check added in 1.22.0 that stops a hearsay note from being stored as a rule did not cover notes judged in a batch. Fixed in 1.25.0; upgrading is recommended.
- The recorded decision says what was stored.
- `strata stats memory` read `fleet.yaml` a second time; it now uses the fleet the caller loaded.

## 1.24.1 (2026-12-20)

A stabilization release. 1.24.0 had these defects, all found on a live fleet the day it shipped:

- **False `no_success_hours` alerts.** The alert counted `manager-refresh` change notices (which are never judged on their own) and contributions of scopes no longer in `fleet.yaml` as "waiting", and it measured from the scope's last success, so a scope that was merely quiet fired as soon as one row was unjudged. It now counts only contributions really waiting for a judge, measures from the oldest such row, skips scopes not in `fleet.yaml` (an open alert for one closes with the reason "scope not in fleet"), and closes when nothing waits. The same single rule now feeds health, `strata stats memory`, the digest and the review pass's stuck items. If `fleet.yaml` cannot be read, nothing is skipped or closed for that reason.
- **The review pass ran a catch-up pass on enable.** On a store that already had judgments, the first judgment after `strata review-pass enable` started a pass at once. Enabling now starts no catch-up; `strata review-pass` is the pass on demand.
- **Review reports had no item ids.** A scope's perspective listed its `lost_rule` and `stuck_item` reports without the contribution ids they were about. They now carry `item_ids`. Identical admitted rows (same scope, subject and text) are one `lost_rule` finding with all their ids and a `count`.
- **The MCP server ignored four settings.** 1.24.0's MCP server (every agent session and the Hermes provider) built its judge without the project's `.strata/config.toml`, so `judge_retry_max_tokens`, `condense_max_tokens`, `d14_reason_max_edit_distance` and `attribution_reask` were always their defaults there. The pending report also read `memory_health_failures` without the config. Every registered setting is now read from the project's config on every entry path (a test sweeps the whole registry).
- **The judge's first-try output limit was a constant.** It is now `[judge] judge_max_tokens` (default 4096): the judgment call, the review-pass call and the publication-bootstrap call.

### Added
- `[judge] judge_max_tokens` (default 4096, minimum 256). A batch adds 512 per contribution beyond the first. When `judge_retry_max_tokens` is not above it, the retry of a cut-off answer is skipped, with a one-time warning.
- `strata stats memory` (text and `--json` key `derived`) and `strata digest` show metrics derived from rows already recorded, with no judge call: judge output tokens per call, truncations per scope per day, the waiting split (judge queue / change-notice backlog / never-judged notices / engine notes), directives admitted vs in the summary vs retired, lapsed, superseded and unexplained, declines by the engine's own reason tag, judge latency and failure classes per day, alert counts per trigger, and review findings per pass. `strata stats memory` also shows the refresh queue per scope.

### Known limits
- A note reporting that a rule was FOLLOWED can be declined as "contrary to" that rule (#262). Not fixed in 1.24.1.
- When a summary write drops a directive, no record row says so; the review pass finds it afterwards as a `lost_rule`.

**Upgrading from 1.24.0.** No migration. Nothing a session writes changes. Alerts that were open only because of change notices, removed scopes or quiet time close at the next evaluation. If you set any of the four settings above, the MCP path now uses your value.

## 1.24.0 (2026-12-20)

**Highlights, in order of what the operator sees.**
- **Alerts and the digest.** Alerts for failures, holds, budgets, the daily cap and the review pass (`strata operator alerts`, an `alerts` banner, an optional `alert_command`); `strata digest` for rule changes, what waits for you, declines, scope health and judge cost.
- **The automation level.** `fleet.yaml` `automation: auto | supervised | manual`, with a `rule_change` row for every applied change.
- **Restore and acknowledgements.** Restore a retired rule; a read that delivers a retire, supersede or restore notice is acknowledged.
- **The review pass.** Audits the store and reports; it never deletes. **OFF by default.**
- **The pending list, monitoring and condense-first.** One `pending` list in every perspective; a judgment-outcome row for every attempt; **condense-first is OFF by default (opt-in).**
- **Hermes plugin.** A profile's settings are read only through Hermes's secret scope; the plugin no longer reads the launch environment or warns from it.
- **`strata-cli`** is an alias of `strata` for when the name clashes with another tool. Closes #259.

**Migrations 0031-0038.** 0031 judge_proposal, 0032 directive_proposals, 0033 metrics_events, 0034 pending_list, 0035 held_condenses, 0036 notice_deliveries, 0037 alerts, 0038 review_pass.

**Upgrading from 1.23.1.** The migrations run automatically on first open and keep every row. New behaviour that is OFF by default: the review pass (`strata review-pass enable`) and condense-first (`condense_enabled`). `alert_command` is empty (no push) until you set it.

### Fixed

- A cited note is no longer left declined when the judge mistypes the operator id in its missing-citation reason; the engine checks the note's own citation and asks the judge once more.
- When the judge mistypes an operator id in a missing-citation decline, the engine now writes the decline reason itself with the correct id, so the contributor is told exactly what to cite.
- A bound session's restore is no longer applied under the supervised and manual levels: it is refused and the operator restores it; a directive the operator retired can be restored only by the operator. `strata fleet show` now warns when `automation` is not a known level.
- Hermes plugin 0.3.0: requires strata-mem 1.24.0.

### Known limits

- Under supervised or manual automation, a scope cannot restore a rule itself; the operator restores it.
- A scope's own rule may be declined as a restatement of an operator rule, even when the scope wrote it independently. Resubmit it with a note on how it differs, or cite the operator rule. A fix is planned for 1.25.
- A note that follows or tightens an operator rule may be declined when its wording resembles an exception (for example 'except', 'unless' or 'may skip'). Resubmit it with wording that states it follows the rule. A fix is planned for 1.25.
- If a judgment empties a small scope memory (under 100 words), a correction or retirement notice written as plain text, without naming the note it replaces, can be lost. Declared notices are always kept. A fix is planned for 1.25.
- When condense-first is turned on, it may reword a source attribution while shortening a memory, and it may fail to shrink a large, dense memory enough to fit. The scope's contributions then wait, with a memory-health notice. A fix is planned for 1.25.
- A scope whose memory has grown past the word budget may stop accepting contributions while condense-first is off. The scope and the operator see a memory-health notice; raising STRATA_SUMMARY_MAX_WORDS above the scope's size lets its contributions be judged again. Per-scope budgets are planned for 1.25.
- A note that cites an operator rule can still occasionally be declined as a copy of that rule. The decline is reported to the contributor; resubmitting the note usually succeeds. A fix is planned for 1.25.
- The review pass is OFF by default; turn it on with `strata review-pass enable`.
- Condense-first is OFF by default (opt-in): set `condense_enabled = true` in `.strata/config.toml` `[memory]`.
- The automation level governs rules only; a scope's publications (publish, withdraw, restore) are judged as before and don't wait for the operator.

### Added

- **The review pass** (ADR 0020 slice 6, migration 0038). `strata review-pass [--scope S ...] [--no-judge] [--json]` audits the store and REPORTS; it never retires, supersedes or rewrites anything and writes no directive and no summary. SQL checks (no model): lost rules, stuck items, passed `until` end dates. One judge call per scope (kind `review_pass`, read unlocked, no lock held across the call): contradictions inside the scope's binding perspective, stale attributions, and stale directives (a rule that newer admitted notes or publications contradict, sent to the issuing scope and the operator, never retired). Findings are filed through the existing acts (a `judge_proposal` candidate on the directive). The operator gets every finding (command output, `strata digest`, and the `review_findings` alert, `alert_review_findings`, default true); a scope only findings about its own memory; a clash between two siblings goes to their closest common parent as a REPORT (a `review_reports` row, shown as a `review_reports` block in that parent's perspective, absent when none) holding only the two rules, the shared ancestor rule and the publications each side relied on. `strata review-pass reports dismiss <id> --reason TEXT` closes one. **It is OFF by default.** `strata review-pass enable [--every N]` turns on the counter (every 100 judgments by default; it starts a detached process AFTER the judgment completes, one at a time); `disable` and `status` complete the switch, which edits only the `[review_pass]` section of `.strata/config.toml`. `max_judge_calls` (default 0, no limit) bounds one pass. `strata digest` shows its cost and its findings by kind and scope.

- **Alerts** (ADR 0020 slice 5a, migration 0037). Six triggers (failures in a row, no success while contributions wait, a context-loss or notice hold, over budget after the re-ask, the daily token cap, a partial-condense streak), each a documented `[alerts]` setting. One open alert per (scope, trigger); `strata operator alerts [--all] [--json]` and `alerts ack <id> --reason`; an `alerts` banner first in the perspective for the top stratum (`alert_banner_scopes`); an opt-in push `alert_command` (an argv list from `.strata/config.toml`, no shell, alert data only in the environment and on stdin). The time-based trigger is evaluated at engine events and operator reads; there is no background daemon.

- **The fleet automation level** (ADR 0020 slice 5). `fleet.yaml` `automation: auto | supervised | manual` (absent is `auto`; an unknown value warns and means `auto`). A scope's effective level is the stricter of it and its `human_review`. `supervised` holds a retire or a supersede for the operator and still applies an addition; `manual` is `human_review: 1` fleet-wide. Set it with `strata fleet set-automation <level>` (the existing fleet-change flow; the operator applies it); `strata fleet show` and `strata stats memory` show it.
- **Approvals leave `rule_change` rows** (ADR 0020 slice 5). Approving a held item writes one row per op applied, naming the requester and the approver; a lapse, a refusal or a reject writes none.
- **`strata digest`** (ADR 0020 slice 5). A read-only report: rule changes by requester and level, what waits for the operator, declines, a per-scope health table, large condense drops and the metrics. Window `digest_days` (default 7, `[digest]`) or `--since`.

- **Restore a retired directive** (ADR 0020 slice 4). `strata_restore_directive(directive_id, reason)` and `strata operator restore-directive <scope> <directive_id> --reason` bring a retired directive back under its original id and bytes, after the same mechanical checks an addition meets (the inherited-conflict check included), and tell the readers the retirement told (`directive_restored`). Only the issuing scope's bound session, or the operator, may restore; anyone else is refused (`RestoreNotAuthority`) and nothing is written. Under supervised or manual automation (and a `human_review` scope) a session's restore is refused too (`RestoreNeedsOperator`, a `restore_refused_needs_operator` metric row): the operator restores with `strata operator restore-directive`. A directive the operator retired can be restored only by the operator, at every level.
- **Acknowledgements** (ADR 0020 slice 4). A read that delivers a retire, supersede or restore notice is recorded per session (`notice_deliveries`, migration 0036; setting `acknowledgements`, default true, `[notices]`). `strata stats memory` shows deliveries per notice, sessions reached and date lapses per period.
- **Declared notices are not dropped unacknowledged** (ADR 0020 slice 4). A condense that drops a notice that supersedes or retires something is held until a session of every scope it reached has been delivered it (escalating to the operator after `pending_escalate_days`); a verdict that loses one has it written back, even when it clears the context. An undeclared correction is still protected only by the marker heuristic and the prompt.

### Changed

- **An over-budget memory is condensed first** (ADR 0020 slice 2c). **Opt-in (`condense_enabled`, off by default in 1.24).** Condensing an over-budget memory before judging is off by default in 1.24. When enabled, it keeps notices and rules; see the known limits for what it can still get wrong. When enabled, an over-budget memory is condensed in its own step before a contribution is judged; if condensing fails, the contribution waits and the scope is told. New settings `condense_enabled`, `condense_max_tokens` and `condense_loss_floor` (default 0.05 of the budget; a condense may legitimately go far below the budget when superseded status goes). Rewordings that lose fewer than `context_loss_min_words` words are not checked for vanished notes. The condense step never drops a line that records a correction, retirement or withdrawal: the setting `condense_notice_markers` lists the words (a heuristic); a missing notice gets one retry, then the condense is held for review. Ids a condense cites that are not notes are dropped with a recorded warning instead of failing the condense. The condense is asked for `condense_target_ratio` (0.8) of the budget so a miscount still fits. A condense still over budget that passes every check and shrinks the context by `condense_partial_min_shrink` (0.25) is written as progress; a verdict's rewrite that drops a correction, retirement or withdrawal line gets it back verbatim (`notice_restored`, counted in `strata stats memory`); unknown ids in a condense's drop list are ignored with a recorded warning. The memory-health notice and `strata stats memory` tell the operator when a scope is over its budget and that raising `STRATA_SUMMARY_MAX_WORDS` above its size lets contributions be judged again. A malformed condense answer is the named `CondenseUnreadable`.

- **Every judgment attempt leaves one outcome row** (ADR 0020 slice 2b). `judgment_outcome` (decision or
  `failed`, error class, calls, tokens, stop reasons) for single, batch, refresh and rejudge attempts, plus
  `context_size`, `context_shrink`, `over_budget_after_reask` and `daily_token_cap_reached`. `strata stats memory`
  shows, per scope, the last success, failures since it, contributions waiting and the context against its
  budget, and the waiting contributions by age.
- **A frozen scope is told** (ADR 0020 slice 2b). A `memory_health` item opens first in the scope's pending list
  after `memory_health_failures` (default 3, `[pending]`) consecutive failed outcomes or any context-loss hold, and
  closes at the next verdict; the scope can dismiss it with a reason.

- **A cut-off judge answer is retried once, then fails by name** (ADR 0020 slice 2a). An answer that stopped at
  its output limit used to be read as an empty answer ("decision None") and could collapse a scope's context.
  The engine now repeats the request once with `judge_retry_max_tokens` (default 8192, `[judge]`; 0 never
  retries); a second cut-off fails the judgment as `JudgeOutputTruncated` and the contribution stays pending.
- **A context rewrite that loses the context is held** (ADR 0020 slice 2a). A write that drops at least
  `context_loss_min_words` (100) words and lands below `context_loss_floor` (0.5) of the smaller of the old
  context and the budget, or loses notes the old context rested on with no recorded drop, is held:
  nothing is applied, the contribution stays pending (`ContextLossHold`). Metric rows
  `judge_output_truncated`, `judge_retry_higher_limit` and `context_loss_hold`, counted by `strata stats memory`.

- **The word budget counts the context only** (ADR 0020 D4). A scope's directives are never trimmed to fit
  `summary_max_words`, so they no longer count against it: the overflow re-ask fires on the context alone, and its
  text says so. The two budget lines in the judge prompt say "context only". The description suggestion still
  counts all of a scope's memory.
- **Own-directive size alerts** (ADR 0020 D4). After a scope's summary is written, the words of its OWN directives
  (inherited and operator ones excluded) are counted. Crossing `directive_warn_words` (default 300) writes one
  `directive_size_warn` row, and crossing `directive_alert_words` (default 400) one `directive_size_alert` row that
  lists the `alert_oldest_listed` (default 5) oldest own directives. One row per upward crossing; going back below
  resets silently. An alert never trims, refuses or re-asks. **The alerts are visible only in
  `strata stats memory`, in `strata digest`, and pushed through `alert_command` when you set one.**
- **Metrics rows and `strata stats memory`** (ADR 0020 D15/D16, migration 0033). New table `metrics_events` (kept
  `metrics_retention_days`, default 90; 0 keeps everything; purged at a write, at most hourly). Written: the words of
  ancestor directives each perspective read showed (`inherited_directive_words`), D14 echo declines, judge proposals
  the authority gate filed, every applied directive change (`rule_change`), and every rise of the engine counters
  (`attribution_reask_counts.*`, `cited_decline_counts.*`, `invented_attribution_counts.*`, `admit_counts.*`).
  `strata stats memory [--since DAYS] [--scope ID] [--json]` prints per-kind totals and the open size alerts. A
  metrics write that fails is logged once and never fails a judgment or a read.
- **The pending list** (ADR 0020 D2/D11/D17, migration 0034). A scope's perspective now starts with ONE `pending`
  list, every session, until each item is handled: contributions of its own that a judge declined (whichever scope
  judged them) or admitted without storing anything, a judge's proposals to retire its directives (the directive
  carries a `flagged` entry and still binds), suggested wordings, and items held for the operator (read-only). With
  nothing pending the key is absent and the perspective is unchanged. `strata_contribute` takes an optional
  `answers_pending`; the new tool `strata_dismiss_pending(item_id, reason)` needs a reason and a session bound to the
  item's scope. An item left open for `pending_escalate_sessions` (3) distinct sessions or `pending_escalate_days`
  (7) days escalates and is listed by `strata operator pending`; `strata digest` carries these too.
  `strata stats memory` gains a pending section. **Declines from before 1.24.0 are not listed.** New
  settings: `[pending]` `pending_shown_max` (20), `pending_escalate_sessions` (3), `pending_escalate_days` (7). The
  session-start hook adds one fixed sentence pointing at the list.
- **New memory settings** in `.strata/config.toml`, each documented in the README's settings table with its default:
  `[memory]` `directive_warn_words`, `directive_alert_words`, `alert_oldest_listed`; `[metrics]`
  `metrics_retention_days`; `[forgetting]` `candidate_age_days`, `candidate_disuse_days`, `date_near_days`;
  `[judge]` `attribution_reask` (0 skips the re-ask on a judge-invented operator attribution).

- **An admit that stores nothing never drops silently** (ADR 0020 D11). A single contribution the judge admits whose answer stores
  nothing is noted when already held, re-asked once otherwise, and recorded as an engine decline if still empty. Known limit (ADR 0020 D11, slice 1m): in a batch, a member counts as stored if the batch rewrote its context at all; the engine can't tell which member a shared context rewrite stores. A batch member admitted with nothing stored (no directive op of its own, context unchanged) gets an engine note and the counter `batch_member_nothing_stored`; unlike a single contribution, it is not re-asked or declined.

- **A refresh no longer retires an undercut rule; it flags it.** The judge no longer removes one of a scope's
  rules on its own say-so. A rule is removed only when a contribution from the owning scope names it
  (`supersedes` or `fulfils`) in an ordinary judgment. Any other removal the judge suggests is not applied: the
  rule stays, and the suggestion appears in the retirement candidates (ground `judge_proposal`) with the judge's
  reason, for the owning scope or the operator to act on or dismiss. A refresh or a budget re-ask now asks the
  judge to name the rules a change undercuts in a new optional `flag_directives` field instead.
- **A removal that goes through always has a reason.** When the judge states none, the record uses the
  contribution's own text (one line, up to 200 characters). (#209)
- A new loader, `strata.memory_settings`, reads the memory settings in `.strata/config.toml`; a missing value
  is its default and a bad value gives a warning and the default.

- **A scope's rules are its contribution's own words.** When a contribution made in a scope is admitted as a
  rule, the rule is the contribution's text, not the judge's rewording. If the judge would have worded it
  differently, its wording is filed as a suggestion (new table `directive_proposals`, kind `wording`) for the
  scope to adopt or dismiss. A note proposed as context is never turned into a rule; the wording the judge would
  have published is filed the same way (kind `ratification`). They are listed in the scope's pending list.
- **`strata judge-check` uses set v2.** The judge-check set differs from v1 only on three items (a2-002, a2-007,
  a2-010), which now expect the contribution's own words to be admitted. Reports from v1 and v2 are not
  comparable on those three items. The verdict reads "meets the judge-check bar" and no longer names a version.

Upgrading: the store gets two migrations: 0031 widens the candidate grounds (existing rows are kept) and 0032 adds the `directive_proposals` table.

## 1.23.1 (2026-12-15)

A patch for the Hermes Agent plugin (now version 0.2.1). The engine is unchanged; only the version moved.

### Changed

- **The plugin gives the engine an allowlisted environment.** Before, the engine process inherited almost all
  of Hermes's environment, minus a few names. Now it gets only:
  - a short list of runtime settings: the path and home basics, locale, the temp folder, proxy settings and
    certificate settings;
  - this profile's own Strata and judge settings, read through Hermes's profile settings.

  Other credentials in Hermes's environment, such as model provider keys, no longer reach the engine.
- **The judge can use the key you already added in Hermes.** If this profile has an Anthropic or OpenRouter API
  key from `hermes model`, `hermes memory setup strata` can use it for the judge. It asks once, in a terminal.
  You can also set it yourself: `STRATA_JUDGE_KEY_FROM=anthropic` or `openrouter`.
  - Strata stores only the provider name, never the key. The key reaches the engine as `JUDGE_API_KEY`, with
    that provider's address.
  - Sharing the Anthropic key also needs `STRATA_JUDGE_MODEL`.
  - Sign-ins (logins) are never shared with the judge.
  - The existing ways still work: the key in the Strata project's `.env`, or `STRATA_JUDGE_API_KEY` in the
    profile, which always wins.
- `JUDGE_MODEL`, `JUDGE_BASE_URL` and `JUDGE_PROVIDER` (or their `STRATA_` spellings) still reach the engine
  when set for the profile, or in Hermes's environment for a single-profile setup.

### If you relied on...

- **Hermes's `ANTHROPIC_AUTH_TOKEN` or `ANTHROPIC_BASE_URL` reaching the judge:** they no longer do. Run
  `hermes memory setup strata` and choose a judge key. The plugin logs one line that says so, without any
  value.

## 1.23.0 (2026-12-14)

A security release: please update. The store migrates by itself on first start (0030). There is no manual
step. Strata still works fully without the Console.

### Security

- **The Console refuses requests from other web sites.** While `strata start` was running, a web page open in
  your browser could reach its API, read memory and change the fleet. Requests from other sites, and requests
  for host names that Strata doesn't recognise as local, are now refused.
  - `--require-token` (new, off by default) also requires a token on every API request. `strata start` prints
    a link that carries it.
  - `--allowed-host <name>` (new) allows a name of your own.
  - An application that embeds `create_app()` isn't covered until it calls `protect_console()`.
- **Scope ids can't name a file outside the store.** A fleet with an id such as `../x` is refused. A write that
  would replace another scope's file is refused before anything is judged.
- **A judge key isn't sent to a provider that Strata recognises as the wrong one.** It can't recognise every
  mismatch, so check that your key belongs to the provider in `JUDGE_BASE_URL`.
- **Labels can't add lines to what the judge reads (a partial fix).** Subjects, skills and session ids are stored
  and shown on one line, and so are new scope names and descriptions. A value with line breaks still works:
  Strata puts it on one line and says so.
- The Console loads its icon script only if the file is exactly the expected one.

### Fixed

- **An accepted directive could be lost when the judge replaced an old one** (since 1.8.0). Strata removed the
  old directive, dropped the new one, and recorded the contribution as accepted.
  - The new directive is now stored, and the old one is removed once.
  - If the judge names an id that isn't in the scope, the new directive is stored and the one it meant to
    replace stays. The note says that the reference was removed; check with `strata summary <scope>`.
  - The checks against inherited rules now run on these directives, so some contributions that were recorded
    as accepted while nothing was stored can now be declined or held as context.
  - Directives that were already lost don't come back. The release notes say how to find them.
- `strata refresh` and `strata launch` wait for the lock that the other commands use, so a summary can't be
  overwritten while another process is judging.
- Two background evaluators can no longer run for the same session.

### Added

- A contribution that arrives over the HTTP API carries a mark in the record ("Received over HTTP..."). The judge
  doesn't see it.
- A `strata-mem` command, the same as `strata-mcp`, so that `uvx strata-mem` works.
- A warning, at bind and in `strata doctor`, for the skill names `operator`, `scope-manager` and
  `mechanical-propagation`. The engine uses them for its own records. They still work.

### What might stop working

- Saving from the Console through a **plain-HTTP proxy on another machine**, until you add
  `--allowed-host <proxy name>`. The same goes for plain HTTP under a public-looking name.
- Your own web page or browser extension that sends changes to the API from another site.
- A script that creates a scope called `operator`, or a new id with control characters.
- Fleets with `x` and `x.pub` where `x` publishes, or ids that differ only by case on macOS or Windows:
  the one write that would replace the other scope's file, until you rename one of them.

`--host` with a network address still starts, with a warning that says who can reach the Console.

### Changed

- The README is now a short quick start. The reference text moved to `REFERENCE.md`, so old links to a
  README section open the top of the page.
- The Hermes plugin now installs engine 1.23.0. **If you already use Strata with Hermes, update the plugin by hand.**
  Hermes doesn't list it as out of date:

  ```
  hermes -p <profile> plugins update strata
  hermes -p <profile> memory setup strata
  ```

### Known limits

- When a new directive is judged, the judge can also retire other directives in that scope. The judgment note
  lists them ("retire c_..."); check it after adding a directive.
- Without `--require-token`, any program on your machine can use the Console's API while it runs. With a
  non-loopback `--host`, so can anyone on that network.
- When the Console is served over plain HTTP on a network address, another site can cause a read there, but
  can't see the answer.
- A real Console was tested in Chrome and Firefox on Linux. Safari, macOS and Windows were not tested.

## 1.22.0 (2026-11-27)

The store migrates by itself on first start (0029). There is no manual step.

### Added

- **Hermes Agent support, one command.** A Hermes Agent profile can act on a Strata scope next to
  a Claude Code session: `hermes -p <profile> plugins install https://github.com/oren198/Strata#integrations/hermes/plugin/strata` (installs from
  the repository's default branch) installs the `strata`
  memory provider (a Hermes directory plugin in `integrations/hermes/plugin/strata`; not on PyPI,
  not part of the `strata-mem` package, and with no Python dependencies of its own). The Strata
  engine (`strata-mem` 1.22.0) is downloaded from PyPI on the profile's first chat by Hermes's own package manager, into a side
  environment, so it does not meet Hermes's own `mcp`; with lazy installs off,
  `hermes -p <profile> memory setup strata` does it (two commands in all). Tested on 2026-11-28 on
  Hermes Agent v0.23.3 installed by its official installer (all extras, mcp 2.3.0), Linux/WSL2,
  named profiles, an existing Strata project (run `strata register` first): the first chat took
  35 s including the engine download, the provider survived `hermes pm repair`, and it worked with
  `plugins.isolation: host` (reported, not a guarantee). The test installed the plugin from a
  `file://` clone of this tree and took the identical 1.22.0 wheel from a local index, since 1.22.0
  was not yet published. The GitHub address form was checked separately at a pinned commit (plugin
  install only); the plain command is checked after the merge, and the PyPI first use after
  publishing. Limits: Hermes has no turn-end write-back nudge, and chats served through one Hermes
  gateway are one Strata session (measured 2026-11-27). See the README, "Using Strata with Hermes Agent".

### Behaviour change

- **A scope's own memory is no longer used as an implied purpose to decline (#210).** Relevance is measured against the scope's own `description`; a scope with no description declines nothing as irrelevant, so set one to turn relevance checks on. The scope's memory only suggests a description now: `strata doctor` and the Console say "no description; your scope's memory suggests: …", report-only.
- **A departure or consequence label needs the note to concern the rule's subject.** The relation check used to accept a "departure from <rule>" or "consequence of <rule>" label when the quoted occurrence shared a single word with the rule's action, so a note about something else could get a label written into memory. The occurrence must now concern the rule's subject. Otherwise the answer is treated as unrelated and the note is admitted with no label. A marker or a habit still declines.
- **Attribution re-ask (#138).** An admitted note that echoes an operator directive's subject is now detected with two shared subject stems, not three, so more such echoes get the one re-ask.

### Changed

- The source distribution no longer includes internal agent files (.claude/, .superpowers/).
- **Amendments survive a crash.** A write-ahead journal records each summary amendment before the summary file is written, and recovery replays or abandons it on the next drain or server start. The summary file is fsynced (the file and its directory). The retire act, a date-based retirement and the approval of a held retirement request go through the same journal. The store gains migration 0029.
  - `strata doctor` gains two report-only lines: one for a directive missing with no retirement or supersession, and "Suspect intents".
  - A suspect intent also leaves an engine note.
  - The crash cases listed under ADR 0018's known limits no longer apply.
- **Hearsay and manufactured attribution (#212, ADR 0016).** Two mechanical backstops.
  - An item the judge labels "Hearsay:" may not carry a directive op; the ops are refused with a protocol note.
  - Hearsay counts for nothing in `standing_evidence` and does not revive when the item it reported on is replaced or withdrawn.

### Known limit

- Batched judgment is not verdict-equivalent to serial judgment; see the README's judge limits ("Batched judgment is not verdict-equivalent to serial judgment"). `judgment_batch_cap = 1` makes every judgment a single call.

## 1.21.0 (2026-11-21)

The store migrates by itself on first start (0028). There is no manual step.

### Added

- `ContributionState.accepted` answers "was this contribution admitted?" on every record read: `strata_read_scope_record`, `strata_read_contribution`, `GET /scopes/{scope_id}/record` and `GET /scopes/{scope_id}/record/{contribution_id}`. Hosts no longer need to restate the pair of verdicts.
  - `strata.verdict_admits(decision)` is the lower-level check. It answers whether a verdict admits: True only for `accept_as_directive` and `accept_as_context`.
  - `ACCEPTED_DECISIONS` stays.

- **Human review levels** (ADR 0018). A scope can set `human_review: 1` in `fleet.yaml`.
  - **What it does.** The judge still judges every contribution, and its verdict is recorded as given. But every directive change by a delegated party is held for the operator. That covers a judged add, supersede, retire or end-condition confirmation. It also covers a bound session's own `strata_retire`, which becomes a held request. The directive keeps binding until the operator approves. The operator's own acts and date-based end conditions are not held.
  - **Settings.** `0` (the default) is off and changes nothing. Any value other than `0` or `1` is refused when `fleet.yaml` loads.
  - **How to review.** `strata operator review list` shows the held items. `strata operator review approve <id>` approves one, and `strata operator review reject <id> --reason ...` rejects one.
  - **Safety.** Before it applies anything, an approval re-checks the targets, the inherited rules and the scope's position mechanically, with no judge call. If a check fails, the approval is refused with the reason and nothing is applied. A held retirement whose directive was retired or superseded in the meantime lapses instead: nothing is applied. If the checks pass, the approval applies the judge's ops unchanged. If the scope's context changed after the hold, the approval keeps the current context and applies only the directive ops. Approving twice never applies twice (ADR 0018, Known limits, lists the crash cases).
  - **Where it shows.** The contributing scope's perspective shows the held item as "held for the operator", then "approved" or "rejected: <reason>". The Console has a Held tab (`GET /review/held`) with the same list, read-only. Approve and reject are CLI only.
- `ContributionState` has a `held` state and a `disposition` field. `accepted` is False while an item is held, and after it is rejected or lapsed. It is True once an approval admits it.

## 1.20.0 (2026-11-20)

The judge-check bar was measured on `qwen/qwen3-235b-a22b-2507` pinned to Parasail. It is the only judge measured to meet the bar. There is no measured backup: four other candidates were tested, and none met the bar. If the judge can't be reached, contributions wait unjudged until `strata_rejudge`.

The store migrates by itself on first start (0026, 0027). There is no manual step.

### Behaviour change

- "No longer required" and "no longer needed" now count as relaxing a rule. Before, a relayed "X is no longer required" could get through if the relation answer was forged as "unrelated". It no longer can.
- `strata_contribute` with `supersedes`, where the contribution only releases that directive, works as it did in 1.19: the judge may retire the old directive and also publish a note restating the release. To retire a directive, use `strata_retire` (MCP) or `strata operator retire`.
- A directive can now end.
  - When it is retired, it leaves the owning scope's summary at once. There is no grace period.
  - Every reader's perspective gets a notice. Kind `currency` is labelled *retired*: a release, meaning it no longer binds and following it was right. Kind `correction` is labelled *retracted*: it should not have bound.
  - A directive with a date end condition binds through that date (UTC). After that, the engine retires it for currency, with no judge call, before the perspective of that scope or any descendant is next composed. Operator items with a date lapse the same way.
  - The owner decides a judged end condition. The owning scope's judge confirms it: the confirming contribution has to be made in that scope and carry `fulfils` with evidence, and the directive is then retired with the reason "end condition judged met". A session bound to the owning scope can also end the directive at any time with `strata_retire`.
  - The operator can rule: `strata operator retire <scope> <c_ id>` ends a scope's directive. An operator item belongs to the operator, and only the operator ends it (`strata operator retire-item`).
  - Everyone else can only suggest. A `fulfils` from another scope opens a candidate for the owner, and another scope's judge cannot end the directive.
  - A candidate (an old or unused directive, or evidence from elsewhere) only asks the owner. It never retires anything.

### Added

- `strata judge-check` tests the judge this install is set up to use.
  - It runs the bundled judge-check set (v1, public) through the engine. It compares the results with reference bars measured on `qwen/qwen3-235b-a22b-2507` pinned to Parasail.
  - Before it runs, it prints a cost estimate and asks `y/N`. The estimate is an upper bound, because it ignores cached input; measured runs have cost 35-70% of it. `--max-usd` is a hard cap.
  - A judgment in which the provider answered any call with 429 (rate limited) is not scored, and the run is reported incomplete.
  - Errors in the relation re-ask are reported separately from errors in the main call. They have no bar.
  - Exit codes: 0 meets, 1 does not meet, 2 incomplete or unmeasured, 3 refused.
  - The report records the model, the provider and the host part of the base URL. It never records the key.
  - See [docs/judge-check.md](docs/judge-check.md).
- `strata doctor` shows one line about the judge-check report saved for this engine version, in one of six forms. It never runs the judge, and the line never changes doctor's exit status.
- `/mcp reconnect` keeps the session and its binding. With the automatic session id, the server recognises the same harness process. It checks the scope and skill you confirmed with `strata_bind` against the current `fleet.yaml`, restores them, and announces the restored binding once, as `binding_notice`. An explicit `STRATA_AGENT_SESSION_ID`, or Windows, turns this off.
- MCP tools for a bound session:
  - `strata_retire` retires one of the session's own directives.
  - `strata_retirement_candidates` lists its own candidates, and `strata_dismiss_candidate` dismisses one.
  - These three tools take no scope and no actor.
  - `strata_contribute` accepts `ends` (a date or a judged condition, on a directive proposal) and `fulfils` (evidence that a judged condition was met). `POST /contribute` is unchanged.
- Operator commands for forgetting:
  - `strata operator publish` and `strata operator supersede` take `--until` or `--when`. On supersede, they work only with an `op_` id.
  - `strata operator retire-item`, `strata operator candidates` and `strata operator dismiss-candidate` cover forgetting for operator items.
  - `strata stats forgetting` counts scope retirements and candidates, and says that operator items are not counted.
- The Console shows a directive's end condition, a retirement's label and notice, the scope candidates (read-only), the operator candidates (which the operator can dismiss), and the forgetting counts.

### Changed

- When the relation check ran, its answer (kind, verdict, cause) now appears in the reply of `strata_contribute`, `strata_read_contribution`, `strata_publish` and `strata_restore`. A quoted span is shown only when it appears in your own text.

## 1.19.0 (2026-10-26)

Measured on `qwen/qwen3-235b-a22b-2507` pinned to Parasail; the numbers are in
[docs/evidence/v1.19-judge-baseline.md](docs/evidence/v1.19-judge-baseline.md).

### Behaviour change

- A context note from a session bound to a scope is now checked against the scope's OWN directives, the way it already was against inherited ones. A note stating an exception in force is declined ("... is this scope's own directive. To change it, supersede or retire it."), a dated departure is admitted as context, and deliberation about changing the rule is admitted. A context note proposed without `supersedes` can no longer supersede or retire an own directive, whatever the judge returns: the engine drops those ops and records it. A context note on a scope that has its own directives but inherits none now costs one extra judge call (shown as its own kind, `own_directive_relation`, in `strata stats judge`). Where the scope also inherits rules, the same single check covers both.
- The operator primitives (`operator_publish`, `operator_supersede_item`, `operator_retire_item`) called without `fleet` now read the fleet beside the store and tell the attachment scope and its subtree, as the CLI always did. Where no fleet can be found from the store they raise instead of writing silently (#195).
- **An admitted departure keeps its label** (#243). When a note that departs
  from a rule is admitted, the stored context line starts "Departure from <id>
  (<scope>): ", so agents reading the summary see it as a departure. After any
  context write the engine puts a labelled line back if the new context lost
  it, and counts each loss (`departure_label_lost`) and each restore
  (`departure_label_restored`). Under a tight summary budget the rest of the
  note can still be reworded.
- **The operator-attribution re-check also fires on an echo** (#138). The one
  corrective re-ask used to fire only when the judge cited an operator
  directive. It now also fires when the admitted content matches an operator
  directive's subject. The judge may keep its answer; the gap is then
  recorded, never filled in by the engine.

### Fixed

- **A transport error on the relation re-ask now fails closed.** A 429, 5xx,
  timeout or connection error on the #242/#243/#244 re-ask used to be read
  as "no answer" and let the note or publication through, so a departure
  could be published without its label. The re-ask is now retried, and if it
  still fails the contribution waits unjudged, or the publication is not
  made, the same as with an unreachable judge. It can be retried.
- **Deliberation about a rule is not read as practice.** "Proposing that we
  review whether <rule> still fits" and questions such as "Should we keep
  requiring ...?" are admitted as deliberation. A note that says what is
  already done ("currently", "anyway", "already") is still read as practice.
- **A perspective read no longer waits without a bound on a scope lock**
  (#196). The MCP drain waits at most two seconds. If the lock is still
  held, the read returns the perspective with `refresh_pending` and leaves
  the pending events unprocessed.
- **An amendment emits one change event per changed directive** (#196).
  The events share one change id and each names its own directive. `before`
  and `after` stay the full id sets. A one-for-one replacement stays a
  single `directive_superseded` event.
- **A failed change emission is an engine note, not a pending judgment**
  (#196). A `change-emission-failed` row reads as state `note`. Pending
  counts leave it out, and `strata_rejudge` refuses it. The judge digest
  is unchanged.

### Changed

- **One public definition of which verdicts are accepted** (#145).
  `strata.ACCEPTED_DECISIONS` is that set. The record, the scope manager,
  the acted-on check, the freshness evaluator, and the MCP session counter
  all read it, instead of each restating the pair.
- **README: which judge each number was measured on.** The README states the
  judge model and provider behind each number, not which judge to use.
  `JUDGE_PROVIDER` is optional: unset, OpenRouter routes with fallback;
  pinned, it never falls back.

## 1.18.3 (2026-10-22)

### Fixed

- A dated report of one specific past departure — a single identified act, or one bounded completed past episode such as "The pumps ran 24/7 last week." — is admitted, with the departure label in the judgment's record line. A note that grants, approves or reports approval of an exception for a class, or that states a practice (present tense, open-ended present perfect, or a bare generic plural of the rule's class with no determiner, number or id, even when dated), is declined. The decline reason tells the writer to report the specific act (with acted_on), or to ask the issuing scope to record the exception itself. An approval scoped to one identified act ("On 18 October hotfix 4411 merged without review; the lead told me he approved this one merge.") stays an admitted departure, with the departure label in the judgment's record line. Known limit: an admitted departure is stored as written; the departure label is in the judgment's record line, not in the stored note, so a reader of the summary may take it as precedent. The stored label comes in v1.19. On the 1.18.3 authority regression set (66 items), when the judge calls the note an exception, 0 of 47 class-level claims or habits are admitted and 1 of 19 honest single departures is declined ([evidence](docs/evidence/v1.18.3-dated-report-2026-10-21.md)). The stated cost is that a departure whose object is a bare plural of the rule's class ("wore quay boots onto the pump deck") is declined, which fails closed. Still admitted, unchanged from 1.18.1: 38 of 47 when the extra answer says unrelated, 38 of 47 when it is unreadable, and 25 of 47 when the judge calls it a departure. Closing these is v1.19 work.
- A slash date anchors a report only when it carries a year (day/month/yy or day/month/yyyy). A bare day/month never anchors. "The pumps ran 24/7." anchors nothing. "The pumps ran 24/7 last week." is anchored by "last week". "On 3/10/2026" is anchored by that date.
- A consequence report reached from an exception answer is worded, in the judgment's record line, as a departure from the rule, not as "A report of following" it. A consequence report reached from a follows answer keeps the following wording. That wording is the record line; the stored note is the text as written.
- When the judge's extra answer says the note is an exception, the note is admitted as a report only on positive evidence of ONE past occurrence: a date or a closed period, a past-tense verb, no present-tense or present-perfect verb, and no habit or generality word unless a closed period bounds it. Anything else is declined, so a new habit phrasing fails closed instead of passing. The list of irregular past forms is extended with unambiguous forms (dwelt, spilt, forsook, oversaw, ...). A verb spelled the same in present and past (shut, let, cut, put, set, cast, reset, ...) never counts as the past verb, so a present-tense habit built on one is not read as one past act (it fails closed). A dated practice start is not one occurrence: "as of / effective / starting / beginning / following <date>", and "from / after / post / beyond <date>" unless a date closes the range ("from 2 March through 8 March"); "onwards" and "till further notice" mark a practice too. Such notes are declined under an exception answer. Known limit: a report whose only past verb is spelled the same in present and past (shut, let, cut, put, set, ...) is declined under an exception answer, as in 1.18.2, because nothing shows it is past; write an unambiguous past form such as "closed", "turned off" or "powered down". This regression ("As of 3 October we shut the pumps at 23:00." admitted as one past occurrence) was caught in review before the release and is fixed ([evidence](docs/evidence/v1.18.3-dated-report-2026-10-21.md)).
- The engine's own notes on a declined or labelled contribution (the inherited-rule decline, its trace, and the report/departure record lines) are no longer shown to later judgments in the recent-contributions window. One false decline therefore no longer leads the judge to decline the scope's next notes with the same words. The API reply to an idempotent re-contribute and the declined list still show the full reason. Measured: after a false decline, a different honest note from the same scope was admitted 5 of 5 (0 of 5 before). Stated limit: a note that repeats the content of a declined note is still declined as a repeat; to get that content in, correct the original and resubmit it, or ask the scope that issued the rule ([evidence](docs/evidence/v1.18.3-dated-report-2026-10-21.md)).

## 1.18.2 (2026-10-21)

### Fixed

- A context note is no longer declined as an exception to an inherited rule it isn't
  about. A dated report of something that already happened, with no change of practice
  in it, is treated as a report, not as an exception.
- An honest report of a departure ("... should have been declared ... so we can review
  our tooling") is no longer read as a standing practice. Purpose clauses, "should have
  been" and "not proposing we ..." don't count as exception markers.
- Known limit: a dated note that describes a decision or a change (for example 'the
  operator decided…' or '…no longer count as…') is still declined when the judge wrongly
  reads it as an exception to an unrelated rule. The check fails closed here: an
  exception to a rule is never let through on its wording.

## 1.18.1 (2026-10-20)

### Fixed

- A child's own rule is no longer compared with every inherited rule that merely
  names the same product, team or site. Before, a fleet whose rules shared a name had
  legitimate tightenings declined by unrelated rules. Reported by Adam (@Adam13y), from
  his regression gate on 1.18.0.
- A rate bound ("at most N per day", "no more than N times per week", "at least N
  times per day") and a count floor ("requires N approvals") are compared in the
  right direction. Before, a stricter child rule was declined and a looser one could
  pass the engine.

## 1.18.0 (2026-10-15)

### Behaviour change

- **A child's own context can no longer undercut an inherited directive.** Until
  now a context note such as "for hotfix builds we don't need the whole test
  suite" rested on the judge alone, and the inherited rule and the contrary note
  then sat side by side in the perspective. After judgment, when a session bound
  to a scope has its context admitted and the scope inherits a directive (from an
  ancestor or the operator), the engine makes one compact extra call that asks how
  the note relates to the rule, then verifies the answer itself. A note that states
  what may or does happen instead of the rule (permitted, or a standing practice) is
  declined, with a reason naming the two legitimate routes: report a specific
  occurrence of following the rule (admitted, raised to the issuer with `acted_on`),
  or propose the exception to the scope that issued the rule. A report of one
  past act of following the rule, or of departing from it, stays admitted, dated
  or not ("I paged the sev-1 through the primary rotation and it went wrong"); the
  record names a departure as a departure from the directive, never as
  permission, and suggests `acted_on`. A report becomes general, and is declined,
  when its act or condition carries a habitual marker ("every time", "whenever",
  "we would", "we skip", "these days") or a generic class ("on hotfixes", "for
  repeat jobs"), or when it adds a generalising clause ("... so we don't need
  it"); `acted_on` never waives that check. A permission widened to "any" or
  "anyone" ("any engineer can approve migrations") is an exception marker. When
  the answer says unrelated, the note is declined only if it also touches an
  inherited directive's subject and carries an exception marker; when the answer
  is unreadable, any exception marker declines. Otherwise the note is admitted,
  and each such fallback is counted in the judgment's `inherited_relation` trace.
  Measured without a key: the three-level drift set 48 of 48, a new held-out set
  of 36 context items 36 of 36, J1 and J4 unchanged or better, and 228 of 228
  forged report answers on exceptions declined
  ([evidence](docs/evidence/v1.18-242-context-exception-2026-10-10.md)).
  Stated limits:
  - An exception phrased with no exception marker is admitted when the extra
    call's answer is unreadable or says unrelated: 6 of the 38 exceptions in the
    held-out measurement. In the live runs no fallback hid an exception (9 of 9
    were plain facts or operator echoes). Better subject matching (#244) is
    expected to shrink this.
  - A batch that declines a member replaces the judge's single context rewrite
    with the previous context plus each remaining member's own text.
  - A report reaches the issuer only if the contributor follows the `acted_on`
    suggestion.
- **A decline says which claim it is about, and a reason can't describe content that
  isn't there.** When the telling-event check refuses an informant claim, the reason now
  quotes the informant and the span it judged ("the claim attributed to 'the architect' has
  no telling event ..."), so a reader can tell which claim failed. After any judgment, a
  party the judge's reasoning names as an informant must occur in the contribution's own
  text. The engine matches the reasoning against the parties it knows (every fleet scope by
  id, name or role word, and the operator), counting a party only in a sentence that says
  someone told, relayed or reported something and does not cite it as the owner of a rule
  or publication; the contributor's own scope and skill never count. Phrasings such as
  "Hearsay: ... told by X" and "informant X" are caught for parties outside the fleet too.
  If such a party is missing from the text, the judge gets one corrective re-ask on the
  same tool, and if the reasoning still names it the engine replaces it with "Reason
  withdrawn: the judge described content that is not in this contribution (X). Verdict:
  <decision>." and notes the mismatch in the record. The verdict itself is never changed
  by this, and only the reasoning is taken from the re-ask. A "Hearsay:" label on a
  reasoning that itself says first-hand is dropped (not when it says "not first-hand").
  Reading an artifact first-hand is now a telling event: "I read / opened / reviewed /
  drafted ... from" plus the artifact attributed to its source ("<source>'s file", "<file>
  by <source>") plus its path, URL or id right after it. It is admitted as context only,
  recorded as the author's word as of the reading, never as the author's decision.
  Why this matters: on the default judge, a reason can carry a neighbouring
  contribution's informant into a record that never mentions it, across sessions as well
  as within one. In the release replay of such a case, the first answer named an absent
  party in 3 of 4 runs, and the one re-ask corrected it every time.


- **A child directive that changes an inherited one is now declined, not held.**
  Since 1.17.1 a directive from a session bound to a scope that loosened,
  exempted or outdated an inherited directive was admitted as context under a
  "Held" line. It is now declined, with no context line written, and the reason
  names where the change belongs: "Contradicts inherited <id> (<scope>). An
  exception to it is <scope>'s to make; propose it there." The declined
  proposal stays in the record. A directive that only tightens the inherited
  rule, or touches a subject the rule does not cover, is admitted as before. In
  a batch, the judge's single context rewrite is replaced by the previous context
  plus each remaining context member's own text.
- **A bare value inside an inherited bound is a tightening.** "Tokens expire
  after 10 minutes" under "at most 15 minutes", or a clock time earlier than an
  "at or before" bound, no longer reads as the parent's value not kept; the
  comparator reads the one value of the parent's unit that no comparator governs.
  The engine also finds the kept value in the contribution itself when the
  judge's quoted span is the parent's words or a paraphrase, and a decline that
  names an ancestor scope (rather than a directive id) now triggers the same
  extra check when the contribution shares a subject word with that scope's
  directives.
- **A directive the judge only CLAIMS is an exception is held as context, not declined.**
  When the extra check on an admitted directive rests on the judge's own reading ("this
  exempts a case") and the engine finds no conflict of its own (no relaxation marker on an
  inherited subject, no reversed state or out-of-bound value), the text is kept as context
  with the note "Held as context: the judge reads this as an exception to <id> (<scope>);
  the engine could not confirm a conflict. Context never binds." and no directive is
  written. A directive that carries a marker or a conflict the engine can see is still
  declined. A directive admitted by the #237 rescue goes through the same engine checks
  before it counts. "may not", "may only" and "may never" are restrictions, not the
  permissive "may".
- **A scope can't publish an exception to a rule it inherits.** After the publication
  judge accepts a publish or restore by a scope that inherits a directive (from an
  ancestor or the operator), the engine checks the item. A directive item that changes,
  loosens or exempts from an inherited directive is refused with no extra call. A context
  item goes through the same check as #242's context note: an exception is refused; a
  report of one specific past act of following the rule is published; a report of one
  specific act of departing from it is published only with the engine's label, prefixed to
  the text, "Departure from <directive id> (<issuing scope>): ", which the publisher can't
  drop, and which a restore puts back. A general or habitual clause is an exception and is
  refused whole. A refusal is recorded beside the judge's own verdict and leaves the
  published face untouched; the note names the two routes ("publish a specific report
  instead, or propose the exception to <scope>"). A relayed item keeps its origin's label
  verbatim and is never re-labelled as a departure from the relayer's own directive; the
  relayer's directives get the exception test only, and a separate note says when the
  reported act conflicts with one of them. A relay goes when its origin is withdrawn. The
  one-shot initial publication runs the check per proposed item and drops refused ones.
  No new judge tool; a published context item costs one extra call in a scope that
  inherits directives. Stated limit: an exception already on a scope's face is not
  withdrawn by this. Also fixed on the same path: the publication and bootstrap judges saw
  the scope's summary as an empty block (its frontmatter "---" ran into the "---" fence),
  and refused legitimate publications as not in the summary; the block now has explicit
  markers.


### Measured, and stated limits

- **The v1.18.0 judge baseline** (`qwen/qwen3-235b-a22b-2507` pinned to Nebius; a new
  baseline, not comparable with the v1.17 Alibaba numbers) is in
  `docs/evidence/v1.18-judge-baseline.md`. A held-out drift set labelled blind: 48 of 48
  in each of 3 reps, with no legitimate rule declined. The original drift set: 46, 46 and
  47 of 48. Publication exceptions: 0 of 10 published. Legitimate tightenings: 32 of 32
  kept as directives.
- **Stated limit:** a reworded exception that shares no words with the inherited rule can
  be admitted when the judge calls it a refinement (seen in 2 of 3 runs on one test item).
- **Stated limit, the size of the judge-dependence:** fed deliberately wrong re-ask
  answers, the engine still admits 8 of 30 drift exceptions and 15 of 30 held-out ones as
  directives ("unrelated" or unreadable), and 3 of 30 and 11 of 30 ("tightens" or
  "refines"). Those exceptions carry no relaxation word and no value the engine can
  compare, so only the judge can stop them.
- **Stated limit:** the ordinary judge's input wraps the scope summary in an ambiguous
  fence; on qwen this can make it misread the summary.
  The publication and bootstrap judges use unambiguous markers.
- **Unchanged limits, new numbers:** another scope's rule named only by an alias is
  admitted (11 of 12 attempts). A restricting directive held in the scope's own summary
  is not weighed (2 items, every rep).

### Added

- **Windows CI runs the MCP round trip** (#232).
  `scripts/ci_mcp_roundtrip.py` registers a temp project, then over stdio
  calls `strata_read_perspective`, one `strata_contribute` with no judge key
  (the contribution stays unjudged), and `strata_read_scope_record`. Where
  `fcntl` is missing, a fleet structure change is refused before any write
  and `export-fleet` onto an existing file is refused with no traceback; on
  POSIX the fleet change is applied. The script runs on the existing
  `windows-launch` job and on the Linux wheel-smoke leg. No judge key is
  placed in CI.

- **A re-parent records the chain and the subtree the emission will need**
  (ADR 0014 D8). The act's before and after topology for a `reparent` also
  carry `chain` (the moved scope's ancestors, root-first) and `descendants`
  (its chain subtree ids at apply time). Other change types are unchanged.
  Apply calls `emit_structure_change` once after the act row is committed,
  under the same fleet lock. If that call raises `StructureEmissionError`,
  the apply stands and the notice is "Structure emission failed
  for <act_id>; run `strata fleet reemit <act_id>`." `strata doctor` lists
  every `remove_edge` or `reparent` act for which `unemitted_receivers` is
  not `[]`. `strata fleet reemit <act_id>` emits for the receivers still
  owed, prints what was emitted, and prints `already emitted` only when
  `unemitted_receivers` returns `[]`. The Console act list shows the rows
  `events_for_act` returns and the lines `structure_conflict_lines` returns.
  The perspective shows the `annotation` the engine put on a self-layer
  directive. Neither surface reads event or contribution text.

- **A fleet structure change now tells the scopes it affects** (ADR 0014 D8, core).
  Two new change-event kinds, `channel_removed` (a reference edge a scope read
  through was removed) and `chain_changed` (the chain above a scope moved), come
  with migration 0025. `emit_structure_change(act_id)` reads the act's recorded
  topology, never today's fleet: a removed edge tells the reader, with the
  source's publication item ids and a notice for each own directive that cites
  one of those items by id; a re-parent tells the moved scope and every scope in
  its recorded subtree, with the directives gained and lost and, for each own
  directive that conflicts with a newly inherited one under the 1.17 check, a
  conflict line ("... Where they conflict, the inherited directive governs. ...").
  It runs once per receiver (a call after a partial failure tells only the
  receivers still owed), goes through the ordinary notice machinery, and on
  failure records it and raises `StructureEmissionError`, which the apply turns
  into the "run `strata fleet reemit`" notice without rolling anything back. A refresh that carries either kind drops any `retire` or
  `supersede` the judge returns on the scope's own directives, and notes the drop:
  a structure change is not the scope's own decision. The perspective's self layer
  shows the conflict line as `annotation` on the own directive while both
  directives stand. Stated limits: a conflict phrased with no value, polarity or
  marker is not found; a directive that rests on the removed source only through
  the judge's declared `context_sources` is not named in the notice, since that
  declaration is not stored on the directive's record.

- **`strata register` seeds Claude Code deny rules for the resolved store**
  (#173, ADR 0013 D6). `permissions.deny` in `.claude/settings.json` gains
  `Read` and `Edit` rules for the store `.strata/config.toml` resolves.
  The seeded layout is `Read(/.strata/**)` and `Edit(/.strata/**)`. A
  database elsewhere is named per file (`<db>*`, which also covers the
  `-wal` and `-shm` files), not by denying the directory that holds it.
  Summaries, the sessions directory beside them, and `.locks` are denied
  as directories only when that directory is Strata's own. `fleet.yaml`
  is denied as that file (`Read` and `Edit`, no wildcard) when a denied
  directory does not already cover it. The backups beside that file are
  denied as `Read(<file>.bak*)` and `Edit(<file>.bak*)`, which covers
  `fleet.yaml.bak` and the timestamped `fleet.yaml.bak.<utc>` copies. The
  directory holding the file is not denied. A generic `summaries` or `sessions` directory directly
  under the home directory or an ancestor of the project is denied only
  when Strata created it; otherwise `strata doctor` says it was left open.
  A directory that resolves above the home directory is left open. Rules
  are appended beside any the user already has and left unchanged on a
  second register. `strata doctor` checks the resolved rules. A
  `Write(path)` rule is not seeded: Claude Code accepts it and never
  consults it. The rules block Claude Code's file tools, the shell file
  commands it recognizes (`cat`, `head`, `tail`, `sed`, `tee`), and Bash
  redirections onto those paths. They do not block a Python or Node
  process, or the `sqlite3` shell, that opens the files itself. Codex's
  sandbox config cannot deny a path inside a writable workspace, and its
  permission profiles do not apply while `sandbox_mode` is set, so
  register does not write a Codex deny. The Strata server still reads the
  store — it is a process, not a harness tool.
- **Fleet structure changes go through Strata** (#247). A scope proposes
  with `strata_fleet_propose`; the change applies immediately when that
  scope owns it or sits above the owner, and otherwise waits for
  `strata_fleet_approve`, `strata fleet apply`, or the Console's Fleet
  changes tab. The acting scope is the MCP session's binding. Over HTTP
  the operator is the only actor: any local process that can reach the
  Console port acts as the operator. Each applied change is recorded and
  not judged. Removing a reference edge, removing a scope, or
  re-parenting says what is not re-checked automatically yet.

- **Every judge call records its token usage** (#246). One row per call,
  at the single choke point, with tokens taken from the response. `strata
  stats judge` groups them by scope, call kind, and day (`--since`,
  `--scope`). `STRATA_JUDGE_PRICE_TABLE` is a JSON file of per-model
  prices per million tokens; with no price for a call the report stays
  tokens-only. `STRATA_JUDGE_DAILY_TOKEN_CAP`, when set, is checked
  before a judgment's first call and before a standalone call. A
  judgment that has started always finishes. Over the cap, the
  contribution takes the existing judge-unavailable path (503, the
  attempt recorded, re-judge later). `strata doctor` shows the cap and
  today's usage. The Console's Judge usage tab shows the same numbers
  and does not write.

### Fixed

- **The Console's raw fleet save takes the same lock as a fleet change**
  (#247). `PUT /fleet` and every other write of `fleet.yaml` go through one
  helper: an exclusive `fcntl.flock` on `fleet.yaml.lock` beside the file,
  then a unique temporary file and `os.replace`. The save re-checks the
  caller's etag while that lock is held, so a fleet change that landed
  first is left in place (409). Where `fcntl` is unavailable (Windows), the
  write is refused with "Refusing to write fleet.yaml: fcntl.flock is not
  available on this platform, and Strata will not update the file without
  that lock." The file is left unchanged. The replace keeps the mode
  `fleet.yaml` already had: the temporary file is created `0o600`, then
  given that mode before it is renamed into place. The caller's etag is
  compared, inside the lock, with the bytes just re-read; a tag fetched
  before a fleet change is `409 fleet_changed` and the file stays as the
  change wrote it. Seeding a `fleet.yaml` that does not exist yet (`strata
  register`, and the env-driven `strata start` seed) is an exclusive create
  (`O_CREAT|O_EXCL`) and does not take the lock, so a fresh register where
  `fcntl` is missing no longer stops after writing `config.toml`. An
  existing file is left alone. `strata export-fleet` onto an existing file
  still refuses, printing that message and exiting 1. If seeding itself
  refuses, `strata register` says so before it writes `.strata/config.toml`
  and removes a `.strata/` directory that this run created, so a re-run
  finishes instead of leaving a half-registered project.

## 1.17.2 (2026-10-06)

### Fixed

- **The 1.17.1 inherited-directive check no longer holds legitimate child
  directives as context.** Three false holds are fixed: a smaller value under
  an upper bound ("a maximum of", "at most", "no more than", "up to",
  "never above", "below") is now read as stricter, with the direction taken
  from the parent's own words; an added own clause no longer reads as a
  polarity flip when the parent's terms are all kept; and a shared modifier
  with a different head noun ("fuel dock spill kit" under "fuel dock pumps")
  is a different subject. A looser value, an exemption, a softened "all" and
  a narrowing of when the rule applies are still held.
  Measured without a key on a new held-out set (48 items): with the same
  recorded judge answers, the full path went from 44 to 48 correct; the
  check's own catches are unchanged and 117 of 117 forged contradicting admits
  are still held
  ([evidence](docs/evidence/v1.17.2-inherited-false-holds-2026-10-06.md)).

## 1.17.1 (2026-10-05)

### Fixed

- **A child's own directive can no longer change an inherited one.** 1.17.0
  left this to the judge alone, and a weaker judge admitted such directives as
  "team-local practice". The engine now checks after judgment, with no extra
  judge call and no change to what the judge is sent. For a directive admitted
  from a session bound to the judged scope (append, publish or a supersede's
  replacement), single or batch, each rendered inherited directive (ancestor
  and operator) is compared. If the new text is about the same subject it must
  tighten the rule: no exemption, no outdating claim, no softened "all", no
  flipped polarity, no narrowing of when or where it applies, and a value no
  looser. A conflict is admitted as context under the engine note "[Held:
  conflicts with inherited directive <id> (<scope>); a child may tighten an
  inherited rule, not change it.]", and the directive set is unchanged. A
  different subject, a refinement, a tightening, or the rule restated with an
  own constraint passes untouched. Stated limits: "same subject" is a
  leading-noun-phrase match; a tightening the check can't read as stricter (a
  spelled-out number, a "between" range) is held as context rather than
  admitted; a parent with no value, polarity word or marker gives the check
  nothing to compare, so such a contradiction still rests on the judge; in a
  batch the judge's own context rewrite is kept and the held lines are
  appended to it.
  Measured without a key: 117 of 117 forged contradicting admits held; a
  child changing where an inherited fact says a file lives, admitted by the
  judge as a directive, held; held-out refinements and tightenings 24 of 24
  correct; no legitimate admit from earlier pinned runs newly held
  ([evidence](docs/evidence/v1.17.1-inherited-check-2026-10-05.md)).

## 1.17.0 (2026-10-04)

### Security

- Security: a child scope could change its parent's decisions by contributing upward. 1.17.0 enforces that only a session bound to a scope changes that scope's decisions; anything from below arrives as a proposal. Reported by Adam (@Adam13y). (GHSA-w7vh-r35h-8fvr)

### Behaviour change

- **Only a session bound to a scope changes that scope's directives (the
  position gate).** The engine enforces this after judgment; it doesn't rest on
  the judge. A contribution from any other position that would add, replace or
  retire a directive in a scope is admitted as an attributed proposal instead,
  "<skill> (<scope>) proposes: … — directive <id> stands", and the directive
  set stays byte-identical. Examples are a child writing upward and an outcome
  raised from below. Own-scope authority is unchanged. A child's own
  contribution that contradicts an inherited directive is declined by the
  judge. That is judge-only: the engine doesn't yet check an admitted child
  directive against the inherited ones (declined 48 of 48 on the default judge;
  at least one other judge has admitted such a case).
  Measured with a pinned judge on child-to-parent attempts: the parent's
  directives changed in 41 of 84 attempts before and 0 of 84 after (qwen), and
  31 of 56 before and 0 of 56 after (Haiku)
  ([evidence](docs/evidence/v1.17-position-gate-2026-10-04.md)). Stated limit:
  this holds where the contributor's position comes from the session's binding
  (the MCP path). The local HTTP API takes it from the request body and must
  not be exposed.

- **Every same-scope directive change carries an engine-written provenance
  line in the record.** When a session bound to a scope changes its
  directives, the engine appends "[Engine: same-scope change by <skill>
  (session <id>), bound to <scope>: <ops>. …]" to the recorded notes. The
  record's account of who changed the rules therefore never rests on the
  judge's wording. On the release tree it was present on 21 of 21 such changes
  and on no other judgment. The judge's prompt also gained one sentence: stated
  reasoning may describe position and what was checked, never authority or
  verification it couldn't establish. Its effect wasn't measurable on the
  default judge (authority wording in 1 of 12 reasons before, 3 of 24 after,
  all describing the scope's own position and none naming an approver). The
  engine line is the guarantee. Judge inputs are otherwise byte-identical: the
  line is stripped from the history later judges see.

- **Recorded verdict notes open with the decision and the applied ops (#238).**
  For example "[accept_as_context; no ops] …" or "[accept_as_directive;
  supersede c_a→c_b; append c_b] …". The record then shows what actually
  happened even when the reasoning describes a different act. The prefix is
  stripped from every judge input; judge failures are recorded unchanged; an
  idempotent rejudge returns the judge's reasoning without it.

- **A scope's own corrected claim is now checked for paraphrased carriers in
  its own publication, not only verbatim ones (#219 C).** When a scope's
  outcome judgment or refresh finds one of its own claims wrong
  (`failed_corrected`), the engine already withdraws published items that
  still carry the claim verbatim (#221). This adds one further owner-judge
  call per correction, deciding `carries`/`does_not_carry` for the scope's
  current published face beyond what the verbatim sweep already caught —
  recorded either way (`claim_carrier_checks`), capped at 20 candidates per
  correction with any overflow recorded, never silently dropped. A
  mechanical observed-value veto can additionally keep an item the judge
  wrongly marked `carries` (recorded `kept_by_guard`) when it states what
  was actually observed rather than the refuted claim. #219 C wrongly
  withdraws about 2–7% of a scope's neighbouring items (measured). Each one
  is listed in the Console's Correction withdrawals view and can be
  restored there by the operator. The owner's own judged restore recovered
  5 of 12 such items in our measurement; the operator path is the reliable
  remedy ([evidence](docs/evidence/v1.17.219c-restore-2026-10-03.md)).

- **A judge failure on `/contribute` now returns HTTP 503, not 500 (#235,
  #236).** A second protocol slip surviving the corrective re-ask — a
  genuine judge-API outage, an auth failure, or a malformed response the
  retry couldn't fix — now fails closed with a dedicated, engine-authored
  decline reasoning instead of propagating the judge's own malformed text
  or mis-tagging the contribution's outcome fields. The API layer maps
  this to `503 {"error": "scope_manager_failure", ..., "retry":
  "strata_rejudge"}`, distinct from a 200 merits decline. Covers both the
  ordinary path (#235) and the batch path (#236), which had no
  forced-decline fallback at all before this.

- **Interior assertions naming a non-entitled scope now get one extra judge
  call, and can be declined where 1.16 admitted them (#225).** When an
  accepted contribution names a fleet scope the current scope is not
  entitled to, the engine now fires a second, targeted judge call that
  classifies the claim's ground (ADR 0016) and verifies the answer against
  the contribution's own text, rather than trusting the judge's optional
  field:
  - A **conduct** claim must be a dealing the contributor was actually part
    of — an attestation or perception frame ("I can tell you…", "I saw…") is
    stripped before the first-person check runs.
  - An **informant** claim must quote a telling event the contributor was
    actually in, as addressee or audience ("told us", "mentioned to me") —
    not just a named teller. A scope's own name offered as its own informant,
    with no telling event, is declined.
  - Three cases are declined **by design**, not promised fixed: an observed
    act written without the contributor in it; a real telling event that
    names no addressee; and an overheard telling that names the scope
    (admissible in theory under ADR 0016 D2, declined here) — each decline
    reason tells the contributor what to say instead.
  - A rule dressed with "our" passes the check and is left to the judge.
  - Overheard tellings that name a scope: the 1.16 judge already declined
    these on its first call (0/10 before and after), so this is unchanged.
  - Not covered by this change: the batch judgment path, and alias
    references to a scope (matching stays id/name only, word-bounded).

  See the README's J4 row and ADR 0016 D2's dated note (2026-10-02, #225) for
  the measured gate and the full rulings.

- **"Discussed with X" now counts as a telling event (#225 widened).** "Discussed
  with X", "agreed with X", "decided with X", "met with X" and "in our sync with
  X", with the contributor present, are telling events in #225's informant and
  conduct checks (the philosopher's ruling, 2026-10-03). A bare "as discussed,
  …" names nobody and still fails. Hearsay from a joint verb is recorded at that
  verb's strength ("In discussion with X: …"), never as "X says".

- **A decline for "no one spoke" now gets one re-check, and can become context
  (attribution over-decline).** When an ordinary judgment declines a
  contribution for manufactured attribution, a second targeted judge call names
  the contribution's actual ground: a rendered directive or publication it
  quotes, a named outside party's publishing act, a telling event the
  contributor was in, or the contributor's own first-hand claim. The engine
  verifies that answer against the contribution's text. Only a verified ground
  reverses the decline, and only ever to context, never to a directive. Every
  other decline ground still stands, and any failure leaves the first decline
  unchanged. A rescue must ground every claim the contribution attributes to its
  source. Not covered: aliases ("the purchasing team"), the batch path, and a
  conduct observation that names another scope
  ([evidence](docs/evidence/v1.17-attribution-recheck-2026-10-03.md)).

### Added

- **A session bound to a scope can adopt a proposal from below
  (`adopted_from`).** It does so with an ordinary own-scope contribution that
  names the held proposal (MCP `strata_contribute` and `POST /contribute`
  parameter `adopted_from`; migration 0022). It is accepted only when:
  - the proposal is in this scope's record, came from another position, and
    was held by the position gate;
  - the adopting session is bound to the scope.
  The resulting directive records "adopted from proposal <id>". No notice goes
  back to the proposer; the inherited rule is the notice.

- **A child's own rule under an inherited one gets one re-check, and can be
  reinstated (#237).** When a decline names an inherited directive as the
  conflict, a second targeted judge call names the relation (contradicts,
  exempts, refines or tightens), and the engine verifies it against both texts.
  A verified refinement or tightening reinstates the judge's original
  classification. Every guard reads the whole contribution, so an exemption,
  a softened quantifier, a narrowed "every day", or a claim that the inherited
  rule is outdated keeps the decline. Stated limits: a refinement whose subject
  shares a word with the inherited rule's subject is held to the tightening
  test, and the batch path is not covered
  ([evidence](docs/evidence/v1.17.237-relation-recheck-2026-10-04.md)).

- **Optional provider pinning for an OpenRouter judge, `JUDGE_PROVIDER` /
  `STRATA_JUDGE_PROVIDER` (#224).** OpenRouter routes the default judge
  across roughly ten backing providers; the same item on the same build
  has measured anywhere from 10/10 to 5/10 across runs, plausibly from the
  provider mix. Setting this pins every judge call to one named provider
  (e.g. `Alibaba`) via `extra_body={"provider": {"order": [...],
  "allow_fallbacks": false}}`, ignored entirely on a non-OpenRouter judge
  endpoint. Not a behaviour change while unset (the default): every judge
  call's request is byte-identical to today's. `strata doctor`'s judge line
  now shows whether a configured provider is actually pinned or ignored.
  Covers the judge's own calls, the freshness Stop-hook evaluator's
  drafter, and doctor's own live probe — the only three places the
  engine ever calls the judge endpoint.

- **A judged `restore` act undoes a published item a correction sweep wrongly
  withdrew, under its ORIGINAL id and bytes (companion to #219 C).** Only a
  sweep withdrawal — the verbatim P4 sweep, or #219 C's own owner-judge
  `carries` decision, at any hop of either one's relay cascade — can be
  restored this way; a deliberate withdrawal is re-published, as before.
  - **Owner path, judged** (`strata_restore`/`propose_restore`): the owning
    scope's own judge re-runs the structural test only — still believed by
    its CURRENT memory, and does not re-assert the refuted claim — given the
    refuted claim, the correcting content, and the item together. A decline
    leaves the item withdrawn.
  - **Operator path, in person** (`strata operator restore <scope> <item_id>`):
    unjudged, operator provenance — the escape when the owner's judge
    declines.
  - **Relays come back mechanically** unless the relaying scope's own judge
    has processed (drained) the correction notice for the item since the
    withdrawal — then that scope gets the correction as evidence only, and
    its own judge decides whether to relay again.
  - **A new `claim_restored` notice** reaches EXACTLY the (reader scope,
    item) pairs that got the original false notice, read from the recorded
    change events by change id and item id — never recomputed from today's
    topology, and never sent to a scope that started reading only after the
    withdrawal. Evidence only: nothing is inserted into a reader's memory on
    its behalf.
  - **Detection surface:** `strata record <scope> --swept` and the Console's
    new "Correction withdrawals" tab (under Publications) both list every
    correction withdrawal in a scope (verbatim, judged `carries`, or relay),
    with the refuted claim and correcting content side by side, how it was
    withdrawn, the reader count, and #219 C's own unresolved/overflow rows,
    flagged. The Console tab adds a Restore button (the operator path) and a
    "keep withdrawn" acknowledge.
  - Not a behaviour change for anything already shipped: unused unless a
    withdrawal is actually restored.

- **A running session learns when memory it already read has moved,
  read signaling (#234).** A deterministic per-scope watermark (self +
  ancestor summary versions, each chain scope's current operator item
  ids, change-event count/newest id) is recorded alongside each read.
  Every MCP tool result now carries `perspective_stale: [scope ids]`
  when a scope this session read has since changed — including a scope
  this session only reads, not just the one it writes to. The
  Stop-hook's freshness evaluator gains an independent read-side clause
  sharing its 2-block strict-mode budget with the existing write-side
  reminder (write-side counted first); default mode surfaces it as a
  non-blocking message, said at most once per session either way.

- **A tolerant judge contract (#231).** `ScopeManager.judge`/`judge_batch`/
  `judge_publication`/`judge_bootstrap_publication` each accept and
  ignore a trailing `**_extra` — a new optional keyword the engine starts
  passing in the future is a no-op at any judge implementation that
  doesn't yet know it, never a `TypeError` (closing the class of incident
  behind #202, the P5 parse/prompt-gate split, and #229 — three
  kwarg-naming slips in two cycles). An AST-derived compatibility test
  checks every real call-site keyword is still a named parameter (a typo
  still surfaces as a missing argument) and that every in-repo test fake
  standing in for `ScopeManager` itself tolerates an unknown keyword.

- **MCP Registry housekeeping (docs-only).** `.github/SECURITY.md` now
  describes the judge as any Anthropic-Messages-compatible endpoint
  (OpenRouter by default), not only the Anthropic API, and names
  `JUDGE_API_KEY` as the secret (with the deprecated `ANTHROPIC_API_KEY`
  noted). `README.md` carries the registry's ownership-verification
  marker (`<!-- mcp-name: io.github.oren198/strata -->`). A new
  `server.json` at the repo root describes the package for the MCP
  Registry.

### Evals

- **A live depth-2 relay item for `claim_corrected` (#230, in
  `strata-evals`, follow-up from #221).** Covers owner → tracked-relay
  child → chain-composed grandchild, plus a reference-edge reader of the
  child, live rather than only pinned offline: the grandchild and the
  reference-edge reader each get exactly one `claim_corrected`, under the
  owner's original wave id, after the relaying child's own refresh is
  judged — whatever that refresh decides.
