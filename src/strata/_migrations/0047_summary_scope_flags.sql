-- 1.26 (#282): a context line that names a scope its source notes do not account for stays
-- listed until the line changes. The metric event is purged with the other metrics, so the open
-- flag is kept here, one row per scope, summary version and line.

CREATE TABLE summary_scope_flags (
    scope_id   TEXT NOT NULL,
    version    INTEGER NOT NULL,
    line_id    TEXT NOT NULL,
    line_text  TEXT NOT NULL,
    scope_ids  TEXT NOT NULL,
    flagged_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, version, line_id)
);
