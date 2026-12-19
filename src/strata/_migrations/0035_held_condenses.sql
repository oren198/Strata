-- Strata migration: held condenses (1.24.0, ADR 0020 slice 2c).
--
-- When an over-budget context is condensed before a verdict and the result is HELD by the
-- context-loss guard, the contribution stays pending and has no judgment row. The proposed text and
-- its drop list must still reach the operator, so they are kept here until the operator approves
-- the proposal, lets it be retried, or it lapses (a later condense succeeded, or the contribution
-- got a verdict).
--
-- Additive: one new table and its index; no existing row or table is touched.

CREATE TABLE held_condenses (
    id               TEXT PRIMARY KEY,
    scope_id         TEXT NOT NULL,
    contribution_ids TEXT NOT NULL,      -- JSON list: the contribution(s) the attempt was for
    new_context      TEXT NOT NULL,      -- the proposed condensed context, verbatim
    lineage_json     TEXT NOT NULL,      -- the proposed per-line lineage, as the condense gave it
    dropped_json     TEXT NOT NULL,      -- JSON list of the notes the condense listed as dropped
    old_words        INTEGER NOT NULL,
    new_words        INTEGER NOT NULL,
    summary_version  INTEGER NOT NULL,   -- the scope's summary version it was proposed against
    reason           TEXT NOT NULL,      -- why it was held (the guard's finding)
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    disposition      TEXT NOT NULL DEFAULT 'held'
                     CHECK (disposition IN ('held', 'approved', 'retried', 'lapsed')),
    resolved_at      TEXT,
    resolved_note    TEXT
);

CREATE INDEX idx_held_condenses_scope ON held_condenses(scope_id, disposition);
