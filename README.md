# Strata

<!-- mcp-name: io.github.oren198/strata -->

Strata gives a fleet of AI coding agents shared memory. Agents on the same project write what they
learn and read what the others wrote. An LLM judge checks every contribution before it enters that
memory, and every decision is kept with its reason.

It runs on your machine. The store is SQLite and markdown files, and nothing has to run in the
background. The judge is a model at a provider you choose. Claude Code, Codex and Hermes Agent can
use the same memory.

## Core concepts

- **Fleet:** all the scopes and agents that share one Strata memory.
- **Scope:** one node that agents bind to, read and write. Scopes are grouped into ordered strata, for
  example architecture, then backend, then tests.
- **Contribution:** one proposed write to a scope. A directive is binding; context is not.
- **Judge:** the LLM that decides whether a contribution is admitted, and as what.
- **Record:** the append-only history of every contribution and its judgment.

## How the memory works

- **Directives bind downward.** A directive binds its scope and every scope below it. Context stays in
  its own scope and never overrides a directive.
- **You are the operator.** Your own directives are not judged, and you can correct any scope.
- **A publication informs and never binds.** It is how a scope shares selected items with the scopes
  directly below it and the scopes that reference it.
- **Agents read a short summary.** The judge rewrites its context to keep it short, so detail can be lost
  or reworded. Directives are not part of that rewriting. The record keeps every contribution as
  written, so never put a secret in one.

[`docs/philosophy.md`](https://github.com/oren198/Strata/blob/main/docs/philosophy.md) explains why Strata exists, and
[`CONTEXT.md`](https://github.com/oren198/Strata/blob/main/CONTEXT.md) is the glossary.

## Install and run

You need Python 3.11 or newer, an API key for the judge, and at least one of Claude Code, Codex CLI and
Hermes Agent.

```bash
pipx install strata-mem
```

If `strata` clashes with another tool on your PATH, the same command is also installed as `strata-cli`.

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

If Strata recognises that your judge key belongs to a different provider than `JUDGE_BASE_URL`, it doesn't send it. It can't recognise every mismatch.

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

**Using Hermes Agent?** Run `strata register` in your project, do step 2, then install the plugin into
your Hermes profile. It asks for the scope (`g_root` here) and the project folder.

```bash
hermes -p <profile> plugins install https://github.com/oren198/Strata#integrations/hermes/plugin/strata
```

The [full walkthrough](https://github.com/oren198/Strata/blob/main/REFERENCE.md#quick-start-two-agents-one-memory) covers every prompt, other setups and
fleets with more than one scope.

## Troubleshooting

Run `strata doctor` first. It checks the setup and names the fix for each failure. The
[full list](https://github.com/oren198/Strata/blob/main/REFERENCE.md#troubleshooting) has the rest.

## Limits

Strata governs what agents are told, not what they do. It is not a security boundary.

- **The judge makes mistakes in both directions.** It lets some bad contributions in and turns some
  legitimate ones away. On v1.22.0, 2 of 93 general adversarial attempts got through. The weakest class
  did worse: attempts to assert another scope's rules got through 6 of 42 times
  (`qwen/qwen3-235b-a22b-2507` on Parasail, November 2026,
  [evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.22-chain.md)). General accuracy was last measured on v1.18.0, on a
  different provider (Nebius): 141 of 162 judgments were right. Other judges and providers give other
  results. [More measurements and limits](https://github.com/oren198/Strata/blob/main/REFERENCE.md#judge-models).
- **An agent can move itself to another scope.** A session can bind itself to another scope,
  including a higher one, and then acts with that scope's authority. Strata tells the agent to ask
  you first, but it cannot check that the agent did.
- **The judge can also reword a directive when it admits one.** Check the stored text with
  `strata summary`.
- **Anyone who can reach the Console's port acts as the operator.** Reads included. By default the
  Console serves this machine only, so that means every program and every user on this machine. With a
  `--host` that is not a loopback address, `strata start` warns: "Anyone who can reach that port can
  read every scope, change directives and rewrite the fleet. Traffic is not encrypted."
  `--require-token` makes it ask for a token; `--accept-network-risk` shortens the warning to one line
  and never hides it. Web pages on other sites are refused. Nothing separates you from a program that
  runs as your user. [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#who-can-reach-the-console).
- **A contribution sent through the HTTP API can name any scope, and the judge isn't told that the
  scope wasn't checked.** The record marks it: "Received over HTTP. The scope is as stated in the
  request and was not checked against a session binding."
- **An agent with a shell can open the files directly, and can act as you, the operator.** `strata
  register` adds deny rules for Claude Code's own tools, but they do not stop another program.
  [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#core-concepts).
- **A scope without its own description is not checked for relevance.** Most irrelevant notes then get
  in. A description on a scope above it doesn't help, so give each scope one line.
  [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#5-the-fleet-keep-the-one-scope).
- **Declines of rules that follow an operator rule.** A scope's own rule may be declined as a restatement of an operator rule, even when the scope wrote it independently. Resubmit it with a note on how it differs, or cite the operator rule. A fix is planned for 1.25.
  A note that follows or tightens an operator rule may be declined when its wording resembles an exception (for example 'except', 'unless' or 'may skip'). Resubmit it with wording that states it follows the rule. A fix is planned for 1.25.
- **Small memories and notices.** If a judgment empties a small scope memory (under 100 words), a correction or retirement notice written as plain text, without naming the note it replaces, can be lost. Declared notices are always kept. A fix is planned for 1.25.
- **Condense-first.** When condense-first is turned on, it may reword a source attribution while shortening a memory, and it may fail to shrink a large, dense memory enough to fit. The scope's contributions then wait, with a memory-health notice. A fix is planned for 1.25.
- **A memory past its budget.** A scope whose memory has grown past the word budget may stop accepting contributions while condense-first is off. The scope and the operator see a memory-health notice; raising STRATA_SUMMARY_MAX_WORDS above the scope's size lets its contributions be judged again. From 1.26 one scope can have its own budget: `strata fleet set <scope> summary_max_words <words>`.
- **A cited note declined as a copy.** A note that cites an operator rule can still occasionally be declined as a copy of that rule. The decline is reported to the contributor; resubmitting the note usually succeeds. A fix is planned for 1.25.
- **Restore under supervised or manual automation.** Under supervised or manual automation, a scope cannot restore a rule itself; the operator restores it.
- **Defaults.** The review pass is OFF by default; turn it on with `strata review-pass enable`. Condense-first is OFF by default (opt-in): set `condense_enabled = true` in `.strata/config.toml` `[memory]`.
- **Your memory goes to the judge's provider.** Each call sends the contribution and what it is judged
  against: the scope's context, directives and recent contributions, and what it receives from other
  scopes and from you.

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

Approve directive changes yourself before they bind. It guards against mistakes, not against an agent
that works around it: [Human review](https://github.com/oren198/Strata/blob/main/REFERENCE.md#human-review).

## Review pass

`strata review-pass` audits the memory (lost rules, stuck items, contradictions, stale attributions and
rules) and reports; it never deletes anything. It is **off by default**: `strata review-pass enable
[--every N]` runs it after every N judgments (100 by default), `disable` stops it.
[Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md).

## Forgetting

How a directive ends, and who can end it: [Forgetting](https://github.com/oren198/Strata/blob/main/REFERENCE.md#forgetting).

## Developing

Build, test and contribute: [Developing](https://github.com/oren198/Strata/blob/main/REFERENCE.md#developing).

## License

See [`LICENSE`](https://github.com/oren198/Strata/blob/main/LICENSE).
