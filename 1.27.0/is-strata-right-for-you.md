# Is Strata right for you?

When several AI agents work on one project, each one forgets what the others learned. One agent makes
a decision, and the next one breaks it. You explain the same thing again in every session. And you
can't see what any of them is working from.

## What Strata does

Strata gives those agents one shared memory. An agent writes down what it learned, and the others read
it. Before a note enters the memory, a language model checks it. That model is called the judge. It
turns away notes that don't belong there, and it gives a reason for every decision.

You can read everything, in the Console or with `strata` commands: what the memory holds now, what was
turned down and why, and what each agent gets to read.

## When it helps

- Two or more agents, or many sessions of one agent, work on the same project.
- You use different agent apps and want them to know the same things. Strata works with Claude Code,
  Codex CLI, OpenCode and Hermes Agent. The Hermes setup was
  [tested on Linux and WSL2 only](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md#using-strata-with-hermes-agent-the-strata-memory-provider).
- Some decisions must hold for every agent, and others only for one part of the project.
- You want to know later who wrote something and why it was accepted.

## When it doesn't

- **One agent on a small project.** A notes file that the agent reads is enough.
- **Search over large documents.** Strata keeps short notes about the work. It doesn't index files.
- **Memory about the users of a chat product.** Strata remembers a project, not the people who talk to
  a bot.
- **Anywhere without a judge model.** Without one, agents can still read the memory, but new notes
  [wait without a decision](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#4-set-your-judge-api-key)
  and don't enter it.

## What it needs

- Python 3.11 or newer.
- At least one of Claude Code, Codex CLI, OpenCode and Hermes Agent.
- A judge: a model at a provider you choose, and an API key for it. The default is a Qwen model on
  OpenRouter. The provider must offer the Anthropic Messages API.

Strata runs on your machine, and nothing has to run in the background. The memory is kept in files in
your project. Each note is sent to the judge's provider, together with the memory it is checked against.

## What it costs to run

Strata is free, under the MIT license. You pay the judge's provider for each check, and some notes need
more than one call.

In a test in September 2026, a run of 90 notes cost $0.0157 with the default judge and $0.2139 with
Claude Haiku 4.5. That was an older version of Strata, so take it as a rough guide.
[The full table](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models) has the other
models. `strata stats judge` shows how many tokens you use, and you can set
[a daily limit](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#environment-variables).

## Its limits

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
[Limits](https://oren198.github.io/Strata/1.27.0/index.md#limits) has the whole list, and
[Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models) has the
measurements.

## How it differs from other kinds of memory

- **A vector store** finds pieces of text that are similar to a question. It doesn't decide whether they
  belong, conflict with a rule, or bind anyone. Strata checks each note before it enters, and gives
  every agent the rules and notes for its part of the project without a search.
- **One shared notes file** takes whatever anyone writes. Strata checks each note, keeps rules apart
  from observations, and keeps a history with the reason for every decision.

## The shortest way to try it

The [Quick start](https://oren198.github.io/Strata/1.27.0/quick-start.md#quick-start-two-agents-one-memory)
connects two agents to one memory on your machine.
