-- Strata migration: the metrics rows and the own-directive size state (1.24.0, ADR 0020 D4/D15/D16).
--
-- metrics_events is the one place a feature's counters are persisted ("features get metrics"): one
-- row per event, written by the engine in the judgment's transaction or best-effort on a read, and
-- read by `strata stats memory`. Rows older than the `[metrics] metrics_retention_days` setting
-- are purged at a write, at most once an hour (metrics_purge_state holds the last purge).
--
-- directive_size_state remembers, per scope and alert level ('warn' or 'alert'), whether the
-- scope's own directives are above that level, so an alert is written once per upward crossing.
--
-- Additive: new tables and indexes only; no existing row or table is touched.

CREATE TABLE metrics_events (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    scope_id   TEXT,
    session_id TEXT,
    value      REAL NOT NULL DEFAULT 1,
    detail     TEXT,
    at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_metrics_events_kind_at ON metrics_events(kind, at);
CREATE INDEX idx_metrics_events_scope_at ON metrics_events(scope_id, at);

CREATE TABLE metrics_purge_state (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    last_purge_at TEXT NOT NULL
);

CREATE TABLE directive_size_state (
    scope_id   TEXT NOT NULL,
    level      TEXT NOT NULL CHECK (level IN ('warn', 'alert')),
    above      INTEGER NOT NULL CHECK (above IN (0, 1)),
    changed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, level)
);
