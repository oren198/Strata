-- 1.25 B1 (ADR 0021 D2): context lines have ids.
--
-- One row per line of a scope's context at a summary version, mirroring the summary file (which
-- stays the canonical render in B1). line_id is stable for the life of a line; rests_on is the
-- JSON list of the contribution ids the line rests on (["unknown"] when none are known, [] for a
-- blank line); since_version is the version the line first appeared. The newest
-- [memory] delta_history_versions versions are kept per scope. Seeding is lazy (the context lives
-- in files, which a SQL migration cannot read). CREATE TABLE only.

CREATE TABLE context_lines (
    scope_id      TEXT NOT NULL,
    version       INTEGER NOT NULL,
    position      INTEGER NOT NULL,
    line_id       TEXT NOT NULL,
    text          TEXT NOT NULL,
    rests_on      TEXT NOT NULL,
    since_version INTEGER NOT NULL,
    PRIMARY KEY (scope_id, version, position)
);
