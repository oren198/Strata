# Quick start: two agents, one memory

The first run this release is built around: **two terminals on one machine, a
Claude Code session and a Codex session bound to the same scope.** One session
learns something and writes it back; the judge admits or declines it, with a
reason you can read; the other session acts on it next time. You can see what
the fleet believes, where each belief came from, and what was kept out.

The engine is embedded — the MCP server applies migrations and opens storage
itself on first use, so nothing needs to run in the background. `strata start`
exists for one reason, the **Console** (step 7); agents never depend on it.

## 1. Prerequisites

- **Python 3.11 or newer** (`strata-mem` declares `requires-python >=3.11`).
  Check: `python3 --version`. On an older interpreter the install refuses rather
  than half-installing — checked on Python 3.10.12: `pip install` stops with
  `ERROR: Package 'strata-mem' requires a different Python: 3.10.12 not in
  '>=3.11'`, and `pipx install --python <3.10 interpreter>` stops with "The Python
  you named does not satisfy '>=3.11'". pipx builds the isolated env from the
  interpreter pipx itself runs on, so that is the one that must be 3.11+. No
  Python 3.11+? See
  [No Python 3.11+ globally?](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#no-python-311-globally-use---bootstrap-venv).
- **Claude Code and Codex CLI**, both installed and logged in (`claude` and
  `codex` on your `PATH`). The register step below wires whichever it finds; this
  quickstart wires both.
- **A judge API key.** The default judge runs on OpenRouter, so get an
  **OpenRouter key** at [openrouter.ai/keys](https://openrouter.ai/keys). An
  Anthropic key, or any other endpoint that speaks the Anthropic Messages API,
  works too (see [step 4](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#4-set-your-judge-api-key)).

## 2. Install

```bash
pipx install strata-mem      # strata + strata-mcp on PATH, in an isolated env
```

`pipx` is the supported install; if you don't have it, [pipx's installation page](https://pipx.pypa.io/stable/installation/) says how to get it on each system. `pip install strata-mem` inside a Python 3.11+
virtualenv also gives you working `strata` and `strata-mcp` commands (checked with
`python3.11 -m venv` + `pip install`); then run `strata` from that environment, or
put its `bin/` on `PATH`, because the registered hooks call bare `strata`. `uv` was
not checked, so nothing is claimed for it. If another `strata` is already on your
`PATH` (an older pipx install, say), see [Troubleshooting](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#troubleshooting).

## 3. Register — wiring both harnesses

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

See [What `strata register` does](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#what-strata-register-does) for the full list.

## 4. Set your judge API key

The default judge is `qwen/qwen3-235b-a22b-2507` on OpenRouter, so the key is an
**OpenRouter key** ([openrouter.ai/keys](https://openrouter.ai/keys)). To judge with
Anthropic instead, use an Anthropic key — see [Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models).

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

The v1.18.0 numbers in [Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models) were measured pinned to Nebius. Alibaba, which earlier releases were measured on, stopped serving this model on OpenRouter on 2026-10-10. `strata doctor` shows which provider is pinned.

**With Codex, use the `.env` file, not an export.** Codex starts its MCP server with
only the `[mcp_servers.strata.env]` table from its own config, not your shell's
environment, so an exported key never reaches it and Codex's contributions go
unjudged. The project `.env` is how the key reaches Codex's server. For Claude Code
alone, `export JUDGE_API_KEY=sk-...` in the shell you launch it from also works.

(The older `ANTHROPIC_API_KEY` / `STRATA_ANTHROPIC_API_KEY` names still work as a
deprecated fallback — see [Environment variables](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#environment-variables).)

Without a key, reads work, but a contribution is recorded with **no verdict**: the
tool returns an error saying the scope-manager cannot judge without a key, and the
contribution shows in `strata record` as "judge errored". Once a key is set (restart
the harness so the server sees it), `strata_rejudge` gives it its verdict.

## 5. The fleet: keep the one scope

`.strata/fleet.yaml` is seeded with one scope, `g_root`. Keep it: one scope is a
complete, working setup, and it is what both terminals bind to. With exactly one
scope, an unset `STRATA_AGENT_SCOPE` auto-binds to it, so **you export nothing**
for either harness. Grow the fleet later, when real roles emerge (edit
`.strata/fleet.yaml` and validate with `strata bootstrap`, or edit it in the
Console); binding becomes an explicit choice once there are two or more scopes —
see [Binding past one scope](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#binding-past-one-scope).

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

## 6. Two terminals, same project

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

## 7. See what the fleet believes

From the project directory:

```bash
strata stats writeback     # write-back rate by harness: who contributed, who closed out, who stayed silent
strata summary g_root      # what the scope currently holds
strata record g_root       # every contribution and its judgment, with reasons
strata start               # serve the Console at http://127.0.0.1:8000/
```

`strata stats writeback` counts ended sessions by default (`--include-open`
adds the rest); its output says what write-back rate and *accounted for* mean.

In the Console (`strata start`; see [Console](https://oren198.github.io/Strata/1.27.0/reference/console.md)), three read-only views
show the demo's claims: a scope's **Agents see** tab (exactly what an agent bound to it
receives — the perspective), its **Record** tab (the full contribution record with each
judgment and its reasoning) and **History**, filtered to Declined (everything the judge declined,
with the reason). Stop it with `Ctrl+C` — nothing else depends on it.

## Binding past one scope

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
([`strata launch`](https://oren198.github.io/Strata/1.27.0/reference/more-commands.md#strata-launch--frictionless-cc-session-binding-adr-0003)).
`strata launch` does not launch Codex.

## Troubleshooting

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
