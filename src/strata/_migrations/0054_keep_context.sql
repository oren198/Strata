-- E1 (#321): a note weaker than an inherited rule.
--
--   judgments.weaker_than   the id of the inherited rule a note was found weaker than, set only
--                           when the note was stored as context for that reason (by the engine,
--                           or by the operator's keep_context act). Adding the column rewrites
--                           no row. A kept note is stored with disposition 'rejected' (the rule
--                           was refused, so an older engine never reads it as one) and is read
--                           back as 'kept_context'.
--   review_acts             rebuilt to admit the act 'keep_context'. No table references it. Every
--                           row is copied with its rowid.

ALTER TABLE judgments ADD COLUMN weaker_than TEXT;

CREATE TABLE review_acts_new (
    id           TEXT PRIMARY KEY,
    item_id      TEXT NOT NULL,
    scope_id     TEXT NOT NULL,
    action       TEXT NOT NULL CHECK (action IN ('approve', 'reject', 'lapse', 'keep_context')),
    actor        TEXT NOT NULL,
    reason       TEXT,
    directive_id TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT INTO review_acts_new
    (rowid, id, item_id, scope_id, action, actor, reason, directive_id, created_at)
SELECT rowid, id, item_id, scope_id, action, actor, reason, directive_id, created_at
FROM review_acts
ORDER BY rowid;

DROP TABLE review_acts;
ALTER TABLE review_acts_new RENAME TO review_acts;

CREATE INDEX idx_review_acts_item ON review_acts(item_id);
