-- 1.25 B4: a contribution that supersedes SEVERAL ids.
--
-- contributions.supersedes keeps the first id (its foreign key holds one). When a contribution
-- names more than one, every one is a row here, in the order given. A single id writes no row.
-- CREATE only.

CREATE TABLE contribution_supersedes (
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    superseded_id   TEXT NOT NULL REFERENCES contributions(id),
    position        INTEGER NOT NULL,
    PRIMARY KEY (contribution_id, superseded_id)
);

CREATE INDEX idx_contribution_supersedes_target ON contribution_supersedes(superseded_id);
