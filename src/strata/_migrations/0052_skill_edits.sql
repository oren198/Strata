-- #300: who changed a skill's text from the Console or the CLI, why, and where the old text went.
CREATE TABLE skill_edits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    skill       TEXT NOT NULL,
    action      TEXT NOT NULL CHECK (action IN ('create', 'edit')),
    reason      TEXT NOT NULL,
    backup_path TEXT,
    before_hash TEXT,
    after_hash  TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
