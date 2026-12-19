-- Strata migration: the pending list (1.24.0, ADR 0020 D2/D11/D17).
--
-- A scope sees ONE pending list, first in its perspective, every session, until each item is
-- handled. Three of the five sources already live in their own tables (retirement candidates,
-- held judgments, directive proposals). The other two, a declined contribution and an admit that
-- stored nothing, had no per-scope row, so this migration adds one:
--
--   pending_notices  one row per declined / not-stored contribution, written in the SAME
--                    transaction as the judgment row it describes. scope_id is the CONTRIBUTING
--                    scope (D11: whichever scope judged it). No backfill: declines from before
--                    1.24 are not listed.
--   pending_shown    which sessions have been shown which item (the first shown_at is kept); a
--                    distinct-session count drives the escalation threshold.
--   pending_escalations  the one row an item gets when it escalates (it stays in the list).
--
-- Additive: three new tables and their indexes; no existing row or table is touched.

CREATE TABLE pending_notices (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('declined', 'not_stored')),
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    judgment_id     TEXT NOT NULL REFERENCES judgments(id),
    reason          TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'dismissed', 'resubmitted', 'acted')),
    resolved_at     TEXT,
    resolved_note   TEXT
);

CREATE INDEX idx_pending_notices_scope ON pending_notices(scope_id, state);
CREATE INDEX idx_pending_notices_contribution ON pending_notices(contribution_id);

CREATE TABLE pending_shown (
    item_id    TEXT NOT NULL,
    session_id TEXT NOT NULL,
    scope_id   TEXT NOT NULL,
    shown_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (item_id, session_id)
);

CREATE INDEX idx_pending_shown_item ON pending_shown(item_id);

CREATE TABLE pending_escalations (
    item_id      TEXT PRIMARY KEY,
    scope_id     TEXT NOT NULL,
    kind         TEXT NOT NULL,
    reason       TEXT NOT NULL CHECK (reason IN ('sessions', 'days')),
    escalated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
