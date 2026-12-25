-- 1.26 (#289): entries of `strata attention` that the operator marked as handled.
--
-- One row per act: who, when and why, and which entry (its kind, ids and fingerprint, see
-- strata.attention). An entry stays off the list while its fingerprint is the settled one and it
-- did not arise again after `arose_at`, the entry's own time when it was settled. `what` is the
-- sentence that was shown, so the act can still be read when the entry can't be worked out again.
-- CREATE TABLE only: nothing existing is touched.

CREATE TABLE attention_settled (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    scope_id      TEXT,
    item_ids_json TEXT NOT NULL,
    fingerprint   TEXT NOT NULL,
    arose_at      TEXT NOT NULL,
    what          TEXT NOT NULL,
    reason        TEXT NOT NULL,
    settled_by    TEXT NOT NULL,
    settled_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
