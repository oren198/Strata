-- 1.25 A2: summary snapshots, so a delta read can say what changed since version N.
--
-- The summary file is overwritten on every write and keeps no history. Each write also records the
-- rendered summary here, keyed (scope, version), and prunes to the newest
-- [memory] delta_history_versions per scope. Nothing reads these but the delta read; a missing
-- snapshot means the full view is served. CREATE TABLE only: nothing existing is rewritten.

CREATE TABLE summary_snapshots (
    scope_id   TEXT NOT NULL,
    version    INTEGER NOT NULL,
    rendered   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, version)
);
