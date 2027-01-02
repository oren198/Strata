# Running Strata in Claude Code

The MCP server operates directly on the SQLite record store and summary files
(ADR 0004 Decision 1, "embedded mode"). The FastAPI backend is the Console UI
layer; running `strata start` is required only to view the UI. The agent loop
— contributions, scope-manager judgments, perspective reads — works whether
the backend is up or down.

> **Entitlement-scoped reads (ADR 0006 D3/D4):**
> `strata_read_perspective`, `strata_read_scope_summary`, and
> `strata_read_scope_record` default to your bound scope
> (`STRATA_AGENT_SCOPE`) when called with no `scope_id`. An explicit
> `scope_id` for `strata_read_scope_summary` reaches your bound scope, its
> inter-stratum ancestors, and any scope referenced by a scope on that chain
> via a reference edge — at any stratum distance, per ADR 0010 (context
> surface); `strata_read_scope_record` and `strata_read_perspective`'s target
> stay chain-only — records audit the authority that binds you, and a
> perspective composes your own chain, not a peer's. `strata_read_perspective`
> itself composes those same chain-referenced scopes in as labelled,
> non-binding `peer_reference` layers (`binding: false`) alongside the chain's
> `self`/`ancestor` layers (`binding: true`) — a referenced scope's directives
> inform the reader but never bind them. Unreferenced scopes and descendants
> stay refused everywhere.
> This supersedes the old HTTP-parity note for `strata_read_scope_record`:
> it now loads the fleet on every call to run this check, so reading your
> own scope's record while it has no rows still returns the empty record
> shape (`{"contributions": [], "judgments": []}`), but a scope outside your
> entitled surface raises instead of silently returning an empty record.

**For a foreign project**: use `strata register` (see
[Adding Strata to an existing project](https://oren198.github.io/Strata/1.27.0/reference/adding-strata-to-an-existing-project.md)
above). The steps below are for developing on Strata itself.

## 1. Start the backend (optional — Console UI only)

```bash
strata start
```

The backend is only required if you want the browser Console UI at
<http://127.0.0.1:8000/>. MCP tool calls work with or without it.

## 2. Register the MCP server in Claude Code

After running `strata register`, `.mcp.json` at the repo root already
contains the correct `mcpServers.strata` entry — that's the file Claude Code
actually reads for project-scoped MCP servers, not `.claude/settings.json`.
**This applies to the Strata repo itself too**: without a discoverable
`.strata/config.toml` the MCP server still starts (soft-start, ADR 0005 D5
dated addendum), but every memory tool stays gated with an actionable error
naming the missing config until one exists and the server is restarted — so
for developing on Strata run `strata register` once from the repo root — it
is strictly additive, and the created `.strata/` workspace is gitignored.
The `.mcp.json` entry it merges is:

```json
{
  "mcpServers": {
    "strata": {
      "command": "strata-mcp",
      "env": {}
    }
  }
}
```

The seeded fleet has one scope, so an unset `STRATA_AGENT_SCOPE` auto-binds
to it (see [Binding past one scope](https://oren198.github.io/Strata/1.27.0/reference/quick-start-two-agents-one-memory.md#binding-past-one-scope)) — nothing to export
before launching `claude`. Once you add scopes, set `STRATA_AGENT_SCOPE` and
`STRATA_AGENT_SKILL` in the shell before launching. Storage paths are read
from `.strata/config.toml`.

`STRATA_AGENT_SKILL` is a skill identifier recorded in provenance and
**validated against the scope's `permitted_skills`** in `fleet.yaml` (when
that list is set and there's a mismatch, the server still starts — soft-start
— but every memory tool stays gated until bound to a permitted skill via
`strata_bind`). It does not select a Claude Code skill file — **the same
generic CC skill (`strata-worker`) works for any role at any scope**.

## 3. Invoke a skill

The repo ships three CC skills under `.claude/skills/`:

| Skill | What it does |
|---|---|
| `/strata` | First-time orientation: shows the fleet, helps you pick a role, points you to the next skill. Use once. |
| `/strata-worker` | Binds the current CC session as a worker at `STRATA_AGENT_SCOPE`. Reads the perspective, contributes observations as `context`, contributes decisions as `directive`, cites memory back to you. **The main skill you'll use.** |
| `/strata-inspect` | Read-only browser. Use when you want to look around without acting. |

## 4. Worked example (multi-session)

Three terminals, three different roles, one shared Strata:

```bash
# Terminal 1 — backend
strata start

# Terminal 2 — architect (skills must be permitted for the scope in fleet.yaml;
# the dev-team template permits code-writer + evidence-summarizer here)
STRATA_AGENT_SCOPE=g_arch     STRATA_AGENT_SKILL=code-writer   \
STRATA_AGENT_SESSION_ID=sess_arch  claude
# Then in the CC session:  /strata-worker

# Terminal 3 — backend developer
STRATA_AGENT_SCOPE=g_backend  STRATA_AGENT_SKILL=code-writer   \
STRATA_AGENT_SESSION_ID=sess_dev   claude
# Then in the CC session:  /strata-worker
```

Each session contributes to the same backend. The developer captures
implementation patterns as `context`; the architect ratifies recurring
patterns into `directive`s that bind everyone below. Watch the state
evolve in <http://127.0.0.1:8000/> (the Console UI) or run `strata
summary g_arch` from a fourth terminal.

<a id="several-terminals"></a>
**Several terminals on one machine are safe, even without the backend
running.** Every `claude` session above talks to its own `strata-mcp`
process, and two of those processes — or a process and the optional Console
backend — can end up contributing to the same scope at the same time. Each
holds its own per-scope lock file under `.strata/.locks/` for the moment it
takes to append a contribution and, separately, for the moment it takes to
judge one — the OS enforces that only one process holds a given lock file at
a time, so two contributions to the same scope can never interleave and
leave the summary out of sync with the record (ADR 0012). Nothing extra to
start or configure: the lock files are created on demand next to your
`strata.db`, so this holds whether or not `strata start` is running.
(Windows: `strata-mcp` still serializes concurrent contributions inside one
process; across processes it does not — see ADR 0012.)

What backs this: two OS processes contributing 20 notes each to one scope lose no accepted note
(`tests/test_interprocess_locks.py`), and `strata refresh` and the launch refresh wait while another
process holds the scope's lock (`tests/test_refresh_cross_process_lock.py`); the suite runs on Linux.
`strata register` writes `.strata/.venv/`, `.strata/strata.db*`, `.strata/summaries/` and `.env` into
`.gitignore` and never `.strata/fleet.yaml` (`tests/test_register.py::test_fresh_project_updates_gitignore`,
`tests/test_register_judge_key.py`). Commit `fleet.yaml`; the database and the summaries stay local.
