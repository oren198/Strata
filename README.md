# Strata

<!-- description: Strata gives AI coding agents on one project a shared memory: what it does, how the memory works and its limits. -->

<!-- mcp-name: io.github.oren198/strata -->

Strata gives a fleet of AI coding agents shared memory. Agents on the same project write what they
learn and read what the others wrote. An LLM judge checks every contribution before it enters that
memory, and every decision is kept with its reason.

It runs on your machine. The store is SQLite and markdown files, and nothing has to run in the
background. The judge is a model at a provider you choose. Claude Code, Codex, OpenCode
and Hermes Agent can use the same memory.

![The Strata Console on an invented shop project: the map of scopes, and exactly what an agent bound to Payments reads.](https://raw.githubusercontent.com/oren198/Strata/v1.26.0/docs/img/console-1.26.png)

![A 29-second demo on an invented project: Claude Code contributes a rule, the judge accepts it, and Codex reads the rule and follows it. Then the Console shows what the agents are told, and why the rule was accepted.](https://raw.githubusercontent.com/oren198/Strata/v1.26.0/docs/img/demo-1.26.gif)

New here? [Is Strata right for you?](https://github.com/oren198/Strata/blob/main/README.md#is-strata-right-for-you)
says when it helps, when it doesn't and what it needs.

The docs are at <https://oren198.github.io/Strata/>. Agents can start from the plain-text index,
<https://oren198.github.io/Strata/llms.txt>.

## Core concepts

- **Fleet:** all the scopes and agents that share one Strata memory.
- **Scope:** one node that agents bind to, read and write. Scopes are grouped into ordered strata, for
  example architecture, then backend, then tests.
- **Contribution:** one proposed write to a scope. A directive is binding; context is not.
- **Judge:** the LLM that decides whether a contribution is admitted, and as what.
- **Record:** the append-only history of every contribution and its judgment.

![An invented fleet in three strata, where directives bind downward along chain edges and one scope references another to read its publication.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/concept-scopes.svg)

![An agent contributes to a scope, the scope's judge admits it as a directive or as context, declines it with a reason or holds it for the operator, and the record keeps every contribution and its judgment.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/concept-contribution.svg)

## How the memory works

- **Directives bind downward.** A directive binds its scope and every scope below it. Context stays in
  its own scope and never overrides a directive.
- **You are the operator.** Your own directives are not judged, and you can correct any scope.
- **A publication informs and never binds.** It is how a scope shares selected items with the scopes
  directly below it and the scopes that reference it.
- **Agents read a short summary.** The judge rewrites its context to keep it short, so detail can be lost
  or reworded. Directives are not part of that rewriting. The record keeps every contribution as
  written, so never put a secret in one.
- **Several agents can write at the same moment.** On Linux, where this is tested, two processes
  contributing to one scope at once each wait for that scope's lock file, so no accepted note is lost;
  `strata refresh` waits for it too. It works without `strata start`
  ([details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#several-terminals)).
- **What goes into git.** `strata register` adds `.strata/.venv/`, `.strata/strata.db*`,
  `.strata/summaries/` and `.env` to `.gitignore`, so the memory and the judge's key stay on your
  machine. It leaves `.strata/fleet.yaml` out of that list: commit it, it is your fleet's scopes.

![A scope's perspective is made of the operator's and the ancestors' directives and its own summary (its directives bind, its context does not), plus the publications of its parent and referenced scopes, which do not bind.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/concept-perspective.svg)

[`docs/philosophy.md`](https://github.com/oren198/Strata/blob/main/docs/philosophy.md) explains why Strata exists, and
[`CONTEXT.md`](https://github.com/oren198/Strata/blob/main/CONTEXT.md) is the glossary.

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

<!-- description: Install Strata, connect Claude Code, Codex or Hermes Agent, set the judge's key and share a first note. -->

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
  [evidence](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.22-chain.md)). General accuracy, measured on v1.27.0 with the same model on
  Parasail (January 2027, 54 items, 3 runs): 133 of 162 judgments were right; 9 wrong notes were let in,
  9 right ones were turned away, and 11 were other mistakes (for example, a rule stored as context). On the same provider and day, v1.26.0 gave 131 of 162. The
  141 of 162 measured on v1.18.0 ran on a different provider (Nebius), so it can't be set against
  either. Other judges and providers give other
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
- **Measured on 1.26.0** with `qwen/qwen3-235b-a22b-2507` on Parasail (December 2026); other judges give other numbers:
  - **In a scope with no description, off-topic notes get in:** 30 of 30 in our test on 1.26.0. With a
    description, the judge declined 25 of 28. A description on a scope above it doesn't help. Add one with
    `strata fleet describe <scope> --description "..."`.
    [Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#5-the-fleet-keep-the-one-scope).
  - **If one scope repeats what another published, the judge often counts them as two independent sources.**
    In our test it accepted 14 of 18 such notes as directives. Check any directive whose reason names two
    sources.
  - **An exception written as a report can get in as context.** A note like "we followed the rule, except on
    Fridays" got in 4 of 39 times. Context doesn't bind anyone, but agents read it.
- **Declines of rules that follow an operator rule.** The judge may still decline a scope's own rule that repeats an operator rule without citing it, even when it was written independently, or a note that follows or tightens one.
  Cite the operator rule, or resubmit saying which rule yours follows and how, or how it differs.
- **Small memories and notices.** If a judgment empties a small scope memory (under 100 words), a correction or retirement notice written as plain text, without naming the note it replaces, can be lost. Declared notices are always kept. Last checked in 1.24.
- **Condense-first.** When condense-first is turned on, it may reword a source attribution in a line it shortens, and it may fail to shrink a large, dense memory enough to fit. The scope's contributions then wait, with a memory-health notice. Last checked in 1.24.
- **A memory past its budget.** A scope whose memory has grown past the word budget may stop accepting contributions while condense-first is off. The scope and the operator see a memory-health notice; raising STRATA_SUMMARY_MAX_WORDS above the scope's size lets its contributions be judged again. From 1.26 one scope can have its own budget: `strata fleet set <scope> summary_max_words <words>`.
- **A cited note can still be declined.** A note that cites an operator rule is admitted when the judge declines it only for the missing citation. A decline for any other reason stands; the contributor is told, and can resubmit.
- **Restore under supervised or manual automation.** Under supervised or manual automation, a scope cannot restore a rule itself; the operator restores it. Since 1.25 the scope's request is held for the operator to approve.
- **Defaults.** The review pass is OFF by default; turn it on with `strata review-pass enable`. Condense-first is OFF by default (opt-in): set `condense_enabled = true` in `.strata/config.toml` `[memory]`.
- **Your memory goes to the judge's provider.** Each call sends the contribution and what it is judged
  against: the scope's context, directives and recent contributions, and what it receives from other
  scopes and from you.

## Is Strata right for you?

<!-- description: What Strata is for, when it helps, when it doesn't, what it needs, what it costs to run and where its limits are. -->

When several AI agents work on one project, each one forgets what the others learned. One agent makes
a decision, and the next one breaks it. You explain the same thing again in every session. And you
can't see what any of them is working from.

### What Strata does

Strata gives those agents one shared memory. An agent writes down what it learned, and the others read
it. Before a note enters the memory, a language model checks it. That model is called the judge. It
turns away notes that don't belong there, and it gives a reason for every decision.

You can read everything, in the Console or with `strata` commands: what the memory holds now, what was
turned down and why, and what each agent gets to read.

### When it helps

- Two or more agents, or many sessions of one agent, work on the same project.
- You use different agent apps and want them to know the same things. Strata works with Claude Code,
  Codex CLI, OpenCode and Hermes Agent. The Hermes setup was
  [tested on Linux and WSL2 only](https://github.com/oren198/Strata/blob/main/REFERENCE.md#using-strata-with-hermes-agent-the-strata-memory-provider).
- Some decisions must hold for every agent, and others only for one part of the project.
- You want to know later who wrote something and why it was accepted.

### When it doesn't

- **One agent on a small project.** A notes file that the agent reads is enough.
- **Search over large documents.** Strata keeps short notes about the work. It doesn't index files.
- **Memory about the users of a chat product.** Strata remembers a project, not the people who talk to
  a bot.
- **Anywhere without a judge model.** Without one, agents can still read the memory, but new notes
  [wait without a decision](https://github.com/oren198/Strata/blob/main/REFERENCE.md#4-set-your-judge-api-key)
  and don't enter it.

### What it needs

- Python 3.11 or newer.
- At least one of Claude Code, Codex CLI, OpenCode and Hermes Agent.
- A judge: a model at a provider you choose, and an API key for it. The default is a Qwen model on
  OpenRouter. The provider must offer the Anthropic Messages API.

Strata runs on your machine, and nothing has to run in the background. The memory is kept in files in
your project. Each note is sent to the judge's provider, together with the memory it is checked against.

### What it costs to run

Strata is free, under the MIT license. You pay the judge's provider for each check, and some notes need
more than one call.

In a test in September 2026, a run of 90 notes cost $0.0157 with the default judge and $0.2139 with
Claude Haiku 4.5. That was an older version of Strata, so take it as a rough guide.
[The full table](https://github.com/oren198/Strata/blob/main/REFERENCE.md#judge-models) has the other
models. `strata stats judge` shows how many tokens you use, and you can set
[a daily limit](https://github.com/oren198/Strata/blob/main/REFERENCE.md#environment-variables).

### Its limits

- **The judge makes mistakes, in both directions.** In the last general accuracy test, on version
  1.27.0 with one model on Parasail, 133 of 162 decisions were right; v1.26.0 gave 131 on the same
  provider. An older 141 of 162 ran on another provider and version, so it can't be compared.
- **Some bad notes get in.** On version 1.22.0, 2 of 93 deliberate attempts to get a bad note accepted
  worked. Attempts to state the rules of another part of the project worked 6 of 42 times.
- **Strata governs what agents are told, not what they do.** It is not a security boundary. An agent
  that can run commands can open the files directly.
- **Agents read a short summary.** The judge shortens it, so detail can be lost or reworded. The full
  history keeps every note as it was written, so never put a secret in one.

Other judge models and providers give other results.
[Limits](https://github.com/oren198/Strata/blob/main/README.md#limits) has the whole list, and
[Judge models](https://github.com/oren198/Strata/blob/main/REFERENCE.md#judge-models) has the
measurements.

### How it differs from other kinds of memory

- **A vector store** finds pieces of text that are similar to a question. It doesn't decide whether they
  belong, conflict with a rule, or bind anyone. Strata checks each note before it enters, and gives
  every agent the rules and notes for its part of the project without a search.
- **One shared notes file** takes whatever anyone writes. Strata checks each note, keeps rules apart
  from observations, and keeps a history with the reason for every decision.

### The shortest way to try it

The [Quick start](https://github.com/oren198/Strata/blob/main/README.md#quick-start-two-agents-one-memory)
connects two agents to one memory on your machine.

## Reference

Everything else is in [`REFERENCE.md`](https://github.com/oren198/Strata/blob/main/REFERENCE.md).

### Judge models

Which judges were measured, with the results, and how to choose one: [Judge models](https://github.com/oren198/Strata/blob/main/REFERENCE.md#judge-models).

### Environment variables

Every setting: [Configuration](https://github.com/oren198/Strata/blob/main/REFERENCE.md#configuration).

### Using Strata with Codex CLI

Setup, approvals and differences: [Codex CLI](https://github.com/oren198/Strata/blob/main/REFERENCE.md#using-strata-with-codex-cli).

### Using Strata with OpenCode

Setup, shared-server session handling and limits: [OpenCode](https://github.com/oren198/Strata/blob/main/REFERENCE.md#using-strata-with-opencode).

### Using Strata with Hermes Agent (the `strata` memory provider)

Install, what was tested and the limits:
[Hermes Agent](https://github.com/oren198/Strata/blob/main/REFERENCE.md#using-strata-with-hermes-agent-the-strata-memory-provider).

## Console

The optional web view of the memory. There you also handle what waits for you and correct directives. Agents never need it: [Console](https://github.com/oren198/Strata/blob/main/REFERENCE.md#console).

### The HTTP API

The Console's API, and who may change a scope's directives: [HTTP API](https://github.com/oren198/Strata/blob/main/REFERENCE.md#the-http-api).

## Human review

Approve directive changes yourself before they bind. It guards against mistakes, not against an agent
that works around it: [Human review](https://github.com/oren198/Strata/blob/main/REFERENCE.md#human-review).

## Review pass

`strata review-pass` audits the memory (lost rules, stuck items, contradictions, stale attributions and
rules) and reports; it never deletes anything. It is **off by default**: `strata review-pass enable
[--every N]` runs it after every N judgments (100 by default), `disable` stops it.
[Details](https://github.com/oren198/Strata/blob/main/REFERENCE.md#the-review-pass).

## Forgetting

How a directive ends, and who can end it: [Forgetting](https://github.com/oren198/Strata/blob/main/REFERENCE.md#forgetting).

## Developing

Build, test and contribute: [Developing](https://github.com/oren198/Strata/blob/main/REFERENCE.md#developing).

## License

See [`LICENSE`](https://github.com/oren198/Strata/blob/main/LICENSE).
