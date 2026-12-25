-- #292: each engine version that opened this store, so health can be compared across upgrades.
CREATE TABLE engine_versions (
    version       TEXT PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL
);
