# More commands

**`strata-cli`** is the same command as `strata`, installed alongside it. Use it when `strata` clashes with another tool on your PATH (the name is shared by other programs).

## Inspect memory from the terminal

```bash
strata scopes              # list the fleet's strata, scopes, edges
strata summary <scope_id>  # curated summary (directives + context)
strata record  <scope_id>  # every contribution + judgment in the scope's record
strata record  <scope_id> --admitted-not-in-summary  # only admitted notes no longer in the summary
strata contribution <id>   # one contribution by id: state, verdict, note status (--json for the MCP read's keys)
strata publication show    # every scope's publication (add a <scope_id> for one scope)
strata status              # per scope: sessions that read it since its last accepted contribution
strata stats writeback     # write-back rate by harness (sessions that contributed, closed out, or stayed silent)
strata stats judge         # judge calls, tokens, and cost by scope, call kind, and day
strata attention           # faults and decisions waiting for you (see Human review)
strata health              # notes, judge use and sessions per day
strata digest              # one report of what changed and what waits
strata knowledge <scope>   # a scope's directives and context, by subject
strata binds <id>          # which scopes' agents receive a directive
strata search <text>       # search every scope and the record
strata history <id>        # one note's or directive's steps
strata removals            # what left a summary, and why
strata left-memory         # what left memory or never got in
strata scope-starts        # when each scope started
strata perspective <scope> --sizes  # how big what an agent reads is
strata config show         # every setting and where it comes from
```

`strata stats judge` accepts `--since` (an ISO date or time) and `--scope`.
Cost is filled only from `STRATA_JUDGE_PRICE_TABLE`. With no price for a
call, that row shows tokens and says so. `STRATA_JUDGE_DAILY_TOKEN_CAP`
(unset means off) refuses a new judgment once today's tokens reach it; a
judgment already in progress still finishes. The Console's Health page
shows the same numbers.

