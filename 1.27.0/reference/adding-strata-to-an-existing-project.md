# Adding Strata to an existing project

The [Quick start](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md) commands work on an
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

## What `strata register` does

`strata register` is strictly additive — it never overwrites files you've already edited.

By default it wires **every harness it finds on this machine**: it detects
Claude Code (the `claude` binary on `PATH`, or a `~/.claude` directory) and
Codex CLI (the `codex` binary, or `~/.codex`) independently, and wires
whichever of those are present — one or both. Pass `--harness claude-code`
or `--harness codex` (repeatable) to narrow to specific harnesses instead of
detecting. OpenCode is wired only when named (`--harness opencode`): when plain
`strata register` finds it (the `opencode` binary, or `~/.config/opencode` or
`~/.local/share/opencode`), it prints one line saying so and how to add it, and
writes nothing for it. If neither is detected (a bare CI machine, a container), it wires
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
  [Memory-freshness Stop-hook](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#memory-freshness-stop-hook)); installs a
  `SessionStart` hook the same way (`.claude/hooks/strata-session-start-hook`),
  which tells the agent to read its perspective first; adds `permissions.deny`
  rules for the files in `.strata/` to `.claude/settings.json`. If an earlier
  Strata release had written the `mcpServers.strata` entry into
  `.claude/settings.json` (a location Claude Code never reads for MCP
  servers), register migrates it into `.mcp.json` and prints a "moved" line;
  a hand-edited legacy entry is left in place with a note instead.
- **codex** — merges Strata into Codex CLI's own `config.toml` and seeds
  `AGENTS.md` with a short memory-moves block — see
  [Using Strata with Codex CLI](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-codex-cli).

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

## After registration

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
your harness? Run `strata start` — see [Console](https://oren198.github.io/Strata/1.27.0/reference/console.md). It's optional and
nothing else depends on it.

Something not working? Run `strata doctor` — it checks your project config,
DB, `fleet.yaml`, harness wiring (MCP entry, Stop hook, skills/config), agent
binding env vars, and that the `strata` on your `PATH` is the install that
registered the project, in one pass, entirely offline (no backend needs to be
running), and tells you exactly what to fix.

## `.strata/config.toml` vs `.strata-role`

Two per-project files, two independent jobs:

- **`.strata/config.toml`** — storage paths (DB, fleet YAML, summaries dir).
  Created by `strata register`. Machine-oriented; says **where memory lives**.
- **`.strata-role`** — an optional default `(scope, skill)` binding for
  `strata launch` (see below). Created by hand, committed to git; says
  **who you are by default**.

Neither implies the other: you can have storage configured with no default
role (`strata launch` prompts interactively), or a role file pointing at a
scope that resolves storage from `config.toml` as usual.

## Checking for skill updates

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

## Memory-freshness Stop-hook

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

## Read signaling (issue #234)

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

## No Python 3.11+ globally? Use `--bootstrap-venv`

If `pipx` can't find Python 3.11+ (locked-down corporate environment), use:

```bash
strata register --bootstrap-venv
```

This creates `.strata/.venv/` with strata installed, and updates `.mcp.json`
to point at the absolute venv path. The `.strata/.venv/` directory is gitignored
automatically. Note: this downloads ~100MB of Python deps.

## Using Strata with Codex CLI

```bash
strata register --harness codex
```

Plain `strata register` already wires Codex when it detects it on the
machine (see [What `strata register` does](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#what-strata-register-does)); use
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
   — see [Memory-freshness Stop-hook](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#memory-freshness-stop-hook)). Whether the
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

## Using Strata with OpenCode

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

## Using Strata with Hermes Agent (the `strata` memory provider)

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
   [step 4](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#4-set-your-judge-api-key).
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
[`integrations/hermes/plugin/strata/README.md`](https://github.com/oren198/Strata/blob/main/integrations/hermes/plugin/strata/README.md).

## Undoing it: `strata unregister`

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
