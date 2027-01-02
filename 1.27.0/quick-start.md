# Quick start

## Install and run

You need Python 3.11 or newer, an API key for the judge, and at least one of Claude Code, Codex CLI,
OpenCode and Hermes Agent.

```bash
pipx install strata-mem
```

No `pipx` yet? Its own page says how to install it on each system: <https://pipx.pypa.io/stable/installation/>.
If `strata` clashes with another tool on your PATH, the same command is also installed as `strata-cli`.
If you install into a virtual environment instead of with `pipx`, keep that environment's `bin/` on
your `PATH` so registered hooks and MCP entries can find `strata`.

Strata is also listed on [Glama](https://glama.ai/mcp/servers/oren198/Strata), where you can browse its tools.

## Quick start: two agents, one memory

Two terminals on one machine, a Claude Code session and a Codex session on the same scope. One learns
something, and the other acts on it.

**1. Register your project.** This wires both harnesses and creates a fleet with one scope, `g_root`.

```bash
cd your-project                # a project root: it has .git, pyproject.toml, ...
strata register --harness claude-code --harness codex
```

The folder needs a project marker: `.git`, `pyproject.toml`, `package.json`, `Cargo.toml` or `go.mod`.
Without one, `strata register` asks whether to go on. With nobody at the terminal it stops and changes
nothing. In a new folder, run `git init` first.

In a terminal, `strata register` also asks once what the first scope's memory is for; a blank answer is
fine, and `--description "..."` sets it. Give one: the judge measures relevance
against it, and in a scope with no description off-topic notes get in (30 of 30 in our test on 1.26.0;
with a description the judge declined 25 of 28).

**2. Set the judge's key** in a `.env` file at the project root. `strata register` adds `.env` to
`.gitignore`. The default judge runs on OpenRouter ([get a key](https://openrouter.ai/keys)).

```
JUDGE_API_KEY=sk-or-...
```

In a terminal, `strata register` asks for the key and saves it for you. With nobody at the terminal it
doesn't ask. When it gets no key, it leaves `.env` as it was, or doesn't create it, and prints how to
add the key later.

If Strata recognises that your judge key belongs to a different provider than `JUDGE_BASE_URL`, it doesn't send it. It can't recognise every mismatch.

**3. Open both agents** in the project folder, each in its own terminal: `claude` and `codex`.

- **Claude Code** asks whether you trust the folder, and then about a new MCP server. Pick *Yes, I trust
  this folder* and *Use this MCP server*. The highlighted default of the second question leaves the
  session without memory. A person has to accept both.
- **Codex** asks you to review hooks. Pick *Trust all and continue*. Allow the Strata tools when it
  asks.

**4. Try it.** Tell Claude Code one decision worth keeping and ask it to contribute it. You see the
judge's verdict. Then ask Codex about that topic.

**5. See what the fleet believes:**

```bash
strata summary g_root      # what the scope holds now
strata record g_root       # every contribution, with the judge's decision and reason
strata attention           # faults and decisions that wait for you
strata start               # the Console, at http://127.0.0.1:8000/
```

**Using Hermes Agent?** Run `strata register` in your project, do step 2, then install the plugin into
your Hermes profile. It asks for the scope (`g_root` here) and the project folder.

```bash
hermes -p <profile> plugins install https://github.com/oren198/Strata#integrations/hermes/plugin/strata
```

The [full walkthrough](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md) covers every prompt, other setups and
fleets with more than one scope.

## Troubleshooting

Run `strata doctor` first. It checks the setup and names the fix for each failure. The
[full list](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#troubleshooting) has the rest.
