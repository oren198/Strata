-- 1.24.0 slice 6 (ADR 0020 D3, D5): the review pass.
--
-- review_passes    One row per pass. A pass is RUNNING while finished_at IS NULL, and the unique
--                  index below lets at most one row be running: the store-wide lock is this row.
--                  pid is the process that runs it; a lock whose pid is gone (or that is older than
--                  [review_pass] lock_stale_minutes) is recovered by the next claim. milestone is
--                  judgments // every for a counter-triggered pass, so a milestone fires once.
-- review_reports   One row per report a pass filed: to the operator (every finding), to a scope
--                  (a finding about its own memory) or to a closest common parent (a sibling
--                  clash). payload_json is exactly what crossed the boundary, so it is auditable.
--                  state is open until the operator dismisses it; delivered_at is the first time the
--                  recipient's perspective showed it.
-- review_pass_acts The operator's enable / disable of the pass (append-only).
-- Nothing existing changes.

CREATE TABLE review_passes (
    id           TEXT PRIMARY KEY,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    trigger      TEXT NOT NULL CHECK (trigger IN ('manual', 'counter')),
    scopes       TEXT NOT NULL DEFAULT '[]',
    judge_calls  INTEGER NOT NULL DEFAULT 0,
    findings     INTEGER NOT NULL DEFAULT 0,
    skipped      TEXT NOT NULL DEFAULT '[]',
    error        TEXT,
    pid          INTEGER,
    milestone    INTEGER
);

CREATE UNIQUE INDEX review_pass_one_running ON review_passes ((1)) WHERE finished_at IS NULL;

CREATE TABLE review_reports (
    id              TEXT PRIMARY KEY,
    pass_id         TEXT NOT NULL,
    recipient_scope TEXT NOT NULL,
    kind            TEXT NOT NULL,
    item_ids_json   TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    finding_scope   TEXT,
    reason          TEXT,
    payload_json    TEXT,
    state           TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'dismissed')),
    delivered_at    TEXT,
    dismissed_at    TEXT,
    dismissed_reason TEXT
);

CREATE INDEX review_reports_by_recipient ON review_reports (recipient_scope, created_at);
CREATE INDEX review_reports_by_pass ON review_reports (pass_id);

CREATE TABLE review_pass_acts (
    id         TEXT PRIMARY KEY,
    action     TEXT NOT NULL CHECK (action IN ('enable', 'disable')),
    every      INTEGER,
    actor      TEXT NOT NULL DEFAULT 'operator',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
