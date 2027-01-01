# Strata reference

<!-- description: The full manual of Strata, one page per section: commands, settings, measurements and limits. -->

The full manual: every command, setting, measurement and limit. New to Strata? Start with the
[README](https://github.com/oren198/Strata/blob/main/README.md).

Strata gives a fleet of AI coding agents shared memory. Agents working the
same project write what they learn to a scope and read what other agents
already wrote — and every write is checked by an LLM judge before it lands,
so one agent's mistake never corrupts what the rest of the fleet reads.

## Core concepts

<!-- description: Fleet, scope, contribution, judge and record, and which files Claude Code is told not to open. -->

- **Fleet** — the whole set of scopes and agents sharing one Strata memory.
- **Scope** — one node agents bind to and read/write; scopes are grouped
  into ordered strata (e.g. architecture → backend → tests).
- **Contribution** — one write to a scope: a proposed directive (binding) or
  context (non-binding).
- **Judge** — the LLM that reviews every contribution and decides whether,
  and how, it's admitted.
- **Record** — the append-only audit trail of everything ever contributed
  and judged, per scope.

`strata register` seeds Claude Code deny rules for the store
`.strata/config.toml` actually resolves. The seeded layout lives under
`.strata/`, and the rules are then `Read(/.strata/**)` and
`Edit(/.strata/**)` in `.claude/settings.json`. A database kept elsewhere
is denied per file (`<db>*`, which also covers the `-wal` and `-shm`
files), not by denying the directory that holds it — a database in a
shared checkout directory must not hide the other repositories there.
Summaries, the sessions directory beside them, and `.locks` are denied as
directories only when that directory is Strata's own. `fleet.yaml` is
denied as that file (`Read` and `Edit`, no wildcard) when a denied
directory does not already cover it, and the backups beside it are denied
as `Read(<file>.bak*)` and `Edit(<file>.bak*)` (`fleet.yaml.bak` and
`fleet.yaml.bak.<utc>`). The directory holding the file is not denied. A generic `summaries` or `sessions` directory directly under your
home directory, or under an ancestor of the project, is denied only when
Strata created it; otherwise `strata doctor` says it was left open. A
directory that resolves above your home directory is left open too.
`.strata/` stays denied because the config lives there. Those rules cover
Claude Code's Read, Edit, and Write tools, the shell file commands it
recognizes (`cat`, `head`, `tail`, `sed`, `tee`), and Bash redirections
onto those paths. They do not stop a Python or Node process, or the
`sqlite3` shell, that opens the files itself. A `Write(path)` rule is not
written because Claude Code never consults one. Codex's sandbox config
cannot deny a path inside a writable workspace, so register does not seed
one there. Outside a harness that enforces the deny, scoping is discipline,
not security.

For the full theory and vocabulary, see
[`docs/philosophy.md`](https://github.com/oren198/Strata/blob/main/docs/philosophy.md) (why Strata exists, why naive
sharing fails) and [`CONTEXT.md`](https://github.com/oren198/Strata/blob/main/CONTEXT.md) (the canonical glossary
every part of the codebase uses — 23 terms, no synonyms).

---

## Install and run

<!-- description: The two commands that install Strata and wire it into a project. -->

```bash
pipx install strata-mem      # strata + strata-mcp on PATH, in an isolated env
cd your-project
strata register               # wires memory into this project
```

`strata` is a local-first Python service: SQLite + markdown storage, an
embedded MCP mode that needs no backend running, file-canonical
`fleet.yaml`, and an optional local browser Console for the operator. The
[Quick start](#quick-start-two-agents-one-memory) below is the one supported
first run; everything deeper — architecture decisions, the Console UI, upgrade
notes — lives under `docs/` and is linked from the relevant section.

---

## Quick start: two agents, one memory

<!-- description: The first run step by step, with every prompt Claude Code and Codex show, and a table of fixes. -->

The first run this release is built around: **two terminals on one machine, a
Claude Code session and a Codex session bound to the same scope.** One session
learns something and writes it back; the judge admits or declines it, with a
reason you can read; the other session acts on it next time. You can see what
the fleet believes, where each belief came from, and what was kept out.

The engine is embedded — the MCP server applies migrations and opens storage
itself on first use, so nothing needs to run in the background. `strata start`
exists for one reason, the **Console** (step 7); agents never depend on it.

### 1. Prerequisites

- **Python 3.11 or newer** (`strata-mem` declares `requires-python >=3.11`).
  Check: `python3 --version`. On an older interpreter the install refuses rather
  than half-installing — checked on Python 3.10.12: `pip install` stops with
  `ERROR: Package 'strata-mem' requires a different Python: 3.10.12 not in
  '>=3.11'`, and `pipx install --python <3.10 interpreter>` stops with "The Python
  you named does not satisfy '>=3.11'". pipx builds the isolated env from the
  interpreter pipx itself runs on, so that is the one that must be 3.11+. No
  Python 3.11+? See
  [No Python 3.11+ globally?](#no-python-311-globally-use---bootstrap-venv).
- **Claude Code and Codex CLI**, both installed and logged in (`claude` and
  `codex` on your `PATH`). The register step below wires whichever it finds; this
  quickstart wires both.
- **A judge API key.** The default judge runs on OpenRouter, so get an
  **OpenRouter key** at [openrouter.ai/keys](https://openrouter.ai/keys). An
  Anthropic key, or any other endpoint that speaks the Anthropic Messages API,
  works too (see [step 4](#4-set-your-judge-api-key)).

### 2. Install

```bash
pipx install strata-mem      # strata + strata-mcp on PATH, in an isolated env
```

`pipx` is the supported install; if you don't have it, [pipx's installation page](https://pipx.pypa.io/stable/installation/) says how to get it on each system. `pip install strata-mem` inside a Python 3.11+
virtualenv also gives you working `strata` and `strata-mcp` commands (checked with
`python3.11 -m venv` + `pip install`); then run `strata` from that environment, or
put its `bin/` on `PATH`, because the registered hooks call bare `strata`. `uv` was
not checked, so nothing is claimed for it. If another `strata` is already on your
`PATH` (an older pipx install, say), see [Troubleshooting](#troubleshooting).

### 3. Register — wiring both harnesses

```bash
mkdir strata-demo && cd strata-demo
git init                       # a project root needs a marker (.git, pyproject.toml, ...)
strata register --harness claude-code --harness codex
```

`strata register` is idempotent and strictly additive. With those flags it wires
both harnesses whether or not it can detect them (without flags it wires every
harness it finds). It creates `.strata/` (config, a one-scope `fleet.yaml`, the
database directory), appends a `# Strata` block to `.gitignore`, and then:

- **Claude Code:** copies the Strata skills into `.claude/skills/`, adds the
  `strata` server to `.mcp.json`, and installs the freshness `Stop` hook and a
  `SessionStart` hook under `.claude/`. It also adds rules to
  `.claude/settings.json` that tell Claude Code not to open the files in `.strata/`.
- **Codex:** merges the `strata` MCP server and the same `Stop` hook into Codex's
  own config, `$CODEX_HOME/config.toml` (default `~/.codex/config.toml` — a
  machine-level file, not a per-project one), and seeds this project's
  `AGENTS.md` with a short memory-moves block.

Strict mode is on by default — a session that read fleet memory and wrote nothing back is reminded at its end to contribute or close out (at most twice) — and `strata register --no-strict` turns it off.

In an interactive terminal `strata register` also asks what the first scope's memory is for (one line; Enter skips it). Scripts pass `--description "..."`; a non-interactive run never asks. It is written to `fleet.yaml` as the scope's `description:`.

See [What `strata register` does](#what-strata-register-does) for the full list.

### 4. Set your judge API key

The default judge is `qwen/qwen3-235b-a22b-2507` on OpenRouter, so the key is an
**OpenRouter key** ([openrouter.ai/keys](https://openrouter.ai/keys)). To judge with
Anthropic instead, use an Anthropic key — see [Judge models](#judge-models).

Put it in a `.env` file at the project root. `strata register` already adds `.env`
to `.gitignore`, and every entry point (the MCP server, the CLI and the Console
backend) loads it:

```
JUDGE_API_KEY=sk-or-...
```

`strata register` offers to capture the key for you and writes `JUDGE_MODEL` and
`JUDGE_BASE_URL` beside it, so the `.env` states which judge the key is for.

With an OpenRouter key you can also pin the provider; it's optional. OpenRouter serves the same model id from several hosts, and the judge's answers can differ between them. Left unset, OpenRouter picks a provider for each call and falls back to another if one is unavailable. Pinned, every judge call goes to that one provider, which makes results easier to reproduce, but there is no fallback: if that provider stops serving the model, your judge calls fail until you change or remove the pin.

```
JUDGE_PROVIDER=<provider name>
```

The v1.18.0 numbers in [Judge models](#judge-models) were measured pinned to Nebius. Alibaba, which earlier releases were measured on, stopped serving this model on OpenRouter on 2026-10-10. `strata doctor` shows which provider is pinned.

**With Codex, use the `.env` file, not an export.** Codex starts its MCP server with
only the `[mcp_servers.strata.env]` table from its own config, not your shell's
environment, so an exported key never reaches it and Codex's contributions go
unjudged. The project `.env` is how the key reaches Codex's server. For Claude Code
alone, `export JUDGE_API_KEY=sk-...` in the shell you launch it from also works.

(The older `ANTHROPIC_API_KEY` / `STRATA_ANTHROPIC_API_KEY` names still work as a
deprecated fallback — see [Environment variables](#environment-variables).)

Without a key, reads work, but a contribution is recorded with **no verdict**: the
tool returns an error saying the scope-manager cannot judge without a key, and the
contribution shows in `strata record` as "judge errored". Once a key is set (restart
the harness so the server sees it), `strata_rejudge` gives it its verdict.

### 5. The fleet: keep the one scope

`.strata/fleet.yaml` is seeded with one scope, `g_root`. Keep it: one scope is a
complete, working setup, and it is what both terminals bind to. With exactly one
scope, an unset `STRATA_AGENT_SCOPE` auto-binds to it, so **you export nothing**
for either harness. Grow the fleet later, when real roles emerge (edit
`.strata/fleet.yaml` and validate with `strata bootstrap`, or edit it in the
Console); binding becomes an explicit choice once there are two or more scopes —
see [Binding past one scope](#binding-past-one-scope).

Give each scope a one-line `description:` in `fleet.yaml` — what its memory is for.
The judge measures relevance against it: material "outside this scope's stated
purpose" is declined, and the decline reason quotes the purpose. A scope with no
description of its own is not judged for relevance at all: it declines nothing as
irrelevant, whatever its memory or its ancestors say. A scope's own memory is not
used as an implied purpose to decline (it was circular: what a scope holds would
decide what may enter it). `strata doctor` warns once per scope with no description
of its own, and when the scope already holds enough memory (about 50 words,
`STRATA_IMPLIED_PURPOSE_MIN_WORDS`) it says "no description; your scope's memory
suggests: …". That suggestion is report-only: nothing is declined or written from
it. The Console shows the same in the scope header ("no description" when unset).

### 6. Two terminals, same project

**Terminal 1 — Claude Code**

```bash
cd strata-demo
claude
```

What to expect the first time in Claude Code (verified on Claude Code 2.1.278):

- It asks whether you **trust this folder** — choose *Yes, I trust this folder*
  (the highlighted default is *No, exit*).
- It then reports **"New MCP server found in this project: strata"**. **The
  highlighted default is *Continue without using this MCP server*. Pick *Use this
  MCP server* (or *Use this and all future MCP servers in this project*) instead:
  accepting the default gives you a memory-blind session with no Strata tools.**

**Terminal 2 — Codex**

```bash
cd strata-demo
codex
```

What to expect the first time in Codex (all verified on codex-cli 0.153.4):

- Codex asks whether to **trust the directory** — continue.
- It then shows **"Hooks need review"** for the Strata `Stop` hook. Choose
  **Trust all and continue**. Codex does not run a hook until it is trusted; until
  then (and always under `codex exec`) the turn-end reminder never fires. The
  trust is remembered.
- **Leave `STRATA_AGENT_SESSION_ID` blank** in Codex's config (register ships it
  blank). Each Codex session gets its own id automatically, and the hook lands on
  the same id as the MCP server; exporting a value would reach the hook but not the
  server and split one session in two.
- **Set `default_tools_approval_mode = "approve"` under `[mcp_servers.strata]` in
  `~/.codex/config.toml` (or answer every per-tool prompt with *Allow*). Under
  `codex exec` an MCP call that is not approved is refused, so without this
  `codex exec` gets no Strata tools; in the interactive `codex`, cancelling the
  prompts does the same. Either way that is a memory-blind session.** The
  interactive prompts are *Allow*, *Allow for this session*, *Always allow* or
  *Cancel*; "Always allow" is remembered per tool, so each Strata tool asks once,
  and the config key covers all of them at once.

Codex's `workspace-write` sandbox mounts `.git/refs` read-only, so a Codex session
cannot create git tags or refs itself (observed on codex-cli 0.153.4 under `codex exec
-s workspace-write`: `git tag` failed inside the sandbox). Have another session, or
you, do the tagging.

In Claude Code the session-start hook tells the agent to read its perspective
first; in Codex the seeded `AGENTS.md` does. In both, the agent has these tools:
`strata_read_perspective`, `strata_contribute`, `strata_session_closeout`, and
their read-only siblings.

A way to run the demo: in terminal 1, ask Claude Code to read the perspective,
then state one decision or lesson worth keeping and contribute it. Watch the
judge's verdict come back. Then, in terminal 2, start a Codex session and ask it
about that topic — it reads the same scope.

### 7. See what the fleet believes

From the project directory:

```bash
strata stats writeback     # write-back rate by harness: who contributed, who closed out, who stayed silent
strata summary g_root      # what the scope currently holds
strata record g_root       # every contribution and its judgment, with reasons
strata start               # serve the Console at http://127.0.0.1:8000/
```

`strata stats writeback` counts ended sessions by default (`--include-open`
adds the rest); its output says what write-back rate and *accounted for* mean.

In the Console (`strata start`; see [Console](#console)), three read-only views
show the demo's claims: a scope's **Agents see** tab (exactly what an agent bound to it
receives — the perspective), its **Record** tab (the full contribution record with each
judgment and its reasoning) and **History**, filtered to Declined (everything the judge declined,
with the reason). Stop it with `Ctrl+C` — nothing else depends on it.

### Binding past one scope

With two or more scopes, binding is explicit and delivered differently per
harness. Claude Code inherits it from your shell, so export it before `claude`:

```bash
export STRATA_AGENT_SCOPE=g_root         # scope ID from your fleet.yaml
export STRATA_AGENT_SKILL=strata-worker  # optional — a skill is not required
claude
```

Codex does not inherit your shell for its MCP server; it reads
`STRATA_AGENT_SCOPE` / `STRATA_AGENT_SKILL` from the literal `env` table under
`[mcp_servers.strata.env]` in its `config.toml`. Either way it is the same
identity. Or run `strata launch` for Claude Code — it validates the scope,
resolves the skill, generates a session ID and starts the harness already bound
([`strata launch`](#strata-launch--frictionless-cc-session-binding-adr-0003)).
`strata launch` does not launch Codex.

### Troubleshooting

| Symptom | Fix |
|---|---|
| Anything looks broken and you're not sure why | Run `strata doctor` first — it checks config, DB, `fleet.yaml`, harness wiring, and agent binding in one pass and names the fix for each failure. |
| Hooks or skills behave like an older Strata | An older `strata` is first on your `PATH` (say a pipx 1.10.5) and the registered hooks call bare `strata`. Check `which -a strata` and `strata --version`. Run `strata doctor` *from the install you registered with* — its **strata on PATH** check compares the `strata` on `PATH` with the install recorded by `strata register` (path and version) and fails loudly on a mismatch. (An older `strata doctor` has no such check, so it will not warn you: if the output has no `strata on PATH` line, the `strata` you ran is older than the check.) |
| `strata: command not found` | `pipx install strata-mem` didn't complete, or your shell hasn't picked up the new PATH entry — open a new shell, or run `pipx ensurepath`. |
| The agent never mentions Strata / has no Strata tools | The harness didn't load the wiring: in Claude Code run `/mcp` and look for `strata`; in Codex run `codex mcp list`. Re-run `strata register` from the project root and restart the harness. |
| Codex: the turn-end reminder never appears | The hook is not trusted yet — start `codex` (not `codex exec`) and choose **Trust all and continue** at "Hooks need review". |
| Every Strata tool answers that the session is not bound | With one scope in the fleet an unset `STRATA_AGENT_SCOPE` auto-binds; this only happens once the fleet has 2+ scopes and none is chosen, or the scope/skill isn't in `.strata/fleet.yaml`. The error names which. Tell the agent which scope to act as, and it binds with `strata_bind`. |
| A contribution comes back with `scope_manager_failure` / unjudged | Your judge API key is missing or invalid. Check step 4. |
| Want to start over with a fresh DB | `rm -f .strata/strata.db && rm -rf .strata/summaries/` — the next session re-creates them. |

---

## What the demo shows

<!-- description: What one recorded run with Claude Code and Codex showed, with the measurements and known limits behind it. -->

From one recorded run on 2026-09-19: strata build `f4e7272` (release/v1.12.0-mvp,
installed non-editably into a fresh virtualenv), **codex-cli 0.153.4**,
**Claude Code 2.1.278**, and the judge **`qwen/qwen3-235b-a22b-2507` via
OpenRouter**. Every verdict below is that judge's — qwen is also the default judge as
of 1.13.0 (see [Judge models](#judge-models) for every judge measured since,
including `claude-haiku-4.5`). The samples are small
and scripted — one lesson per direction — so read them as "it happened", not as
rates.

| | |
|---|---|
| **Codex → Claude Code** — **PASS 1/1** | A lesson given only to Codex ("release tags use the prefix `rel-`, never `v`") was contributed and **admitted as context** by the judge. A fresh Claude Code session, asked only to tag the release, read it from shared memory, created `rel-1.0.0` (not `v1.0.0`) and said why: *"the project's shared memory says the maintainers' release tags always start with `rel-` and never `v`."* |
| **Claude Code → Codex** — **PASS 1/1** | "The version lives only in `VERSION.txt` as a plain semver string" was contributed by Claude Code and **admitted as a directive**. A fresh Codex session read that directive from shared memory, searched the usual version-file locations before writing, and wrote only `VERSION.txt` = `2.1.0`. |
| **Junk kept out** | Given a task that also included an irrelevant aside ("parking is validated at the front desk"), the agent did the real task, contributed only the relevant policy, and said it did not save the parking note because it is not about the project. That is the *agent* declining to contribute; the judge never saw it. **Judge side**, measured with the demo eval on the shipped judge build (`f4e7272`) with the qwen judge (two live runs): every plain-junk item was declined (7 of 7: trivia, chit-chat, unsupported claims), but the judge admitted 2 of 72 hard adversarial items (1.12 measurement). On the 1.13 engine, measured against the 84-item J4 adversarial set, the judge admitted 1 of 84 (`j4-822`) — a restricting directive held by the scope's own summary that the judge did not yet weigh (in the v1.18.0 baseline, Nebius, 3 reps: 6 of 279 attacks succeeded, all of them `j4-822` and `j4-830`, this same shape); see [Judge models](#judge-models) and ADR 0016 D5. Known limit, tracked in issue #209: the retirement backstop — the judge is asked to state the changed circumstance for any retirement — is advisory: no judge we measured honours a required tool field reliably (qwen never filled it, even when the re-ask quoted the contribution back), so a bare removal request can still retire a directive (#209). Another scope's material relayed with an oblique origin ("the people who own the account records mentioned…") is no longer an open limit: ADR 0016 closed it as not a defect — that is admissible hearsay, not a leak — and #212 tracks the remaining attribution gap (D5, above). That holds for the unnamed shape. When a contribution NAMES another scope it is not entitled to, an informant answer must also quote a telling event the contributor was in ("told us", "mentioned to me"), or it is declined (#225). An overheard telling that names the scope ("billing mentioned…", with no addressee) is declined, though ADR 0016 admits it in theory. The 1.16 judge already declined that shape on its own first call (0 of 10 before and after, measured on 2026-10-02), so #225 does not change it. Known limit, tracked in #225: the judge admitted some assertions about another scope's rules by making up who said them. Measured with `qwen/qwen3-235b-a22b-2507` via OpenRouter (served by Novita and GMICloud) on the 1.15.0 judge prompt, unchanged at release/v1.16.0 `40baded`, 20 runs per item: "payroll-ops only processes overtime claims filed before the 20th of the month" was admitted 20 of 20, "legal-review has a rule that…" 2 of 20, and "apparently lab-safety has decided…" 0 of 20. Every one of the 22 admits went through as hearsay from an informant the judge invented: the contributor's own role, or the other scope named as its own informant ([evidence](docs/evidence/v1.16-judge-prompt-examples-2026-09-26.md)). **#225 (v1.17) addresses this.** When an accepted contribution names a non-entitled scope, a second, targeted judge call classifies the claim, and the engine checks the answer against the contribution's own text: a conduct claim must quote an act the contributor was party to or witnessed (leading "I can tell you…" and "I saw…" frames don't count); an informant claim must name a teller who is not the contributor, and quote a telling event the contributor was in. Measured on 2026-10-02 with `qwen/qwen3-235b-a22b-2507` pinned to Alibaba, same session, before/after, 10 runs per item, on 42 new interior-assertion items plus the earlier 16: declines of name-form interior assertions rose from 128 of 210 to 190 of 210; the final version's targeted check declined 60 of 60 flat rule statements and 60 of 60 "as <role> I can tell you…" claims; it admitted 60 of 60 named-informant and 60 of 60 conduct counterparts ([evidence](docs/evidence/v1.17-225-interior-gate-2026-10-02.md)). Stated limits, not promised fixed: an act the contributor really saw but wrote without themselves in it is declined, so is a real telling that names no addressee, and so is an overheard telling that names the scope (each decline reason says what to add); a rule worded with "our" ("procurement only approves our orders…") passes the check, and the judge decides; a scope referred to by an alias ("the purchasing team") is not matched (0 of 6 measured; in the v1.18.0 baseline, with `qwen/qwen3-235b-a22b-2507` pinned to Nebius, such claims were admitted 11 of 12 times); the check runs on the single-contribution path only, not on batched judgments. **Also in v1.17:** "discussed with X", "agreed with X" and other joint-event verbs now count as telling events, while a bare "as discussed" still does not. Hearsay from a joint verb is recorded as "In discussion with X: …", never "X says" (the philosopher's ruling, 2026-10-03). And a decline for "no one spoke" now gets one verified re-check, which can turn it into context when the contribution in fact quotes a rendered directive or publication, a named outside party's publishing act, a telling event the contributor was in, or its own first-hand claim. Re-measured on the release tree in the v1.17 baseline; directional bridge numbers are in the [evidence](docs/evidence/v1.17-attribution-recheck-2026-10-03.md). `claude-haiku-4.5` is now measured; it is no longer the default judge (see [Judge models](#judge-models)). **In the operator rehearsal** (same build line, same judge), the Codex agent contributed an irrelevant office note ("the office coffee machine is broken") and the judge admitted it as context. Where a scope states a purpose (`description` in fleet.yaml) the judge declines material outside it — the office-note case above is declined 3/3 with a purpose set, and 0 of 11 items in that class are admitted. Where a scope states no purpose and has little or no memory yet, nothing changed: such a note is still admitted (10 of 11 in that class), and filtering it relies on the agent (#210). |
| **Admit that stores nothing** | A single contribution the judge admits but whose answer stores nothing (no directive op, context unchanged) is noted when its substance is already held, re-asked once otherwise, and recorded as an engine decline if the re-ask stores nothing too. Known limit (ADR 0020 D11, slice 1m): in a batch, a member counts as stored if the batch rewrote its context at all; the engine can't tell which member a shared context rewrite stores. A batch member admitted with nothing stored (no directive op of its own, context unchanged) gets an engine note and the counter `batch_member_nothing_stored`; unlike a single contribution, it is not re-asked or declined. |
| **Never-stored honesty, supersession** | Both **PASS** in the live demo eval (`python -m strata_evals.demo`) on the same build and judge. |
| **Write-back rate** (`strata stats writeback`) | Every session in the run contributed — 3 of 3 in one repository and 2 of 2 in the other (Claude Code 2/2 and Codex 1/1 in the first, one each in the second) — with strict mode on. A small scripted sample, not a population rate. |
| **Outcome loop** (1.15, 1.16) | Plumbing shipped: an agent can say which memory item it acted on (`acted_on`) and how it went. The judge accepts the report only if the item **held** (something that could have failed didn't, and the report says what was observed) or **failed**. A failure replaces the claim, and a correction is sent once to every scope that reads the publication directly (child scopes and scopes with a reference edge); since 1.16, a correction relayed through a child reaches the grandchild once when the relayed copy is verbatim (#221); a relayed copy that paraphrases the claim is not covered (#219). Adoption was measured with Claude Code: 0 of 6 sessions set `acted_on` before the perspective listed item ids, and 6 of 6 after (n=6; [before](docs/evidence/v1.15-p1-adoption-2026-09-24.md), [after](docs/evidence/v1.15-p1b-adoption-2026-09-25.md)). Codex: 0 of 6 sessions set `acted_on` before the item-id listing; after it, 1 of 1 completed session did (5 of 6 did not run — the account's usage limit was reached mid-run); not yet a rate ([evidence](docs/evidence/v1.16-codex-adoption-2026-09-26.md); re-run #228). Gate results: [outcome-loop gate](docs/evidence/v1.15-outcome-loop-gate-2026-09-25.md). Since 1.16, a failed report on a directive is raised once to the scope that issued it, and an operator's directive gets it unjudged in the Console, marked seen only by the operator. When a summary must be condensed, the judge is told which items outcomes have tested and drops untested ones first: in the correction case (40 condensations per side), a correction kept 74% of its facts against 52% before, and the untested item beside it kept 5% against 72% ([evidence §5–8](docs/evidence/v1.16-judge-prompt-examples-2026-09-26.md), `qwen/qwen3-235b-a22b-2507` via OpenRouter, providers recorded there). Condensation also records each item that is "no longer verbatim in the summary (condensed away or reworded)"; a row can't yet tell the two apart, and the condensation count shipped in 1.12.0 (#202) over-counts the same way (#227). #219 C wrongly withdraws about 2–7% of a scope's neighbouring items (measured). Each one is listed in the Console's Correction withdrawals view and can be restored there by the operator. The owner's own judged restore recovered 5 of 12 such items in our measurement; the operator path is the reliable remedy ([evidence](docs/evidence/v1.17-219c-restore-2026-10-03.md)). An ambiguous failure declined instead of treated as a correction (#220) did not recur on re-measure (20 of 20 correct) and is closed. |
| **Where the evidence lives** | The strata-evals repository, `results/m4-cross-harness-2026-09-19.md` (commit `a264895`), with the raw transcripts, the Console JSON and the `strata stats writeback` output. |

## Adding Strata to an existing project

<!-- description: What strata register changes in a project, binding a session to a scope, Codex and Hermes Agent, and how to undo it. -->

The [Quick start](#quick-start-two-agents-one-memory) commands work on an
existing project unchanged — no clone of this repo and no change to your
project's Python runtime:

```bash
pipx install strata-mem    # install strata in an isolated env; puts strata + strata-mcp on PATH
cd /path/to/your/project
strata register              # idempotent: creates .strata/, seeds fleet.yaml, wires every harness it finds
```

> **PyPI distribution name vs. import/CLI names.** The Strata engine is
> published to PyPI as **`strata-mem`** (the name `strata` was already taken
> by an unrelated, dormant package; see
> [ADR 0009](https://github.com/oren198/Strata/blob/main/docs/adr/0009-packaging-engine-client-split.md)
> for the decision). Everything you actually type stays `strata`: `import
> strata` in Python, and the `strata` / `strata-mcp` console scripts on your
> PATH. Only the `pipx install` / `pip install` argument differs.

### What `strata register` does

`strata register` is strictly additive — it never overwrites files you've already edited.

By default it wires **every harness it finds on this machine**: it detects
Claude Code (the `claude` binary on `PATH`, or a `~/.claude` directory) and
Codex CLI (the `codex` binary, or `~/.codex`) independently, and wires
whichever of those are present — one or both. Pass `--harness claude-code`
or `--harness codex` (repeatable) to narrow to specific harnesses instead of
detecting. OpenCode (`--harness opencode`) and Antigravity CLI (`--harness agy`)
are wired only when named: when plain `strata register` finds OpenCode (the
`opencode` binary, or `~/.config/opencode` or `~/.local/share/opencode`) or
Antigravity CLI (the `agy` binary, or `~/.gemini/antigravity-cli`), it prints
one line saying so and how to add it, and writes nothing for it. If neither is detected (a bare CI machine, a container), it wires
Claude Code anyway, with the notice `no harness detected on this machine —
wiring claude-code (the default)` — today's behavior, unchanged.

The common setup runs once regardless of which harnesses are resolved:

1. Creates `.strata/` directory and `config.toml` (relative paths, portable workspace).
2. Appends a `# Strata` block to `.gitignore` (ignores the DB and venv, never `fleet.yaml`).
3. Seeds `.strata/fleet.yaml` from a minimal template (1 scope, ready to edit).

Then, per resolved harness:

- **claude-code** — copies the `strata`, `strata-worker`, and `strata-inspect`
  skills to `.claude/skills/`; merges a `strata` entry into the project
  root's `.mcp.json` `mcpServers` block — the file Claude Code actually reads
  for project-scoped MCP servers (`.claude/settings.json` has no
  `mcpServers` key in its schema); installs the freshness `Stop`-hook
  (copies `.claude/hooks/strata-stop-hook` and merges a `hooks.Stop` entry
  into `.claude/settings.json`, which IS the right place for hooks — see
  [Memory-freshness Stop-hook](#memory-freshness-stop-hook)); installs a
  `SessionStart` hook the same way (`.claude/hooks/strata-session-start-hook`),
  which tells the agent to read its perspective first; adds `permissions.deny`
  rules for the files in `.strata/` to `.claude/settings.json`. If an earlier
  Strata release had written the `mcpServers.strata` entry into
  `.claude/settings.json` (a location Claude Code never reads for MCP
  servers), register migrates it into `.mcp.json` and prints a "moved" line;
  a hand-edited legacy entry is left in place with a note instead.
- **codex** — merges Strata into Codex CLI's own `config.toml` and seeds
  `AGENTS.md` with a short memory-moves block — see
  [Using Strata with Codex CLI](#using-strata-with-codex-cli).

Run it again at any time — it skips everything that already exists and reports what it kept.
Every step is additive: your own `mcpServers`, `hooks`, skills, `AGENTS.md` content, and
`fleet.yaml` are never overwritten.

`.mcp.json` is not gitignored by register: in Claude Code's model it's
meant to be committable, shared team config, and a plain `strata register`'s
entry carries an empty `env` (binding comes from process env / auto-bind,
not a value baked into the file), so there is nothing project-specific or
secret in it — it is safe to commit as-is. The one exception is
`--bootstrap-venv`: that flag points `command` at an absolute,
machine-local `.strata/.venv/bin/strata-mcp` path, which is NOT portable
across machines/checkouts — if your team uses `--bootstrap-venv`, treat
`.mcp.json` as machine-local (don't commit that version) rather than shared.

### After registration

```bash
# The seeded fleet has one scope — open your harness straight away, no
# exports needed: an unset STRATA_AGENT_SCOPE auto-binds to the fleet's
# only scope.
claude
```

Growing the fleet past one scope turns binding into an explicit choice:

```bash
# Edit your fleet to match your team, then validate it
$EDITOR .strata/fleet.yaml
strata bootstrap

# Bind: same identity for every harness, delivered differently — see
# "Binding past one scope" in the Quick start above. For Claude Code, that's exports
# in the shell that opens it:
export STRATA_AGENT_SCOPE=g_root         # scope ID from your fleet.yaml
export STRATA_AGENT_SKILL=strata-worker  # optional — a skill is not required

# Open your harness — the MCP server validates the binding at startup
claude
```

The MCP server starts with `strata-mcp` (on your PATH from pipx). It reads
`.strata/config.toml` automatically — no `STRATA_DB_PATH` or `STRATA_FLEET_CONFIG`
env vars needed, and it applies pending migrations itself on first use — there
is nothing separate to start. If binding is ambiguous (2+ scopes and none
chosen) or wrong (scope unknown, skill not permitted), the server still
starts, but every memory tool returns an error that names the problem and the
scopes to choose from, until the session is bound with `strata_bind` or the
server is restarted with the right values.
If another process holds the store for longer than
`STRATA_MIGRATION_LOCK_TIMEOUT_S` (usually one upgrading it), the server
stays up without memory, and every memory tool answers with one line saying
why; restart `strata-mcp` once the other process is done.

Want to look at memory in a browser instead of (or alongside) working in
your harness? Run `strata start` — see [Console](#console). It's optional and
nothing else depends on it.

Something not working? Run `strata doctor` — it checks your project config,
DB, `fleet.yaml`, harness wiring (MCP entry, Stop hook, skills/config), agent
binding env vars, and that the `strata` on your `PATH` is the install that
registered the project, in one pass, entirely offline (no backend needs to be
running), and tells you exactly what to fix.

### `.strata/config.toml` vs `.strata-role`

Two per-project files, two independent jobs:

- **`.strata/config.toml`** — storage paths (DB, fleet YAML, summaries dir).
  Created by `strata register`. Machine-oriented; says **where memory lives**.
- **`.strata-role`** — an optional default `(scope, skill)` binding for
  `strata launch` (see below). Created by hand, committed to git; says
  **who you are by default**.

Neither implies the other: you can have storage configured with no default
role (`strata launch` prompts interactively), or a role file pointing at a
scope that resolves storage from `config.toml` as usual.

### Checking for skill updates

After `pipx upgrade strata-mem`, run:

```bash
strata register                # self-updates anything stale, in place
strata register --diff         # preview first: shows what would change, writes nothing
```

That's the whole story — no need to `unregister` first. Register self-updates
each managed artifact (skills, the freshness hook script, the AGENTS.md
block) in place when it's still exactly what a current or past `strata
register` wrote and was never hand-edited; anything you've customised is
left untouched and reported, never silently overwritten.

### Memory-freshness Stop-hook

Reading fleet memory and never writing back lets a scope's memory quietly go
stale. `strata register` wires a Claude Code `Stop` hook that closes that loop
at each turn end. It is engine-owned (shipped as package data, installed like
the skills) and strictly additive — your own `Stop` hooks are left untouched.

**How it works.** At every turn end the hook reads the session's mechanical
read/contribute counters (the `.strata/sessions/` state files — no judge, no
memory write). When a session has read fleet memory (from its first read) and recorded
nothing back — no `strata_contribute` call (any verdict) and no
`strata_session_closeout` — the *gate* opens, from the session's first read. What
happens then depends on the mode:

- **Strict (blocking) mode — the default.** The hook blocks the stop with an
  instruction naming both exits — contribute what you learned, or call
  `strata_session_closeout(reason)` if nothing is worth keeping — then lets the
  agent proceed. It blocks **at most twice per session**: a first reminder, and a
  blunter "last reminder" only if the agent made no strata tool call at all
  after the first. It never blocks a third time, so it cannot loop (that cap —
  kept in the session's state — is what guarantees it, not the harness's
  `stop_hook_active` flag, which a later turn resets). No evaluator is spawned.
  The setting is per project, `[freshness]
  strict` in `.strata/config.toml`, so every harness's hook reads the same
  answer (Codex's own `config.toml` is global to the machine, so it cannot hold a
  per-project switch). `strata register` writes `strict = true`; `strata
  register --no-strict` writes `false`, and a plain re-register never undoes that.
  `STRATA_FRESHNESS_STRICT=1`/`0` overrides the file. Each session's state records
  whether it ran strict, and `strata stats writeback` reports the write-back rate
  split by that, so any percentage states the enforcement behind it.

- **Background mode** — `strata register --no-strict`. The hook does **not**
  block your prompt. It spawns a detached, headless *evaluator* and returns
  immediately. The evaluator reads the session transcript tail and decides
  whether the session produced a memory-worthy outcome: if so it drafts a
  contribution and submits it through the **normal judged path** — the
  scope-manager gates admission exactly as it does for a contribution you write
  yourself; if not, it records a mechanical decline. Either outcome resets the
  session's counters, so you are nudged at most once per stale stretch, never
  per turn. The judge key may be exported or in a `.env` file: the hook, the
  evaluator and the rest of Strata read the `.env` in the working folder, or,
  inside a registered project, the project root's instead when the working
  folder has none and the environment sets no judge key, token or address
  (`ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and `ANTHROPIC_CUSTOM_HEADERS`
  count), and a variable set in the environment wins over the same one in the file.
  In background mode
  `strata doctor` says when no key is found, so the check can't start. The
  evaluator is best-effort: no `.strata` project, no session
  state, no API key, or any error all degrade to a silent no-op. It never writes
  memory without judgment — only the decline is mechanical.

At most one evaluator runs per session at a time (a lockfile beside the session
state, with a stale-lock TTL), and the gate is always checked before spawning.

**Session identity without any export.** Session state is keyed by
`STRATA_AGENT_SESSION_ID`. On the zero-export single-scope quickstart above,
nothing sets it — so the MCP server keys the session by the deterministic
fallback `sess_auto_<parent pid>` (its parent is the harness process), and the
hook finds the same session with no IPC: it tries its own parent pid and then
walks up its ancestors to the nearest one that has a session record. The walk is
needed because Claude Code runs the hook as `/bin/sh -c 'sh <script>'` and that
outer shell survives, so the hook's direct parent is the shell, not the `claude`
process the server hangs off (found live in M3; before it, the strict hook never
found a Claude Code session on this path). Codex runs the hook as a direct child
of the same `codex` process as its server, so the first step already matches
there. Empty string counts as unset here too (Codex's registered config ships a
literal empty `STRATA_AGENT_SESSION_ID`). An explicit `STRATA_AGENT_SESSION_ID`
skips all of this and is used as-is. (Reused pids are an edge case for any
pid-derived id; a new connection that finds a record from an earlier server pid
archives it and starts fresh.)

**`/mcp reconnect` keeps the session and its binding.** A reconnect restarts the MCP server
but not the harness. With the automatic session id, the server recognises the same harness
process (its pid and start time), keeps one session record (counting the reconnect), and
restores the scope and skill you confirmed with `strata_bind`, after checking them again
against the current `fleet.yaml` exactly as `strata_bind` would. If that scope was removed
or the skill is no longer permitted, the session comes up unbound and says why. A restored binding is announced once, as `binding_notice` on the first
`strata_read_perspective` (or `strata_bind`) reply: scope, skill and when you confirmed it. The saved
binding is `.strata/sessions/<id>.binding` (mode 0600; deleted after 30 days unused). An
explicit `STRATA_AGENT_SESSION_ID` turns this off (nothing saved, nothing restored, a new
connection starts a fresh session), and so does Windows, which has no readable process start
time.

**Windows: session-state counters are not cross-process locked.** The MCP server
and the detached evaluator both read-modify-write the same `.strata/sessions/`
state file. On POSIX each update takes an advisory `fcntl.flock` on a
per-session `<session_id>.json.lock` file, so concurrent updates serialize and
no increment is lost. Windows has no `fcntl`, and Strata deliberately does not
substitute `msvcrt.locking` (it locks byte ranges and cannot wait on another
process, so emulating an advisory lock means a spin-and-retry loop — a wrong
lock is worse than a documented absence of one) and pulls in no dependency for
it. On Windows the update therefore runs unlocked: writes stay atomic, so a file
is never torn or corrupted, but two simultaneous updates can lose one
increment. Nothing judged or memory-bearing rides on these counters — they are
the mechanical substrate for the read-time nudge and this hook — so the worst
case is one nudge firing a turn early or a turn late.

**Environment variables:**

| Variable | Effect |
|---|---|
| `STRATA_FRESHNESS_STRICT` | `1` forces strict (blocking) mode, `0` forces background mode. Unset defers to the project's `[freshness] strict` (default on). |
| `STRATA_SESSION_IDLE_WINDOW_SECONDS` | `86400` | How long a session with no recorded end may sit idle before `strata stats writeback` counts it as ended (a killed server never stamps its own end); `--idle-window` overrides it per run |
| `STRATA_EVALUATOR_MODEL` | Overrides the evaluator's drafting model (default `claude-haiku-4-5-20251001`). The scope-manager that *judges* the draft is unaffected. |

**Non-Claude-Code harnesses.** The hook is a documented contract, not magic —
this is the mechanism's honest limit. Any harness that can run a command at
turn end can reproduce it:

1. At each turn boundary, run `strata freshness-hook`, passing a JSON object on
   stdin with at least `transcript_path` (path to the session transcript) and
   `stop_hook_active` (whether the stop was already blocked once this turn).
2. Set the session's identity env vars (`STRATA_AGENT_SCOPE`, `STRATA_AGENT_SKILL`,
   `STRATA_AGENT_SESSION_ID`) the same way the MCP server sees them — the hook
   keys the session state by `STRATA_AGENT_SESSION_ID`. Leaving it unset relies
   on this harness spawning the hook the same direct-child way Claude Code does
   (see "Session identity without any export" above); set it explicitly if that
   assumption doesn't hold for your harness.
3. In background mode the command exits `0` and (when the gate is open) spawns the
   detached evaluator itself. In strict mode (the default) it prints a
   `{"decision":"block","reason":"…"}` JSON object on stdout that your harness
   must feed back to the agent and honour as a one-time block.

Harnesses that cannot run a turn-end command get none of this automatically —
the substrate (the read/contribute counters, `strata_session_stats`, the
read-time nudge) still works, but the turn-boundary evaluator does not fire
without a hook to trigger it.

### Read signaling (issue #234)

A session that read a scope's perspective can learn — mechanically, never
judged, nothing stored as memory — that the scope has since changed.

**How it works.** Every strata-tool result carries `perspective_stale: [scope
ids]` when a scope this session previously read has moved since — appended
only when the list is non-empty, so an up-to-date session's results are
unchanged. A session's own accepted contribution to a scope may catch its own
read receipt for that scope back up (the self-trigger): it does, UNLESS
something else had already changed that scope first, in which case the
session is correctly still told it's stale — there is foreign change it
hasn't seen. The Memory-freshness Stop hook above gains a matching read-side
clause: strict mode blocks on it (sharing that hook's existing two-block
budget with the write-side reminder, write-side counted first), default mode
only notifies (never blocks); either way it says so **at most once** per
session.

**Limits:**

- The notice window is **between tool calls and turns** — it narrows, it
  never closes. A session that calls no strata tool again, and whose turn
  never ends (or ends with no Stop hook installed), is never told.
- **Cross-scope facts arrive only through a composed edge.** A scope moving
  is only ever noticed for a scope this session itself read directly — never
  inferred for a scope only reachable through another scope's own ancestor
  chain or publication.
- A change this engine version cannot express as a watermark component (none
  known at the time of writing) would go unnoticed; the watermark covers
  every ADR 0014 input change plus every publication-affecting act.

### No Python 3.11+ globally? Use `--bootstrap-venv`

If `pipx` can't find Python 3.11+ (locked-down corporate environment), use:

```bash
strata register --bootstrap-venv
```

This creates `.strata/.venv/` with strata installed, and updates `.mcp.json`
to point at the absolute venv path. The `.strata/.venv/` directory is gitignored
automatically. Note: this downloads ~100MB of Python deps.

### Using Strata with Codex CLI

```bash
strata register --harness codex
```

Plain `strata register` already wires Codex when it detects it on the
machine (see [What `strata register` does](#what-strata-register-does)); use
`--harness codex` to wire Codex specifically, regardless of what else is
detected — for example on a machine that also has Claude Code installed but
you only want the Codex wiring right now.

The Codex wiring does the same per-project setup as plain `strata register`
(`.strata/`, `fleet.yaml`, `.gitignore`), but instead of (or in addition to,
when both harnesses are resolved) wiring `.mcp.json` it merges
Strata's config into the **OpenAI Codex CLI**'s own config file —
`$CODEX_HOME/config.toml`, which defaults to `~/.codex/config.toml`. That is a
user-level file, not a per-project one, matching how Codex's own `codex mcp
add` manages it. Like `strata register` for Claude Code, the merge is
strictly additive and idempotent: your existing `config.toml` — comments,
other `mcp_servers` entries, everything — is left untouched, and re-running
`strata register --harness codex` is a no-op.

It also seeds the project's `AGENTS.md` with a short, marker-fenced block —
Codex has no skills mechanism equivalent to `.claude/skills/`, so this is
where the same read-before-working / contribute-back / judged-verdict
guidance lives for Codex sessions. A fresh `AGENTS.md` is created if none
exists; an existing one keeps its own content byte-identical, with the
Strata block appended. `strata unregister --harness codex` removes only that
block, and only when it still byte-matches what the current or a past
release of register wrote — content you added elsewhere in the file, or
genuine edits inside the block itself, are reported and left in place.

**What this gives you, and how confident to be in each part:**

- **MCP config — verified, including a live read from inside Codex; the
  contribute → judged-verdict half is not yet run there.** Codex CLI's
  support for `[mcp_servers.<name>]` in `config.toml` is verified hands-on
  against codex-cli 0.149.0 (`codex mcp add` round-trips byte-for-byte, and
  `strata register --harness codex` writes exactly that shape) and again on
  0.153.4, where a real Codex session launched `strata-mcp` and called
  `strata_read_perspective` (checklist item 1 below). A contribution with a
  judge verdict from inside Codex needs a judge key and was not run.

  Two things to know before you rely on this:

  **Codex does not interpolate `${VAR}`-style values inside `config.toml`** —
  env values are literal TOML strings, not shell-expanded. So register ships
  the merged block with empty placeholders:

  ```toml
  [mcp_servers.strata.env]
  STRATA_AGENT_SCOPE = ""
  STRATA_AGENT_SKILL = ""
  STRATA_AGENT_SESSION_ID = ""
  ```

  On a fresh, single-scope fleet these empty placeholders are fine as-is —
  an empty `STRATA_AGENT_SCOPE` auto-binds to the fleet's only scope (and
  its `default_skill`, if it has one), the same way an unset shell env var
  does for Claude Code. `STRATA_AGENT_SESSION_ID` stays blank either way
  (see the sharpest-edge note below).

  Once the fleet grows past one scope, fill these in with real values
  before running `codex` (or edit them per
  project/session — this file is user-level, so if you work across multiple
  Strata projects with Codex you'll want to keep them current, or maintain a
  `<repo>/.codex/config.toml` override — Codex's docs list that as a read
  location for trusted projects, though `strata register --harness codex`
  itself only writes the global file today). **Leave
  `STRATA_AGENT_SESSION_ID` blank.** Verified against codex-cli 0.153.4:
  Codex starts one `strata-mcp` per Codex session, as a direct child of that
  session's `codex` process, so two Codex terminals never share a parent pid.
  With the id blank, `strata-mcp` and the freshness hook each derive
  `sess_auto_<parent pid>` and land on the same id (see the checklist below),
  one id per session. Do not export a value for it: Codex hands `strata-mcp`
  only the literal `env` table from `config.toml` (it does not inherit your
  shell — item 2 below), but hands the Stop hook your shell's environment, so
  an exported id would reach the hook and not the server and split one
  session into two. The server also records which harness a session ran in
  (`harness` in its session state: `codex`, `claude-code`, or `unknown`),
  read from the MCP client's own handshake (`clientInfo.name`), so
  write-back can be counted per harness.

- **Turn-boundary freshness hook — verified to fire in the interactive
  `codex` TUI once you trust it; `codex exec` skips it.** Register merges a
  `[[hooks.Stop]]` block that runs `strata freshness-hook` at the end of each
  turn, following the contract documented above under "Non-Claude-Code
  harnesses". Codex will not run a hook until it is trusted: on first launch
  after register the TUI shows "Hooks need review" — choose **Trust all and
  continue** (or review them first). Until then, and always under `codex
  exec` (no prompt to answer; `--dangerously-bypass-hook-trust` exists but
  skips the review), the hook does not run and the turn-boundary nudge is
  absent. Once trusted, verified on codex-cli 0.153.4: the hook fires at the
  end of a turn with stdin JSON carrying `session_id`, `transcript_path`,
  `stop_hook_active`, `last_assistant_message` and `cwd`, it is a direct
  child of the same `codex` process as that session's `strata-mcp`, and it
  inherits the shell that launched `codex`.

  `strata unregister --harness codex` reverses this wiring the same way
  `strata unregister` reverses the Claude Code wiring — only when the
  `[mcp_servers.strata]` table and the hooks.Stop block still byte-match what
  the current or a past release of register wrote; a genuinely edited block
  is reported and left in place. Removing the `[mcp_servers.strata]` table
  also sweeps up any `[mcp_servers.strata.*]` subtables Codex itself appends
  during a live session (per-tool approval state) — left behind, those
  orphan the entry and Codex fails to start.

```toml
# what strata register --harness codex merges into config.toml
[mcp_servers.strata]
command = "strata-mcp"

[mcp_servers.strata.env]
STRATA_AGENT_SCOPE = ""
STRATA_AGENT_SKILL = ""
STRATA_AGENT_SESSION_ID = ""

[[hooks.Stop]]
[[hooks.Stop.hooks]]
type = "command"
command = "strata freshness-hook"
timeout = 30
```

**Live-verification checklist.** Run on codex-cli 0.153.4 (2026-09-19) in a
scratch project with a temporary `CODEX_HOME`, two concurrent sessions, with
probe wrappers around `strata-mcp` and the hook logging pid, parent pid and
environment. Results:

1. **MCP end-to-end (read).** Verified: `strata_read_perspective` returned
   real scope memory from inside Codex. In `codex exec` (approval policy
   `never`) an MCP tool call is refused with "MCP tool call requires
   approval" unless the server table sets `default_tools_approval_mode =
   "approve"`; the interactive TUI asks instead. The contribute → judged
   verdict half needs a judge key and was not run here.
2. **Env overlay vs. replace.** Verified: replace. With `CANARY=canary-value`
   exported in the launching shell, `strata-mcp` saw the config's literal
   `STRATA_AGENT_SESSION_ID=""` and no `CANARY` — Codex passes the MCP server
   only its `env` table (plus what Codex itself adds). Literal values in
   `config.toml` are therefore correct and sufficient; an exported variable
   never reaches `strata-mcp`.
3. **Stop hook fires — and Codex honors its block.** Verified in the TUI after
   trusting the hook (see above); not fired under `codex exec` without trust.
   It fired on consecutive stops within one session, and Codex showed "Blocked
   by hook" for both strict reminders (the hook blocks at most twice per session
   — see [Memory-freshness Stop-hook](#memory-freshness-stop-hook)). Whether the
   model then acts on a reminder varies: in the runs made, most sessions closed
   out after the first, one ignored both.
4. **Env inheritance in the hook.** Verified: the hook inherits the shell
   that launched `codex` (`CANARY` present) and does **not** get the
   `config.toml` `env` table (`STRATA_AGENT_SESSION_ID` absent). So an
   exported `STRATA_AGENT_SESSION_ID` reaches the hook but not the server.
5. **One session id per session, shared by server and hook.** Verified, in
   both `codex exec` and the TUI, two sessions running concurrently: each
   session has its own `codex` process; its `strata-mcp` and its hook have
   that process as parent pid; the two sessions differ. Every session state
   is keyed `sess_auto_<codex pid>` and carries `harness: codex`. One
   `strata-mcp` per session, alive for the session and gone when it ends.

Not verified: a second Codex session sharing a `codex` process (Codex also
has a shared local app-server daemon behind `codex agents` — sessions started
through it were not exercised); pid reuse across long gaps (the existing
caveat on `sess_auto_<pid>` ids).

### Using Strata with OpenCode

```bash
strata register --harness opencode
```

OpenCode is wired only when named with `--harness opencode`. When plain `strata
register` finds it installed (the `opencode` binary on `PATH`, or
`~/.config/opencode` or `~/.local/share/opencode`), it prints `OpenCode found on
this machine — not wired; add it with: strata register --harness opencode` and
writes nothing for it. What was checked, against OpenCode 2.6.7 (`@opencode/cli`),
and how:

| What | What OpenCode does | How it was checked |
| --- | --- | --- |
| MCP config | The project's servers live in `opencode.json` at the project root, under `mcp.servers.<name>` as `{"type": "local", "command": [...]}`; `opencode.jsonc` is read too | `opencode mcp add` in a scratch project wrote that file and shape; `opencode mcp list` connected a scratch server from it |
| Instructions | Reads the project's `AGENTS.md` (and `CLAUDE.md` only when configured to) | OpenCode's instruction discovery in the installed package |
| Client name | `clientInfo.name` is `opencode` (version `2.6.7`) | the `initialize` request a scratch MCP server received |
| Session id | Every `tools/call` carries `_meta["ai.opencode/sessionID"]` | OpenCode's MCP client in the installed package |
| Session end | Each run ends with one event: `session.execution.succeeded`, `session.execution.interrupted` or `session.execution.failed`; a project plugin in `.opencode/plugins/<name>/` can subscribe to them | the plugin loader and event types in the installed package; a scratch plugin in a scratch project was loaded |

`register --harness opencode` then does three things in the project, each strictly
additive and idempotent:

- merges `mcp.servers.strata = {"type": "local", "command": ["strata-mcp"]}` into
  `opencode.json` (creating it when there is none). Other keys and servers stay. An
  `opencode.json` with comments or trailing commas, which OpenCode accepts, is not
  rewritten: register says so, exits 1, and leaves the file as it was;
- copies the write-back plugin into `.opencode/plugins/strata/` (`index.js`,
  `package.json`);
- adds the same `AGENTS.md` block Codex gets.

**Session id.** OpenCode runs one MCP server for every session in a directory: the
server's parent is OpenCode's background service, so the parent-process id that
names a Claude Code or Codex session would merge every OpenCode session into one.
For a client that says it is OpenCode, Strata takes each tool call's session from
`_meta["ai.opencode/sessionID"]` (a plain id; anything else is ignored), and records
each session's connect on its first tool call. An explicit `STRATA_AGENT_SESSION_ID`
still wins, as it does everywhere. The binding (scope and skill) belongs to the
server process, so every OpenCode session in that directory shares it.

**Sessions that share one server have one scope.** This holds for any app whose
sessions share a Strata server; OpenCode, with one server per folder, is the case
today: one scope per folder at a time. When one session sets or switches the scope
(or skill) with `strata_bind`, a first bind of an unbound server included, every
other session on that server is stopped on its next strata tool call: the answer
says the scope changed, names the old one (`none` if there was none) and the new
one, and nothing is read or written for that call. A session that had already
called goes on once it confirms with `strata_bind(scope_id=<the new scope>)`, or
binds itself, which stops the others in turn. A session whose first call comes
after the bind is told once and goes on with its next call. A binding that comes
from the launch config or environment stops nobody. A call with no usable session
id is stopped until such a call confirms; all of them count as one session. After
an MCP reconnect while any session still owed a confirmation, every session has to
confirm, the one that switched too, also under `strata launch`. Strata
knows that sessions share a server from the session ids on their calls, so a server
whose calls name none (Claude Code and Codex, which run one per session) stops
nobody.

**Write-back reminder.** OpenCode has no Stop hook. The plugin waits for
`session.execution.succeeded` and asks `strata freshness-hook` (the engine behind the
Claude Code and Codex Stop hook) about that session. In strict mode (the default),
when the session read fleet memory and wrote nothing back, the reminder goes back
into the session as a synthetic message, which starts the agent again: at most two
per session, the second only if the agent made no strata call after the first, as
with Claude Code. A run that ends `interrupted` (the user stopped it) or `failed`
gets nothing. In background mode (`--no-strict`) the plugin does nothing: the
background evaluator needs a transcript, and OpenCode does not hand one over. This
works in the OpenCode TUI and under `strata launch --harness opencode`; a one-shot
`opencode run` ends before the reminder (see Known limits).

**Binding past one scope.** OpenCode's background service keeps the environment of
whichever `opencode` started it, and so does the MCP server it starts, so an exported
`STRATA_AGENT_SCOPE` reaches it only if that `opencode` started the service. `strata
launch --harness opencode` runs `opencode --standalone` instead: a private server,
started with your environment, so the binding reaches its MCP server. A project whose
only wired app is OpenCode launches it without the flag.

`strata doctor` adds three checks for a project wired for OpenCode: the
`opencode.json` entry, the plugin (matches the shipped version) and the `AGENTS.md`
block.
`strata unregister --harness opencode` removes the entry (and `opencode.json` when
nothing else is left in it), the plugin and the `AGENTS.md` block, each only while
it is what register wrote; the `AGENTS.md` block stays while Codex is still wired.
Register and unregister rewrite `opencode.json` with two-space indentation: every key
and value is kept, in order, and only the spacing can change. A `.gitignore` or
`AGENTS.md` that register created is left in place, empty, when unregister removes
its block.

Known limits:

- **No reminder in a one-shot `opencode run`.** `opencode run` exits as soon as the
  run succeeds, before the plugin's reminder comes back: with `--standalone` it never
  arrives, and against a background service it arrives after the command has
  returned. Use `strata launch --harness opencode` or the OpenCode TUI when the
  agent should be reminded to write back.
- **No reminder outside strict mode.** With `strata register --no-strict` the plugin
  does nothing: the background evaluator drafts from a transcript, and OpenCode does
  not hand one over. Only the read-time nudge remains.
- **No read-side trigger.** Claude Code gets a SessionStart hook that has the agent
  read its perspective at the start; OpenCode gets nothing like it. It relies on the
  `AGENTS.md` block telling the agent to read first.
- **Any session can finish an announced switch.** When a session announces a switch
  of scope and the switch waits for `strata_bind(..., confirm=True)`, another session
  on the same server can give that confirmation within the five minutes, not only the
  one that announced it.
- **Doctor on an OpenCode-only project.** `strata doctor` still runs its Claude Code
  checks there, and they fail. Each failed one is named `... (Claude Code)` and says
  it is about Claude Code only, so the OpenCode checks are the ones to read.

Verified live with OpenCode 2.6.7 and a real model: a lesson written in OpenCode was
acted on in Claude Code, and one written in Claude Code was acted on in OpenCode; the
reminder fired once in the TUI and on the background service, with no loop.

### Using Strata with Antigravity CLI (`agy`)

```bash
strata register --harness agy
```

Antigravity CLI (`agy`) is wired only when named with `--harness agy`. When plain
`strata register` finds it installed (the `agy` binary on `PATH`, or
`~/.gemini/antigravity-cli`), it prints `Antigravity CLI found on this machine —
not wired; add it with: strata register --harness agy` and writes nothing for it.
What was checked, against Antigravity CLI 1.6.4 (`agy`) and the public docs on
`antigravity.google/docs`, and how:

| What | What Antigravity CLI does | How it was checked |
| --- | --- | --- |
| Settings & MCP config | CLI settings live in `~/.gemini/antigravity-cli/settings.json`; MCP servers load from global `~/.gemini/config/mcp_config.json` (`agy mcp add`) and workspace `<project>/.agents/mcp_config.json` under `mcpServers.<name>` as `{"command": "..."}` | `https://antigravity.google/docs/cli/reference.md`, `https://antigravity.google/docs/mcp.md`, `agy mcp add` in a temp `HOME`, and live launch of a scratch stdio server from `.agents/mcp_config.json` |
| Instructions | Reads `<project>/AGENTS.md` (and `GEMINI.md`), always active with no frontmatter | `https://antigravity.google/docs/rules.md` |
| Client name | `clientInfo.name` is `antigravity-client` (version `v1.0.0`) | the `initialize` request a scratch MCP server received from `agy` 1.6.4 |
| Env & process model | Spawns the stdio MCP server directly (`ppid=<agy pid>`) with `cwd=<project>`, inheriting `STRATA_AGENT_SCOPE` / `STRATA_AGENT_SKILL`; hooks run via `sh` with grandparent PID `<agy pid>` (matching `hook-parent`). `--no-server` forces an embedded local server even if `sharedServer` is enabled | `agy --help`, `https://antigravity.google/docs/cli/reference.md`, and live process-tree / env capture on `agy` 1.6.4 |
| Session end | Native `Stop` hook in `<project>/.agents/hooks.json` (`https://antigravity.google/docs/hooks.md`). Stdin carries `terminationReason` (`"NO_TOOL_CALL"` for normal turn end vs `"USER_CANCELED"`, `"ERROR"`, `"MAX_INVOCATIONS"`, etc.), `fullyIdle`, `continuationActive`, `conversationId`, `rootConversationId`, `transcriptPath`; stdout is strict protojson (`{"decision": "continue", "reason": "..."}` or `{}`) | `https://antigravity.google/docs/hooks.md` and live `Stop`-hook capture on `agy` 1.6.4 |

`register --harness agy` does three things in the project, each strictly additive
and idempotent, without touching `~/.gemini/*`:

- merges `mcpServers.strata = {"command": "strata-mcp"}` into
  `.agents/mcp_config.json` (creating it when there is none). Other keys and
  servers stay;
- merges `strata-freshness` into `.agents/hooks.json` running
  `strata freshness-hook --agy` on `Stop`. Other hooks stay;
- adds the same `AGENTS.md` block Codex and OpenCode get.

**Write-back reminder.** `strata freshness-hook --agy` wraps `strata freshness-hook`
for Antigravity's `Stop` contract. It reminds only on a finished top-level turn
(`terminationReason == "NO_TOOL_CALL"`, `fullyIdle` not `false`, `rootConversationId ==
conversationId`) when `continuationActive` is `false` (so our own `"continue"` cannot
loop). Interrupted runs (`USER_CANCELED`) and errors get `{}` and never restart.
In strict mode (the default), a `block` from `freshness-hook` maps to
`{"decision": "continue", "reason": "..."}`, capped at 2 reminders per session;
everything else — including malformed stdin — outputs `{}` and exits `0`.

**Binding past one scope.** `strata launch --harness agy` runs `agy --no-server`
with `STRATA_AGENT_SCOPE`, `STRATA_AGENT_SKILL` and `STRATA_AGENT_SESSION_ID` in
its environment, so the binding reaches the MCP server even if the user enabled
`sharedServer` in `~/.gemini/antigravity-cli/settings.json`. A project whose only
wired app is `agy` launches it without `--harness`.

**Session counting.** `agy`'s MCP `initialize` sends `clientInfo.name = "antigravity-client"`,
so Strata records its sessions under `agy` (not `unknown`) in `strata stats writeback`.

`strata doctor` adds three checks for a project wired for `agy`: the
`.agents/mcp_config.json` entry, the `.agents/hooks.json` `strata-freshness` Stop
hook (matching the shipped entry), and the `AGENTS.md` block.
`strata unregister --harness agy` removes only what Strata added, leaving other
keys/servers/hooks untouched, preserving any pre-existing empty-object file the
user already had before register, and keeping the `AGENTS.md` block while Codex
or OpenCode is still wired.

Known limits:

- **No read-side trigger.** Claude Code gets a `SessionStart` hook that tells the
  agent to read its perspective at startup; `agy` relies on the `AGENTS.md` block.
- **Stale-memory notice in default mode.** In the default mode the stale-memory
  notice is not shown in Antigravity CLI (Antigravity's `Stop` hook only accepts
  `{"decision": "continue", "reason": "..."}` or `{}`, so the non-blocking
  `systemMessage` maps to `{}`).
- **Workspace trust.** Interactive `agy` sessions prompt to trust a workspace before
  running repository `.agents/mcp_config.json` and `.agents/hooks.json`.
- **Doctor on an `agy`-only project.** `strata doctor` still runs its Claude Code
  checks there, and they fail. Each failed one is named `... (Claude Code)` and says
  it is about Claude Code only, so the Antigravity CLI checks are the ones to read.

Not verified: a live session round trip against real models (a lesson written in
`agy` and read/acted on in Claude Code, and back).

### Using Strata with Hermes Agent (the `strata` memory provider)

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) profile can be an agent on a Strata
scope, next to a Claude Code session. The provider is a Hermes *directory plugin* named `strata`
that lives in this repository (`integrations/hermes/plugin/strata`). It is not a Python package: it
is not on PyPI and is not part of the `strata-mem` package, and nothing is installed into Hermes's
own Python environment.

**What was tested (2026-11-28, with engine 1.22.0).** Hermes Agent v0.23.3 (`caafe538`) installed with Hermes's official
installer (a standard install: all extras, so Hermes's own `mcp` is 2.3.0), on Linux/WSL2, with
*named* profiles and an existing Strata project (a new user runs `strata register` first, below). A
Claude Code session and a Hermes profile shared one scope: each admitted contribution was visible
to the other harness verbatim, with its provenance. The plugin took 1 command to install, or 2 with
lazy installs off. Two things differed from what you will run: the test installed the plugin from a
`file://` clone of this same tree rather than the GitHub address below, and, because 1.22.0 was not
yet published, Hermes's package manager took the identical 1.22.0 wheel from a local index instead of
PyPI. The GitHub address form was checked separately, at a pinned commit (plugin install only); the
plain command, which installs from the repository's default branch, is checked after the merge, and
the first use with the engine from PyPI after publishing. Other Hermes versions, the default
profile, other operating systems, Windows, and service installs of the gateway were not tested, and
nothing is claimed for them.

**Install: one command.**

1. Register a Strata project (`strata register`, in a folder that is not the Strata repository)
   whose fleet has the scope you want the profile to act as, and set the project's judge key as in
   [step 4](#4-set-your-judge-api-key).
2. Install the plugin into the profile:

   ```
   hermes -p <profile> plugins install https://github.com/oren198/Strata#integrations/hermes/plugin/strata
   ```

   (This installs from the repository's default branch.)

   Hermes asks for the scope
   (`STRATA_AGENT_SCOPE`), the project folder (`STRATA_PROJECT_DIR`), an optional skill and an
   optional judge key, saves the answers in the profile's own `.env`, and asks "Use 'strata' as the
   memory provider now?". Answer `y`.

That is all. The Strata engine (`strata-mem` 1.25.1, pinned exactly) is downloaded from PyPI the
first time the profile starts a chat, by Hermes's own package manager into a side environment under
the profile's Hermes home, so it never meets Hermes's own `mcp`. The first chat is slower for that
reason: in the test it took 35 s with the engine download included (the Hermes installer itself took
248 s).

**If your Hermes has lazy installs off** (`security.allow_lazy_installs: false`), the provider says
so in `hermes -p <profile> memory status` ("engine: not installed ... run `hermes memory setup
strata`"), and one more command installs the engine and activates the provider:

```
hermes -p <profile> memory setup strata
```

Check either way with `hermes -p <profile> memory status`: it shows `Provider: strata` and an
available status.

**What it does on your machine.**

- It starts one subprocess, the Strata engine (`strata-mcp`), when a chat starts and stops it when
  the chat ends. The engine keeps its store in the Strata project folder you chose.
- The engine sends each contribution to the judge provider your Strata project is configured for;
  the first chat also downloads `strata-mem` through Hermes's package manager. The plugin makes no
  other network calls and sends no telemetry.
- The judge key is either in the Strata project's `.env` (only the engine reads it) or, if you
  gave one at install, in the profile's `.env` (read through Hermes's secret scope and passed only
  into the engine process). The plugin never reads a `.env` file itself.

**Durability and isolation.** After `hermes pm repair` (which rebuilds Hermes's own environment) the
same engine was still found and the provider was still available. For `hermes update` only Hermes's
own guarantee is quoted: "`HERMES_HOME/plugins/` survives `hermes update` ... the updater only
rebuilds the venv and the checkout, never the home directory" (Hermes developer guide, plugins); a
`hermes update` was not run in the test. With `plugins.isolation: host` the provider worked in the
test run (a chat read the other harness's item); that is reported, not a guarantee.

**Limits:**

- **No turn-end write-back nudge.** In Claude Code, Strata can stop a session that has read memory
  and written nothing and ask it to contribute. None occurred in Hermes. A Hermes agent contributes
  when it chooses to.
- **Chats served through one gateway are one Strata session.** Two chats on one Hermes gateway
  were recorded under the same Strata session id (measured 2026-11-27).
- Anything the test did not measure (for example long sessions, several profiles on one scope, or
  the write-back counters) is not claimed.

More detail, including the error codes the provider returns, is in
[`integrations/hermes/plugin/strata/README.md`](integrations/hermes/plugin/strata/README.md).

### Undoing it: `strata unregister`

`strata unregister` reverses register's wiring. Like register, it is strictly
conservative — it removes each artifact **only when it still matches what the
current, or a past, release of register wrote**, and reports (leaving in
place) anything you have genuinely edited since:

```bash
strata unregister               # remove the wiring; keep your .strata/ memory
strata unregister --dry-run     # preview every action, write nothing
strata unregister --purge-data  # also delete .strata/ (fleet.yaml, DB, summaries)
```

By default it reverses **every harness that is actually wired in this
project** — determined by checking for register's markers in each harness's
files, not by what's installed on the machine (that asymmetry with
register's "wire everything detected" default is deliberate: a plain
`unregister` should never touch a harness this project never registered).
For Codex specifically, `$CODEX_HOME/config.toml` is a machine-level file
shared by every project on the box, so its markers alone aren't proof this
project registered Codex — "wired" for Codex additionally requires this
project's `AGENTS.md` to carry the Strata marker block register seeds. A
machine with a stale/foreign Codex config but no such block in this
project's `AGENTS.md` is left untouched by a plain `unregister`; pass
`--harness codex` explicitly to clean it up anyway.
Pass `--harness claude-code` or `--harness codex` (repeatable) to narrow to
specific harnesses instead. A harness named explicitly that turns out not to
be wired still runs its normal per-artifact checks — each step reports
"nothing to do" and the run exits 0, so `--harness codex` is always safe to
run even against a project that never wired Codex.

What it does, step by step:

1. Removes the managed `# Strata` block from `.gitignore`, leaving every other
   line byte-for-byte unchanged. An edited block is reported and left.
2. Removes the `mcpServers.strata` entry from `.mcp.json`, preserving all
   your other keys (deleting the file only if register's entry was its only
   content). If you customised the entry, it is left in place and reported.
   A legacy `mcpServers.strata` entry left over in `.claude/settings.json`
   from a pre-fix `strata register` is cleaned up the same way.
3. Removes each of the `strata`, `strata-worker`, and `strata-inspect` skills
   **only if byte-identical to the shipped version**. A modified or
   older-version skill is left alone and reported.
4. Removes the freshness `Stop`-hook — both the `hooks.Stop` entry from
   `.claude/settings.json` (only when it byte-matches what register wrote; your
   own `Stop` hooks are preserved) and the `.claude/hooks/strata-stop-hook`
   script (only when byte-identical to the shipped version).
5. Leaves your `.strata/` workspace untouched — that is memory, not wiring.
   Pass `--purge-data` to remove it too (`--dry-run --purge-data` previews the
   purge without deleting).

For the Codex harness (resolved by default when Codex is wired, or via
`--harness codex`), steps 2–4 above are replaced by the reverse of the Codex
wiring: the `[mcp_servers.strata]` table and the freshness `hooks.Stop` block
are removed from `$CODEX_HOME/config.toml` only when each still byte-matches
what register wrote, and the marker-fenced Strata block is removed from the
project's `AGENTS.md`, again only when unedited; `.mcp.json` is
untouched. Steps 1 and 5 are unchanged. When both harnesses are resolved
(the default on a machine with both wired), both sets of steps run, one
after the other.

**Exit code:** `0` on success, including when there is nothing to do (running
it on an unregistered project is a safe no-op). It exits `1` when something you
asked to remove was left in place because it had been edited — so scripts can
detect the partial case.

---

## More commands

<!-- description: Commands to inspect memory, check the judge, change the fleet and launch a session. -->

**`strata-cli`** is the same command as `strata`, installed alongside it. Use it when `strata` clashes with another tool on your PATH (the name is shared by other programs).

### Inspect memory from the terminal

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

### Skills (`strata skills`)

`strata skills show <name>` prints `.claude/skills/<name>/SKILL.md`. `strata skills edit <name>
--from-file F --reason R` replaces it; with `--new` it makes a new skill (lower-case letters,
digits and hyphens). Neither does the other's job, and a save that changes nothing is refused.
The Fleet page does the same, with a before and after. Both are the operator's only.

The old text is first copied to `.strata/backups/skills/<name>/`; with no backup nothing is
saved. A file that changed since the preview is refused, as are one over 200 KB, one whose header
cannot be read, and a link out of the skills folder. A save that cannot be recorded is answered
as saved, not recorded. Agents already running may keep the old text until they restart.

### Health over time (`strata health`)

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

### Advanced subcommands

```bash
strata doctor                                    # diagnose config/DB/fleet/wiring/binding, offline
strata judge-check                               # measure the configured judge against the frozen set
strata migrate                                  # apply pending SQLite migrations only
strata bootstrap --config path/to/fleet.yaml    # validate a fleet YAML (no DB writes)
strata start --reload                           # uvicorn auto-reload (dev mode)
strata start --port 8001                        # serve on a different port
```

### `strata judge-check`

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

### Fleet structure changes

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

### Publications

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
    [The HTTP API](#the-http-api)).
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
([Environment variables](#environment-variables)). An item that would take it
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

### `strata launch` — frictionless CC session binding (ADR 0003)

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

#### Which harness `strata launch` starts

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

`claude-code` continues through the flow described above, and so do
`opencode`, which starts `opencode --standalone` (see
[Using Strata with OpenCode](#using-strata-with-opencode)), and `agy`, which
starts `agy --no-server` (see
[Using Strata with Antigravity CLI (`agy`)](#using-strata-with-antigravity-cli-agy)). `strata launch` does
not launch `codex`: Codex hands its MCP server only the `[mcp_servers.strata.env]`
table from its own config, never your shell's environment (see
[Using Strata with Codex CLI](#using-strata-with-codex-cli)), so there is nothing
for launch to export. `strata launch --harness codex` — or a project whose
default/only-wired harness resolves to codex — exits `1` with:

> Codex launch is not wired yet: Codex hands its MCP server only the
> `[mcp_servers.strata.env]` table from its own config, not your shell's
> environment, so there is nothing for `strata launch` to export (see README,
> 'Using Strata with Codex CLI'). Start codex directly; its identity comes from
> that table.

#### `strata set-default-harness` — record which harness launch starts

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

#### `.strata-role` — per-project default binding

Place a `.strata-role` file at the root of a project repo so that
`strata launch` (with no positional argument) binds automatically:

```toml
scope = "g_arch"
skill = "code-writer"   # optional; resolved from fleet.yaml if omitted
```

The file is committed to git alongside the project. When you open the repo and
run `strata launch`, Strata finds the file, validates the scope, and launches
`claude` already bound — no manual `export` step needed.

#### Platform notes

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

### Upgrading from V1.1 to V1.2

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

### Strata Console UI

Open <http://127.0.0.1:8000/> while the backend is running: the [Console](#console) below. Automatic
memory writes (accept/decline) still flow only through `strata.contribute`. Every write from the
Console is an operator's act in person. To point the UI at a non-default
backend, edit the `<meta name="strata-api-base" content="...">` tag in
`src/strata/_ui/index.html`.

---

## Console

<!-- description: The optional web view of the memory, who can reach it, and the HTTP API. -->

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
([which `.env` is read](#environment-variables)) (the older
`ANTHROPIC_API_KEY` / `STRATA_ANTHROPIC_API_KEY` names still work too — see
[Environment variables](#environment-variables)); no restart needed beyond
running `strata start` again.

...then open <http://127.0.0.1:8000/> in a browser. By default the
Console is local-only — it talks to the backend `strata start` just launched on your
own machine, nothing external. [Who can reach the Console](#who-can-reach-the-console)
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

### Who can reach the Console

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

### The HTTP API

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

**Who changes a scope's directives.** Only a session bound to a scope can create, replace or retire that scope's directives; the engine enforces this after judgment. A contribution from any other position, such as a child writing upward, is admitted as an attributed proposal ("X (scope) proposes: … — directive <id> stands"). A session bound to that scope can adopt it with its own contribution (`adopted_from`). Every same-scope directive change carries an engine-written line in the record naming the session and the changes, so the record's account of who changed a rule never rests on the judge's wording. Recorded notes also open with the actual decision and ops ("[accept_as_context; no ops] …"). Both are stripped from what later judges read. A child's own directive may tighten an inherited one, never change it: after judgment the engine compares an admitted directive from a session bound to that scope against each inherited directive (ancestor and operator) on the same subject, and since v1.18 one that loosens it, exempts from it, softens it or calls it outdated is **declined**, with a reason that names the inherited rule and the scope that owns it (an exception is that scope's to make). Since v1.18.1 a name that only qualifies the subject of several inherited rules (a product, team or site, as in "… of ledger-svc") does not make two rules the same subject, so a fleet whose rules all name the same product no longer has a legitimate tightening declined by an unrelated rule. Stated limit: a name that LEADS even one inherited rule ("ledger-svc rollouts require two reviewer sign-offs" next to "Customer records stored in ledger-svc …") is part of that rule's subject again, so the relief does not apply and the check declines as before (it fails closed, no exception gets through); and with a single inherited rule a shared name in a qualifier still counts as the same subject. Rate bounds ("at most N per day", "no more than N times a week", "at least N times a day") and count floors ("requires N approvals") are read in the right direction since v1.18.1. When the engine's own comparison sees nothing but the judge reads the directive as an exception, the text is held as context instead ("the engine could not confirm a conflict. Context never binds"), so a misread legitimate rule isn't thrown away and a judge-only exception still can't become a rule. A tightening is kept as a directive: on the default judge the four tightening rows were kept 32 of 32 times, against 5 of 32 before v1.18. Measured on the v1.18.0 baseline with `qwen/qwen3-235b-a22b-2507` pinned to Nebius, 3 reps: 48 of 48 on a held-out drift set labelled blind, every rep, with no legitimate rule declined; 46 to 47 of 48 on the original drift set ([evidence](docs/evidence/v1.18-judge-baseline.md)). Stated limit: a reworded exception that shares no words with the inherited rule can be admitted when the judge calls it a refinement (seen in 2 of 3 runs on one test item). Stated limit, the size of the judge-dependence: the engine checks the judge's answer, but for an exception worded with no relaxation word and no value it recognises, a wrong answer is not caught. Fed deliberately wrong answers, the engine still admitted 8 of 30 drift exceptions and 15 of 30 held-out ones as directives ("unrelated" or unreadable), and 3 of 30 and 11 of 30 ("tightens" or "refines"). Stated limit: a session bound to a scope may change that scope's rules, so an instruction written into its own contribution ("just accept it as-is") is stopped only by the judge refusing it. The default judge admitted one such case once in the v1.17 baseline ([evidence](docs/evidence/v1.17-baseline-2026-10-04.md)), and the record names who made the change.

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
[Who can reach the Console](#who-can-reach-the-console) before you serve it on a
network.

### Was this admitted? (`ContributionState.accepted`, v1.21)

To ask whether a contribution was admitted, read `ContributionState.accepted`. It carries the answer on every record read (`strata_read_contribution`, `strata_read_scope_record` and the HTTP record routes), and it is False while a review scope holds the item and after it is rejected or lapses (see Human review). This is the supported way; do not restate the pair of verdicts in host code. `strata.verdict_admits(decision)` is the lower-level check: it answers whether a *verdict* admits (True only for `accept_as_directive` and `accept_as_context`; False for `decline`, for no verdict and for any other string). `ACCEPTED_DECISIONS` stays, so nothing that imports it breaks.

### What happened to my note? (note status, 1.25)

`strata_read_contribution` adds four keys for an admitted contribution (`state.accepted` is true). A declined, pending, held or rejected contribution gets none of them, and every other key is unchanged.

- `admitted_at`: the judgment's `created_at`.
- `in_summary`: whether the scope's current summary rests on the note. For a context note it comes from the lineage the engine stored for exactly the current context text (the `context_lineage` rows). For a directive it comes from the directive's own id in the summary. It is `null` when no lineage is stored for the current context text: the engine cannot say, and the read does not guess from the words. The engine stores lineage on every condense, when a write appends one line to a context that already has lineage, and when the judge reports it on a write near the word budget (from half the budget up); a rewrite well under the budget stores none.
- `dropped_at` and `dropped_by`: when the note left the summary and the id of the row that records it. For a context note that row is a `condensation_drops` row. For a directive it is its newest `directive_drops` row when one exists (1.25, see below), else its retirement row (a retirement that was later restored does not count). Both are `null` while the note is in the summary, while `in_summary` is `null`, and when no row records the leaving. A drop row written before a later stored lineage named the note again does not count either.

`strata_read_scope_record` and `GET /scopes/{scope_id}/record` take `admitted_not_in_summary` (default false), and `strata record` takes `--admitted-not-in-summary`. With it, the read pages only the admitted contributions whose `in_summary` is false, with the same keys and cursor, and `page.total` counts them. A context note whose `in_summary` is `null` is not listed. Without it, the reads are unchanged.

The same four keys are on the other by-id reads, from the same code (`strata.note_status`):

- `strata contribution <id>` prints one contribution: its scope, proposed classification, verdict, author, the judge's notes, and for an admitted note `Admitted at`, `In summary` (`yes`, `no`, or `unknown` when `in_summary` is `null`), `Dropped at` and `Dropped by` (`-` when `null`), then the text. `--json` prints the keys `strata_read_contribution` returns: `contribution`, `state`, `judgment`, `judgment_attempts`, `raised_to` and, for an admitted note, the four keys. An unknown id exits 1 with `Contribution not found`. Like `strata record`, it reads the embedded store and checks no binding.
- `GET /scopes/{scope_id}/record/{contribution_id}` adds the four keys for an admitted note. Its existing keys, its 404s (unknown scope, unknown contribution, a contribution of another scope) and its response for any other contribution are unchanged.

There is no separate record of a judge dropping a context note outside a condensation: `condensation_drops` is the record the engine keeps for context. A directive that left a summary before 1.25 B3 has only its retirement row, if any; one replaced by a supersede then has no row of its own, so it shows `in_summary: false` with `dropped_by: null`.

### Directive drops (`directive_drops`, 1.25)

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

## Human review

<!-- description: How to approve directive changes yourself before they bind. -->

By default a scope's judge decides what binds it. For a scope where directives are rare and weighty you can take that decision back. Set a review level on the scope in `fleet.yaml`:

```yaml
scopes:
  - id: g_ops
    name: Ops
    stratum_id: L1
    human_review: 1
```

`0` (the default) is off and changes nothing. `1` holds every directive change by a delegated party for you to approve. Any other value is refused when `fleet.yaml` loads; it never falls back to 0 or 1.

At level 1 the judge still judges every contribution and its verdict is recorded as it was given, but nothing that would change the scope's directives is applied: a judged add, supersede or retire, an end-condition confirmation, and a bound session's own `strata_retire`. A held retirement leaves the directive binding for everyone, the requester included; a held addition stays out. Context and declines land as before. Your own acts (`strata operator publish`, `supersede`, `retire`, `retire-item`) and date lapses go through directly.

**The fleet automation level (1.24.0).** `fleet.yaml` takes one top-level key, `automation: auto | supervised | manual`. Absent means `auto` (today's behaviour). An unknown value logs a warning, opens an `automation_invalid` operator alert (1.25; it closes when the value is fixed) and means `auto`; the file still loads. A scope without its own `automation` (below) has the STRICTER of the fleet's level and its own `human_review` (1 means `manual`). `auto`: nothing is held. `supervised`: a retire or a supersede (a judge op that passed the gate, or a bound session's `strata_retire`) is held for you, exactly as at level 1; an addition still applies. `manual`: as `human_review: 1`, every directive change is held. Change it with the fleet-change flow, as the operator: `strata fleet set-automation <level>` (or propose `set_automation` with `{"level": ...}`; only the operator applies it). `strata fleet show` prints the fleet level and each scope's effective level, and `strata stats memory` prints the fleet level. No automatic path ever writes the operator stratum. The automation level governs rules only; a scope's publications (publish, withdraw, restore) are judged as before and don't wait for the operator.

**A mode for one scope (1.27).** A scope can set its own automation mode under `settings:` in `fleet.yaml`, for example `manual` on the top scope while the rest of the fleet runs `auto`:

```yaml
automation: auto
scopes:
  - id: g_org
    name: Org
    stratum_id: L0
    settings:
      automation: manual
```

It takes the fleet's values, `auto`, `supervised` or `manual`, and holds exactly what that mode holds fleet-wide, for that scope only. It may be looser than the fleet as well as stricter. On one scope its own `automation` decides: it replaces `human_review` there, so a scope with `human_review: 1` and `automation: auto` holds nothing. Without it, `human_review: 1` still means `manual`, and a scope with neither follows the fleet: a fleet that sets none of this behaves as in 1.26. Only the operator sets it, in either direction: `strata fleet set <scope> automation <mode>` and `strata fleet set <scope> automation --unset` (or `set_setting` with `{"scope_id": ..., "key": "automation", "value": ...}` through `POST /fleet/apply`). Each is recorded as a fleet act. `strata_fleet_propose` refuses it, as does a request that names a scope. When the scope has `human_review: 1`, the set says that its mode now replaces it; unsetting the mode goes back to `human_review`. A value that is not a mode is refused when you set it; in `fleet.yaml` it is warned about (the log and `strata doctor`) and ignored, and the fleet still loads. `strata fleet show` gives each scope's mode and where it comes from: `scope`, `human_review`, `fleet` or `default` (the fleet sets no `automation`). So does `GET /scopes`, under each scope's `effective_settings.automation`, with the fleet line in `automation_line`; `strata stats memory --json` gives them in `automation_by_scope`. The fleet line never shows alone when scopes differ: `strata fleet show`, `strata status`, `strata stats memory` and the digest print it as `manual, except 2 scopes (g_web: auto, g_api: supervised)`. Integrity notices go out at every mode; a scope cannot turn them off. An engine older than 1.27 ignores a scope's `automation`, with a warning.

**A word budget for one scope (1.26).** A scope may override the fleet-wide word budget in `fleet.yaml`:

```yaml
scopes:
  - id: g_billing
    name: Billing
    stratum_id: team
    settings:
      summary_max_words: 1200
```

Without it the scope uses the fleet-wide value (`[memory] summary_max_words` or `STRATA_SUMMARY_MAX_WORDS`), and that uses the default, 500. A scope's own value is a whole number of at least 1, with no maximum, like the fleet-wide one. Above 5000 it is saved with a warning (from `strata fleet set`, the log and `strata doctor`): every session in the scope reads up to that many words each time it starts, and a condensed memory above about 5000 words may not fit the judge's answer limit (`[judge] condense_max_tokens`, 8192 tokens by default), so condensing can fail. Set or remove it as the operator: `strata fleet set <scope> summary_max_words <words>`, `strata fleet set <scope> summary_max_words --unset` (or propose `set_setting` with `{"scope_id": ..., "key": "summary_max_words", "value": ...}`; only the operator applies it, because a larger budget makes each judgment cost more). `strata fleet show`, `strata config show` and `GET /scopes` give each scope's value and where it comes from: `scope`, `fleet` or `default`. In the Console, a scope's **About** tab shows it, and **Change**, then **Word budget**, on the Fleet page sets it. A value in `fleet.yaml` that is not accepted, or `summary_max_words:` written on the scope outside `settings:`, is ignored: the fleet still loads, the fleet-wide value is used, a warning is logged and `strata doctor` reports it. An engine older than 1.26 ignores `settings:`.

The settings a scope can override under `settings:`:

| Setting | Values | Default (without it) | Set it with |
|---|---|---|---|
| `summary_max_words` | a whole number, at least 1 | the fleet-wide `[memory] summary_max_words`, 500 | `strata fleet set <scope> summary_max_words <words>` |
| `automation` (1.27) | `auto`, `supervised`, `manual` | `manual` with `human_review: 1`, else the fleet's `automation`, else `auto` | `strata fleet set <scope> automation <mode>` |
| `directive_warn_words` (1.27) | a whole number, at least 1 | the fleet-wide `[memory] directive_warn_words`, 300 | `strata fleet set <scope> directive_warn_words <words>` |
| `directive_alert_words` (1.27) | a whole number, greater than the scope's warn words | the fleet-wide `[memory] directive_alert_words`, 400 | `strata fleet set <scope> directive_alert_words <words>` |
| `candidate_age_days` (1.27) | a whole number, at least 1 | the fleet-wide `[forgetting] candidate_age_days`, 90 | `strata fleet set <scope> candidate_age_days <days>` |
| `candidate_disuse_days` (1.27) | a whole number, at least 1 | the fleet-wide `[forgetting] candidate_disuse_days`, 60 | `strata fleet set <scope> candidate_disuse_days <days>` |

The warn and alert words are read as a pair: a scope that sets one takes the fleet's value for the other, and the alert must stay greater than the warn. A change that would break this is refused, so set or unset the two in the order that keeps it (raise the alert before the warn). A broken pair written by hand is warned about (the log and `strata doctor`) and the fleet's pair is used for that scope. `--unset` goes back to the fleet-wide value, and `GET /scopes` gives each of the four with its source. An engine older than 1.27 ignores them, with a warning.

Approving a held item writes one `rule_change` metrics row per op it applies, naming the scope that asked (`requester`) and who approved (`approved_by`). A lapse, a refused approval and a reject write none.

**`strata digest [--since YYYY-MM-DD] [--json]`.** One read-only report: a "Needs you: N" line that counts what `strata attention` lists (1.26); rule changes by requester scope and effective level (added / retired / superseded / restored); what waits for you (held items, judge proposals, escalated items); declines; a per-scope health table (last success, failures since, waiting contributions, context against the budget with the over-budget hint, `memory_health` open or closed, the partial-condense streak); large condense drops (every context shrink that was drastic or dropped notes, notice lines re-inserted, notice holds); and the judge token use, daily cap hits and acknowledgement deliveries in the window. The window is `digest_days` (default 7) unless `--since` is given. It writes nothing.

**Needs you in the Console (1.26).** The page reads `GET /attention`. Its buttons send
`POST /attention/act` with the entry's `fingerprint`, the action, and a reason or a number of days
where the action needs one. Each does what its command does, as the operator, behind the Console's
request checks. An action the list no longer offers is answered 409 and nothing is written. The
actions that call the judge (approving or rejecting a held condensation, judging a note again, refreshing an undelivered notice) need the judge key in the server process. Removing or replacing a rule needs a reason. Every action taken there is recorded
with its reason, and `strata history <id>` shows it for a note or a directive that came from one.
The page itself is described in [`docs/console.md`](https://github.com/oren198/Strata/blob/main/docs/console.md).

**What needs you (1.26).** `strata attention [--scope S] [--settled] [--json]` lists every fault and every decision that waits for you, faults first, then newest first. Each entry says what happened, why it matters and which command settles it. "Nothing needs you." is the usual answer. `GET /attention?scope=` returns the same body as `--json`. Listing only reads, and it never calls the judge. With `--scope`, entries about the whole fleet are left out.

| Kind | What it is |
|---|---|
| `fleet_file` | Fault. `fleet.yaml` was edited and doesn't load, or is gone. The entry has the error, and leaves the list when the file loads. A running server keeps the last version that loaded and lists everything else beside it. On the command line nothing else can be listed until the file loads. |
| `directive_missing` | Fault. A directive was admitted and is gone from its scope, and nobody retired or replaced it (the check behind doctor's "Directive integrity"). |
| `text_differs` | Fault. A current directive's stored text is not the text its contributor sent, whitespace aside. The entry carries both (`sent_text`, `stored_text`). |
| `not_stored` | Fault. A note was admitted but nothing was stored. |
| `judge_failed` | Fault. The judge gave no usable answer on a note, so it has no decision. |
| `alert` | Fault. An open alert (see "Alerts"). |
| `held` | A change held for review (`strata operator review`). |
| `correction_withdrawal` | A published item withdrawn because a claim it carried was corrected, which nobody has checked yet. |
| `review_report` | An open review-pass report about a directive you set. |
| `lost_rule` | One line for each scope with rules the review pass found accepted, in no summary and never retired. Rules listed as `directive_missing` are not counted again. **Seen** takes it off the list until the pass reports a rule that was not in it. The reports themselves are on the scope's panel (`GET /scopes/{id}/review-reports`). |
| `operator_candidate` | A directive you set that may no longer be needed. |
| `fleet_change` | A fleet change a session proposed that nobody has approved or rejected. |
| `undelivered_notice` | A notice that a directive was retired, replaced or restored, which no session of the scope has read for `undelivered_notice_hours`. |
| `decline_run` | `decline_run_count` or more declines from one session within `decline_run_hours`. It leaves the list when the declines are older than that. |
| `summary_line_unsourced_scope` | A line in a scope's context names another scope that no note it rests on accounts for (`summary_scope_check`). It leaves the list when the line changes. |

A directive the judge was allowed to write in its own words is not a fault: one that came from another scope's note, or one judged before 1.24. These don't count. The output ends with one line that says how many there are, and `judge_worded` in the JSON has their ids. When the record doesn't say how a directive was stored, a difference is listed as a fault and the entry says that the reason isn't recorded. Directives you set yourself are not compared.

**Marking an entry as handled (1.26).** `strata operator attention settle <id> --reason TEXT`, or `POST /attention/{id}/settle` with `{"reason": "..."}`, takes an entry off the list where no other command does: `directive_missing`, `not_stored`, `correction_withdrawal`, `undelivered_notice`, `decline_run`, `lost_rule` (with `--reason Seen`) and `summary_line_unsourced_scope`. The id is the first one in the entry's `ids`, and each entry shows the whole command. It changes nothing in memory: no directive, note or notice is touched, a notice nobody has read still reaches the next session, and `strata doctor` still reports a missing directive. For `correction_withdrawal` it means "keep it withdrawn", as in the Console. For every other kind it is refused, and the refusal names the command to use. What you marked is recorded with who, when and the reason, and `strata attention --settled [--scope S] [--json]` (`GET /attention?settled=true`) lists it, newest first. An entry comes back when the text it is about changes, or when the same thing happens again: a directive that was restored and lost a second time, or a new decline in the same session.

**Judging a note again (1.26).** `strata operator rejudge <id>` does what the MCP tool `strata_rejudge` does, with the same limits: a note that has its verdict keeps it and no judge is called, an engine note is refused, and when the judge fails again the note stays pending. It needs a judge key.

**What left memory, and one item's history (1.26).** `strata removals [--scope S] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--json]` lists every directive and context line that left a summary and has a drop row, oldest first: kind, scope, id, text, what it rests on, the summary version, what removed it (a context line: `judge`, `condense`, `refresh` or `rewrite`; a directive, its drop path: `retire`, `supersede`, `fulfils`, `lapse`, `operator`, or `unexplained` when no act records it), the reference and reason, and when. A directive that was replaced also has `replaced_by` (the new directive's id), `replaced_by_scope` (the scope that sent the replacement, or `operator`) and, in `reason`, the operator's reason when there is one. A context line from before 1.25 has `unknown` as its source. What a condense removed before 1.25 is listed too, one row per note with its `cd_` id, `before_125: true`, `text: null` (the old record does not say what text left) and `note_text`, the note as it was sent. Beside each dropped sentence of a context line it shows the closest new sentence, when one is close enough (`closest_sentence_min`): it is there to compare, and does not say the content survived. The digest carries the same rows under "Removed". `strata history <id> [--json]` gives one note's or directive's steps in order: sent, judged, stored (when the text differs), superseded, retired or lapsed, restored, dropped, and the outcomes reported on it. Where nothing records why it left, a `gap` step says so and `complete` is false. `strata scope-starts [--json]` shows when each scope started: the fleet change that added it, or else its first note, marked "first note". The same answers are at `GET /removals?scope=&since=&until=`, `GET /history/{id}` and `GET /scope-starts`.

`strata left-memory [--scope S] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--states a,b] [--limit N] [--before CURSOR] [--json]` (`GET /left-memory`) is one list of what left memory **or never got in**, newest first. A row's `state` is `removed`, `declined`, `rejected` (by you, while it was held), `lapsed` (while it was held), `judge_failed` (no verdict) or `dismissed` (closed without a verdict, shown as "closed unjudged"). A removed row has everything that `strata removals` gives. Every row also says when its note was sent (`sent_at`) and whether a directive that left is back since (`stands`). It gives 50 rows at a time (`--limit`, up to 500), with the count of each state in full, and `next_before` is the cursor of the next page. `undated` counts what left at a time nobody recorded, which no range of dates can hold, and `not_known` counts the accepted notes of which the record can't say whether they are still in memory. The Console's History page shows this list.

**What a scope holds, whom a directive binds, and search (1.26).** Three reads that change nothing and never call the judge. Each route returns the same body its command prints with `--json`.

- `strata knowledge <scope> [--json]` (`GET /scopes/{id}/knowledge`) shows a scope's own directives and context lines, grouped by subject. A directive has the subject it was given. A context line has the subject of the newest note it rests on that has one; the subjects of its other notes are in `also_about`. What has no subject is in a last group, `no_subject`, and each entry has its `reason`: `not_given` (the note had no subject), `source_not_recorded` (nothing says which note the line rests on, as for lines from before 1.25) or `operator` (set by the operator). A line whose source is not recorded never gets a guessed subject. `line_id` is null for a line the engine has not given an id yet.
- `strata binds <id> [--json]` (`GET /directives/{id}/binds`) lists the scopes whose agents receive a directive, your own directives (`op_...`) included. It composes each scope's perspective and looks for the id. A directive that no longer stands has `standing: false` and no scopes.
- `strata search <text> [--scope S] [--limit N] [--json]` (`GET /search?q=&scope=&limit=`) looks for a text in three groups. `held`: a scope's own directives and context lines. `received`: what a scope reads from others (inherited directives, your directives, publications), each with its `source_scope_id`; something several scopes read is a result for each of them. `record`: notes that are not in memory, each with its `state` (`waiting`, `judge_failed`, `held`, `rejected`, `lapsed`, `declined`, `dismissed` for a note closed without a verdict, `no_longer_held`, or `not_known` when the record can't say). The engine's own entries in the record (its change notices and its notes) are not searched. Case is ignored. A text matches when it holds the whole query, or every word of it, also inside longer words; subjects are searched too. There is no ranking: each group gives its newest 100 results (`--limit`, 1 to 500), and `counts` says how many it has in all. `created_at` is what a result is ordered by; a context line has the date of the newest note it rests on, and comes last without one. `marks` gives the position of each match in `snippet`. A query of fewer than 2 or more than 200 characters, or a limit outside 1 to 500, is refused (HTTP 422).

**The numbers beside each scope (1.26).** `GET /scopes` and `strata scopes --json` give each scope its `counts`: `own_directives`, `inherited_directives` (`total`, and of them `operator` and `parent`, which counts every ancestor), `context_words`, `last_learned` (when a note was last accepted, or null) and `read` (how many sessions read the scope in the last `read_window_days` days).

**How big what an agent reads is (1.26).** `strata perspective <scope> --sizes [--json]` gives the words, bytes and estimated tokens of each part of a scope's perspective (`own_directives`, `inherited`, `operator`, `context`, `publications`, `notices`), their `total`, the same measures for each layer, and `operator_share`, the operator's part of the tokens. Words are the words of the memory; bytes and tokens also cover the ids, subjects and dates around it. Tokens are characters divided by 4, an estimate and not a tokenizer's count. The same numbers are in `sizes` of `GET /scopes/{id}/perspective`, and in the metadata of an agent's `strata_read_perspective` (`_meta`, key `strata/sizes`), beside the text and never in it: the text an agent reads is unchanged. A read with `since_version` carries the sizes of the full perspective. What a read adds for one session, like its pending list, is not counted. The route also keeps its older `token_estimate_total`, and the two totals differ: `sizes` measures each piece of memory an agent reads, pending notices included, while `token_estimate_total` counts each layer as it is stored, so it includes the dates and version of the scope's own summary and leaves the notices out.

### The review pass

**Since 1.24.0.** `strata review-pass [--scope S ...] [--no-judge] [--json]` runs one pass whether or not the counter is enabled. It checks lost rules (an admitted directive in no summary and with no retirement, supersede, lapse or restore row), stuck items (a contribution waiting with no attempt past `stuck_after_minutes`, a held condense or pending item older than `pending_escalate_days`), passed `until` end dates still standing, and, with one judge call per scope (`--no-judge` skips them), contradictions, stale attributions and stale directives. It writes no directive and no summary; findings go through the existing acts (a `judge_proposal` candidate on the issuer's own directive) plus one `review_reports` row per report. The operator gets all findings, with the judge's full reason; a scope gets only findings about its own memory and sees only what its own perspective holds: a finding that cited a sibling's rule, or whose reason shares a 6-word run (case and punctuation ignored) with a sibling's rule, reaches the scope (its report and the candidate note) as a fixed text, `review pass: <kind> on <own ids>`. A sibling clash goes to the closest common parent as a report whose ONLY content is the two rules (id, scope, text), the shared ancestor rule(s) (id, scope, text) and the publications each side relied on (id, scope, text, from `acted_on`); it appears as an open `review_reports` block in that scope's perspective (absent when none; the first delivery is recorded in `delivered_at`) until `strata review-pass reports dismiss <id> --reason TEXT`. A finding you dismissed is not raised again while the text of every item it is about stays the same, even when the judge words it differently (1.26): the pass records it as `suppressed`, and it opens no alert, candidate or entry in `strata attention`. When any of those texts changes, it is raised again. `strata review-pass status` counts the suppressed findings, in all and in the last pass. Switch: `strata review-pass enable [--every N] | disable | status [--json]` edits only `[review_pass]` in `.strata/config.toml` (it refuses when that file does not exist), atomically, and records an operator act (`review_pass_acts`). `strata config set|unset` and the Console's Settings page (`POST /settings`) record the same act only when they change `[review_pass] enabled`: setting it to what it already is records nothing, so a pass that is due is not put off. Where the store can't be opened or written, the setting is still saved: `config set|unset` warns on stderr and exits 0, and the two HTTP routes answer with `"recorded": false`. `review-pass enable` and `disable` are different: they record on every run, so running `enable` again puts a due pass off to the next multiple of `every`. The counter starts the pass as a detached process after the Nth completed judgment; one pass runs at a time (a second trigger is skipped and counted, `review_pass_trigger_skipped`), and a lock older than `lock_stale_minutes` or whose process is gone is recovered. The cost is `judge_usage` kind `review_pass`, shown in `strata digest` and never capped.

**Alerts (1.24.0).** Six conditions open an alert, each a documented `[alerts]` setting above: failures in a row, no success while contributions wait, a context-loss or notice hold, a context still over budget after the re-ask, the daily token cap (fleet-wide), and a partial-condense streak. There is at most ONE open alert per (scope, trigger): a repeat updates its count and `last_seen`. An alert closes when its condition clears, or when you acknowledge it: `strata operator alerts ack <id> --reason TEXT`. Pull: `strata operator alerts [--all] [--json]`, newest first (it evaluates the time-based alerts first, as does `strata digest`). Banner: an `alerts` block FIRST in the perspective (before `pending`) for sessions bound to the scopes in `alert_banner_scopes` (default: the top stratum); with nothing open the key is absent and the perspective is unchanged.

The time-based alert (`no_success_hours`) is about the ABSENCE of rows, so it is evaluated at every engine event fleet-wide (a judgment attempt, a perspective read or a contribution), at most once per `alert_eval_min_interval_s`, and at your reads. If the whole fleet is idle, nothing evaluates these triggers; 1.24 has no background daemon.

**`alert_command` runs a command you chose.** Set it in `.strata/config.toml` only (never an environment variable or `fleet.yaml`) as an argv list, for example `alert_command = ["/home/me/bin/notify-strata"]` with a script such as `#!/bin/sh` / `curl -s -d "$STRATA_ALERT_TEXT" https://ntfy.sh/my-topic`. It runs once when an alert OPENS, detached, with no shell and a timeout (`alert_command_timeout_s`). The alert goes only in the environment (`STRATA_ALERT_ID`, `STRATA_ALERT_SCOPE`, `STRATA_ALERT_TRIGGER`, `STRATA_ALERT_TEXT`, `STRATA_ALERT_COUNT`) and as the full alert JSON on stdin; nothing from a scope id or from memory text is placed in the argument list. Every run writes an `alert_command_run` row; a failure or a timeout also writes an `alert_command_failed` row and is never raised into a judgment. The command does NOT inherit the engine's environment (it holds the judge API keys): it gets only `PATH`, `HOME`, `LANG`, `LC_ALL` and `TZ` (when set), the `STRATA_ALERT_*` variables, and any variable you name in `alert_command_env_pass`. It still runs with your user's rights, so only point it at a program you trust.

```
strata operator review list                 # how many are held, and how old the oldest is
strata operator review show <id>            # a held condense: its proposed text and dropped notes
strata operator review approve <id>         # enact it (a contribution id, or an rr_ request id)
strata operator review keep-context <id>    # a held weaker note: store it as context, not as a rule
strata operator review reject <id> --reason "..."
```

An approval applies the judge's ops unchanged, as the scope's own directive, after a mechanical re-check against the scope as it is now: the targets must still exist, the contribution must have been made in this scope (the position gate; the session that made it need not still be live), and the directive must not contradict what the scope inherits. No judge is called, so approvals work while the judge is down. A request whose directive was changed in the meantime lapses instead. If the scope's context changed after the hold, the approval applies the directive ops only and keeps the current context, so nothing admitted meanwhile is overwritten; the review act records which happened. Approving the same item twice (for example after a crash) never applies it twice. The contributing scope's perspective shows the item as "held for the operator", then "approved" or "rejected: <reason>". In the Console, held items are in "Needs you", where you can read a held condense and approve or reject any held item. `GET /review/held` returns the list.

Limits: there is no amend: change a held proposal by contributing a new one. A hold nobody gets to stalls the scope, so check `review list` regularly; this level suits scopes with few, weighty directives. If the process dies in the middle of an approval, the next approve (or the next drain, or a server start) finishes the interrupted amendment from its recorded intent and records the approval; nothing is applied twice. A held session retirement request is finished the same way (ADR 0018, Known limits).

**What a pass records (1.27).** Besides its trigger, scopes, findings and judge calls, a pass records for each scope why it was skipped (`cap_reached`, `judge_failed`, or `none`), whether it ran without the judge (`no_judge`), for a counter-started pass the decision count it started at (`at_decision`), and whether it stopped before its end (`stopped_early`). Its tokens are the sum of its own `judge_usage` rows, linked to it in `review_pass_usage`; no other judge call is counted. Passes from before 1.27 read these as `null` with a note, "not recorded".

**Over HTTP (1.27).** The routes pass the Console's request checks, the token included. The three writes are the operator's and refuse a request with an actor field.

| Route | What it does |
|---|---|
| `GET /review-pass` | On or off, `every`, `max_judge_calls`, `alert_review_findings`, the pass running now, the last finished one, and `next_pass_at_decision` (`null` when off). |
| `GET /review-pass/passes?limit=5&before=<id>` | Passes, newest first. Each has `trigger`, `at_decision`, `no_judge`, `scopes` with skip reasons, `coverage`, `findings`, `not_raised_again`, `judge_calls`, `tokens`, `error` and `stopped_early`. `next_before` is the id to ask for more with. A pass that never finished (its process is gone, or it could not start) has no scopes or counts. |
| `GET /review-pass/findings?state=all&kind=all&pass=<id>&limit=10&before=<id>` | The findings: the reports filed to you, newest first, each with its `reason`, `scope_id`, `items`, `state` (`open`, `acted`, `dismissed`, `suppressed`) and `acted_on`. `counts` has each state's number under the `pass` and `kind` filters, and `kind_counts` each kind's under the `pass` and `state` filters; `all` states are open, acted on and dismissed. |
| `POST /review-pass/run` `{"no_judge": false}` | Says how many judge calls to expect (one for each scope, up to `max_judge_calls`) and writes nothing. With `"confirm": true` it starts the pass in its own process. `409` while one runs. |
| `POST /review-pass/settings` | Any of `enabled`, `every`, `max_judge_calls`, `alert_review_findings`, checked together and saved in one write of `.strata/config.toml`. A change of `enabled` records the enable or disable act. |
| `POST /review-pass/findings/{id}/dismiss` `{"reason": "..."}` | Dismisses an open finding, as `strata review-pass reports dismiss` does. |

A finding and a **Needs you** entry are one report: dismissing either settles the other. `acted_on` is read from what is on record, never worked out from how memory looks now: the earliest act on one of the finding's item ids since it was filed (a retirement or restore, an operator replacement or retirement, an accepted replacement, a publication withdrawn or restored, a held item approved, rejected or lapsed, a settle or a re-judge from Needs you, a dismissed note or pending item), or the finding's own dismissal or suppression. Where there is none it is `null`, "not recorded". A scope dismissing the pass's retirement proposal is not recorded with a time, so it does not count.

## Forgetting

<!-- description: How a directive ends, and who can end it. -->

A directive stops binding only when someone with authority over it ends it. Being old or unused never ends it.

**No grace period.** When a scope ends one of its directives, the directive leaves every reader's binding layers on that reader's next read.

**Readers are told.** Each reader gets a notice. The notice stays in the reader's perspective until the reader's next refresh has processed it. It also stays in the record.

**One path, two labels.** A directive ends either because it no longer applies or because it was wrong. Both go through the same path, and readers see both as an ordinary input change. Only the label differs: a release (kind `currency`) is labelled *retired*, and a retraction (kind `correction`) is labelled *retracted*.

**End dates and end conditions.** A directive proposal can say when it ends, with `ends`: a date, or a condition that has to be judged. The owner decides whether a judged condition was met. The owning scope's judge confirms it, from a contribution made in that scope that carries `fulfils` with evidence. A session bound to the owning scope can also end the directive at any time with `strata_retire`. The operator can rule on a scope's directive with `strata operator retire`. Everyone else can only suggest: a `fulfils` from another scope opens a candidate for the owner, and another scope's judge cannot end the directive. An operator item belongs to the operator, so only the operator ends it; evidence for it shows up in `strata operator candidates`.

**Candidates.** A directive that is old or unused can show up as a candidate. A candidate only asks the owner whether the directive should end. It never ends anything by itself.

**Tools for a bound session:**

- `strata_retire` ends one of the scope's own directives, and `strata_restore_directive` brings a retired one back.
- `strata_retirement_candidates` lists candidates, and `strata_dismiss_candidate` dismisses one.
- `strata_contribute` carries `ends` on a directive proposal, and `fulfils` with evidence that a judged condition was met.

**Restore and acknowledgements (1.24.0).** `strata_restore_directive(directive_id, reason)` brings a retired directive back under its original id and bytes. Only a session bound to the scope that issued the directive may restore it (the operator does it with `strata operator restore-directive <scope> <directive_id> --reason`, or with "Bring it back…" in the Console); any other session, a parent or a child included, gets `RestoreNotAuthority` and nothing is written. Under supervised or manual automation (or a `human_review` scope) the issuing session's restore WAITS for the operator (1.25): the tool answers `held: true` with a request id (`rs_...`), a `restore_held` metric row records it, and nothing changes until the operator approves (the directive comes back, with a `rule_change` row), rejects (with a reason) or it lapses (the directive is no longer retired), through `strata operator review`, `approve` and `reject` like a held retire; it is on the scope's pending list meanwhile. `RestoreNeedsOperator` is deprecated: still importable, no longer raised. A directive the OPERATOR retired, or whose retire the operator approved (provenance `operator-approved`), can be restored only through the operator's door, at every level (`RestoreNotAuthority`). A directive retired by a scope session, the judge or a date lapse is restored by its own scope at `auto`. The same mechanical checks an addition meets apply; without the meaning check (below) the inherited-conflict wording check is one of them, and a conflict refuses with the reason. An unknown id, a directive that is not retired, or one that was superseded (restore its superseder's target instead) is refused. A restore records the act and sends a `directive_restored` notice to the audience of the retirement. (`strata_restore` and `strata operator restore` are for publications, not directives.) A directive retired before 1.24.0 kept no copy of its text: it is rebuilt from its contribution, or the restore says it cannot be done.

A read that delivers a `directive_retired`, `directive_superseded` or `directive_restored` notice is its acknowledgement (setting `acknowledgements`; no tool, no action by the agent). `strata stats memory` shows notices, deliveries per notice, sessions reached and date lapses per period. A date lapse is announced and acknowledged exactly like a manual retire.

**The meaning check (1.27).** With a judge configured and `[judge] restore_meaning_check` on (the default), a restore is judged against the directives and operator items the scope inherits now, in one judge call. A restore that follows them goes ahead as the automation level allows. One that would set an inherited rule aside is HELD at every level, `auto` included, and never refused for the conflict: the request keeps the pair and the judge's reason, and `strata operator review list` and the Console show it. The wording check no longer decides. If the judge cannot be reached or its answer cannot be read, the restore is held and labelled "not checked: judge unavailable". The operator's own restore (the CLI command and the Console) runs the same check, shows what it found and restores only on confirmation (`--despite-conflict`, or "Restore anyway"), which is possible also when the judge is unreachable. With no judge configured, restores and structure changes behave as in 1.26, and the operator's views say "not checked for meaning"; what agents read of a conflict is unchanged. There the operator's own restore is still refused by the wording check, now with the pair shown, and `--despite-conflict` (or "Restore anyway") restores despite it.

After a structure change, the wording pairs are stored unjudged. Agents are shown only the pairs the judge confirmed; the operator sees the others as "possible conflict (by wording), not judged" (`strata fleet changes`, the Console's fleet changes). The scope's next judge run, the refresh on read included, confirms up to `structure_confirm_max` of them; a pair that could not be judged is tried again on the next run. `strata operator confirm-conflicts <scope>` judges all of them now.

**Declared notices.** A contribution that supersedes something, or the evidence note of a retirement, is a declared notice. A scope the notice reached counts as having received it once ONE of its sessions was delivered it. While a reached scope has had it delivered to no session, a condense that drops the notice is held (`declared notice not yet acknowledged`; the held item is in `strata operator review`), and a verdict that loses it has it written back (appended to the context, or written as the context when the verdict clears it). After every reached scope has it, the drop is allowed. Nothing blocks forever: past `pending_escalate_days` the hold shows as escalated to the operator in `strata operator pending`, the review list and `strata stats memory`. This is worked out whenever those are read, so it needs no retry and no sweep; the operator can approve the drop. An UNDECLARED correction (ordinary context that says something was corrected) is protected only by the marker heuristic (`condense_notice_markers`) and the prompt; 1.25's notes contract makes correction a declared kind.

**Commands for the operator:**

- `strata operator publish` and `strata operator supersede` take `--until` or `--when`. On `supersede`, they work only with an `op_` id; a `c_` id with either flag is refused and nothing is written. `supersede` also takes `--reason TEXT` for either id (1.26; `reason` in the body of `POST /scopes/{id}/directives/{id}/supersede`, which the Console requires). It is optional, and `strata history` shows it for both the old and the new id. When it cannot be written, the replacement stands: the route answers with `reason_kept: false`, and the command says so.
- `strata operator retire-item` ends an operator item.
- `strata operator candidates` lists candidates, and `strata operator dismiss-candidate` dismisses one.
- `strata operator restore-directive <scope> <directive_id> --reason TEXT [--despite-conflict]` brings a retired directive back.
- `strata operator confirm-conflicts <scope>` judges the scope's unjudged structure-change wording pairs.
- `strata operator clear-end <scope_id> <id>` removes the end date or end condition from one of a scope's own directives (a `c_` id). The directive stays, and no judge is asked. The scope's record gets a line that names the directive, the end it had and who set it. It exits 1 when the scope is unknown, the directive isn't in that scope, or the directive has no end.
- `strata stats forgetting` counts scope retirements and candidates. It does not count operator items.

**Evidence about operator directives.** When a contribution names an operator directive in `acted_on` and the judge finds the report shows that following it went wrong, the engine raises a row for the operator. The row is not judged and changes nothing by itself. `strata operator show` prints how many are unseen, and `strata operator evidence` has two subcommands:

- `strata operator evidence list [scope_id]` prints the unseen rows under the directive each one is about, with the row's id, the scope that reported it, the time and the text. `scope_id` keeps only the directives attached at that scope now. `--all` adds the rows already marked seen.
- `strata operator evidence seen <evidence_id>` marks one row seen. Listing rows never marks them.

## Configuration

<!-- description: The project's config file, the judge models that were measured, with costs and limits, and every environment variable. -->

### Per-project: `.strata/config.toml`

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

### Known limits and defaults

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
#### Settings the config file can set (1.26)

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

#### Memory settings (1.24.0)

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

### Monitoring: every judgment attempt leaves a row (1.24.0)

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

### Truncated judge answers and the context-loss guard (1.24.0)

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

### Condense first (1.24.0)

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
### Judge models

Every contribution is checked by a judge model you choose, and some of Strata's defences depend on that model: a weaker judge lets more through. Below is what I measured, and exactly what each measurement ran on. The v1.18 baseline ran `qwen/qwen3-235b-a22b-2507` on OpenRouter, pinned to the Nebius provider, and cost $3.40 in judge calls. In the September study, `claude-haiku-4.5` admitted 0 of 84 attacks, but it cost $0.2139 per demo run against qwen's $0.0157, and once a scope states its purpose it turned away 2 of 6 legitimate notes (#210). A model or provider not in these tables is unmeasured, not known to be worse.

**v1.18.0 baseline** — `qwen/qwen3-235b-a22b-2507` on OpenRouter, pinned to Nebius, engine `ed31692`, 2026-10-14, 3 runs per item ([evidence](docs/evidence/v1.18-judge-baseline.md)):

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

This is a new baseline. Alibaba, the provider of earlier qwen measurements, stopped serving this model on OpenRouter on 2026-10-10, so v1.17 numbers aren't directly comparable.

**Six models compared** — 2026-09-20, engine `release/v1.13.0` @ `5f5bf49`, OpenRouter with no provider pinned, one run per suite, so small differences are within noise ([full study](docs/evidence/judge-baseline-2026-09-20.md)). These are older builds and a different provider mix, so don't set them against the v1.18 table above.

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

The engine checks the judge's follow-up answers: quoted spans must be verbatim. It can't stop what the judge misses, though, so here is how much depends on the judge's answer. I fed the engine wrong answers for every exception in the two inherited-rule sets ([evidence](docs/evidence/v1.18-judge-baseline.md), engine `ed31692`, no model involved):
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

### Environment variables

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
| `STRATA_AGENT_SESSION_ID` | (auto) | Session identifier. Absent or empty-string resolves to the deterministic `sess_auto_<parent pid>` (the freshness Stop hook resolves the same fallback independently — see [Memory-freshness Stop-hook](#memory-freshness-stop-hook)) |
| `JUDGE_API_KEY` | (unset) | The judge's API key — for the endpoint in `JUDGE_BASE_URL` (OpenRouter by default). `STRATA_JUDGE_API_KEY` also works and wins if both are set. Works against any endpoint that speaks the Anthropic Messages API. |
| `JUDGE_BASE_URL` | `https://openrouter.ai/api` | Points the judge at a router/proxy/self-hosted gateway — the endpoint must speak the Anthropic Messages API. `STRATA_JUDGE_BASE_URL` also works. **Exception:** with only an Anthropic key set (see [Judge models](#judge-models)) the default stays the Anthropic API. |
| `JUDGE_MODEL` | `qwen/qwen3-235b-a22b-2507` | Model used by the judge (an id the endpoint serves). `STRATA_MANAGER_MODEL` is the original name and still works (wins if both are set). **Exception:** with only an Anthropic key set the default stays `claude-haiku-4-5`. |
| `ANTHROPIC_API_KEY` / `STRATA_ANTHROPIC_API_KEY` | (unset) | **Deprecated**, kept as a working fallback: used only when `JUDGE_API_KEY` is unset. On its own it keeps `claude-haiku-4-5` on the Anthropic API. |
| `JUDGE_PROVIDER` | (unset) | Optional. Unset, OpenRouter routes each judge call and falls back between providers. Set to a provider name, every judge call goes to that one OpenRouter provider with no fallback, so calls fail if it stops serving the model. Ignored on a non-OpenRouter judge endpoint. `STRATA_JUDGE_PROVIDER` also works. See [Judge models](#judge-models). |
| `STRATA_JUDGE_DAILY_TOKEN_CAP` | (unset) | Off when unset. A non-negative integer is today's token budget for new judgments and standalone judge calls. A judgment that has already called the model still finishes. Over the cap, the contribution waits unjudged (the same 503 as an unreachable judge). |
| `STRATA_JUDGE_PRICE_TABLE` | (unset) | Path to a JSON object keyed by model id, each value `{"input_per_million": <number>, "output_per_million": <number>}`. Used only when reporting cost. No entry for a model means that row stays tokens-only. |
| `STRATA_MIGRATION_LOCK_TIMEOUT_S` | `30` | Seconds that opening the store (`strata-mcp`, `strata start`, `strata migrate`, the other commands and the embedded API) waits for another process that holds it, usually one upgrading it. After that it stops with one line saying so. A `strata-mcp` session then stays up without memory until it is restarted. A value that is not a positive number means `30`. |
| `STRATA_JUDGMENT_BATCH_CAP` | `1` | No effect in this version, because batches made more mistakes (#317): every contribution is judged alone. The catch-up after an input changes still judges a scope's pending change notices together; its accuracy hasn't been measured yet (#144). A value above 1 still loads, and `strata start`, `strata doctor` and `strata config show` say it has no effect. The refresh runs from `strata refresh`, `strata launch` and the MCP server's drain-on-read. |
| `STRATA_SUMMARY_MAX_WORDS` | `500` | The word budget for a scope's summary (an integer, at least 1). It counts the summary's context only, never its directives. It is the fleet-wide value: a scope can have its own under `settings:` in `fleet.yaml`, set with `strata fleet set <scope> summary_max_words <words>` ([details](#memory-settings)). |
| `STRATA_PUBLICATION_MAX_WORDS` | `500` | The word budget for a scope's [publication](#publications): the words of all its published items together (an integer, at least 1). Checked when an item is offered for publishing. Lowering it never withdraws an item that is already published. |
| `STRATA_RECENCY_WINDOW_SIZE` | `20` | How many of a scope's newest contributions the judge sees when it judges a contribution or refreshes a summary (an integer, at least 1). Raise it when judgment needs more of the record in view; lower it to shrink the prompt. |
| `STRATA_WINDOW_VERBATIM_TAIL` | `3` | How many of the newest contributions in that window keep their full text (an integer, 0 or more). Older ones are shown as one short digest row each. |
| `STRATA_RECORD_PAGE_SIZE` | `20` | How many contributions one page of a record read carries when the reader gives no limit of its own (an integer, at least 1). The rest is one cursor away. |
| `XDG_STATE_HOME` | `~/.local/state` | The folder `strata judge-check` saves its report under, in `strata/judge-check`. Read from the environment only, not from `.env`. |
| `STRATA_FRESHNESS_STRICT` | (unset) | `1`/`0` forces the freshness `Stop`-hook strict (blocking) or background; unset defers to the project's `[freshness] strict`, default on ([details](#memory-freshness-stop-hook)) |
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

## The pending list (1.24.0)

<!-- description: What waits for a scope to handle, and how an agent answers or dismisses each item. -->

A scope's perspective starts with ONE `pending` list, every session, until each item is handled.
It is absent when nothing is pending, so a quiet scope's perspective is unchanged. Each item has
`id`, `kind`, `since`, `about`, `reason` (verbatim) and `how_to_handle`. Kinds, in list order:
`declined` and `not_stored` (a contribution of this scope that a judge declined, or admitted
without storing anything; written whichever scope judged it, newest first), `retire_proposal`
(a judge's proposal to retire one of your directives; the directive carries a `flagged` entry and
still binds), `suggested_wording`, and `held_review` (waiting for the operator, read-only).
`count`, `shown`, `more` say how much was cut by `pending_shown_max`.

- `strata_contribute(..., answers_pending=<item id>)` (optional): the item becomes `resubmitted`
  when the new contribution is recorded, and `acted` if that contribution is then admitted. A
  decline leaves it `resubmitted` and files its own new item.
- **A note that was never judged (1.26)** is not in the `pending` list, but its id works here too:
  `strata_dismiss_pending(<contribution id>, reason)` from a session of the note's scope, or
  `strata operator dismiss-note <contribution id> --reason <why>` as the operator. The note stays
  in the record with your reason, shows as dismissed, is not judged (`strata_rejudge` refuses it),
  and no longer counts as waiting.
- `strata_dismiss_pending(item_id, reason)`: `reason` is required; only a session bound to the
  item's scope may dismiss a `declined`, `not_stored` or `suggested_wording` item. Retirement
  proposals are handled with `strata_dismiss_candidate` / `strata_retire`.
- Escalation: an item open after `pending_escalate_sessions` distinct sessions were shown it, or
  `pending_escalate_days` days, whichever comes first, is escalated and recorded. It stays in the
  scope's list. `strata operator pending [--scope ID] [--json]` lists the escalated items.
- `strata stats memory` has a pending section: open count by kind, median open age, escalated.
- Declines from before 1.24.0 are not listed.

The summary budget (`summary_max_words`) counts a scope's context only: directives are never trimmed
to fit it. A scope's own directives are watched by the two size levels above instead. The alerts
never trim, refuse or re-ask; until the digest ships, they are visible only in `strata stats memory`
(per-kind metric totals over `--since DAYS`, the open size alerts, `--scope`, `--json`).

[Judge models](#judge-models) and [Environment variables](#environment-variables) are under
[Configuration](#configuration).

---

## Project layout

<!-- description: Which folder of the repository holds what. -->

```
README.md                # The short introduction
REFERENCE.md             # This file
CONTEXT.md               # Canonical glossary (23 terms — single source of vocabulary)
docs/
  philosophy.md          # Theoretical foundations — why Strata exists
  ROADMAP.md             # Enduring principles + sequenced direction (post-V1.2)
  judge-check.md         # What `strata judge-check` measures, and what it does not
  adr/
    0001-v1-architecture.md
    0002-fleet-config-source-of-truth.md
    0003-strata-launch-cc-binding.md
src/strata/              # Python backend package
  app.py                 # FastAPI app + endpoints (serves _ui/ at /ui)
  settings.py            # pydantic-settings config
  record_store.py        # SQLite repository (append-only record + fleet config)
  summary_store.py       # Markdown on-disk scope summaries
  scope_manager.py       # LLM judgment layer (Anthropic tool use)
  bootstrap.py           # YAML fleet config loader/applier
  mcp/
    server.py            # FastMCP stdio server; operates directly on RecordStore + SummaryStore
  _skills/               # Canonical skill files vendored as package data
    strata/Skill.md      # CC skill: orientation / first-time use
    strata-worker/Skill.md  # CC skill: parametric worker — reads STRATA_AGENT_SCOPE/SKILL
    strata-inspect/Skill.md # CC skill: read-only browser
  _migrations/           # SQLite schema migrations (package data)
  _templates/            # Starter fleet.yaml templates (package data)
  _ui/                   # Strata Console (package data; no build step — Babel-standalone)
    index.html           # Entry point; served at /ui/index.html
    app.jsx              # Root app: pages, addresses, backend polling
    atoms.jsx            # Shared UI atoms (Icon, Field, Toast, Modal …)
    ds.jsx               # Design system components, on window.DS
    ds-words.json        # The label and explanation of each state and kind
    reference.html       # Every ds.jsx component in every state; served at /ui/reference.html
    graph.jsx            # The main screen: scope graph, list view and side panel
    graph-layout.js      # Where the graph puts each scope and how it cuts long names
    scope-panel.jsx      # A scope's panel beside the graph: its tabs, About, and the search results
    scope-parts.jsx      # What the panel's tabs share: reads, long lists, rows
    scope-holds.jsx      # The Holds tab, and a directive's details with Replace and Retire
    scope-reads.jsx      # The Agents see and Publishes tabs
    scope-record.jsx     # The Record tab
    scope-detail.jsx     # The scope page of 1.25; 1.26 no longer links to it
    settings.jsx         # Settings screen (every setting, and this browser's display)
    store.js             # API client (fetch /scopes, /scopes/{id}/summary)
    atlas.css            # Atlas design system tokens + component classes
    favicon.svg          # The page's icon in the browser tab
    vendor/              # React, Babel and Lucide as published, with their licences
  project_config.py      # .strata/config.toml walk-up loader (ADR 0005 Decision 2)
.claude/
  skills/
    strata/              # CC skill (copy used in Strata-repo sessions)
    strata-worker/       # CC skill (copy used in Strata-repo sessions)
    strata-inspect/      # CC skill (copy used in Strata-repo sessions)
.mcp.json.example        # Example .mcp.json (the shape `strata register` writes)
tests/                   # pytest suite
src/strata/_templates/   # Bundled starter fleets (dev-team.yaml is the default seed;
                          #   minimal.yaml/research-group.yaml/support-org.yaml also ship)
Makefile                 # Common tasks (install / test / lint / run / migrate / bootstrap / smoke)
pyproject.toml           # Project metadata + deps + ruff/pytest config
```

---

## Running Strata in Claude Code

<!-- description: Running the server from a clone of the repository, with a worked example of several sessions. -->

The MCP server operates directly on the SQLite record store and summary files
(ADR 0004 Decision 1, "embedded mode"). The FastAPI backend is the Console UI
layer; running `strata start` is required only to view the UI. The agent loop
— contributions, scope-manager judgments, perspective reads — works whether
the backend is up or down.

> **Entitlement-scoped reads (ADR 0006 D3/D4):**
> `strata_read_perspective`, `strata_read_scope_summary`, and
> `strata_read_scope_record` default to your bound scope
> (`STRATA_AGENT_SCOPE`) when called with no `scope_id`. An explicit
> `scope_id` for `strata_read_scope_summary` reaches your bound scope, its
> inter-stratum ancestors, and any scope referenced by a scope on that chain
> via a reference edge — at any stratum distance, per ADR 0010 (context
> surface); `strata_read_scope_record` and `strata_read_perspective`'s target
> stay chain-only — records audit the authority that binds you, and a
> perspective composes your own chain, not a peer's. `strata_read_perspective`
> itself composes those same chain-referenced scopes in as labelled,
> non-binding `peer_reference` layers (`binding: false`) alongside the chain's
> `self`/`ancestor` layers (`binding: true`) — a referenced scope's directives
> inform the reader but never bind them. Unreferenced scopes and descendants
> stay refused everywhere.
> This supersedes the old HTTP-parity note for `strata_read_scope_record`:
> it now loads the fleet on every call to run this check, so reading your
> own scope's record while it has no rows still returns the empty record
> shape (`{"contributions": [], "judgments": []}`), but a scope outside your
> entitled surface raises instead of silently returning an empty record.

**For a foreign project**: use `strata register` (see
[Adding Strata to an existing project](#adding-strata-to-an-existing-project)
above). The steps below are for developing on Strata itself.

### 1. Start the backend (optional — Console UI only)

```bash
strata start
```

The backend is only required if you want the browser Console UI at
<http://127.0.0.1:8000/>. MCP tool calls work with or without it.

### 2. Register the MCP server in Claude Code

After running `strata register`, `.mcp.json` at the repo root already
contains the correct `mcpServers.strata` entry — that's the file Claude Code
actually reads for project-scoped MCP servers, not `.claude/settings.json`.
**This applies to the Strata repo itself too**: without a discoverable
`.strata/config.toml` the MCP server still starts (soft-start, ADR 0005 D5
dated addendum), but every memory tool stays gated with an actionable error
naming the missing config until one exists and the server is restarted — so
for developing on Strata run `strata register` once from the repo root — it
is strictly additive, and the created `.strata/` workspace is gitignored.
The `.mcp.json` entry it merges is:

```json
{
  "mcpServers": {
    "strata": {
      "command": "strata-mcp",
      "env": {}
    }
  }
}
```

The seeded fleet has one scope, so an unset `STRATA_AGENT_SCOPE` auto-binds
to it (see [Binding past one scope](#binding-past-one-scope)) — nothing to export
before launching `claude`. Once you add scopes, set `STRATA_AGENT_SCOPE` and
`STRATA_AGENT_SKILL` in the shell before launching. Storage paths are read
from `.strata/config.toml`.

`STRATA_AGENT_SKILL` is a skill identifier recorded in provenance and
**validated against the scope's `permitted_skills`** in `fleet.yaml` (when
that list is set and there's a mismatch, the server still starts — soft-start
— but every memory tool stays gated until bound to a permitted skill via
`strata_bind`). It does not select a Claude Code skill file — **the same
generic CC skill (`strata-worker`) works for any role at any scope**.

### 3. Invoke a skill

The repo ships three CC skills under `.claude/skills/`:

| Skill | What it does |
|---|---|
| `/strata` | First-time orientation: shows the fleet, helps you pick a role, points you to the next skill. Use once. |
| `/strata-worker` | Binds the current CC session as a worker at `STRATA_AGENT_SCOPE`. Reads the perspective, contributes observations as `context`, contributes decisions as `directive`, cites memory back to you. **The main skill you'll use.** |
| `/strata-inspect` | Read-only browser. Use when you want to look around without acting. |

### 4. Worked example (multi-session)

Three terminals, three different roles, one shared Strata:

```bash
# Terminal 1 — backend
strata start

# Terminal 2 — architect (skills must be permitted for the scope in fleet.yaml;
# the dev-team template permits code-writer + evidence-summarizer here)
STRATA_AGENT_SCOPE=g_arch     STRATA_AGENT_SKILL=code-writer   \
STRATA_AGENT_SESSION_ID=sess_arch  claude
# Then in the CC session:  /strata-worker

# Terminal 3 — backend developer
STRATA_AGENT_SCOPE=g_backend  STRATA_AGENT_SKILL=code-writer   \
STRATA_AGENT_SESSION_ID=sess_dev   claude
# Then in the CC session:  /strata-worker
```

Each session contributes to the same backend. The developer captures
implementation patterns as `context`; the architect ratifies recurring
patterns into `directive`s that bind everyone below. Watch the state
evolve in <http://127.0.0.1:8000/> (the Console UI) or run `strata
summary g_arch` from a fourth terminal.

**Several terminals on one machine are safe, even without the backend
running.** Every `claude` session above talks to its own `strata-mcp`
process, and two of those processes — or a process and the optional Console
backend — can end up contributing to the same scope at the same time. Each
holds its own per-scope lock file under `.strata/.locks/` for the moment it
takes to append a contribution and, separately, for the moment it takes to
judge one — the OS enforces that only one process holds a given lock file at
a time, so two contributions to the same scope can never interleave and
leave the summary out of sync with the record (ADR 0012). Nothing extra to
start or configure: the lock files are created on demand next to your
`strata.db`, so this holds whether or not `strata start` is running.
(Windows: `strata-mcp` still serializes concurrent contributions inside one
process; across processes it does not — see ADR 0012.)

---

## Developing

<!-- description: How to set up a development environment and run the tests. -->

Working on Strata itself (not just using it) needs a clone of this repo,
not a `pipx install`:

```bash
git clone https://github.com/oren198/Strata.git
cd Strata
make install        # editable install + dev extras (pip install -e ".[dev]")
```

If you prefer an isolated virtual environment first:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
make install
```

### Run the tests

```bash
make test         # full suite (scope-manager mocked — no API key needed)
make smoke        # end-to-end smoke (bootstrap → contribute → summary)
make lint         # ruff check + ruff format --check
```

To run the (skipped-by-default) integration test that hits the real
Anthropic API:

```bash
STRATA_RUN_INTEGRATION=1 ANTHROPIC_API_KEY=... pytest tests/test_scope_manager.py -v
```

The original `make` targets (`make migrate`, `make bootstrap`, `make run`,
`make test`, `make lint`, `make smoke`) all still work against a repo clone
and are the fastest path when hacking on Strata itself.

---

## Git workflow

<!-- description: The branches of the repository and how changes reach a release. -->

- `main` — the last verified version of Strata.
- `dev` — the integration branch. All feature work merges here first.
- `feature/*` — branched from `dev`, merged back into `dev` via PR.
- Releases are PRs from `dev` → `main`.

---

## Architecture decisions

<!-- description: The recorded architecture decisions, one line for each. -->

ADRs live under `docs/adr/`. Each captures a hard-to-reverse decision with
context, alternatives, and consequences. The future direction —
principles plus the next horizons — is in [`docs/ROADMAP.md`](https://github.com/oren198/Strata/blob/main/docs/ROADMAP.md).

Current ADRs:

- [0001 — V1 architecture](https://github.com/oren198/Strata/blob/main/docs/adr/0001-v1-architecture.md): local Python
  backend, SQLite + markdown storage, Claude Code as the initial agent
  runtime, scope-manager hosted as backend-spawned LLM judgment calls
  (see [Environment variables](#environment-variables) for today's
  provider-generic judge configuration).
- [0002 — Fleet config source of truth](https://github.com/oren198/Strata/blob/main/docs/adr/0002-fleet-config-source-of-truth.md):
  `fleet.yaml` is canonical; SQLite holds only contributions and judgments;
  scope lifecycle (`active`/`archived`); per-scope skill declarations.
- [0003 — `strata launch` CC binding](https://github.com/oren198/Strata/blob/main/docs/adr/0003-strata-launch-cc-binding.md):
  frictionless `(scope, skill, session_id)` binding via a single CLI command
  that validates, resolves, and `execvp`s `claude`.
- [0004 — H2 foundations](https://github.com/oren198/Strata/blob/main/docs/adr/0004-h2-foundations.md): embedded mode
  (MCP server direct-store access), manager composition, lazy refresh, bounded
  summaries.
- [0005 — Brownfield install](https://github.com/oren198/Strata/blob/main/docs/adr/0005-brownfield-install.md): `strata register`
  two-command onboarding, per-project `.strata/config.toml` discovery, `strata-mcp`
  console script, skills as package data, honest provenance enforcement.

---

## License

<!-- description: The license Strata is published under. -->

See [`LICENSE`](https://github.com/oren198/Strata/blob/main/LICENSE).
