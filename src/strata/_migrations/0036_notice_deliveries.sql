-- Strata migration: restore, acknowledgements (1.24.0 slice 4, ADR 0020 D9).
--
-- 1. `notice_deliveries`: one row per (change event, session) when a perspective read DELIVERED a
--    directive_retired / directive_superseded / directive_restored notice to that session. The
--    primary key makes a repeat read a no-op. The session id is the server-derived one.
-- 2. `change_events.kind` gains `directive_restored` (a restored directive tells exactly the
--    readers its retirement told). SQLite cannot widen a CHECK in place, so this is the
--    recreate-table rewrite (0011, 0012, 0017, 0021, 0025's shape); the columns are 0025's.
-- 3. `retirements` gains `directive_json` (the retired directive as it stood, so a restore brings
--    back the SAME id and bytes) and `restored_at` / `restored_by` (the restore act's mark).

CREATE TABLE change_events_new (
    id              TEXT PRIMARY KEY,
    change_id       TEXT NOT NULL,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    scope_id        TEXT NOT NULL,
    source_scope_id TEXT,
    item_id         TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN (
                        'published',
                        'amended',
                        'withdrawn',
                        'directive_appended',
                        'directive_superseded',
                        'directive_retired',
                        'directive_restored',
                        'directive_unspliced',
                        'operator_directive_changed',
                        'claim_corrected',
                        'claim_superseded',
                        'claim_restored',
                        'channel_removed',
                        'chain_changed'
                    )),
    before          TEXT,
    after           TEXT,
    hop             INTEGER NOT NULL DEFAULT 0,
    processed_at    TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    self_notice     INTEGER NOT NULL DEFAULT 0,
    shown_at        TEXT,
    claim_id        TEXT
);

INSERT INTO change_events_new
    (id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
     before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id)
SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
       before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id
FROM change_events;

DROP TABLE change_events;

ALTER TABLE change_events_new RENAME TO change_events;

CREATE INDEX idx_change_events_scope_pending ON change_events(scope_id, processed_at);
CREATE INDEX idx_change_events_change ON change_events(change_id);

CREATE TABLE notice_deliveries (
    change_event_id TEXT NOT NULL,
    session_id      TEXT NOT NULL,
    delivered_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (change_event_id, session_id)
);

ALTER TABLE retirements ADD COLUMN directive_json TEXT;
ALTER TABLE retirements ADD COLUMN restored_at TEXT;
ALTER TABLE retirements ADD COLUMN restored_by TEXT;
