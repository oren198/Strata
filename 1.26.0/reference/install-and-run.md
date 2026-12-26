# Install and run

```bash
pipx install strata-mem      # strata + strata-mcp on PATH, in an isolated env
cd your-project
strata register               # wires memory into this project
```

`strata` is a local-first Python service: SQLite + markdown storage, an
embedded MCP mode that needs no backend running, file-canonical
`fleet.yaml`, and an optional local browser Console for the operator. The
[Quick start](https://oren198.github.io/Strata/1.26.0/reference/quick-start-two-agents-one-memory.md) below is the one supported
first run; everything deeper — architecture decisions, the Console UI, upgrade
notes — lives under `docs/` and is linked from the relevant section.
