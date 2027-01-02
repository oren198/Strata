BEGIN TRANSACTION;
CREATE TABLE _migrations (
            name        TEXT PRIMARY KEY,
            applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );
INSERT INTO "_migrations" VALUES('0001_initial.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0002_drop_fleet_tables.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0003_judgment_attempts.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0004_operator.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0005_publication.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0006_optional_skill.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0007_failed_judgment_marker.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0008_publication_judgment_attempts.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0009_publication_relay.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0010_change_events.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0011_change_event_kinds.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0012_directive_unspliced_kind.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0013_judgment_summary_version.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0014_self_notice.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0015_retirement_circumstance.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0016_acted_on.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0017_claim_kinds.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0018_raised_from_operator_evidence.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0019_condensation_drops.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0020_claim_carrier_checks.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0021_restore_act.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0022_adopted_from.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0023_fleet_structure_act.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0024_judge_usage.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0025_structure_change_kinds.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0026_directive_forgetting.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0027_relation_calls.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0028_human_review.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0029_amendment_intents.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0030_received_via.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0031_judge_proposal.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0032_directive_proposals.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0033_metrics_events.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0034_pending_list.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0035_held_condenses.sql','2026-12-28 07:02:49');
INSERT INTO "_migrations" VALUES('0036_notice_deliveries.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0037_alerts.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0038_review_pass.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0039_summary_snapshots.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0040_restore_requests.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0041_context_lines.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0042_directive_drops.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0043_context_line_drops.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0044_contribution_supersedes.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0045_review_fingerprints.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0046_operator_approved_retire_provenance.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0047_summary_scope_flags.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0048_attention_settled.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0049_note_dismissals.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0050_fleet_structure_act_details.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0051_engine_versions.sql','2026-12-28 07:02:50');
INSERT INTO "_migrations" VALUES('0052_skill_edits.sql','2026-12-28 07:02:50');
CREATE TABLE alert_eval_state (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    last_eval_at TEXT NOT NULL
);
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
INSERT INTO "alerts" VALUES('al_a322a3db9096',NULL,'review_findings','2026-12-28 07:02:50','2026-12-28 07:02:50',2,'{"findings": 2, "pass_id": "rp_86999217410f"}','open',NULL,NULL);
CREATE TABLE amendment_intents (
    id               TEXT PRIMARY KEY,
    scope_id         TEXT NOT NULL,
    expected_version INTEGER NOT NULL,
    state            TEXT NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'done', 'abandoned', 'suspect')),
    payload_json     TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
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
CREATE TABLE attention_settled (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    scope_id      TEXT,
    item_ids_json TEXT NOT NULL,
    fingerprint   TEXT NOT NULL,
    arose_at      TEXT NOT NULL,
    what          TEXT NOT NULL,
    reason        TEXT NOT NULL,
    settled_by    TEXT NOT NULL,
    settled_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE "change_events" (
    id              TEXT PRIMARY KEY,
    change_id       TEXT NOT NULL,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    scope_id        TEXT NOT NULL,
    source_scope_id TEXT,
    item_id         TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN (
                        'published',
                        'amended',
                        'withdrawn',
                        'directive_appended',
                        'directive_superseded',
                        'directive_retired',
                        'directive_restored',
                        'directive_unspliced',
                        'operator_directive_changed',
                        'claim_corrected',
                        'claim_superseded',
                        'claim_restored',
                        'channel_removed',
                        'chain_changed'
                    )),
    before          TEXT,
    after           TEXT,
    hop             INTEGER NOT NULL DEFAULT 0,
    processed_at    TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    self_notice     INTEGER NOT NULL DEFAULT 0,
    shown_at        TEXT,
    claim_id        TEXT
);
INSERT INTO "change_events" VALUES('ce_52def9e05a2e001b','chg_a4e28c66c25fa678','c_27030e961ddde844','g_shop','g_shop','c_2034eb9f4378a664','directive_retired','The till is counted at noon.',NULL,0,NULL,'2026-12-28 07:02:50',0,'2026-12-28 07:02:50',NULL);
CREATE TABLE claim_carrier_checks (
    id                  TEXT PRIMARY KEY,
    change_id           TEXT NOT NULL,
    scope_id            TEXT NOT NULL,
    corrected_claim_id  TEXT NOT NULL,
    item_id             TEXT NOT NULL,
    outcome             TEXT NOT NULL CHECK (outcome IN (
                            'carries',
                            'does_not_carry',
                            'unresolved_overflow',
                            'unresolved_unreadable',
                            'kept_by_guard'
                        )),
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE claim_corrections (
    id                      TEXT PRIMARY KEY,
    change_id               TEXT NOT NULL,
    claim_id                TEXT NOT NULL,
    scope_id                TEXT NOT NULL,
    corrected_claim_content TEXT NOT NULL,
    correcting_content      TEXT NOT NULL,
    created_at              TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE condensation_drops (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    summary_version INTEGER NOT NULL,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    state_at_drop   TEXT NOT NULL CHECK (state_at_drop IN (
                        'corroborated',
                        'correcting',
                        'raised',
                        'unexamined'
                    )),
    words_before    INTEGER NOT NULL,
    words_after     INTEGER NOT NULL,
    budget          INTEGER NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE condensation_order_checks (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    summary_version INTEGER,
    measured        INTEGER NOT NULL CHECK (measured IN (0, 1)),
    reason          TEXT,
    dropped_n       INTEGER NOT NULL DEFAULT 0,
    kept_n          INTEGER NOT NULL DEFAULT 0,
    unattributed_n  INTEGER NOT NULL DEFAULT 0,
    inversions_n    INTEGER NOT NULL DEFAULT 0,
    detail          TEXT NOT NULL DEFAULT '{}',
    checked_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE context_line_drops (
    id          TEXT PRIMARY KEY,
    scope_id    TEXT NOT NULL,
    line_id     TEXT NOT NULL,
    text        TEXT NOT NULL,
    rests_on    TEXT NOT NULL,
    dropped_ids TEXT NOT NULL,
    version     INTEGER NOT NULL,
    removed_by  TEXT NOT NULL,
    ref         TEXT,
    reason      TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE (scope_id, line_id, version)
);
CREATE TABLE context_lineage (
    scope_id         TEXT NOT NULL,
    context_hash     TEXT NOT NULL,
    line_no          INTEGER NOT NULL,
    contribution_ids TEXT NOT NULL DEFAULT '[]',
    summary_version  INTEGER,
    stored_at        TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, context_hash, line_no)
);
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
CREATE TABLE contribution_supersedes (
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    superseded_id   TEXT NOT NULL REFERENCES contributions(id),
    position        INTEGER NOT NULL,
    PRIMARY KEY (contribution_id, superseded_id)
);
CREATE TABLE "contributions" (
    id                       TEXT PRIMARY KEY,
    scope_id                 TEXT NOT NULL,
    content                  TEXT NOT NULL,
    proposed_classification  TEXT NOT NULL CHECK (proposed_classification IN ('directive', 'context')),
    subject                  TEXT,
    supersedes               TEXT REFERENCES "contributions"(id),
    contributor_scope_id     TEXT NOT NULL,
    contributor_skill        TEXT,
    contributor_session_id   TEXT NOT NULL,
    contributor_ts           TEXT NOT NULL,
    created_at               TEXT NOT NULL DEFAULT (datetime('now')),
    acted_on                 TEXT REFERENCES "contributions"(id),
    acted_on_operator_item   TEXT REFERENCES operator_acts(id),
    raised_from              TEXT REFERENCES "contributions"(id), adopted_from TEXT REFERENCES contributions(id), ends TEXT, fulfils TEXT, received_via TEXT
    CHECK (received_via IS NULL OR received_via IN ('http', 'http+token')),
    CHECK (acted_on IS NULL OR acted_on_operator_item IS NULL)
);
INSERT INTO "contributions" VALUES('c_2034eb9f4378a664','g_shop','The till is counted at noon.','directive',NULL,NULL,'g_shop',NULL,'s_1','t','2026-12-28 07:02:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_63e591d96246f363','g_shop','The door sticks.','directive',NULL,NULL,'g_shop',NULL,'s_1','t','2026-12-28 07:02:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0bb3e4be7234692d','g_yard','The gate is locked at six.','directive',NULL,NULL,'g_yard',NULL,'s_1','t','2026-12-28 07:02:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_27030e961ddde844','g_shop','[Input change chg_a4e28c66c25fa678 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_2034eb9f4378a664
- source scope: g_shop
- before: The till is counted at noon.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-12-28T07:02:50.182921+00:00','2026-12-28 07:02:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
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
INSERT INTO "directive_drops" VALUES('dd_b30ee8526fe8713e','g_shop','c_2034eb9f4378a664',2,'operator','ret_3f97381521820acf','2026-12-28 07:02:50');
CREATE TABLE directive_proposals (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    kind            TEXT NOT NULL CHECK (kind IN ('wording', 'ratification')),
    wording         TEXT NOT NULL,
    note            TEXT,
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'adopted', 'dismissed')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at     TEXT
);
CREATE TABLE directive_size_state (
    scope_id   TEXT NOT NULL,
    level      TEXT NOT NULL CHECK (level IN ('warn', 'alert')),
    above      INTEGER NOT NULL CHECK (above IN (0, 1)),
    changed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, level)
);
INSERT INTO "directive_size_state" VALUES('g_shop','warn',0,'2026-12-28 07:02:50');
INSERT INTO "directive_size_state" VALUES('g_shop','alert',0,'2026-12-28 07:02:50');
CREATE TABLE engine_versions (
    version       TEXT PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL
);
INSERT INTO "engine_versions" VALUES('1.26.0','2026-12-28 07:02:50','2026-12-28 07:02:50');
CREATE TABLE fleet_change_proposals (
    id                       TEXT PRIMARY KEY,
    change_type              TEXT NOT NULL,
    payload                  TEXT NOT NULL,
    proposer_position        TEXT NOT NULL,
    owner_scope_id           TEXT,
    widens_proposer_reach    INTEGER NOT NULL CHECK (widens_proposer_reach IN (0, 1)),
    changes_proposer_binding INTEGER NOT NULL CHECK (changes_proposer_binding IN (0, 1)),
    status                   TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'rejected')),
    created_at               TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at              TEXT,
    resolved_by              TEXT
);
CREATE TABLE fleet_structure_acts (
    id                       TEXT PRIMARY KEY,
    proposal_id              TEXT,
    change_type              TEXT NOT NULL,
    proposer_position        TEXT NOT NULL,
    approver_position        TEXT NOT NULL,
    widens_proposer_reach    INTEGER NOT NULL CHECK (widens_proposer_reach IN (0, 1)),
    changes_proposer_binding INTEGER NOT NULL CHECK (changes_proposer_binding IN (0, 1)),
    owner_scope_id           TEXT,
    before_topology          TEXT NOT NULL,
    after_topology           TEXT NOT NULL,
    created_at               TEXT NOT NULL DEFAULT (datetime('now'))
, details_json TEXT);
CREATE TABLE held_condenses (
    id               TEXT PRIMARY KEY,
    scope_id         TEXT NOT NULL,
    contribution_ids TEXT NOT NULL,      -- JSON list: the contribution(s) the attempt was for
    new_context      TEXT NOT NULL,      -- the proposed condensed context, verbatim
    lineage_json     TEXT NOT NULL,      -- the proposed per-line lineage, as the condense gave it
    dropped_json     TEXT NOT NULL,      -- JSON list of the notes the condense listed as dropped
    old_words        INTEGER NOT NULL,
    new_words        INTEGER NOT NULL,
    summary_version  INTEGER NOT NULL,   -- the scope's summary version it was proposed against
    reason           TEXT NOT NULL,      -- why it was held (the guard's finding)
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    disposition      TEXT NOT NULL DEFAULT 'held'
                     CHECK (disposition IN ('held', 'approved', 'retried', 'lapsed')),
    resolved_at      TEXT,
    resolved_note    TEXT
);
CREATE TABLE held_judgments (
    contribution_id TEXT PRIMARY KEY REFERENCES contributions(id),
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE judge_usage (
    id              TEXT PRIMARY KEY,
    created_at      TEXT NOT NULL,
    scope_id        TEXT,
    call_kind       TEXT NOT NULL,
    contribution_id TEXT,
    model           TEXT,
    provider        TEXT,
    latency_ms      INTEGER,
    input_tokens    INTEGER,
    output_tokens   INTEGER
);
INSERT INTO "judge_usage" VALUES('jus_5cb09ed33e11e29e','2026-12-28T07:02:50+00:00','g_shop','review_pass',NULL,'scripted',NULL,0,100,10);
INSERT INTO "judge_usage" VALUES('jus_98fdccb4152d7230','2026-12-28T07:02:50+00:00','g_yard','review_pass',NULL,'scripted',NULL,0,100,10);
INSERT INTO "judge_usage" VALUES('jus_2efce2b8ad1e737a','2026-12-28T07:02:50+00:00','g_shop','review_pass',NULL,'scripted',NULL,0,100,10);
CREATE TABLE judgment_attempts (
    id              TEXT PRIMARY KEY,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    error_class     TEXT NOT NULL,
    message         TEXT,
    attempted_at    TEXT NOT NULL DEFAULT (datetime('now')),
    outcome         TEXT CHECK (outcome IS NULL OR outcome = 'judge_failed')
);
CREATE TABLE judgments (
    id              TEXT PRIMARY KEY,
    contribution_id TEXT NOT NULL UNIQUE REFERENCES contributions(id),
    decision        TEXT NOT NULL CHECK (decision IN ('accept_as_directive', 'accept_as_context', 'decline')),
    judged_by       TEXT NOT NULL,
    notes           TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    summary_version INTEGER
, disposition TEXT
    CHECK (disposition IS NULL OR disposition IN ('held', 'approved', 'rejected', 'lapsed')));
INSERT INTO "judgments" VALUES('j_52fb0afcf0b2eb35','c_2034eb9f4378a664','accept_as_directive','m',NULL,'2026-12-28 07:02:50',NULL,NULL);
INSERT INTO "judgments" VALUES('j_65eeff44ec56e087','c_63e591d96246f363','accept_as_directive','m',NULL,'2026-12-28 07:02:50',NULL,NULL);
INSERT INTO "judgments" VALUES('j_7f1787968622ddcb','c_0bb3e4be7234692d','accept_as_directive','m',NULL,'2026-12-28 07:02:50',NULL,NULL);
CREATE TABLE metrics_events (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    scope_id   TEXT,
    session_id TEXT,
    value      REAL NOT NULL DEFAULT 1,
    detail     TEXT,
    at         TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO "metrics_events" VALUES(1,'pending_handled','g_shop',NULL,1.0,'{"how": "acted", "item_id": "rc_e6f55ef8e4c85819", "item_kind": "retire_proposal"}','2026-12-28 07:02:50');
CREATE TABLE metrics_purge_state (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    last_purge_at TEXT NOT NULL
);
INSERT INTO "metrics_purge_state" VALUES(1,'2026-12-28 07:02:50');
CREATE TABLE note_dismissals (
    contribution_id TEXT PRIMARY KEY REFERENCES contributions(id),
    reason TEXT NOT NULL,
    dismissed_by_scope TEXT,
    dismissed_by_session TEXT,
    dismissed_at TEXT NOT NULL
);
CREATE TABLE notice_deliveries (
    change_event_id TEXT NOT NULL,
    session_id      TEXT NOT NULL,
    delivered_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (change_event_id, session_id)
);
CREATE TABLE operator_act_forgetting (
    act_id           TEXT PRIMARY KEY REFERENCES operator_acts(id),
    ends             TEXT,
    kind             TEXT CHECK (kind IN ('currency', 'correction')),
    notice           TEXT,
    cause            TEXT CHECK (cause IN ('act', 'date_lapse', 'condition_judged')),
    actor_session_id TEXT
);
CREATE TABLE operator_acts (
    id               TEXT PRIMARY KEY,
    act              TEXT NOT NULL CHECK (act IN ('publish', 'supersede', 'retire')),
    target_scope_id  TEXT NOT NULL,
    kind             TEXT CHECK (kind IN ('directive', 'context')),
    content          TEXT,
    subject          TEXT,
    supersedes       TEXT REFERENCES operator_acts(id),
    retires          TEXT REFERENCES operator_acts(id),
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE operator_evidence (
    id                  TEXT PRIMARY KEY,
    operator_item_id    TEXT NOT NULL REFERENCES operator_acts(id),
    raised_from         TEXT NOT NULL REFERENCES contributions(id),
    reporter_scope_id   TEXT NOT NULL,
    reporter_skill      TEXT,
    reporter_session_id TEXT NOT NULL,
    reporter_ts         TEXT NOT NULL,
    content             TEXT NOT NULL,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    seen_at             TEXT
);
CREATE TABLE pending_escalations (
    item_id      TEXT PRIMARY KEY,
    scope_id     TEXT NOT NULL,
    kind         TEXT NOT NULL,
    reason       TEXT NOT NULL CHECK (reason IN ('sessions', 'days')),
    escalated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE pending_notices (
    id              TEXT PRIMARY KEY,
    scope_id        TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('declined', 'not_stored')),
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    judgment_id     TEXT NOT NULL REFERENCES judgments(id),
    reason          TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'dismissed', 'resubmitted', 'acted')),
    resolved_at     TEXT,
    resolved_note   TEXT
);
CREATE TABLE pending_shown (
    item_id    TEXT NOT NULL,
    session_id TEXT NOT NULL,
    scope_id   TEXT NOT NULL,
    shown_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (item_id, session_id)
);
CREATE TABLE "publication_acts" (
    id                       TEXT PRIMARY KEY,
    scope_id                 TEXT NOT NULL,
    act                      TEXT NOT NULL CHECK (act IN ('publish', 'withdraw', 'restore')),
    kind                     TEXT CHECK (kind IN ('directive', 'context')),
    content                  TEXT,
    subject                  TEXT,
    anchors                  TEXT,
    withdraws                TEXT REFERENCES "publication_acts"(id),
    restores                 TEXT REFERENCES "publication_acts"(id),
    restored_by              TEXT REFERENCES "publication_acts"(id),
    acknowledged             INTEGER NOT NULL DEFAULT 0,
    "trigger"                TEXT,
    proposer_scope_id        TEXT NOT NULL,
    proposer_skill           TEXT,
    proposer_session_id      TEXT NOT NULL,
    proposer_ts              TEXT NOT NULL,
    created_at               TEXT NOT NULL DEFAULT (datetime('now')),
    origin_scope_id          TEXT,
    relay_scope_id           TEXT,
    relay_item_id            TEXT
);
CREATE TABLE publication_judgment_attempts (
    id           TEXT PRIMARY KEY,
    act_id       TEXT NOT NULL REFERENCES publication_acts(id),
    error_class  TEXT NOT NULL,
    message      TEXT,
    attempted_at TEXT NOT NULL DEFAULT (datetime('now')),
    outcome      TEXT CHECK (outcome IS NULL OR outcome = 'judge_failed')
);
CREATE TABLE publication_judgments (
    id          TEXT PRIMARY KEY,
    act_id      TEXT NOT NULL UNIQUE REFERENCES publication_acts(id),
    decision    TEXT NOT NULL CHECK (decision IN ('accept', 'decline')),
    judged_by   TEXT NOT NULL,
    reasoning   TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE relation_calls (
    id               TEXT PRIMARY KEY,
    contribution_id  TEXT REFERENCES contributions(id),
    act_id           TEXT REFERENCES publication_acts(id),
    call             TEXT NOT NULL CHECK (call IN ('context', 'directive')),
    answer_kind      TEXT,
    inherited_id     TEXT,
    origin           TEXT,
    occurrence_span  TEXT,
    instead_span     TEXT,
    requirement_span TEXT,
    verdict          TEXT NOT NULL,
    fallback         INTEGER NOT NULL DEFAULT 0 CHECK (fallback IN (0, 1)),
    reason           TEXT,
    marker           TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK ((contribution_id IS NULL) <> (act_id IS NULL))
);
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
CREATE TABLE "retirement_candidates" (
    id              TEXT PRIMARY KEY,
    directive_id    TEXT NOT NULL,
    scope_id        TEXT NOT NULL,
    ground          TEXT NOT NULL
                    CHECK (ground IN ('date_near', 'condition_evidence', 'age', 'disuse',
                                      'judge_proposal')),
    evidence_ids    TEXT NOT NULL DEFAULT '[]',
    opened_at       TEXT NOT NULL DEFAULT (datetime('now')),
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'dismissed', 'acted')),
    dismissed_until TEXT,
    note            TEXT
);
INSERT INTO "retirement_candidates" VALUES('rc_e6f55ef8e4c85819','c_2034eb9f4378a664','g_shop','judge_proposal','["c_2034eb9f4378a664"]','2026-12-28 07:02:50','acted',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_6dc2c65dbf104bb2','c_63e591d96246f363','g_shop','judge_proposal','["c_63e591d96246f363"]','2026-12-28 07:02:50','open',NULL,'Review pass (stale_directive): Old.');
INSERT INTO "retirement_candidates" VALUES('rc_2119c5157c78d120','c_0bb3e4be7234692d','g_yard','judge_proposal','["c_0bb3e4be7234692d"]','2026-12-28 07:02:50','open',NULL,'Review pass (stale_directive): Old.');
CREATE TABLE retirement_requests (
    id               TEXT PRIMARY KEY,
    scope_id         TEXT NOT NULL,
    directive_id     TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('currency', 'correction')),
    notice           TEXT NOT NULL,
    actor_session_id TEXT NOT NULL,
    requested_at     TEXT NOT NULL DEFAULT (datetime('now')),
    disposition      TEXT NOT NULL DEFAULT 'held'
        CHECK (disposition IN ('held', 'approved', 'rejected', 'lapsed')),
    reason           TEXT
);
CREATE TABLE retirements (
    id           TEXT PRIMARY KEY,
    scope_id     TEXT NOT NULL,
    directive_id TEXT NOT NULL,
    retired_by   TEXT NOT NULL,
    reason       TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
, changed_circumstance TEXT, kind TEXT CHECK (kind IN ('currency', 'correction')), notice TEXT, actor_session_id TEXT, cause TEXT
    CHECK (cause IN ('act', 'date_lapse', 'condition_judged')), end_condition TEXT, evidence_contribution_id TEXT REFERENCES contributions(id), intent_id TEXT, directive_json TEXT, restored_at TEXT, restored_by TEXT);
INSERT INTO "retirements" VALUES('ret_3f97381521820acf','g_shop','c_2034eb9f4378a664','operator','Sold the till.','2026-12-28 07:02:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'{"id":"c_2034eb9f4378a664","content":"The till is counted at noon.","subject":null,"source_scope_id":"g_shop","source_skill":null,"created_at":"2026-10-01T00:00:00+00:00","adopted_from":null,"end_condition":null,"set_by":null}',NULL,NULL);
CREATE TABLE review_acts (
    id           TEXT PRIMARY KEY,
    item_id      TEXT NOT NULL,
    scope_id     TEXT NOT NULL,
    action       TEXT NOT NULL CHECK (action IN ('approve', 'reject', 'lapse')),
    actor        TEXT NOT NULL,
    reason       TEXT,
    directive_id TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE review_pass_acts (
    id         TEXT PRIMARY KEY,
    action     TEXT NOT NULL CHECK (action IN ('enable', 'disable')),
    every      INTEGER,
    actor      TEXT NOT NULL DEFAULT 'operator',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO "review_pass_acts" VALUES('ra_f48a4a3b6755','enable',100,'operator','2026-12-28 07:02:50');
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
INSERT INTO "review_passes" VALUES('rp_75ec940d79da','2026-12-28 07:02:50','2026-12-28 07:02:50','manual','["g_shop", "g_yard"]',2,3,'[]',NULL,2577912,NULL);
INSERT INTO "review_passes" VALUES('rp_86999217410f','2026-12-28 07:02:50','2026-12-28 07:02:50','manual','["g_shop", "g_yard"]',1,2,'["g_yard"]',NULL,2577912,NULL);
CREATE TABLE "review_reports" (
    id              TEXT PRIMARY KEY,
    pass_id         TEXT NOT NULL,
    recipient_scope TEXT NOT NULL,
    kind            TEXT NOT NULL,
    item_ids_json   TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    finding_scope   TEXT,
    reason          TEXT,
    payload_json    TEXT,
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'dismissed', 'suppressed')),
    delivered_at    TEXT,
    dismissed_at    TEXT,
    dismissed_reason TEXT,
    fingerprint     TEXT
);
INSERT INTO "review_reports" VALUES('rr_9da7642570a3','rp_75ec940d79da','operator','stale_directive','["c_2034eb9f4378a664"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'278cd6961b5fa17b1de8ea574a2cdc3b4cc2b2d2101273257632a8dcc8c5afc4');
INSERT INTO "review_reports" VALUES('rr_f6f04fb6dfef','rp_75ec940d79da','g_shop','stale_directive','["c_2034eb9f4378a664"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'278cd6961b5fa17b1de8ea574a2cdc3b4cc2b2d2101273257632a8dcc8c5afc4');
INSERT INTO "review_reports" VALUES('rr_500fa7a2ec76','rp_75ec940d79da','operator','stale_directive','["c_63e591d96246f363"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'2199779c06a73d8f4fc95d135c43540457e47cc6be3c9ebe97c57e30594f2271');
INSERT INTO "review_reports" VALUES('rr_627cf8987c47','rp_75ec940d79da','g_shop','stale_directive','["c_63e591d96246f363"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'2199779c06a73d8f4fc95d135c43540457e47cc6be3c9ebe97c57e30594f2271');
INSERT INTO "review_reports" VALUES('rr_e39bb0bcf7a6','rp_75ec940d79da','operator','stale_directive','["c_0bb3e4be7234692d"]','2026-12-28 07:02:50','g_yard','Old.',NULL,'dismissed',NULL,'2026-12-28 07:02:50','It is right.','9538ce4c7a0fff1b55f539c724bdd90dfc3287c1d6345d48527f270242fee9a4');
INSERT INTO "review_reports" VALUES('rr_ebb74f1b055b','rp_75ec940d79da','g_yard','stale_directive','["c_0bb3e4be7234692d"]','2026-12-28 07:02:50','g_yard','Old.',NULL,'open',NULL,NULL,NULL,'9538ce4c7a0fff1b55f539c724bdd90dfc3287c1d6345d48527f270242fee9a4');
INSERT INTO "review_reports" VALUES('rr_89c1604302ee','rp_86999217410f','operator','stale_directive','["c_2034eb9f4378a664"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'278cd6961b5fa17b1de8ea574a2cdc3b4cc2b2d2101273257632a8dcc8c5afc4');
INSERT INTO "review_reports" VALUES('rr_ee08f4139864','rp_86999217410f','g_shop','stale_directive','["c_2034eb9f4378a664"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'278cd6961b5fa17b1de8ea574a2cdc3b4cc2b2d2101273257632a8dcc8c5afc4');
INSERT INTO "review_reports" VALUES('rr_7dad1763042b','rp_86999217410f','operator','stale_directive','["c_63e591d96246f363"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'2199779c06a73d8f4fc95d135c43540457e47cc6be3c9ebe97c57e30594f2271');
INSERT INTO "review_reports" VALUES('rr_ea71e16ec6ee','rp_86999217410f','g_shop','stale_directive','["c_63e591d96246f363"]','2026-12-28 07:02:50','g_shop','Old.',NULL,'open',NULL,NULL,NULL,'2199779c06a73d8f4fc95d135c43540457e47cc6be3c9ebe97c57e30594f2271');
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
CREATE TABLE summary_scope_flags (
    scope_id   TEXT NOT NULL,
    version    INTEGER NOT NULL,
    line_id    TEXT NOT NULL,
    line_text  TEXT NOT NULL,
    scope_ids  TEXT NOT NULL,
    flagged_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, version, line_id)
);
CREATE TABLE summary_snapshots (
    scope_id   TEXT NOT NULL,
    version    INTEGER NOT NULL,
    rendered   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, version)
);
INSERT INTO "summary_snapshots" VALUES('g_yard',1,'---
condensed: false
scope_id: g_yard
updated_at: ''2026-10-01T00:00:00+00:00''
version: 1
---

# Scope: g_yard

## Directives

### [c_0bb3e4be7234692d] The gate is locked at six.
- subject: 
- source: scope=g_yard · at=2026-10-01T00:00:00+00:00

> The gate is locked at six.

## Context

_(none yet)_
','2026-12-28 07:02:50');
INSERT INTO "summary_snapshots" VALUES('g_shop',1,'---
condensed: false
scope_id: g_shop
updated_at: ''2026-10-01T00:00:00+00:00''
version: 1
---

# Scope: g_shop

## Directives

### [c_2034eb9f4378a664] The till is counted at noon.
- subject: 
- source: scope=g_shop · at=2026-10-01T00:00:00+00:00

> The till is counted at noon.

### [c_63e591d96246f363] The door sticks.
- subject: 
- source: scope=g_shop · at=2026-10-01T00:00:00+00:00

> The door sticks.

## Context

_(none yet)_
','2026-12-28 07:02:50');
INSERT INTO "summary_snapshots" VALUES('g_shop',2,'---
condensed: false
scope_id: g_shop
updated_at: ''2026-12-28T07:02:50.168537+00:00''
version: 2
---

# Scope: g_shop

## Directives

### [c_63e591d96246f363] The door sticks.
- subject: 
- source: scope=g_shop · at=2026-10-01T00:00:00+00:00

> The door sticks.

## Context

_(none yet)_
','2026-12-28 07:02:50');
CREATE INDEX idx_operator_acts_target_scope ON operator_acts(target_scope_id);
CREATE INDEX idx_retirements_scope ON retirements(scope_id);
CREATE INDEX idx_contributions_scope ON contributions(scope_id, created_at);
CREATE INDEX idx_judgments_contrib ON judgments(contribution_id);
CREATE INDEX idx_judgment_attempts_contrib ON judgment_attempts(contribution_id);
CREATE INDEX idx_operator_evidence_item ON operator_evidence(operator_item_id);
CREATE INDEX idx_operator_evidence_raised_from ON operator_evidence(raised_from);
CREATE INDEX idx_condensation_drops_scope ON condensation_drops(scope_id, created_at);
CREATE INDEX idx_condensation_drops_contribution ON condensation_drops(contribution_id);
CREATE INDEX idx_claim_carrier_checks_scope ON claim_carrier_checks(scope_id, created_at);
CREATE INDEX idx_claim_carrier_checks_claim ON claim_carrier_checks(corrected_claim_id);
CREATE INDEX idx_publication_acts_scope ON publication_acts(scope_id);
CREATE INDEX idx_publication_judgment_attempts_act ON publication_judgment_attempts(act_id);
CREATE INDEX idx_claim_corrections_claim ON claim_corrections(claim_id, change_id);
CREATE INDEX idx_fleet_change_proposals_status ON fleet_change_proposals(status);
CREATE INDEX idx_fleet_structure_acts_proposal ON fleet_structure_acts(proposal_id);
CREATE INDEX idx_judge_usage_created ON judge_usage(created_at);
CREATE INDEX idx_judge_usage_scope ON judge_usage(scope_id, created_at);
CREATE INDEX idx_condensation_order_checks_scope ON condensation_order_checks(scope_id);
CREATE UNIQUE INDEX idx_relation_calls_contribution
    ON relation_calls(contribution_id, call) WHERE contribution_id IS NOT NULL;
CREATE UNIQUE INDEX idx_relation_calls_act
    ON relation_calls(act_id, call) WHERE act_id IS NOT NULL;
CREATE INDEX idx_retirement_requests_scope ON retirement_requests(scope_id, disposition);
CREATE INDEX idx_review_acts_item ON review_acts(item_id);
CREATE INDEX idx_amendment_intents_scope_state ON amendment_intents(scope_id, state);
CREATE UNIQUE INDEX idx_retirements_intent
    ON retirements(scope_id, directive_id, intent_id) WHERE intent_id IS NOT NULL;
CREATE INDEX idx_retirement_candidates_scope ON retirement_candidates(scope_id, state);
CREATE UNIQUE INDEX idx_retirement_candidates_open
    ON retirement_candidates(directive_id, ground) WHERE state = 'open';
CREATE INDEX idx_directive_proposals_scope ON directive_proposals(scope_id, state);
CREATE INDEX idx_metrics_events_kind_at ON metrics_events(kind, at);
CREATE INDEX idx_metrics_events_scope_at ON metrics_events(scope_id, at);
CREATE INDEX idx_pending_notices_scope ON pending_notices(scope_id, state);
CREATE INDEX idx_pending_notices_contribution ON pending_notices(contribution_id);
CREATE INDEX idx_pending_shown_item ON pending_shown(item_id);
CREATE INDEX idx_held_condenses_scope ON held_condenses(scope_id, disposition);
CREATE INDEX idx_change_events_scope_pending ON change_events(scope_id, processed_at);
CREATE INDEX idx_change_events_change ON change_events(change_id);
CREATE UNIQUE INDEX alerts_one_open
    ON alerts (COALESCE(scope_id, ''), trigger) WHERE state = 'open';
CREATE INDEX alerts_by_state ON alerts (state, last_seen);
CREATE UNIQUE INDEX review_pass_one_running ON review_passes ((1)) WHERE finished_at IS NULL;
CREATE INDEX idx_restore_requests_scope ON restore_requests(scope_id, disposition);
CREATE INDEX idx_directive_drops_scope ON directive_drops(scope_id, created_at);
CREATE INDEX idx_directive_drops_directive ON directive_drops(directive_id);
CREATE INDEX idx_context_line_drops_scope ON context_line_drops(scope_id, created_at);
CREATE INDEX idx_contribution_supersedes_target ON contribution_supersedes(superseded_id);
CREATE INDEX review_reports_by_recipient ON review_reports (recipient_scope, created_at);
CREATE INDEX review_reports_by_pass ON review_reports (pass_id);
DELETE FROM "sqlite_sequence";
COMMIT;
