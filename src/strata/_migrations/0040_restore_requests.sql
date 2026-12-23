-- 1.25 A3: a scope session's restore under supervised / manual WAITS for the operator.
--
-- restore_requests mirrors retirement_requests (0028): the bound session's own strata_restore at a
-- non-auto level is recorded as HELD instead of refused. It changes nothing until the operator
-- approves (the directive comes back), rejects (resolution = the operator's reason) or it lapses
-- (the directive is no longer retired). Nothing is deleted. CREATE TABLE only.

CREATE TABLE restore_requests (
    id               TEXT PRIMARY KEY,
    scope_id         TEXT NOT NULL,
    directive_id     TEXT NOT NULL,
    reason           TEXT NOT NULL,
    actor_session_id TEXT NOT NULL,
    requested_at     TEXT NOT NULL DEFAULT (datetime('now')),
    disposition      TEXT NOT NULL DEFAULT 'held'
        CHECK (disposition IN ('held', 'approved', 'rejected', 'lapsed')),
    resolution       TEXT
);

CREATE INDEX idx_restore_requests_scope ON restore_requests(scope_id, disposition);