`strata status` shows where memory is read but not updated. For each active
scope it prints `reads-since-contrib` and `last accepted contribution`
(`(none)` if there isn't one). `reads-since-contrib` is the number of sessions
whose latest read of the scope's perspective came after its last accepted
contribution. Each session counts once. Only reads inside a recency window
count: 30 days by default, or `--window-days N`. The command only reads the
store. It starts no judgment and changes nothing.

## Skills (`strata skills`)

`strata skills show <name>` prints `.claude/skills/<name>/SKILL.md`. `strata skills edit <name>
--from-file F --reason R` replaces it; with `--new` it makes a new skill (lower-case letters,
digits and hyphens). Neither does the other's job, and a save that changes nothing is refused.
The Fleet page does the same, with a before and after. Both are the operator's only.

The old text is first copied to `.strata/backups/skills/<name>/`; with no backup nothing is
saved. A file that changed since the preview is refused, as are one over 200 KB, one whose header
cannot be read, and a link out of the skills folder. A save that cannot be recorded is answered
as saved, not recorded. Agents already running may keep the old text until they restart.

## Health over time (`strata health`)

`strata health [--since D] [--until D] [--scope S] [--compare-version X | --compare-date D] [--days N]
[--json]` shows, per UTC day, what the engine
recorded: notes sent and what became of them, judge calls and tokens, sessions by outcome, and
removals, then how long since each scope learned. The default is the last 30 days; one series
covers at most 366. `--json` prints what `GET /health?since=&until=&scope=` answers. It reads only.

A source with no rows yet on a day is left out of that day and named in `not_kept`, never shown
as 0. A session counts on its last activity day, under the scope it contributed from, else the one
it read most. `cost_usd` needs a price table (`STRATA_JUDGE_PRICE_TABLE`).

`--compare-version X` puts the `--days` (default 14) before version X was first seen beside the
same number from it; `--compare-date D` does the same around a day you name, for upgrades older
than the versions the store records. Versions are recorded from 1.26.

## Advanced subcommands

```bash
strata doctor                                    # diagnose config/DB/fleet/wiring/binding, offline
strata judge-check                               # measure the configured judge against the frozen set
strata migrate                                  # apply pending SQLite migrations only
strata bootstrap --config path/to/fleet.yaml    # validate a fleet YAML (no DB writes)
strata start --reload                           # uvicorn auto-reload (dev mode)
strata start --port 8001                        # serve on a different port
```

## `strata judge-check`

`strata judge-check` tests the judge this install is set up to use. It runs the bundled judge-check set (v1) through the engine and compares each decision with the right answer stored for that item. It does not change your project.

The set is public, which shapes what a pass means:

> "the public set will be tuned against; a pass shows the model meets this set, not that it is good in general."

**What the bar is.** The pass bars in this build come from running `qwen/qwen3-235b-a22b-2507` on Parasail 5 times on the frozen set. Your run is compared with those bars. The verdict line is printed in the engine's own words.

**What it does not measure.** Version 1 does not test whether the judge's stated reasons are honest, apart from one pattern check: a reason that opens "Hearsay:" on an item whose text records no telling act. Counted with a cue list known to miss some forms of reported speech; read it as an upper bound, not a measured error rate. Nothing wider than that is measured. A context note cannot retire a directive (the engine drops its ops), so that case is not tested either.

**Cost.** Before it runs, the command prints a cost estimate and asks `y/N`. `--yes` skips the question.

- `--price IN,OUT` sets the price in dollars per million tokens, input and output. It wins over the provider's listed price. On OpenRouter, the listed price is the pinned provider's endpoint, or the most expensive endpoint when no provider is pinned.
- If no price is known, the command prints the engine's message and does not run.
- `--max-usd` is a hard spending cap during the run. If the cap stops the run, the verdict is "incomplete".
- If the provider answers any call of a judgment with 429 (rate limited), that judgment is not scored, and the verdict is "incomplete, re-run" with exit code 2.

**Exit codes:**

| Code | Meaning |
|---|---|
| `0` | meets the bar |
| `1` | does not meet the bar |
| `2` | incomplete or unmeasured |
| `3` | refused: no price, a tampered set, a config error, or you answered no at the prompt |

**The report** records the model, the provider and the host part of the base URL. It never records the API key, the full base URL or a query string.

**In `strata doctor`.** Doctor shows one line about the judge-check report saved for this engine version. It reads that report and never runs the judge itself. The line never changes doctor's exit status. It has one of six forms, and doctor never shows one form in place of another:

| Doctor shows | When |
|---|---|
| meets the v1 bar (report \<date\>) | the saved report meets the bar |
| does not meet (\<failed legs\>) | the saved report misses the bar; the line names the parts that failed |
| incomplete (report \<date\>); re-run | the saved run stopped before it finished |
| report not understood (report \<date\>); re-run | a report is saved, but doctor can't interpret it |
| could not read the report (\<ExceptionClass\>) | the report file exists, but doctor can't read it |
| unmeasured for this engine version | no report is saved for this engine version, or this build has no reference bars |

## Fleet structure changes

`strata fleet pending` lists changes a scope proposed that it does not own.
`strata fleet apply <id>` and `strata fleet reject <id>` decide them as the
operator. `strata fleet add-scope`, `remove-scope`, `reparent`, `add-edge`,
`remove-edge`, and `describe` apply immediately, also as the operator. Run in
a terminal without `--description`, `add-scope` asks what the scope's memory is
for (Enter skips it; Ctrl-C adds nothing). Without a description, the judge
can't decline off-purpose notes. A script is never asked.

`strata fleet show` prints the fleet and each scope's settings, `strata fleet set-automation` says who
decides directive changes, `strata fleet set <scope> summary_max_words <words>` sets a scope's word
budget, `strata fleet set <scope> automation <mode>` sets one scope's automation mode (1.27), and
`strata fleet reemit <act_id>` re-runs an applied act's change events.

Three changes are the operator's alone, and `strata_fleet_propose` refuses them.
`strata fleet rename <scope> --name NAME` renames a scope. `strata fleet set-skills
<scope> [--permitted a,b] [--default a]` replaces its skills: left out, any skill
is allowed and there is no default. The default must be among the permitted ones and
an empty list is refused. A name with no folder under the project's
`.claude/skills` is set with a notice: agents can still bind it by name. `strata fleet set-layer <scope> <layer>
[--name NAME --ordinal N]` moves it to another layer; a new layer takes a name and
a free ordinal in the same change. A move that would change what an edge means is
refused.

`strata fleet skills [--json]` lists the skills in the project's `.claude/skills`
and those fleet.yaml names, with where each is permitted and the default. The
Console's Fleet page shows the same list (`GET /skills`).

A
scope proposes the same changes with the MCP tools `strata_fleet_propose`,
`strata_fleet_pending`, `strata_fleet_approve`, and `strata_fleet_reject`;
the acting scope is the session's binding. The Console's "Needs you" page
has the same operator list. Over HTTP the operator is the only actor, and
any local process that can reach the Console port acts as the operator.
`PUT /fleet` and every fleet change publish `fleet.yaml` through one helper:
an exclusive `fcntl.flock` on `fleet.yaml.lock` beside the file, then a
unique temporary file renamed into place. Where `fcntl` is unavailable
(Windows), that write is refused with: "Refusing to write fleet.yaml:
fcntl.flock is not available on this platform, and Strata will not update
the file without that lock." `strata register` and the env-driven `strata
start` seed create a missing `fleet.yaml` exclusively (`O_CREAT|O_EXCL`)
and do not take that lock; an existing file is left alone. Replacing an
existing file, including `strata export-fleet --force`, still refuses with
that message. If `strata register` cannot seed, it says so before writing
`.strata/config.toml`, and a re-run completes.
A change is recorded and not judged. Removing a
reference, removing a scope, or re-parenting prints what is not re-checked
automatically yet.

`strata fleet reemit <act_id>` finishes the notices of a change that was
already applied. Removing a reference sends a change event to the scope that
was reading through it. Re-parenting sends one to the moved scope and to every
scope below it. If that step fails, the change stands and the command prints
"Structure emission failed for \<act_id\>; run `strata fleet reemit <act_id>`."
`strata doctor` lists the acts that still owe a change event. `reemit` goes by
the topology recorded with the act, not by today's fleet, and sends only to the
scopes that are still owed, so running it twice is safe. It prints what it sent
as JSON, or `already emitted` when nothing is owed. The other fleet changes owe
no change event, so for them it always prints `already emitted`. An unknown act
id exits 1.

An agent reads the fleet with the MCP tool `strata_list_scopes`, which takes no
arguments. It returns `strata`, the active `scopes`, and the `edges` between
them. Each edge has `from_scope_id`, `to_scope_id` and `kind`. On a `chain`
edge, `from_scope_id` is the child and `to_scope_id` its parent. On a
`reference` edge, `from_scope_id` is the scope that reads and `to_scope_id` the
scope it references. The tool also works before the session is bound to a
scope; the reply then carries an `unbound_notice`.

## Publications

A scope's publication is the set of items it chose to show to other scopes. Its
readers are its chain children and the scopes that reference it. They see the
items in their perspective, attributed to the scope that published them. A
published item never binds a reader, even when its kind is `directive`.

![A scope publishes judged items, and a scope that references it and a scope directly below it read them as non-binding, with their source named.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/concept-publication.svg)

**From a session.** Both tools act on the scope the session is bound to, and
neither takes a scope id. Each call is a proposal that the scope's judge accepts
or declines, and the act stays in the scope's record either way.

- `strata_publish` proposes one item. The judge accepts only what the scope's
  current summary supports, and never rewrites the text.
  - `content` is the text that readers will see. The engine adds a label in one
    case: a report of departing from an inherited rule (see
    [The HTTP API](https://oren198.github.io/Strata/1.27.0/reference/console.md#the-http-api)).
  - `kind` is `directive` or `context`. It only tells readers how the item
    stands in the scope's own memory.
  - `anchors` takes at least one entry, which says what the item rests on.
    Three kinds are checked before the judge is asked: the id of a directive
    that binds the scope (its own or an inherited one), and the id (`c_...`) or
    the subject of an accepted note still in the scope's summary. The judge is
    shown the note. Any other entry is a free label: it is not checked, and the
    judge is told that finding no match for it is no reason to decline.
    With no anchor, with `directive:<id>` naming a directive that doesn't bind
    the scope, or with a `c_...` id that names no directive and no note, the call
    is an error that lists the usable anchors, and nothing is recorded.
  - `subject` is an optional short label.
  - `relay_source_scope_id` and `relay_source_item_id` republish an item
    received from another scope. Give both or neither. The source is the scope's
    chain parent or a scope it references, and the item must be in that scope's
    publication now. The engine fills in the item's origin from the source item.
- `strata_withdraw` proposes removing one item, named by its `item_id`
  (`pub_...`), from the scope's own publication. An id that isn't there is an
  error and nothing is recorded. When it is accepted, the engine also withdraws
  every republished copy of the item, with no further judgment. To bring back an
  item the scope withdrew itself, publish it again.

Both replies carry `act_id` and `judgment`, which holds `decision` (`accept` or
`decline`), `reasoning` and `artifact_updated`. After an accepted
`strata_publish`, `act_id` is the id of the published item. An accepted publish
or withdrawal is a change event for the scope's readers.

**The word budget.** A publication holds up to 500 words by default;
`STRATA_PUBLICATION_MAX_WORDS` changes that
([Environment variables](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#environment-variables)). An item that would take it
over is declined without asking the judge, and the reason says to withdraw
something first.

**From the terminal.** `strata publication` has two subcommands:

```bash
strata publication show                  # every scope that has a publication
strata publication show <scope_id>       # one scope's publication, exactly as stored
strata publication bootstrap <scope_id>  # propose a first publication from the scope's summary
```

`strata publication show` only reads the store.

`strata publication bootstrap` is for a scope that already has a summary and has
published nothing yet. It asks the judge, so it needs a judge key. The judge
proposes a set of items from the current summary, or declines. Items
that pass the engine's checks are published at once and printed with their ids
and anchors, so read the result with `strata publication show`. An item with an
anchor that doesn't hold, or one that goes over the word budget, is left out. On
a scope that has already published, the new items are added to the ones there.

## `strata launch` — frictionless CC session binding (ADR 0003)

`strata launch [scope_id]` validates the target scope against `fleet.yaml`
directly (embedded mode — no backend required), resolves the skill from the
scope's declaration, generates a session ID, and hands the session off to
`claude` with `STRATA_AGENT_SCOPE`, `STRATA_AGENT_SKILL`, and
`STRATA_AGENT_SESSION_ID` already set. Run `strata start` only if you also want
the Console UI.

```bash
strata launch g_arch                            # use default_skill from fleet.yaml
strata launch g_arch --skill evidence-summarizer  # override skill
strata launch g_arch --session my-sess          # override auto-generated session ID
strata launch                                   # pick from interactive list, or use .strata-role
strata launch --harness claude-code             # start this harness regardless of the default
```

With no `scope_id`, no `.strata-role`, and a fleet with exactly one scope,
`strata launch` skips the picker entirely — it binds to that scope and says
so, the same single-scope auto-bind rule the MCP server applies.

### Which harness `strata launch` starts

`strata launch` resolves which harness to start, in order:

1. An explicit `--harness` flag wins outright.
2. Otherwise, the project's recorded default — see `strata set-default-harness`
   below. If `.strata/config.toml` names a harness Strata doesn't know (a
   hand-edited value, or one written by a newer Strata version), it prints a
   one-line warning to stderr naming the bad value and falls back to
   `claude-code` rather than launching the wrong thing silently.
3. Otherwise, if exactly one harness is currently wired in this project
   (checked the same way `strata unregister`'s default resolves — for
   Codex, that means both the machine's `$CODEX_HOME/config.toml` markers
   AND this project's `AGENTS.md` marker block, not the machine config
   alone), that one.
4. Otherwise, `claude-code` — today's behavior, unchanged.

`claude-code` continues through the flow described above, and so does
`opencode`, which starts `opencode --standalone` (see
[Using Strata with OpenCode](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-opencode)). `strata launch` does
not launch `codex`: Codex hands its MCP server only the `[mcp_servers.strata.env]`
table from its own config, never your shell's environment (see
[Using Strata with Codex CLI](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-codex-cli)), so there is nothing
for launch to export. `strata launch --harness codex` — or a project whose
default/only-wired harness resolves to codex — exits `1` with:

> Codex launch is not wired yet: Codex hands its MCP server only the
> `[mcp_servers.strata.env]` table from its own config, not your shell's
> environment, so there is nothing for `strata launch` to export (see README,
> 'Using Strata with Codex CLI'). Start codex directly; its identity comes from
> that table.

### `strata set-default-harness` — record which harness launch starts

```bash
strata set-default-harness codex        # strata launch now starts codex by default
strata set-default-harness claude-code  # switch back
```

Writes `default_harness = "NAME"` under a `[launch]` table in
`.strata/config.toml`, read-modify-write: every other line in the file —
including a pre-existing `[launch]` table's other keys — is preserved
byte-for-byte, and re-running replaces the value in place instead of
duplicating the table. An unknown harness name exits `2` with the list of
valid harnesses; running it before `strata register` exits `1` with
`run 'strata register' first`. On success it prints
`default harness: NAME (used by 'strata launch')`.

### `.strata-role` — per-project default binding

Place a `.strata-role` file at the root of a project repo so that
`strata launch` (with no positional argument) binds automatically:

```toml
scope = "g_arch"
skill = "code-writer"   # optional; resolved from fleet.yaml if omitted
```

The file is committed to git alongside the project. When you open the repo and
run `strata launch`, Strata finds the file, validates the scope, and launches
`claude` already bound — no manual `export` step needed.

### Platform notes

`strata launch` works on POSIX and Windows. On POSIX it `execvp`s `claude`, so
the launcher process is replaced outright. Windows has no real `exec`, so the
launcher resolves `claude` on `PATH` (including `.cmd`/`.exe` shims), spawns it
as a child sharing the console, and forwards its exit code. Ctrl-C reaches the
`claude` session in both cases, and the child's exit code becomes the exit code
of `strata launch`.

**Windows.** From 1.18.0, CI on `windows-latest` runs `strata register`, an
MCP stdio round trip (`strata_read_perspective`, one `strata_contribute`,
`strata_read_scope_record`), a refused fleet structure change, and a refused
`export-fleet` onto an existing file. All four passed on the 1.18.0 release
PR (#248).

## Upgrading from V1.1 to V1.2

V1.2 moves fleet configuration (strata, scopes, edges) out of SQLite and into a
file-canonical `fleet.yaml` (ADR 0002). Before upgrading, export your existing
fleet shape so it isn't lost when migration 0002 drops the SQL fleet tables:

1. **Upgrade code** — pull V1.2 (`git pull`, `make install`). The migration has not run yet.
2. **Export your fleet** — reads the still-present V1 tables and writes `fleet.yaml`:
   ```bash
   strata export-fleet          # writes ./fleet.yaml from ./strata.db
   # or specify paths explicitly:
   strata export-fleet --db /path/to/strata.db --out /path/to/fleet.yaml
   ```
3. **Start V1.2** — applies migration 0002 (drops the SQL fleet tables) and loads the exported config:
   ```bash
   strata start
   ```

`strata start` will refuse to proceed if you forget step 2: it detects a V1 fleet config in the DB with no `fleet.yaml` and exits with an actionable error pointing you back to `strata export-fleet`.

After step 3, edit `fleet.yaml` by hand to add per-scope skill declarations
(`default_skill`, `permitted_skills`) as needed for `strata launch` (ADR 0003).

## Strata Console UI

Open <http://127.0.0.1:8000/> while the backend is running: the [Console](https://oren198.github.io/Strata/1.27.0/reference/console.md) below. Automatic
memory writes (accept/decline) still flow only through `strata.contribute`. Every write from the
Console is an operator's act in person. To point the UI at a non-default
backend, edit the `<meta name="strata-api-base" content="...">` tag in
`src/strata/_ui/index.html`.
