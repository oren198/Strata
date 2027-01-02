# Project layout

```
README.md                # The short introduction
REFERENCE.md             # This file
CONTEXT.md               # Canonical glossary (23 terms — single source of vocabulary)
docs/
  philosophy.md          # Theoretical foundations — why Strata exists
  ROADMAP.md             # Enduring principles + sequenced direction (post-V1.2)
  judge-check.md         # What `strata judge-check` measures, and what it does not
  adr/
    0001-v1-architecture.md
    0002-fleet-config-source-of-truth.md
    0003-strata-launch-cc-binding.md
src/strata/              # Python backend package
  app.py                 # FastAPI app + endpoints (serves _ui/ at /ui)
  settings.py            # pydantic-settings config
  record_store.py        # SQLite repository (append-only record + fleet config)
  summary_store.py       # Markdown on-disk scope summaries
  scope_manager.py       # LLM judgment layer (Anthropic tool use)
  bootstrap.py           # YAML fleet config loader/applier
  mcp/
    server.py            # FastMCP stdio server; operates directly on RecordStore + SummaryStore
  _skills/               # Canonical skill files vendored as package data
    strata/Skill.md      # CC skill: orientation / first-time use
    strata-worker/Skill.md  # CC skill: parametric worker — reads STRATA_AGENT_SCOPE/SKILL
    strata-inspect/Skill.md # CC skill: read-only browser
  _migrations/           # SQLite schema migrations (package data)
  _templates/            # Starter fleet.yaml templates (package data)
  _ui/                   # Strata Console (package data; no build step — Babel-standalone)
    index.html           # Entry point; served at /ui/index.html
    app.jsx              # Root app: pages, addresses, backend polling
    atoms.jsx            # Shared UI atoms (Icon, Field, Toast, Modal …)
    ds.jsx               # Design system components, on window.DS
    ds-words.json        # The label and explanation of each state and kind
    reference.html       # Every ds.jsx component in every state; served at /ui/reference.html
    graph.jsx            # The main screen: scope graph, list view and side panel
    graph-layout.js      # Where the graph puts each scope and how it cuts long names
    scope-panel.jsx      # A scope's panel beside the graph: its tabs, About, and the search results
    scope-parts.jsx      # What the panel's tabs share: reads, long lists, rows
    scope-holds.jsx      # The Holds tab, and a directive's details with Replace and Retire
    scope-reads.jsx      # The Agents see and Publishes tabs
    scope-record.jsx     # The Record tab
    scope-detail.jsx     # The scope page of 1.25; 1.26 no longer links to it
    settings.jsx         # Settings screen (every setting, and this browser's display)
    store.js             # API client (fetch /scopes, /scopes/{id}/summary)
    atlas.css            # Atlas design system tokens + component classes
    favicon.svg          # The page's icon in the browser tab
    vendor/              # React, Babel and Lucide as published, with their licences
  project_config.py      # .strata/config.toml walk-up loader (ADR 0005 Decision 2)
.claude/
  skills/
    strata/              # CC skill (copy used in Strata-repo sessions)
    strata-worker/       # CC skill (copy used in Strata-repo sessions)
    strata-inspect/      # CC skill (copy used in Strata-repo sessions)
.mcp.json.example        # Example .mcp.json (the shape `strata register` writes)
tests/                   # pytest suite
src/strata/_templates/   # Bundled starter fleets (dev-team.yaml is the default seed;
                          #   minimal.yaml/research-group.yaml/support-org.yaml also ship)
Makefile                 # Common tasks (install / test / lint / run / migrate / bootstrap / smoke)
pyproject.toml           # Project metadata + deps + ruff/pytest config
```
