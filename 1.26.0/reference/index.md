# Strata reference

The full manual: every command, setting, measurement and limit. New to Strata? Start with the
[README](https://oren198.github.io/Strata/1.26.0/index.md).

Strata gives a fleet of AI coding agents shared memory. Agents working the
same project write what they learn to a scope and read what other agents
already wrote — and every write is checked by an LLM judge before it lands,
so one agent's mistake never corrupts what the rest of the fleet reads.


## Sections

- [Core concepts](https://oren198.github.io/Strata/1.26.0/reference/core-concepts.md): Fleet, scope, contribution, judge and record, and which files Claude Code is told not to open.
- [Install and run](https://oren198.github.io/Strata/1.26.0/reference/install-and-run.md): The two commands that install Strata and wire it into a project.
- [Quick start: two agents, one memory](https://oren198.github.io/Strata/1.26.0/reference/quick-start-two-agents-one-memory.md): The first run step by step, with every prompt Claude Code and Codex show, and a table of fixes.
- [What the demo shows](https://oren198.github.io/Strata/1.26.0/reference/what-the-demo-shows.md): What one recorded run with Claude Code and Codex showed, with the measurements and known limits behind it.
- [Adding Strata to an existing project](https://oren198.github.io/Strata/1.26.0/reference/adding-strata-to-an-existing-project.md): What strata register changes in a project, binding a session to a scope, Codex and Hermes Agent, and how to undo it.
- [More commands](https://oren198.github.io/Strata/1.26.0/reference/more-commands.md): Commands to inspect memory, check the judge, change the fleet and launch a session.
- [Console](https://oren198.github.io/Strata/1.26.0/reference/console.md): The optional web view of the memory, who can reach it, and the HTTP API.
- [Human review](https://oren198.github.io/Strata/1.26.0/reference/human-review.md): How to approve directive changes yourself before they bind.
- [Forgetting](https://oren198.github.io/Strata/1.26.0/reference/forgetting.md): How a directive ends, and who can end it.
- [Configuration](https://oren198.github.io/Strata/1.26.0/reference/configuration.md): The project's config file, the judge models that were measured, with costs and limits, and every environment variable.
- [The pending list (1.24.0)](https://oren198.github.io/Strata/1.26.0/reference/the-pending-list-1240.md): What waits for a scope to handle, and how an agent answers or dismisses each item.
- [Project layout](https://oren198.github.io/Strata/1.26.0/reference/project-layout.md): Which folder of the repository holds what.
- [Running Strata in Claude Code](https://oren198.github.io/Strata/1.26.0/reference/running-strata-in-claude-code.md): Running the server from a clone of the repository, with a worked example of several sessions.
- [Developing](https://oren198.github.io/Strata/1.26.0/reference/developing.md): How to set up a development environment and run the tests.
- [Git workflow](https://oren198.github.io/Strata/1.26.0/reference/git-workflow.md): The branches of the repository and how changes reach a release.
- [Architecture decisions](https://oren198.github.io/Strata/1.26.0/reference/architecture-decisions.md): The recorded architecture decisions, one line for each.
- [License](https://oren198.github.io/Strata/1.26.0/reference/license.md): The license Strata is published under.
