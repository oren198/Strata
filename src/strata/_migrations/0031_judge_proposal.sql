-- Strata migration: a judge's removal proposal is a retirement candidate (1.24.0, ADR 0020 D1).
--
-- The judge is not the authority over a scope's own directives. When it proposes to remove one
-- that the contribution did not name, the engine drops the removal, keeps the directive, and
-- files the proposal as a `retirement_candidates` row with the new ground 'judge_proposal'
-- (evidence_ids = the contribution that prompted it, note = the judge's stated reason). It
-- reaches the operator and the owning scope through the same surfaces as every other candidate.
--
-- SQLite cannot widen a CHECK, so this is the recreate-table rewrite (the shape 0011 used): new
-- table, copy, drop, rename, recreate the two indexes. Every existing row is carried across
-- verbatim: no backfill, no reinterpretation.

CREATE TABLE retirement_candidates_new (
    id              TEXT PRIMARY KEY,
    directive_id    TEXT NOT NULL,
    scope_id        TEXT NOT NULL,
    ground          TEXT NOT NULL
                    CHECK (ground IN ('date_near', 'condition_evidence', 'age', 'disuse',
                                      'judge_proposal')),
    evidence_ids    TEXT NOT NULL DEFAULT '[]',
    opened_at       TEXT NOT NULL DEFAULT (datetime('now')),
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'dismissed', 'acted')),
    dismissed_until TEXT,
    note            TEXT
);

INSERT INTO retirement_candidates_new
    (id, directive_id, scope_id, ground, evidence_ids, opened_at, state, dismissed_until, note)
SELECT id, directive_id, scope_id, ground, evidence_ids, opened_at, state, dismissed_until, note
FROM retirement_candidates;

DROP TABLE retirement_candidates;
ALTER TABLE retirement_candidates_new RENAME TO retirement_candidates;

CREATE INDEX idx_retirement_candidates_scope ON retirement_candidates(scope_id, state);
-- one open candidate per (directive, ground): a recompute never duplicates
CREATE UNIQUE INDEX idx_retirement_candidates_open
    ON retirement_candidates(directive_id, ground) WHERE state = 'open';
