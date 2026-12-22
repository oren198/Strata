-- 1.25 B3 (ADR 0021 D3, context half): a context line that leaves writes a row.
--
-- One row per line that is gone at summary version `version`, or that a replace left with fewer
-- sources (reason 'replaced'). `text` and `rests_on` are the OLD line; `dropped_ids` are the
-- sources it no longer carries. `removed_by` is judge, condense or refresh ('rewrite' when the
-- write did not say), `ref` the contribution id(s) or the condense call id. Never pruned.
-- CREATE only; independent of 0042.

CREATE TABLE context_line_drops (
    id          TEXT PRIMARY KEY,
    scope_id    TEXT NOT NULL,
    line_id     TEXT NOT NULL,
    text        TEXT NOT NULL,
    rests_on    TEXT NOT NULL,
    dropped_ids TEXT NOT NULL,
    version     INTEGER NOT NULL,
    removed_by  TEXT NOT NULL,
    ref         TEXT,
    reason      TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE (scope_id, line_id, version)
);

CREATE INDEX idx_context_line_drops_scope ON context_line_drops(scope_id, created_at);
