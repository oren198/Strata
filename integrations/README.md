# integrations/

What lives here, and what does not.

- **Claude Code and Codex** are wired up by `strata register` (the harnesses Strata knows are
  `install.KNOWN_HARNESSES`: `claude-code` and `codex`). Everything they need ships inside the
  `strata-mem` package: the `strata-mcp` server, the hooks (Claude Code's session-start and stop
  hooks; Codex's Stop hook), and Claude Code's skills. There is nothing to install from this
  directory.
- **Hermes Agent** has a separate directory plugin, `hermes/plugin/strata`, which Hermes loads
  after `hermes plugins install …`. It is not part of the `strata-mem` package, and the source
  distribution excludes `/integrations`.

For Hermes, see the root README's section "Using Strata with Hermes Agent" and
[`hermes/README.md`](hermes/README.md).
