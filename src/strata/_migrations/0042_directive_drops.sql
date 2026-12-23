-- 1.25 B3, directive half (ADR 0021 D3): directive_drops, one row per directive that leaves a
-- scope's summary.
--
-- Before this, a directive that left a summary kept a trace only when its act wrote one (a
-- retirements row, or the superseder's `supersedes`). The 1.24 review pass found admitted
-- directives missing from a summary with no row at all. Now the ONE summary write point
-- (`SummaryStore.write`) compares the directive ids before and after every write, and writes a row
-- here for each id that left, whatever the caller: a judge or batch verdict, a refresh, a condense,
-- a restore, an operator or Console edit, a date lapse.
--
--   summary_version  the version where the directive is first absent (the write that dropped it).
--   path             the act that removed it, read at the write from that act's own record:
--                      retire       a retire op in a verdict, or a bound session's retire act
--                      supersede    a supersede op (or a publish naming `supersedes`) in a verdict
--                      fulfils      a retire op confirming a judged end condition (a `fulfils` note)
--                      lapse        the date-lapse sweep
--                      operator     the operator's retire or supersede (CLI or Console)
--                      unexplained  no act explains it
--   cause_id         the act's cause when known: the contribution that owns the op (a verdict),
--                    the evidence contribution (fulfils), the act's amendment intent id (a retire
--                    act or a lapse; its retirements row carries the same intent_id), the operator's
--                    retirements row or correcting contribution (operator). NULL when unexplained.
--
-- Rows are append-only and written best effort beside the summary file (the file and the DB share
-- no transaction): a failure is logged and never fails the summary write. CREATE TABLE and CREATE
-- INDEX only: nothing existing is rewritten.

CREATE TABLE directive_drops (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    directive_id    TEXT NOT NULL,
    summary_version INTEGER NOT NULL,
    path            TEXT NOT NULL CHECK (path IN (
                        'retire',
                        'supersede',
                        'fulfils',
                        'lapse',
                        'operator',
                        'unexplained'
                    )),
    cause_id        TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_directive_drops_scope ON directive_drops(scope_id, created_at);
CREATE INDEX idx_directive_drops_directive ON directive_drops(directive_id);
