-- 1.26 (#302): a contribution whose text a model drafted, not the session, is marked, so it never
-- corrects a rule by the sender's authority. A new table, so no existing row or reader changes
-- (contributions.received_via allows only the HTTP values).

CREATE TABLE machine_drafted (
    contribution_id TEXT PRIMARY KEY,
    drafted_by      TEXT NOT NULL
);
