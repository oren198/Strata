-- 1.26 S6a (#268): a dismissed review-pass finding stays dismissed until a text it is about changes.
--
-- review_reports gains `fingerprint` (see strata.fingerprints: the finding's kind, the ids it is
-- about and a hash of each one's text; never the judge's wording) and a third state, `suppressed`:
-- a finding a later pass raised again after the operator dismissed the same one. It is recorded and
-- counted, and shown nowhere as open.
-- SQLite cannot widen a CHECK in place, so this is the recreate-table rewrite (0036's shape); the
-- other columns are 0038's. Rows filed before this migration keep a NULL fingerprint: readers work
-- it out, and the next pass or dismissal stores it.

CREATE TABLE review_reports_new (
    id              TEXT PRIMARY KEY,
    pass_id         TEXT NOT NULL,
    recipient_scope TEXT NOT NULL,
    kind            TEXT NOT NULL,
    item_ids_json   TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    finding_scope   TEXT,
    reason          TEXT,
    payload_json    TEXT,
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'dismissed', 'suppressed')),
    delivered_at    TEXT,
    dismissed_at    TEXT,
    dismissed_reason TEXT,
    fingerprint     TEXT
);

INSERT INTO review_reports_new
    (id, pass_id, recipient_scope, kind, item_ids_json, created_at, finding_scope, reason,
     payload_json, state, delivered_at, dismissed_at, dismissed_reason)
SELECT id, pass_id, recipient_scope, kind, item_ids_json, created_at, finding_scope, reason,
       payload_json, state, delivered_at, dismissed_at, dismissed_reason
FROM review_reports ORDER BY rowid;

DROP TABLE review_reports;

ALTER TABLE review_reports_new RENAME TO review_reports;

CREATE INDEX review_reports_by_recipient ON review_reports (recipient_scope, created_at);
CREATE INDEX review_reports_by_pass ON review_reports (pass_id);
