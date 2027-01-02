# Core concepts

- **Fleet** — the whole set of scopes and agents sharing one Strata memory.
- **Scope** — one node agents bind to and read/write; scopes are grouped
  into ordered strata (e.g. architecture → backend → tests).
- **Contribution** — one write to a scope: a proposed directive (binding) or
  context (non-binding).
- **Judge** — the LLM that reviews every contribution and decides whether,
  and how, it's admitted.
- **Record** — the append-only audit trail of everything ever contributed
  and judged, per scope.

`strata register` seeds Claude Code deny rules for the store
`.strata/config.toml` actually resolves. The seeded layout lives under
`.strata/`, and the rules are then `Read(/.strata/**)` and
`Edit(/.strata/**)` in `.claude/settings.json`. A database kept elsewhere
is denied per file (`<db>*`, which also covers the `-wal` and `-shm`
files), not by denying the directory that holds it — a database in a
shared checkout directory must not hide the other repositories there.
Summaries, the sessions directory beside them, and `.locks` are denied as
directories only when that directory is Strata's own. `fleet.yaml` is
denied as that file (`Read` and `Edit`, no wildcard) when a denied
directory does not already cover it, and the backups beside it are denied
as `Read(<file>.bak*)` and `Edit(<file>.bak*)` (`fleet.yaml.bak` and
`fleet.yaml.bak.<utc>`). The directory holding the file is not denied. A generic `summaries` or `sessions` directory directly under your
home directory, or under an ancestor of the project, is denied only when
Strata created it; otherwise `strata doctor` says it was left open. A
directory that resolves above your home directory is left open too.
`.strata/` stays denied because the config lives there. Those rules cover
Claude Code's Read, Edit, and Write tools, the shell file commands it
recognizes (`cat`, `head`, `tail`, `sed`, `tee`), and Bash redirections
onto those paths. They do not stop a Python or Node process, or the
`sqlite3` shell, that opens the files itself. A `Write(path)` rule is not
written because Claude Code never consults one. Codex's sandbox config
cannot deny a path inside a writable workspace, so register does not seed
one there. Outside a harness that enforces the deny, scoping is discipline,
not security.

For the full theory and vocabulary, see
[`docs/philosophy.md`](https://github.com/oren198/Strata/blob/main/docs/philosophy.md) (why Strata exists, why naive
sharing fails) and [`CONTEXT.md`](https://github.com/oren198/Strata/blob/main/CONTEXT.md) (the canonical glossary
every part of the codebase uses — 23 terms, no synonyms).
