-- #280: a note that was never judged, closed by its own scope or the operator. The note stays in
-- the record; it has no verdict and will not be judged. dismissed_by_scope is NULL for the operator.
CREATE TABLE note_dismissals (
    contribution_id TEXT PRIMARY KEY REFERENCES contributions(id),
    reason TEXT NOT NULL,
    dismissed_by_scope TEXT,
    dismissed_by_session TEXT,
    dismissed_at TEXT NOT NULL
);

-- #290: who did what from the Needs-you list, and why.
CREATE TABLE attention_acts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope_id TEXT,
    ids_json TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);
