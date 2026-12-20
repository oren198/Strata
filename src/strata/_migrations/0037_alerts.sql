-- 1.24.0 slice 5a (ADR 0020 D10): alerts, the operator's push and pull of "something is wrong".
--
-- alerts           One row per alert. At most ONE row is open per (scope, trigger): a repeat
--                  updates count and last_seen. scope_id NULL is a fleet-wide alert (the daily
--                  token cap); the unique index folds NULL to '' so two open fleet-wide alerts of
--                  one trigger cannot exist either. An alert ends 'closed' (its condition cleared)
--                  or 'acked' (the operator acknowledged it, with a reason).
-- alert_eval_state The time of the last time-trigger evaluation (one row), so the engine's
--                  rate limit survives a restart.
-- Nothing existing changes.

CREATE TABLE alerts (
    id          TEXT PRIMARY KEY,
    scope_id    TEXT,
    trigger     TEXT NOT NULL,
    first_seen  TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen   TEXT NOT NULL DEFAULT (datetime('now')),
    count       INTEGER NOT NULL DEFAULT 1,
    detail_json TEXT NOT NULL DEFAULT '{}',
    state       TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'closed', 'acked')),
    closed_at   TEXT,
    ack_reason  TEXT
);

CREATE UNIQUE INDEX alerts_one_open
    ON alerts (COALESCE(scope_id, ''), trigger) WHERE state = 'open';
CREATE INDEX alerts_by_state ON alerts (state, last_seen);

CREATE TABLE alert_eval_state (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    last_eval_at TEXT NOT NULL
);
