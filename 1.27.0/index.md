# Strata


Strata gives a fleet of AI coding agents shared memory. Agents on the same project write what they
learn and read what the others wrote. An LLM judge checks every contribution before it enters that
memory, and every decision is kept with its reason.

It runs on your machine. The store is SQLite and markdown files, and nothing has to run in the
background. The judge is a model at a provider you choose. Claude Code, Codex, OpenCode
and Hermes Agent can use the same memory.

![The Strata Console on an invented shop project: the map of scopes, and exactly what an agent bound to Payments reads.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/console-1.26.png)

![A 29-second demo on an invented project: Claude Code contributes a rule, the judge accepts it, and Codex reads the rule and follows it. Then the Console shows what the agents are told, and why the rule was accepted.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/demo-1.26.gif)

New here? [Is Strata right for you?](https://oren198.github.io/Strata/1.27.0/is-strata-right-for-you.md)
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
  ([details](https://oren198.github.io/Strata/1.27.0/reference/running-strata-in-claude-code.md#several-terminals)).
- **What goes into git.** `strata register` adds `.strata/.venv/`, `.strata/strata.db*`,
  `.strata/summaries/` and `.env` to `.gitignore`, so the memory and the judge's key stay on your
  machine. It leaves `.strata/fleet.yaml` out of that list: commit it, it is your fleet's scopes.

![A scope's perspective is made of the operator's and the ancestors' directives and its own summary (its directives bind, its context does not), plus the publications of its parent and referenced scopes, which do not bind.](https://raw.githubusercontent.com/oren198/Strata/v1.27.0/docs/img/concept-perspective.svg)

[`docs/philosophy.md`](https://github.com/oren198/Strata/blob/main/docs/philosophy.md) explains why Strata exists, and
[`CONTEXT.md`](https://github.com/oren198/Strata/blob/main/CONTEXT.md) is the glossary.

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
  results. [More measurements and limits](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models).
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
  runs as your user. [Details](https://oren198.github.io/Strata/1.27.0/reference/console.md#who-can-reach-the-console).
- **A contribution sent through the HTTP API can name any scope, and the judge isn't told that the
  scope wasn't checked.** The record marks it: "Received over HTTP. The scope is as stated in the
  request and was not checked against a session binding."
- **An agent with a shell can open the files directly, and can act as you, the operator.** `strata
  register` adds deny rules for Claude Code's own tools, but they do not stop another program.
  [Details](https://oren198.github.io/Strata/1.27.0/reference/core-concepts.md).
- **Measured on 1.26.0** with `qwen/qwen3-235b-a22b-2507` on Parasail (December 2026); other judges give other numbers:
  - **In a scope with no description, off-topic notes get in:** 30 of 30 in our test on 1.26.0. With a
    description, the judge declined 25 of 28. A description on a scope above it doesn't help. Add one with
    `strata fleet describe <scope> --description "..."`.
    [Details](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#5-the-fleet-keep-the-one-scope).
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

## Reference

Everything else is in [`REFERENCE.md`](https://oren198.github.io/Strata/1.27.0/reference/index.md).

### Judge models

Which judges were measured, with the results, and how to choose one: [Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models).

### Environment variables

Every setting: [Configuration](https://oren198.github.io/Strata/1.27.0/reference/configuration.md).

### Using Strata with Codex CLI

Setup, approvals and differences: [Codex CLI](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-codex-cli).

### Using Strata with OpenCode

Setup, shared-server session handling and limits: [OpenCode](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-opencode).

### Using Strata with Hermes Agent (the `strata` memory provider)

Install, what was tested and the limits:
[Hermes Agent](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-hermes-agent-the-strata-memory-provider).

## Console

The optional web view of the memory. There you also handle what waits for you and correct directives. Agents never need it: [Console](https://oren198.github.io/Strata/1.27.0/reference/console.md).

### The HTTP API

The Console's API, and who may change a scope's directives: [HTTP API](https://oren198.github.io/Strata/1.27.0/reference/console.md#the-http-api).

## Human review

Approve directive changes yourself before they bind. It guards against mistakes, not against an agent
that works around it: [Human review](https://oren198.github.io/Strata/1.27.0/reference/human-review.md).

## Review pass

`strata review-pass` audits the memory (lost rules, stuck items, contradictions, stale attributions and
rules) and reports; it never deletes anything. It is **off by default**: `strata review-pass enable
[--every N]` runs it after every N judgments (100 by default), `disable` stops it.
[Details](https://oren198.github.io/Strata/1.27.0/reference/human-review.md#the-review-pass).

## Forgetting

How a directive ends, and who can end it: [Forgetting](https://oren198.github.io/Strata/1.27.0/reference/forgetting.md).

## Developing

Build, test and contribute: [Developing](https://oren198.github.io/Strata/1.27.0/reference/developing.md).

## License

See [`LICENSE`](https://github.com/oren198/Strata/blob/main/LICENSE).

- [Is Strata right for you?](https://oren198.github.io/Strata/1.27.0/is-strata-right-for-you.md): What Strata is for, when it helps, when it doesn't, what it needs, what it costs to run and where its limits are.
- [Quick start](https://oren198.github.io/Strata/1.27.0/quick-start.md): Install Strata, connect Claude Code, Codex or Hermes Agent, set the judge's key and share a first note.
- [Strata reference](https://oren198.github.io/Strata/1.27.0/reference/index.md): The full manual of Strata, one page per section: commands, settings, measurements and limits.
- [CLI reference](https://oren198.github.io/Strata/1.27.0/cli-reference.md): Every strata CLI command and option, from the argument parser.
- [MCP tools](https://oren198.github.io/Strata/1.27.0/mcp-tools.md): Every Strata MCP server tool, with its description and parameters.
- [Settings](https://oren198.github.io/Strata/1.27.0/settings.md): Every Strata operator setting, with its default, file and section.
- [Release notes](https://oren198.github.io/Strata/1.27.0/release-notes/index.md): What changed in each Strata release from 1.25.0.
- [Security Policy](https://oren198.github.io/Strata/1.27.0/security.md): How to report a security problem in Strata privately, and what to keep in mind when assessing one.
