-- Strata migration: a judge's suggested wording, and a context note's ratification, are proposals
-- (1.24.0, ADR 0020 D10/D13).
--
-- A scope's directives are its contribution's own words. When the judge would have published a
-- directive in its own wording, the engine applies the contribution's bytes and files the judge's
-- wording here as kind 'wording'. When a CONTEXT contribution would have been ratified into a
-- directive, the engine drops the op and files the proposed wording here as kind 'ratification'.
-- Nothing is applied from a row: the owning scope decides (a later slice lists and resolves them),
-- so state and resolved_at are here from the start and need no second migration.
--
-- Additive: one new table and one index; no existing row or table is touched.

CREATE TABLE directive_proposals (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    kind            TEXT NOT NULL CHECK (kind IN ('wording', 'ratification')),
    wording         TEXT NOT NULL,
    note            TEXT,
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'adopted', 'dismissed')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at     TEXT
);

CREATE INDEX idx_directive_proposals_scope ON directive_proposals(scope_id, state);
