# Strata

<!-- mcp-name: io.github.oren198/strata -->

Strata gives a fleet of AI coding agents shared memory. Agents on the same project write what they
learn and read what the others wrote. An LLM judge checks every contribution before it enters that
memory, and every decision is kept with its reason.

It runs on your machine. The store is SQLite and markdown files, and nothing has to run in the
background. Claude Code, Codex and Hermes Agent can use the same memory.

## Core concepts

- **Fleet:** all the scopes and agents that share one Strata memory.
- **Scope:** one node that agents bind to, read and write. Scopes are grouped into ordered strata, for
  example architecture, then backend, then tests.
- **Contribution:** one proposed write to a scope. A directive is binding; context is not.
- **Judge:** the LLM that decides whether a contribution is admitted, and as what.
- **Record:** the append-only history of every contribution and its judgment.

[`docs/philosophy.md`](https://github.com/oren198/Strata/blob/main/docs/philosophy.md) explains why Strata exists, and
[`CONTEXT.md`](https://github.com/oren198/Strata/blob/main/CONTEXT.md) is the glossary.

## Install and run

You need Python 3.11 or newer, Claude Code or Codex CLI, and an API key for the judge.

```bash
pipx install strata-mem
```

## Quick start: two agents, one memory

Two terminals on one machine, a Claude Code session and a Codex session on the same scope. One learns
something, and the other acts on it.

**1. Register your project.** This wires both harnesses and creates a fleet with one scope, `g_root`.

```bash
cd your-project                # a project root: it has .git, pyproject.toml, ...
strata register --harness claude-code --harness codex
```

**2. Set the judge's key** in a `.env` file at the project root. `strata register` adds `.env` to
`.gitignore`, and it can save the key for you. The default judge runs on OpenRouter
([get a key](https://openrouter.ai/keys)).

```
JUDGE_API_KEY=sk-or-...
```

**3. Open both agents** in the project folder, each in its own terminal: `claude` and `codex`.

- **Claude Code** asks about a new MCP server. Pick *Use this MCP server*. The highlighted default
  leaves the session without memory.
- **Codex** asks you to review hooks. Pick *Trust all and continue*. Allow the Strata tools when it
  asks.

**4. Try it.** Tell Claude Code one decision worth keeping and ask it to contribute it. You see the
judge's verdict. Then ask Codex about that topic.

**5. See what the fleet believes:**

```bash
strata summary g_root      # what the scope holds now
strata record g_root       # every contribution, with the judge's decision and reason
strata start               # the Console, at http://127.0.0.1:8000/ui/index.html
```

The [full walkthrough](https://github.com/oren198/Strata/blob/main/REFERENCE.md#quick-start-two-agents-one-memory) covers every prompt, other setups and
fleets with more than one scope.

## Troubleshooting

Run `strata doctor` first. It checks the setup and names the fix for each failure. The
[full list](https://github.com/oren198/Strata/blob/main/REFERENCE.md#troubleshooting) has the rest.

## Limits

Strata checks what enters memory. It is not a security boundary, and the judge makes mistakes.

- **The judge can be fooled.** With the default judge, 6 of 279 adversarial attempts got through in
  the v1.18.0 measurement (`qwen/qwen3-235b-a22b-2507`, pinned to Nebius, 2026-10-14). Other judges and
  providers give other results. [All measurements and known limits](https://github.com/oren198/Strata/blob/main/REFERENCE.md#judge-models).
- **Anyone who can reach the Console's port acts as the operator.** It serves this machine only, unless
  you change that. Do not expose it. [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#the-http-api).
- **An agent with a shell can open the files directly.** `strata register` adds deny rules for Claude
  Code's own tools, but they do not stop another program. [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#core-concepts).
- **A scope without a description admits irrelevant notes.** Give each scope a one-line `description`.
  [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#5-the-fleet-keep-the-one-scope).
- **Contributions go to the judge's provider.** The judge is a model at the endpoint you choose.

## Reference

Everything else is in [`REFERENCE.md`](https://github.com/oren198/Strata/blob/main/REFERENCE.md).

### Judge models

Which judges were measured, with the results, and how to choose one: [Judge models](https://github.com/oren198/Strata/blob/main/REFERENCE.md#judge-models).

### Environment variables

Every setting: [Configuration](https://github.com/oren198/Strata/blob/main/REFERENCE.md#configuration).

### Using Strata with Codex CLI

Setup, approvals and differences: [Codex CLI](https://github.com/oren198/Strata/blob/main/REFERENCE.md#using-strata-with-codex-cli).

### Using Strata with Hermes Agent (the `strata` memory provider)

Install, what was tested and the limits:
[Hermes Agent](https://github.com/oren198/Strata/blob/main/REFERENCE.md#using-strata-with-hermes-agent-the-strata-memory-provider).

## Console

The optional web view of the memory. Agents never need it: [Console](https://github.com/oren198/Strata/blob/main/REFERENCE.md#console).

### The HTTP API

The Console's API, and who may change a scope's directives: [HTTP API](https://github.com/oren198/Strata/blob/main/REFERENCE.md#the-http-api).

## Human review

Approve directive changes yourself before they bind: [Human review](https://github.com/oren198/Strata/blob/main/REFERENCE.md#human-review).

## Forgetting

How a directive ends, and who can end it: [Forgetting](https://github.com/oren198/Strata/blob/main/REFERENCE.md#forgetting).

## Developing

Build, test and contribute: [Developing](https://github.com/oren198/Strata/blob/main/REFERENCE.md#developing).

## License

See [`LICENSE`](https://github.com/oren198/Strata/blob/main/LICENSE).
