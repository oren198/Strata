BEGIN TRANSACTION;
CREATE TABLE _migrations (
            name        TEXT PRIMARY KEY,
            applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );
INSERT INTO "_migrations" VALUES('0001_initial.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0002_drop_fleet_tables.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0003_judgment_attempts.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0004_operator.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0005_publication.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0006_optional_skill.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0007_failed_judgment_marker.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0008_publication_judgment_attempts.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0009_publication_relay.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0010_change_events.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0011_change_event_kinds.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0012_directive_unspliced_kind.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0013_judgment_summary_version.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0014_self_notice.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0015_retirement_circumstance.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0016_acted_on.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0017_claim_kinds.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0018_raised_from_operator_evidence.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0019_condensation_drops.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0020_claim_carrier_checks.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0021_restore_act.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0022_adopted_from.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0023_fleet_structure_act.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0024_judge_usage.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0025_structure_change_kinds.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0026_directive_forgetting.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0027_relation_calls.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0028_human_review.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0029_amendment_intents.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0030_received_via.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0031_judge_proposal.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0032_directive_proposals.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0033_metrics_events.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0034_pending_list.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0035_held_condenses.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0036_notice_deliveries.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0037_alerts.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0038_review_pass.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0039_summary_snapshots.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0040_restore_requests.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0041_context_lines.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0042_directive_drops.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0043_context_line_drops.sql','2026-07-06 09:00:00');
INSERT INTO "_migrations" VALUES('0044_contribution_supersedes.sql','2026-07-06 09:00:00');
CREATE TABLE alert_eval_state (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    last_eval_at TEXT NOT NULL
);
INSERT INTO "alert_eval_state" VALUES(1,'2026-07-08 01:02:19');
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
INSERT INTO "alerts" VALUES('al_0000000000c3','g_seeds','context_loss_hold','2026-07-08 01:02:22','2026-07-08 01:02:22',1,'{"contribution_ids": ["c_00000000000000c1"], "lost_ids": [], "new_words": 3, "old_words": 150, "rule": "A", "source": "condense"}','open',NULL,NULL);
INSERT INTO "alerts" VALUES('al_0000000000ce',NULL,'review_findings','2026-10-11 01:02:24','2026-10-11 01:02:24',1,'{"findings": 3, "pass_id": "rp_0000000000c6"}','open',NULL,NULL);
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
INSERT INTO "amendment_intents" VALUES('ai_000000000000000d','g_nursery',1,'done','{"judged_ids": ["c_0000000000000009"], "change_ids": ["chg_000000000000000c"], "hop": 0, "previous_ids": [], "new_ids": ["c_0000000000000009"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-06 09:00:09','2026-07-06 09:00:12');
INSERT INTO "amendment_intents" VALUES('ai_000000000000001a','g_garden',1,'done','{"judged_ids": ["c_0000000000000014"], "change_ids": ["chg_0000000000000019"], "hop": 0, "previous_ids": [], "new_ids": ["c_0000000000000014"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-06 12:00:19','2026-07-06 12:00:21');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000025','g_garden',2,'done','{"judged_ids": ["c_000000000000001f"], "change_ids": ["chg_0000000000000024"], "hop": 0, "previous_ids": ["c_0000000000000014"], "new_ids": ["c_0000000000000014", "c_000000000000001f"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-06 15:00:28','2026-07-06 15:00:30');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000030','g_garden',3,'done','{"judged_ids": ["c_000000000000002a"], "change_ids": ["chg_000000000000002f"], "hop": 0, "previous_ids": ["c_0000000000000014", "c_000000000000001f"], "new_ids": ["c_0000000000000014", "c_000000000000002a"], "retirements": [], "removals": [["c_000000000000001f", "c_000000000000002a"]], "removed_directive_ids": ["c_000000000000001f"], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-06 18:00:37','2026-07-06 18:00:40');
INSERT INTO "amendment_intents" VALUES('ai_000000000000003e','g_garden',4,'done','{"judged_ids": ["c_0000000000000038"], "change_ids": ["chg_000000000000003d"], "hop": 0, "previous_ids": ["c_0000000000000014", "c_000000000000002a"], "new_ids": ["c_0000000000000014", "c_000000000000002a", "c_0000000000000038"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-06 21:00:47','2026-07-06 21:00:49');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000044','g_garden',5,'done','{"type": "retire_act", "judged_ids": [], "directive_id": "c_0000000000000038", "kind": "currency", "notice": "The old pump was sold.", "actor_session_id": "s-g_garden", "retired_by": "scope-session", "cause": "act", "end_condition": null, "evidence_contribution_id": null, "before": "The old pump runs twice a day.", "directive_json": "{\"id\":\"c_0000000000000038\",\"content\":\"The old pump runs twice a day.\",\"subject\":null,\"source_scope_id\":\"g_garden\",\"source_skill\":null,\"created_at\":\"2026-07-06 21:00:40\",\"adopted_from\":null,\"end_condition\":null,\"set_by\":null}", "remaining_ids": ["c_0000000000000014", "c_000000000000002a"], "change_id": "chg_0000000000000043"}','2026-07-07 00:00:49','2026-07-07 00:00:53');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000053','g_roses',1,'done','{"judged_ids": ["c_000000000000004d"], "change_ids": ["chg_0000000000000052"], "hop": 0, "previous_ids": [], "new_ids": ["c_000000000000004d"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 00:01:00','2026-07-07 00:01:00');
INSERT INTO "amendment_intents" VALUES('ai_000000000000005a','g_seeds',1,'done','{"judged_ids": ["c_0000000000000054"], "change_ids": ["chg_0000000000000059"], "hop": 0, "previous_ids": [], "new_ids": ["c_0000000000000054"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 03:01:07','2026-07-07 03:01:07');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000061','g_nursery',2,'done','{"judged_ids": ["c_000000000000005b"], "change_ids": ["chg_0000000000000060"], "hop": 0, "previous_ids": ["c_0000000000000009"], "new_ids": ["c_0000000000000009"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 06:01:14','2026-07-07 06:01:14');
INSERT INTO "amendment_intents" VALUES('ai_000000000000006a','g_garden',6,'done','{"judged_ids": ["c_0000000000000064"], "change_ids": ["chg_0000000000000069"], "hop": 0, "previous_ids": ["c_0000000000000014", "c_000000000000002a"], "new_ids": ["c_0000000000000014", "c_000000000000002a"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 08:01:21','2026-07-07 08:01:21');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000073','g_roses',2,'done','{"judged_ids": ["c_000000000000006d"], "change_ids": ["chg_0000000000000072"], "hop": 0, "previous_ids": ["c_000000000000004d"], "new_ids": ["c_000000000000004d"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 10:01:28','2026-07-07 10:01:28');
INSERT INTO "amendment_intents" VALUES('ai_000000000000009a','g_seeds',2,'done','{"judged_ids": ["c_0000000000000094"], "change_ids": ["chg_0000000000000099"], "hop": 0, "previous_ids": ["c_0000000000000054"], "new_ids": ["c_0000000000000054"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 15:01:50','2026-07-07 15:01:50');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000a3','g_seeds',3,'done','{"judged_ids": ["c_000000000000009d"], "change_ids": ["chg_00000000000000a2"], "hop": 0, "previous_ids": ["c_0000000000000054"], "new_ids": ["c_0000000000000054"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 17:01:57','2026-07-07 17:01:57');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000ac','g_seeds',4,'done','{"judged_ids": ["c_00000000000000a6"], "change_ids": ["chg_00000000000000ab"], "hop": 0, "previous_ids": ["c_0000000000000054"], "new_ids": ["c_0000000000000054"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 19:02:04','2026-07-07 19:02:04');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000b5','g_seeds',5,'done','{"judged_ids": ["c_00000000000000af"], "change_ids": ["chg_00000000000000b4"], "hop": 0, "previous_ids": ["c_0000000000000054"], "new_ids": ["c_0000000000000054"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 21:02:11','2026-07-07 21:02:11');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000be','g_seeds',6,'done','{"judged_ids": ["c_00000000000000b8"], "change_ids": ["chg_00000000000000bd"], "hop": 0, "previous_ids": ["c_0000000000000054"], "new_ids": ["c_0000000000000054"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-07-07 23:02:18','2026-07-07 23:02:18');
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
INSERT INTO "change_events" VALUES('ce_0000000000000004','chg_0000000000000002','c_0000000000000003','g_garden','g_garden','op_0000000000000001','operator_directive_changed',NULL,'The greenhouse door stays shut.',0,NULL,'2026-07-06 09:00:01',0,'2026-07-06 09:00:01',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000006','chg_0000000000000002','c_0000000000000005','g_roses','g_garden','op_0000000000000001','operator_directive_changed',NULL,'The greenhouse door stays shut.',0,NULL,'2026-07-06 09:00:02',0,'2026-07-06 09:00:02',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000008','chg_0000000000000002','c_0000000000000007','g_seeds','g_garden','op_0000000000000001','operator_directive_changed',NULL,'The greenhouse door stays shut.',0,NULL,'2026-07-06 09:00:03',0,'2026-07-06 09:00:03',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000000f','chg_000000000000000c','c_000000000000000e','g_garden','g_nursery','c_0000000000000009','directive_appended',NULL,'c_0000000000000009',0,NULL,'2026-07-06 09:00:10',0,'2026-07-06 09:00:10',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000011','chg_000000000000000c','c_0000000000000010','g_roses','g_nursery','c_0000000000000009','directive_appended',NULL,'c_0000000000000009',0,NULL,'2026-07-06 09:00:11',0,'2026-07-06 09:00:11',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000013','chg_000000000000000c','c_0000000000000012','g_seeds','g_nursery','c_0000000000000009','directive_appended',NULL,'c_0000000000000009',0,NULL,'2026-07-06 09:00:12',0,'2026-07-06 09:00:12',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000001c','chg_0000000000000019','c_000000000000001b','g_roses','g_garden','c_0000000000000014','directive_appended',NULL,'c_0000000000000014',0,NULL,'2026-07-06 12:00:20',0,'2026-07-06 12:00:20',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000001e','chg_0000000000000019','c_000000000000001d','g_seeds','g_garden','c_0000000000000014','directive_appended',NULL,'c_0000000000000014',0,NULL,'2026-07-06 12:00:21',0,'2026-07-06 12:00:21',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000027','chg_0000000000000024','c_0000000000000026','g_roses','g_garden','c_000000000000001f','directive_appended','c_0000000000000014','c_0000000000000014, c_000000000000001f',0,NULL,'2026-07-06 15:00:29',0,'2026-07-06 15:00:29',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000029','chg_0000000000000024','c_0000000000000028','g_seeds','g_garden','c_000000000000001f','directive_appended','c_0000000000000014','c_0000000000000014, c_000000000000001f',0,NULL,'2026-07-06 15:00:30',0,'2026-07-06 15:00:30',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000033','chg_000000000000002f','c_0000000000000032','g_roses','g_garden','c_000000000000001f','directive_superseded','c_0000000000000014, c_000000000000001f','c_0000000000000014, c_000000000000002a',0,NULL,'2026-07-06 18:00:38',0,'2026-07-06 18:00:38',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000035','chg_000000000000002f','c_0000000000000034','g_seeds','g_garden','c_000000000000001f','directive_superseded','c_0000000000000014, c_000000000000001f','c_0000000000000014, c_000000000000002a',0,NULL,'2026-07-06 18:00:39',0,'2026-07-06 18:00:39',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000037','chg_000000000000002f','c_0000000000000036','g_garden','g_garden','c_000000000000001f','directive_superseded','c_0000000000000014, c_000000000000001f','c_0000000000000014, c_000000000000002a',0,'2026-07-06 18:00:40','2026-07-06 18:00:40',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000040','chg_000000000000003d','c_000000000000003f','g_roses','g_garden','c_0000000000000038','directive_appended','c_0000000000000014, c_000000000000002a','c_0000000000000014, c_000000000000002a, c_0000000000000038',0,NULL,'2026-07-06 21:00:48',0,'2026-07-06 21:00:48',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000042','chg_000000000000003d','c_0000000000000041','g_seeds','g_garden','c_0000000000000038','directive_appended','c_0000000000000014, c_000000000000002a','c_0000000000000014, c_000000000000002a, c_0000000000000038',0,NULL,'2026-07-06 21:00:49',0,'2026-07-06 21:00:49',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000048','chg_0000000000000043','c_0000000000000047','g_roses','g_garden','c_0000000000000038','directive_retired','The old pump runs twice a day.',NULL,0,NULL,'2026-07-07 00:00:51',0,'2026-07-07 00:00:51',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000004a','chg_0000000000000043','c_0000000000000049','g_seeds','g_garden','c_0000000000000038','directive_retired','The old pump runs twice a day.',NULL,0,NULL,'2026-07-07 00:00:52',0,'2026-07-07 00:00:52',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000004c','chg_0000000000000043','c_000000000000004b','g_garden','g_garden','c_0000000000000038','directive_retired','The old pump runs twice a day.',NULL,0,'2026-07-07 00:00:53','2026-07-07 00:00:53',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000082','chg_0000000000000080','c_0000000000000081','g_roses','g_seeds','pub_000000000000007a','published',NULL,'Seed orders close on the first of the month.',0,NULL,'2026-07-07 13:01:36',0,'2026-07-07 13:01:36',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000008b','chg_0000000000000089','c_000000000000008a','g_roses','g_seeds','pub_0000000000000083','published',NULL,'Tomato seed is free this week.',0,NULL,'2026-07-07 14:01:39',0,'2026-07-07 14:01:39',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000091','chg_000000000000008f','c_0000000000000090','g_roses','g_seeds','pub_0000000000000083','withdrawn','Tomato seed is free this week.',NULL,0,NULL,'2026-07-07 15:01:41',0,'2026-07-07 15:01:41',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000093','chg_000000000000008f','c_0000000000000092','g_seeds','g_seeds','pub_0000000000000083','withdrawn','Tomato seed is free this week.',NULL,0,'2026-07-07 15:01:42','2026-07-07 15:01:42',1,NULL,NULL);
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
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000063','g_nursery',2,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-07-07 06:01:14');
INSERT INTO "condensation_order_checks" VALUES('coc_000000000000006c','g_garden',6,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-07-07 08:01:21');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000075','g_roses',2,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-07-07 10:01:28');
INSERT INTO "condensation_order_checks" VALUES('coc_000000000000009c','g_seeds',2,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-07-07 15:01:50');
INSERT INTO "condensation_order_checks" VALUES('coc_00000000000000a5','g_seeds',3,1,NULL,0,1,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_0000000000000094"], "unattributed": 0}','2026-07-07 17:01:57');
INSERT INTO "condensation_order_checks" VALUES('coc_00000000000000ae','g_seeds',4,1,NULL,0,2,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_0000000000000094", "c_000000000000009d"], "unattributed": 0}','2026-07-07 19:02:04');
INSERT INTO "condensation_order_checks" VALUES('coc_00000000000000b7','g_seeds',5,1,NULL,0,3,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_0000000000000094", "c_000000000000009d", "c_00000000000000a6"], "unattributed": 0}','2026-07-07 21:02:11');
INSERT INTO "condensation_order_checks" VALUES('coc_00000000000000c0','g_seeds',6,1,NULL,0,4,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_0000000000000094", "c_000000000000009d", "c_00000000000000a6", "c_00000000000000af"], "unattributed": 0}','2026-07-07 23:02:18');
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
INSERT INTO "context_lineage" VALUES('g_nursery','a654cb3670dc6f52b7da3fdeead3543e011e120fcd31ff2f0afe84d9622e82d6',1,'["c_000000000000005b"]',2,'2026-07-07 06:01:14');
INSERT INTO "context_lineage" VALUES('g_garden','0243eecd97e6dad4f1b5a6ba23300189a36b0b225ca05894f3b41c2668fa881f',1,'["c_0000000000000064"]',6,'2026-07-07 08:01:21');
INSERT INTO "context_lineage" VALUES('g_roses','21b645f74155a567769f0803da19b8812baaa34478ef65a6d040dd40bc3c5d68',1,'["c_000000000000006d"]',2,'2026-07-07 10:01:28');
INSERT INTO "context_lineage" VALUES('g_seeds','77ac308c6e50b8e430d43f13076f9a7d2f215c4c7144fc0e71f148361875d5b7',1,'["c_0000000000000094"]',2,'2026-07-07 15:01:50');
INSERT INTO "context_lineage" VALUES('g_seeds','fb8b0b704135c467f9370ee4b22403ed89a3c744053e3e9cbcc7a0d855a15907',1,'["c_0000000000000094"]',3,'2026-07-07 17:01:57');
INSERT INTO "context_lineage" VALUES('g_seeds','fb8b0b704135c467f9370ee4b22403ed89a3c744053e3e9cbcc7a0d855a15907',2,'["c_000000000000009d"]',3,'2026-07-07 17:01:57');
INSERT INTO "context_lineage" VALUES('g_seeds','2982e92fa3e5f1ce5e3aa3b4b6d6954e24d249596ff5ede017fc282224fedf8f',1,'["c_0000000000000094"]',4,'2026-07-07 19:02:04');
INSERT INTO "context_lineage" VALUES('g_seeds','2982e92fa3e5f1ce5e3aa3b4b6d6954e24d249596ff5ede017fc282224fedf8f',2,'["c_000000000000009d"]',4,'2026-07-07 19:02:04');
INSERT INTO "context_lineage" VALUES('g_seeds','2982e92fa3e5f1ce5e3aa3b4b6d6954e24d249596ff5ede017fc282224fedf8f',3,'["c_00000000000000a6"]',4,'2026-07-07 19:02:04');
INSERT INTO "context_lineage" VALUES('g_seeds','f073c430464ca4282a4da3eb347ca4d08bc08c3bea59a28e08745961d0aae489',1,'["c_0000000000000094"]',5,'2026-07-07 21:02:11');
INSERT INTO "context_lineage" VALUES('g_seeds','f073c430464ca4282a4da3eb347ca4d08bc08c3bea59a28e08745961d0aae489',2,'["c_000000000000009d"]',5,'2026-07-07 21:02:11');
INSERT INTO "context_lineage" VALUES('g_seeds','f073c430464ca4282a4da3eb347ca4d08bc08c3bea59a28e08745961d0aae489',3,'["c_00000000000000a6"]',5,'2026-07-07 21:02:11');
INSERT INTO "context_lineage" VALUES('g_seeds','f073c430464ca4282a4da3eb347ca4d08bc08c3bea59a28e08745961d0aae489',4,'["c_00000000000000af"]',5,'2026-07-07 21:02:11');
INSERT INTO "context_lineage" VALUES('g_seeds','96fbce42d0ad86a8716070ecfdb56b913525ae509950f6d64516ff9c9bc6aadf',1,'["c_0000000000000094"]',6,'2026-07-07 23:02:18');
INSERT INTO "context_lineage" VALUES('g_seeds','96fbce42d0ad86a8716070ecfdb56b913525ae509950f6d64516ff9c9bc6aadf',2,'["c_000000000000009d"]',6,'2026-07-07 23:02:18');
INSERT INTO "context_lineage" VALUES('g_seeds','96fbce42d0ad86a8716070ecfdb56b913525ae509950f6d64516ff9c9bc6aadf',3,'["c_00000000000000a6"]',6,'2026-07-07 23:02:18');
INSERT INTO "context_lineage" VALUES('g_seeds','96fbce42d0ad86a8716070ecfdb56b913525ae509950f6d64516ff9c9bc6aadf',4,'["c_00000000000000af"]',6,'2026-07-07 23:02:18');
INSERT INTO "context_lineage" VALUES('g_seeds','96fbce42d0ad86a8716070ecfdb56b913525ae509950f6d64516ff9c9bc6aadf',5,'["c_00000000000000b8"]',6,'2026-07-07 23:02:18');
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
INSERT INTO "context_lines" VALUES('g_nursery',2,0,'l_0000000000000062','The nursery opened a second gate in May.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_garden',6,0,'l_000000000000006b','The north bed drains slowly after rain.','["unknown"]',6);
INSERT INTO "context_lines" VALUES('g_roses',2,0,'l_0000000000000074','The climbing roses flower ten days later than the shrubs.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_seeds',2,0,'l_000000000000009b','Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_seeds',3,0,'l_000000000000009b','Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_seeds',3,1,'l_00000000000000a4','Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.','["unknown"]',3);
INSERT INTO "context_lines" VALUES('g_seeds',4,0,'l_000000000000009b','Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_seeds',4,1,'l_00000000000000a4','Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.','["unknown"]',3);
INSERT INTO "context_lines" VALUES('g_seeds',4,2,'l_00000000000000ad','Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.','["unknown"]',4);
INSERT INTO "context_lines" VALUES('g_seeds',5,0,'l_000000000000009b','Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_seeds',5,1,'l_00000000000000a4','Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.','["unknown"]',3);
INSERT INTO "context_lines" VALUES('g_seeds',5,2,'l_00000000000000ad','Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.','["unknown"]',4);
INSERT INTO "context_lines" VALUES('g_seeds',5,3,'l_00000000000000b6','Drawer 3 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 4.','["unknown"]',5);
INSERT INTO "context_lines" VALUES('g_seeds',6,0,'l_000000000000009b','Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.','["unknown"]',2);
INSERT INTO "context_lines" VALUES('g_seeds',6,1,'l_00000000000000a4','Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.','["unknown"]',3);
INSERT INTO "context_lines" VALUES('g_seeds',6,2,'l_00000000000000ad','Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.','["unknown"]',4);
INSERT INTO "context_lines" VALUES('g_seeds',6,3,'l_00000000000000b6','Drawer 3 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 4.','["unknown"]',5);
INSERT INTO "context_lines" VALUES('g_seeds',6,4,'l_00000000000000bf','Drawer 4 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 5.','["unknown"]',6);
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
INSERT INTO "contributions" VALUES('c_0000000000000003','g_garden','[Input change chg_0000000000000002 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000001
- source scope: g_garden
- before: (nothing — this is an addition)
- after: The greenhouse door stays shut.','context','manager-refresh',NULL,'g_garden','scope-manager','change-event','2026-07-06T09:00:01+00:00','2026-07-06 09:00:01',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000005','g_roses','[Input change chg_0000000000000002 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000001
- source scope: g_garden
- before: (nothing — this is an addition)
- after: The greenhouse door stays shut.','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-06T09:00:02+00:00','2026-07-06 09:00:02',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000007','g_seeds','[Input change chg_0000000000000002 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000001
- source scope: g_garden
- before: (nothing — this is an addition)
- after: The greenhouse door stays shut.','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-06T09:00:03+00:00','2026-07-06 09:00:03',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000009','g_nursery','Every plant for sale carries a label.','directive',NULL,NULL,'g_nursery',NULL,'s-g_nursery','2026-11-02T09:00:00+00:00','2026-07-06 09:00:03',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000000e','g_garden','[Input change chg_000000000000000c — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000009
- source scope: g_nursery
- before: (nothing — this is an addition)
- after: c_0000000000000009','context','manager-refresh',NULL,'g_garden','scope-manager','change-event','2026-07-06T09:00:10+00:00','2026-07-06 09:00:10',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000010','g_roses','[Input change chg_000000000000000c — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000009
- source scope: g_nursery
- before: (nothing — this is an addition)
- after: c_0000000000000009','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-06T09:00:11+00:00','2026-07-06 09:00:11',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000012','g_seeds','[Input change chg_000000000000000c — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000009
- source scope: g_nursery
- before: (nothing — this is an addition)
- after: c_0000000000000009','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-06T09:00:12+00:00','2026-07-06 09:00:12',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000014','g_garden','Tools are cleaned before they are put away.','directive',NULL,NULL,'g_garden',NULL,'s-g_garden','2026-11-02T09:00:00+00:00','2026-07-06 12:00:12',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000001b','g_roses','[Input change chg_0000000000000019 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000014
- source scope: g_garden
- before: (nothing — this is an addition)
- after: c_0000000000000014','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-06T12:00:20+00:00','2026-07-06 12:00:20',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000001d','g_seeds','[Input change chg_0000000000000019 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000014
- source scope: g_garden
- before: (nothing — this is an addition)
- after: c_0000000000000014','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-06T12:00:21+00:00','2026-07-06 12:00:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000001f','g_garden','The beds are watered at noon.','directive',NULL,NULL,'g_garden',NULL,'s-g_garden','2026-11-02T09:00:00+00:00','2026-07-06 15:00:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000026','g_roses','[Input change chg_0000000000000024 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000001f
- source scope: g_garden
- before: c_0000000000000014
- after: c_0000000000000014, c_000000000000001f','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-06T15:00:29+00:00','2026-07-06 15:00:29',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000028','g_seeds','[Input change chg_0000000000000024 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000001f
- source scope: g_garden
- before: c_0000000000000014
- after: c_0000000000000014, c_000000000000001f','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-06T15:00:30+00:00','2026-07-06 15:00:30',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000002a','g_garden','The beds are watered at dawn.','directive',NULL,'c_000000000000001f','g_garden',NULL,'s-g_garden','2026-11-02T09:00:00+00:00','2026-07-06 18:00:30',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000032','g_roses','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000001f
- source scope: g_garden
- before: c_0000000000000014, c_000000000000001f
- after: c_0000000000000014, c_000000000000002a','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-06T18:00:38+00:00','2026-07-06 18:00:38',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000034','g_seeds','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000001f
- source scope: g_garden
- before: c_0000000000000014, c_000000000000001f
- after: c_0000000000000014, c_000000000000002a','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-06T18:00:39+00:00','2026-07-06 18:00:39',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000036','g_garden','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000001f
- source scope: g_garden
- before: c_0000000000000014, c_000000000000001f
- after: c_0000000000000014, c_000000000000002a
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_garden','scope-manager','change-event','2026-07-06T18:00:40+00:00','2026-07-06 18:00:40',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000038','g_garden','The old pump runs twice a day.','directive',NULL,NULL,'g_garden',NULL,'s-g_garden','2026-11-02T09:00:00+00:00','2026-07-06 21:00:40',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000003f','g_roses','[Input change chg_000000000000003d — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000038
- source scope: g_garden
- before: c_0000000000000014, c_000000000000002a
- after: c_0000000000000014, c_000000000000002a, c_0000000000000038','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-06T21:00:48+00:00','2026-07-06 21:00:48',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000041','g_seeds','[Input change chg_000000000000003d — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000038
- source scope: g_garden
- before: c_0000000000000014, c_000000000000002a
- after: c_0000000000000014, c_000000000000002a, c_0000000000000038','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-06T21:00:49+00:00','2026-07-06 21:00:49',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000047','g_roses','[Input change chg_0000000000000043 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000038
- source scope: g_garden
- before: The old pump runs twice a day.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-07T00:00:51+00:00','2026-07-07 00:00:51',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000049','g_seeds','[Input change chg_0000000000000043 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000038
- source scope: g_garden
- before: The old pump runs twice a day.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-07T00:00:52+00:00','2026-07-07 00:00:52',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000004b','g_garden','[Input change chg_0000000000000043 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000038
- source scope: g_garden
- before: The old pump runs twice a day.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_garden','scope-manager','change-event','2026-07-07T00:00:53+00:00','2026-07-07 00:00:53',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000004d','g_roses','Roses are pruned above an outward bud.','directive',NULL,NULL,'g_roses',NULL,'s-g_roses','2026-11-02T09:00:00+00:00','2026-07-07 00:00:53',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000054','g_seeds','Seed packets are dated by hand.','directive',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 03:01:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000005b','g_nursery','The nursery opened a second gate in May.','context',NULL,NULL,'g_nursery',NULL,'s-g_nursery','2026-11-02T09:00:00+00:00','2026-07-07 06:01:07',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000064','g_garden','The north bed drains slowly after rain.','context',NULL,NULL,'g_garden',NULL,'s-g_garden','2026-11-02T09:00:00+00:00','2026-07-07 08:01:14',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000006d','g_roses','The climbing roses flower ten days later than the shrubs.','context',NULL,NULL,'g_roses',NULL,'s-g_roses','2026-11-02T09:00:00+00:00','2026-07-07 10:01:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000076','g_roses','The roses look nice.','context',NULL,NULL,'g_roses',NULL,'s-g_roses','2026-11-02T09:00:00+00:00','2026-07-07 12:01:28',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000081','g_roses','[Input change chg_0000000000000080 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_000000000000007a
- source scope: g_seeds
- before: (nothing — this is an addition)
- after: Seed orders close on the first of the month.','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-07T13:01:36+00:00','2026-07-07 13:01:36',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000008a','g_roses','[Input change chg_0000000000000089 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000083
- source scope: g_seeds
- before: (nothing — this is an addition)
- after: Tomato seed is free this week.','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-07T14:01:39+00:00','2026-07-07 14:01:39',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000090','g_roses','[Input change chg_000000000000008f — an input this scope''s memory rests on has changed.]
- change: withdrawn
- item: pub_0000000000000083
- source scope: g_seeds
- before: Tomato seed is free this week.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_roses','scope-manager','change-event','2026-07-07T15:01:41+00:00','2026-07-07 15:01:41',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000092','g_seeds','[Input change chg_000000000000008f — an input this scope''s memory rests on has changed.]
- change: withdrawn
- item: pub_0000000000000083
- source scope: g_seeds
- before: Tomato seed is free this week.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_seeds','scope-manager','change-event','2026-07-07T15:01:42+00:00','2026-07-07 15:01:42',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000094','g_seeds','Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.','context',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 15:01:43',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000009d','g_seeds','Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.','context',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 17:01:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000a6','g_seeds','Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.','context',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 19:01:57',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000af','g_seeds','Drawer 3 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 4.','context',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 21:02:04',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000b8','g_seeds','Drawer 4 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 5.','context',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 23:02:11',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000c1','g_seeds','Drawer 9 is stuck.','context',NULL,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-08 01:02:18',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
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
INSERT INTO "directive_drops" VALUES('dd_0000000000000031','g_garden','c_000000000000001f',3,'supersede','c_000000000000002a','2026-07-06 18:00:37');
INSERT INTO "directive_drops" VALUES('dd_0000000000000045','g_garden','c_0000000000000038',5,'retire','ai_0000000000000044','2026-07-07 00:00:50');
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
INSERT INTO "directive_size_state" VALUES('g_nursery','warn',0,'2026-07-06 09:00:09');
INSERT INTO "directive_size_state" VALUES('g_nursery','alert',0,'2026-07-06 09:00:09');
INSERT INTO "directive_size_state" VALUES('g_garden','warn',0,'2026-07-06 12:00:19');
INSERT INTO "directive_size_state" VALUES('g_garden','alert',0,'2026-07-06 12:00:19');
INSERT INTO "directive_size_state" VALUES('g_roses','warn',0,'2026-07-07 00:01:00');
INSERT INTO "directive_size_state" VALUES('g_roses','alert',0,'2026-07-07 00:01:00');
INSERT INTO "directive_size_state" VALUES('g_seeds','warn',0,'2026-07-07 03:01:07');
INSERT INTO "directive_size_state" VALUES('g_seeds','alert',0,'2026-07-07 03:01:07');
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
);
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
INSERT INTO "held_condenses" VALUES('hc_00000000000000c4','g_seeds','["c_00000000000000c1"]','Seed needs cold.','[{"line": 1, "sources": ["c_0000000000000094"]}]','[]',150,3,6,'150 -> 3 words (rule A)','2026-07-08 01:02:22','held',NULL,NULL);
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
INSERT INTO "judge_usage" VALUES('jus_000000000000000a','2026-07-06T09:00:07+00:00','g_nursery','judgment','c_0000000000000009','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000015','2026-07-06T12:00:16+00:00','g_garden','judgment','c_0000000000000014','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000016','2026-07-06T12:00:18+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000020','2026-07-06T15:00:25+00:00','g_garden','judgment','c_000000000000001f','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000021','2026-07-06T15:00:27+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000002b','2026-07-06T18:00:34+00:00','g_garden','judgment','c_000000000000002a','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000002c','2026-07-06T18:00:36+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000039','2026-07-06T21:00:44+00:00','g_garden','judgment','c_0000000000000038','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000003a','2026-07-06T21:00:46+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000004e','2026-07-07T00:00:57+00:00','g_roses','judgment','c_000000000000004d','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000004f','2026-07-07T00:00:59+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000055','2026-07-07T03:01:04+00:00','g_seeds','judgment','c_0000000000000054','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000056','2026-07-07T03:01:06+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000005c','2026-07-07T06:01:11+00:00','g_nursery','judgment','c_000000000000005b','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000005d','2026-07-07T06:01:13+00:00',NULL,'own_directive_relation',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000065','2026-07-07T08:01:18+00:00','g_garden','judgment','c_0000000000000064','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000066','2026-07-07T08:01:20+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000006e','2026-07-07T10:01:25+00:00','g_roses','judgment','c_000000000000006d','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000006f','2026-07-07T10:01:27+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000077','2026-07-07T12:01:32+00:00','g_roses','judgment','c_0000000000000076','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000007b','2026-07-07T13:01:34+00:00','g_seeds','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000007d','2026-07-07T13:01:35+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000084','2026-07-07T14:01:37+00:00','g_seeds','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000086','2026-07-07T14:01:38+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000008d','2026-07-07T15:01:40+00:00','g_seeds','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000095','2026-07-07T15:01:47+00:00','g_seeds','judgment','c_0000000000000094','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000096','2026-07-07T15:01:49+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000009e','2026-07-07T17:01:54+00:00','g_seeds','judgment','c_000000000000009d','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000009f','2026-07-07T17:01:56+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000a7','2026-07-07T19:02:01+00:00','g_seeds','judgment','c_00000000000000a6','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000a8','2026-07-07T19:02:03+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000b0','2026-07-07T21:02:08+00:00','g_seeds','judgment','c_00000000000000af','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000b1','2026-07-07T21:02:10+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000b9','2026-07-07T23:02:15+00:00','g_seeds','judgment','c_00000000000000b8','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000ba','2026-07-07T23:02:17+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000c2','2026-07-08T01:02:22+00:00',NULL,'condense',NULL,'claude-haiku-4-5',NULL,0,100,20);
CREATE TABLE judgment_attempts (
    id              TEXT PRIMARY KEY,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    error_class     TEXT NOT NULL,
    message         TEXT,
    attempted_at    TEXT NOT NULL DEFAULT (datetime('now')),
    outcome         TEXT CHECK (outcome IS NULL OR outcome = 'judge_failed')
);
INSERT INTO "judgment_attempts" VALUES('ja_00000000000000c5','c_00000000000000c1','CondenseFailed','ContextLossHold: the condensed context: 150 words became 3 (rule A); it was not written','2026-07-08 01:02:22','judge_failed');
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
INSERT INTO "judgments" VALUES('j_000000000000000b','c_0000000000000009','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000009] Scripted verdict. [Engine: same-scope change by (no skill) (session s-g_nursery), bound to g_nursery: append c_0000000000000009. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-06 09:00:09',1,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000017','c_0000000000000014','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000014] Scripted verdict. [directive relation: admit, touches no rule] [Engine: same-scope change by (no skill) (session s-g_garden), bound to g_garden: append c_0000000000000014. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-06 12:00:19',1,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000022','c_000000000000001f','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000001f] Scripted verdict. [directive relation: admit, touches no rule] [Engine: same-scope change by (no skill) (session s-g_garden), bound to g_garden: append c_000000000000001f. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-06 15:00:28',2,NULL);
INSERT INTO "judgments" VALUES('j_000000000000002d','c_000000000000002a','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000002a; supersede c_000000000000001f→c_000000000000002a] Scripted verdict. [directive relation: admit, touches no rule] [Engine: same-scope change by (no skill) (session s-g_garden), bound to g_garden: append c_000000000000002a; supersede c_000000000000001f→c_000000000000002a. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-06 18:00:37',3,NULL);
INSERT INTO "judgments" VALUES('j_000000000000003b','c_0000000000000038','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000038] Scripted verdict. [directive relation: admit, touches no rule] [Engine: same-scope change by (no skill) (session s-g_garden), bound to g_garden: append c_0000000000000038. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-06 21:00:47',4,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000050','c_000000000000004d','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000004d] Scripted verdict. [directive relation: admit, touches no rule] [Engine: same-scope change by (no skill) (session s-g_roses), bound to g_roses: append c_000000000000004d. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-07 00:01:00',1,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000057','c_0000000000000054','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000054] Scripted verdict. [directive relation: admit, touches no rule] [Engine: same-scope change by (no skill) (session s-g_seeds), bound to g_seeds: append c_0000000000000054. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-07-07 03:01:07',1,NULL);
INSERT INTO "judgments" VALUES('j_000000000000005e','c_000000000000005b','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 06:01:14',2,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000067','c_0000000000000064','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 08:01:21',6,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000070','c_000000000000006d','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 10:01:28',2,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000078','c_0000000000000076','decline','scope-manager','[decline] Scripted verdict.','2026-07-07 12:01:33',NULL,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000097','c_0000000000000094','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 15:01:50',2,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000a0','c_000000000000009d','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 17:01:57',3,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000a9','c_00000000000000a6','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 19:02:04',4,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000b2','c_00000000000000af','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 21:02:11',5,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000bb','c_00000000000000b8','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, touches no rule]','2026-07-07 23:02:18',6,NULL);
CREATE TABLE metrics_events (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    scope_id   TEXT,
    session_id TEXT,
    value      REAL NOT NULL DEFAULT 1,
    detail     TEXT,
    at         TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO "metrics_events" VALUES(1,'judgment_outcome','g_nursery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000009", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_directive", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-07-06 09:00:08');
INSERT INTO "metrics_events" VALUES(2,'rule_change','g_nursery','s-g_nursery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_nursery"}','2026-07-06 09:00:09');
INSERT INTO "metrics_events" VALUES(3,'context_size','g_nursery',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-07-06 09:00:09');
INSERT INTO "metrics_events" VALUES(4,'judgment_outcome','g_garden',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000014", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-06 12:00:18');
INSERT INTO "metrics_events" VALUES(5,'attribution_reask_counts.accepts_checked','g_garden','s-g_garden',1.0,NULL,'2026-07-06 12:00:19');
INSERT INTO "metrics_events" VALUES(6,'rule_change','g_garden','s-g_garden',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_garden"}','2026-07-06 12:00:19');
INSERT INTO "metrics_events" VALUES(7,'context_size','g_garden',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-07-06 12:00:19');
INSERT INTO "metrics_events" VALUES(8,'judgment_outcome','g_garden',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000001f", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-06 15:00:27');
INSERT INTO "metrics_events" VALUES(9,'attribution_reask_counts.accepts_checked','g_garden','s-g_garden',1.0,NULL,'2026-07-06 15:00:28');
INSERT INTO "metrics_events" VALUES(10,'rule_change','g_garden','s-g_garden',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_garden"}','2026-07-06 15:00:28');
INSERT INTO "metrics_events" VALUES(11,'judgment_outcome','g_garden',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000002a", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-06 18:00:36');
INSERT INTO "metrics_events" VALUES(12,'attribution_reask_counts.accepts_checked','g_garden','s-g_garden',1.0,NULL,'2026-07-06 18:00:37');
INSERT INTO "metrics_events" VALUES(13,'rule_change','g_garden','s-g_garden',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_garden"}','2026-07-06 18:00:37');
INSERT INTO "metrics_events" VALUES(14,'rule_change','g_garden','s-g_garden',1.0,'{"contribution_id": null, "level": "own", "op": "supersede", "requester": "g_garden"}','2026-07-06 18:00:37');
INSERT INTO "metrics_events" VALUES(15,'judgment_outcome','g_garden',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000038", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-06 21:00:46');
INSERT INTO "metrics_events" VALUES(16,'attribution_reask_counts.accepts_checked','g_garden','s-g_garden',1.0,NULL,'2026-07-06 21:00:47');
INSERT INTO "metrics_events" VALUES(17,'rule_change','g_garden','s-g_garden',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_garden"}','2026-07-06 21:00:47');
INSERT INTO "metrics_events" VALUES(18,'judgment_outcome','g_roses',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000004d", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 00:00:59');
INSERT INTO "metrics_events" VALUES(19,'attribution_reask_counts.accepts_checked','g_roses','s-g_roses',1.0,NULL,'2026-07-07 00:01:00');
INSERT INTO "metrics_events" VALUES(20,'rule_change','g_roses','s-g_roses',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_roses"}','2026-07-07 00:01:00');
INSERT INTO "metrics_events" VALUES(21,'context_size','g_roses',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-07-07 00:01:00');
INSERT INTO "metrics_events" VALUES(22,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000054", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 03:01:06');
INSERT INTO "metrics_events" VALUES(23,'attribution_reask_counts.accepts_checked','g_seeds','s-g_seeds',1.0,NULL,'2026-07-07 03:01:07');
INSERT INTO "metrics_events" VALUES(24,'rule_change','g_seeds','s-g_seeds',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_seeds"}','2026-07-07 03:01:07');
INSERT INTO "metrics_events" VALUES(25,'context_size','g_seeds',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-07-07 03:01:07');
INSERT INTO "metrics_events" VALUES(26,'judgment_outcome','g_nursery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000005b", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 06:01:13');
INSERT INTO "metrics_events" VALUES(27,'context_size','g_nursery',NULL,1.0,'{"budget": 500, "over": false, "words": 8}','2026-07-07 06:01:14');
INSERT INTO "metrics_events" VALUES(28,'context_op_no_sources','g_nursery',NULL,1.0,NULL,'2026-07-07 06:01:14');
INSERT INTO "metrics_events" VALUES(29,'judgment_outcome','g_garden',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000064", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 08:01:20');
INSERT INTO "metrics_events" VALUES(30,'attribution_reask_counts.accepts_checked','g_garden','s-g_garden',1.0,NULL,'2026-07-07 08:01:21');
INSERT INTO "metrics_events" VALUES(31,'context_size','g_garden',NULL,1.0,'{"budget": 500, "over": false, "words": 7}','2026-07-07 08:01:21');
INSERT INTO "metrics_events" VALUES(32,'context_op_no_sources','g_garden',NULL,1.0,NULL,'2026-07-07 08:01:21');
INSERT INTO "metrics_events" VALUES(33,'judgment_outcome','g_roses',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000006d", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 10:01:27');
INSERT INTO "metrics_events" VALUES(34,'attribution_reask_counts.accepts_checked','g_roses','s-g_roses',1.0,NULL,'2026-07-07 10:01:28');
INSERT INTO "metrics_events" VALUES(35,'context_size','g_roses',NULL,1.0,'{"budget": 500, "over": false, "words": 10}','2026-07-07 10:01:28');
INSERT INTO "metrics_events" VALUES(36,'context_op_no_sources','g_roses',NULL,1.0,NULL,'2026-07-07 10:01:28');
INSERT INTO "metrics_events" VALUES(37,'judgment_outcome','g_roses',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000076", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "decline", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-07-07 12:01:32');
INSERT INTO "metrics_events" VALUES(38,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000094", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 15:01:49');
INSERT INTO "metrics_events" VALUES(39,'attribution_reask_counts.accepts_checked','g_seeds','s-g_seeds',1.0,NULL,'2026-07-07 15:01:50');
INSERT INTO "metrics_events" VALUES(40,'context_size','g_seeds',NULL,1.0,'{"budget": 500, "over": false, "words": 30}','2026-07-07 15:01:50');
INSERT INTO "metrics_events" VALUES(41,'context_op_no_sources','g_seeds',NULL,1.0,NULL,'2026-07-07 15:01:50');
INSERT INTO "metrics_events" VALUES(42,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000009d", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 17:01:56');
INSERT INTO "metrics_events" VALUES(43,'attribution_reask_counts.accepts_checked','g_seeds','s-g_seeds',1.0,NULL,'2026-07-07 17:01:57');
INSERT INTO "metrics_events" VALUES(44,'context_size','g_seeds',NULL,1.0,'{"budget": 500, "over": false, "words": 60}','2026-07-07 17:01:57');
INSERT INTO "metrics_events" VALUES(45,'context_op_no_sources','g_seeds',NULL,1.0,NULL,'2026-07-07 17:01:57');
INSERT INTO "metrics_events" VALUES(46,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000a6", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 19:02:03');
INSERT INTO "metrics_events" VALUES(47,'attribution_reask_counts.accepts_checked','g_seeds','s-g_seeds',1.0,NULL,'2026-07-07 19:02:04');
INSERT INTO "metrics_events" VALUES(48,'context_size','g_seeds',NULL,1.0,'{"budget": 500, "over": false, "words": 90}','2026-07-07 19:02:04');
INSERT INTO "metrics_events" VALUES(49,'context_op_no_sources','g_seeds',NULL,1.0,NULL,'2026-07-07 19:02:04');
INSERT INTO "metrics_events" VALUES(50,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000af", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 21:02:10');
INSERT INTO "metrics_events" VALUES(51,'attribution_reask_counts.accepts_checked','g_seeds','s-g_seeds',1.0,NULL,'2026-07-07 21:02:11');
INSERT INTO "metrics_events" VALUES(52,'context_size','g_seeds',NULL,1.0,'{"budget": 500, "over": false, "words": 120}','2026-07-07 21:02:11');
INSERT INTO "metrics_events" VALUES(53,'context_op_no_sources','g_seeds',NULL,1.0,NULL,'2026-07-07 21:02:11');
INSERT INTO "metrics_events" VALUES(54,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000b8", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-07-07 23:02:17');
INSERT INTO "metrics_events" VALUES(55,'attribution_reask_counts.accepts_checked','g_seeds','s-g_seeds',1.0,NULL,'2026-07-07 23:02:18');
INSERT INTO "metrics_events" VALUES(56,'context_size','g_seeds',NULL,1.0,'{"budget": 500, "over": false, "words": 150}','2026-07-07 23:02:18');
INSERT INTO "metrics_events" VALUES(57,'context_op_no_sources','g_seeds',NULL,1.0,NULL,'2026-07-07 23:02:18');
INSERT INTO "metrics_events" VALUES(58,'context_loss_hold','g_seeds',NULL,1.0,'{"contribution_ids": ["c_00000000000000c1"], "lost_ids": [], "new_words": 3, "old_words": 150, "rule": "A", "source": "condense"}','2026-07-08 01:02:22');
INSERT INTO "metrics_events" VALUES(59,'condense_failed','g_seeds',NULL,1.0,'{"budget": 80, "cause": "ContextLossHold", "contribution_ids": ["c_00000000000000c1"], "message": "the condensed context: 150 words became 3 (rule A); it was not written", "old_words": 150}','2026-07-08 01:02:22');
INSERT INTO "metrics_events" VALUES(60,'judgment_outcome','g_seeds',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000c1", "error_class": "CondenseFailed", "input_tokens": 100, "judge_calls": 1, "outcome": "failed", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-07-08 01:02:22');
CREATE TABLE metrics_purge_state (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    last_purge_at TEXT NOT NULL
);
INSERT INTO "metrics_purge_state" VALUES(1,'2026-07-08 01:02:22');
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
INSERT INTO "operator_acts" VALUES('op_0000000000000001','publish','g_garden','directive','The greenhouse door stays shut.','greenhouse',NULL,NULL,'2026-07-06 09:00:00');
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
INSERT INTO "pending_notices" VALUES('pn_0000000000000079','g_roses','declined','c_0000000000000076','j_0000000000000078','Scripted verdict.','2026-07-07 12:01:33','open',NULL,NULL);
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
INSERT INTO "publication_acts" VALUES('pub_000000000000007a','g_seeds','publish','context','Seed orders close on the first of the month.',NULL,'["subject:orders"]',NULL,NULL,NULL,0,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 13:01:33',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_0000000000000083','g_seeds','publish','context','Tomato seed is free this week.',NULL,'["subject:tomatoes"]',NULL,NULL,NULL,0,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 14:01:36',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_000000000000008c','g_seeds','withdraw',NULL,NULL,NULL,NULL,'pub_0000000000000083',NULL,NULL,0,NULL,'g_seeds',NULL,'s-g_seeds','2026-11-02T09:00:00+00:00','2026-07-07 15:01:39',NULL,NULL,NULL);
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
INSERT INTO "publication_judgments" VALUES('pubj_000000000000007e','pub_000000000000007a','accept','scope-manager','Scripted verdict.','2026-07-07 13:01:35');
INSERT INTO "publication_judgments" VALUES('pubj_0000000000000087','pub_0000000000000083','accept','scope-manager','Scripted verdict.','2026-07-07 14:01:38');
INSERT INTO "publication_judgments" VALUES('pubj_000000000000008e','pub_000000000000008c','accept','scope-manager','The week is over.','2026-07-07 15:01:40');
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
INSERT INTO "relation_calls" VALUES('rc_0000000000000018','c_0000000000000014',NULL,'directive','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-06 12:00:19');
INSERT INTO "relation_calls" VALUES('rc_0000000000000023','c_000000000000001f',NULL,'directive','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-06 15:00:28');
INSERT INTO "relation_calls" VALUES('rc_000000000000002e','c_000000000000002a',NULL,'directive','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-06 18:00:37');
INSERT INTO "relation_calls" VALUES('rc_000000000000003c','c_0000000000000038',NULL,'directive','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-06 21:00:47');
INSERT INTO "relation_calls" VALUES('rc_0000000000000051','c_000000000000004d',NULL,'directive','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 00:01:00');
INSERT INTO "relation_calls" VALUES('rc_0000000000000058','c_0000000000000054',NULL,'directive','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 03:01:07');
INSERT INTO "relation_calls" VALUES('rc_000000000000005f','c_000000000000005b',NULL,'context','unrelated','c_0000000000000009','g_nursery (this scope)',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 06:01:14');
INSERT INTO "relation_calls" VALUES('rc_0000000000000068','c_0000000000000064',NULL,'context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 08:01:21');
INSERT INTO "relation_calls" VALUES('rc_0000000000000071','c_000000000000006d',NULL,'context','unrelated','c_000000000000004d','g_roses (this scope)',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 10:01:28');
INSERT INTO "relation_calls" VALUES('rc_000000000000007f',NULL,'pub_000000000000007a','context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 13:01:35');
INSERT INTO "relation_calls" VALUES('rc_0000000000000088',NULL,'pub_0000000000000083','context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 14:01:38');
INSERT INTO "relation_calls" VALUES('rc_0000000000000098','c_0000000000000094',NULL,'context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 15:01:50');
INSERT INTO "relation_calls" VALUES('rc_00000000000000a1','c_000000000000009d',NULL,'context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 17:01:57');
INSERT INTO "relation_calls" VALUES('rc_00000000000000aa','c_00000000000000a6',NULL,'context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 19:02:04');
INSERT INTO "relation_calls" VALUES('rc_00000000000000b3','c_00000000000000af',NULL,'context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 21:02:11');
INSERT INTO "relation_calls" VALUES('rc_00000000000000bc','c_00000000000000b8',NULL,'context','unrelated','c_0000000000000009','g_nursery',NULL,NULL,NULL,'admit',1,'touches no rule',NULL,'2026-07-07 23:02:18');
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
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000cd','c_0000000000000014','g_garden','judge_proposal','["c_0000000000000014", "c_0000000000000064"]','2026-10-11 01:02:24','open',NULL,'Review pass (stale_directive): The note describes another way of working.');
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d0','c_0000000000000009','g_nursery','age','[]','2026-10-11 01:02:25','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d1','c_0000000000000009','g_nursery','disuse','[]','2026-10-11 01:02:25','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d2','c_0000000000000014','g_garden','age','[]','2026-10-11 01:02:26','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d3','c_0000000000000014','g_garden','disuse','[]','2026-10-11 01:02:26','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d4','c_000000000000002a','g_garden','age','[]','2026-10-11 01:02:26','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d5','c_000000000000002a','g_garden','disuse','[]','2026-10-11 01:02:26','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d6','op_0000000000000001','g_garden','age','[]','2026-10-11 01:02:26','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d7','op_0000000000000001','g_garden','disuse','[]','2026-10-11 01:02:26','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d8','c_000000000000004d','g_roses','age','[]','2026-10-11 01:02:27','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000d9','c_000000000000004d','g_roses','disuse','[]','2026-10-11 01:02:27','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000da','c_0000000000000054','g_seeds','age','[]','2026-10-11 01:02:28','open',NULL,NULL);
INSERT INTO "retirement_candidates" VALUES('rc_00000000000000db','c_0000000000000054','g_seeds','disuse','[]','2026-10-11 01:02:28','open',NULL,NULL);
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
INSERT INTO "retirements" VALUES('ret_0000000000000046','g_garden','c_0000000000000038','scope-session','The old pump was sold.','2026-07-07 00:00:50',NULL,'currency','The old pump was sold.','s-g_garden','act',NULL,NULL,'ai_0000000000000044','{"id":"c_0000000000000038","content":"The old pump runs twice a day.","subject":null,"source_scope_id":"g_garden","source_skill":null,"created_at":"2026-07-06 21:00:40","adopted_from":null,"end_condition":null,"set_by":null}',NULL,NULL);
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
INSERT INTO "review_passes" VALUES('rp_0000000000c6','2026-10-11 01:02:24','2026-10-11 01:02:24','manual','["g_nursery", "g_garden", "g_roses", "g_seeds"]',4,3,'[]',NULL,1251,NULL);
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
INSERT INTO "review_reports" VALUES('rr_0000000000c7','rp_0000000000c6','operator','stuck_item','["hc_00000000000000c4"]','2026-10-11 01:02:24','g_seeds','held condense waiting since 2026-07-08 01:02:22',NULL,'open',NULL,NULL,NULL);
INSERT INTO "review_reports" VALUES('rr_0000000000c8','rp_0000000000c6','g_seeds','stuck_item','["hc_00000000000000c4"]','2026-10-11 01:02:24','g_seeds','held condense waiting since 2026-07-08 01:02:22',NULL,'open',NULL,NULL,NULL);
INSERT INTO "review_reports" VALUES('rr_0000000000c9','rp_0000000000c6','operator','stuck_item','["pn_0000000000000079"]','2026-10-11 01:02:24','g_roses','pending item open since 2026-07-07 12:01:33',NULL,'open',NULL,NULL,NULL);
INSERT INTO "review_reports" VALUES('rr_0000000000ca','rp_0000000000c6','g_roses','stuck_item','["pn_0000000000000079"]','2026-10-11 01:02:24','g_roses','pending item open since 2026-07-07 12:01:33',NULL,'open',NULL,NULL,NULL);
INSERT INTO "review_reports" VALUES('rr_0000000000cb','rp_0000000000c6','operator','stale_directive','["c_0000000000000014", "c_0000000000000064"]','2026-10-11 01:02:24','g_garden','The note describes another way of working.',NULL,'open',NULL,NULL,NULL);
INSERT INTO "review_reports" VALUES('rr_0000000000cc','rp_0000000000c6','g_garden','stale_directive','["c_0000000000000014", "c_0000000000000064"]','2026-10-11 01:02:24','g_garden','The note describes another way of working.',NULL,'open',NULL,NULL,NULL);
INSERT INTO "review_reports" VALUES('rr_0000000000cf','rp_0000000000c6','operator','stale_directive','["op_0000000000000001"]','2026-10-11 01:02:24','g_garden','The greenhouse has no door any more.',NULL,'open',NULL,NULL,NULL);
CREATE TABLE summary_snapshots (
    scope_id   TEXT NOT NULL,
    version    INTEGER NOT NULL,
    rendered   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, version)
);
INSERT INTO "summary_snapshots" VALUES('g_garden',1,'---
condensed: false
scope_id: g_garden
updated_at: ''2026-07-06T12:00:17+00:00''
version: 1
---

# Scope: g_garden

## Directives

### [c_0000000000000014] Tools are cleaned before they are put away.
- subject: 
- source: scope=g_garden · at=2026-07-06 12:00:12

> Tools are cleaned before they are put away.

## Context

_(none yet)_
','2026-07-06 15:00:28');
INSERT INTO "summary_snapshots" VALUES('g_garden',2,'---
condensed: false
scope_id: g_garden
updated_at: ''2026-07-06T15:00:26+00:00''
version: 2
---

# Scope: g_garden

## Directives

### [c_0000000000000014] Tools are cleaned before they are put away.
- subject: 
- source: scope=g_garden · at=2026-07-06 12:00:12

> Tools are cleaned before they are put away.

### [c_000000000000001f] The beds are watered at noon.
- subject: 
- source: scope=g_garden · at=2026-07-06 15:00:21

> The beds are watered at noon.

## Context

_(none yet)_
','2026-07-06 18:00:37');
INSERT INTO "summary_snapshots" VALUES('g_garden',3,'---
condensed: false
scope_id: g_garden
updated_at: ''2026-07-06T18:00:35+00:00''
version: 3
---

# Scope: g_garden

## Directives

### [c_0000000000000014] Tools are cleaned before they are put away.
- subject: 
- source: scope=g_garden · at=2026-07-06 12:00:12

> Tools are cleaned before they are put away.

### [c_000000000000002a] The beds are watered at dawn.
- subject: 
- source: scope=g_garden · at=2026-07-06 18:00:30

> The beds are watered at dawn.

## Context

_(none yet)_
','2026-07-06 21:00:47');
INSERT INTO "summary_snapshots" VALUES('g_garden',4,'---
condensed: false
scope_id: g_garden
updated_at: ''2026-07-06T21:00:45+00:00''
version: 4
---

# Scope: g_garden

## Directives

### [c_0000000000000014] Tools are cleaned before they are put away.
- subject: 
- source: scope=g_garden · at=2026-07-06 12:00:12

> Tools are cleaned before they are put away.

### [c_000000000000002a] The beds are watered at dawn.
- subject: 
- source: scope=g_garden · at=2026-07-06 18:00:30

> The beds are watered at dawn.

### [c_0000000000000038] The old pump runs twice a day.
- subject: 
- source: scope=g_garden · at=2026-07-06 21:00:40

> The old pump runs twice a day.

## Context

_(none yet)_
','2026-07-07 00:00:50');
INSERT INTO "summary_snapshots" VALUES('g_nursery',1,'---
condensed: false
scope_id: g_nursery
updated_at: ''2026-07-06T09:00:08+00:00''
version: 1
---

# Scope: g_nursery

## Directives

### [c_0000000000000009] Every plant for sale carries a label.
- subject: 
- source: scope=g_nursery · at=2026-07-06 09:00:03

> Every plant for sale carries a label.

## Context

_(none yet)_
','2026-07-07 06:01:14');
INSERT INTO "summary_snapshots" VALUES('g_nursery',2,'---
condensed: false
scope_id: g_nursery
updated_at: ''2026-07-07T06:01:12+00:00''
version: 2
---

# Scope: g_nursery

## Directives

### [c_0000000000000009] Every plant for sale carries a label.
- subject: 
- source: scope=g_nursery · at=2026-07-06 09:00:03

> Every plant for sale carries a label.

## Context

The nursery opened a second gate in May.
','2026-07-07 06:01:14');
INSERT INTO "summary_snapshots" VALUES('g_garden',5,'---
condensed: false
scope_id: g_garden
updated_at: ''2026-07-07T00:00:50+00:00''
version: 5
---

# Scope: g_garden

## Directives

### [c_0000000000000014] Tools are cleaned before they are put away.
- subject: 
- source: scope=g_garden · at=2026-07-06 12:00:12

> Tools are cleaned before they are put away.

### [c_000000000000002a] The beds are watered at dawn.
- subject: 
- source: scope=g_garden · at=2026-07-06 18:00:30

> The beds are watered at dawn.

## Context

_(none yet)_
','2026-07-07 08:01:21');
INSERT INTO "summary_snapshots" VALUES('g_garden',6,'---
condensed: false
scope_id: g_garden
updated_at: ''2026-07-07T08:01:19+00:00''
version: 6
---

# Scope: g_garden

## Directives

### [c_0000000000000014] Tools are cleaned before they are put away.
- subject: 
- source: scope=g_garden · at=2026-07-06 12:00:12

> Tools are cleaned before they are put away.

### [c_000000000000002a] The beds are watered at dawn.
- subject: 
- source: scope=g_garden · at=2026-07-06 18:00:30

> The beds are watered at dawn.

## Context

The north bed drains slowly after rain.
','2026-07-07 08:01:21');
INSERT INTO "summary_snapshots" VALUES('g_roses',1,'---
condensed: false
scope_id: g_roses
updated_at: ''2026-07-07T00:00:58+00:00''
version: 1
---

# Scope: g_roses

## Directives

### [c_000000000000004d] Roses are pruned above an outward bud.
- subject: 
- source: scope=g_roses · at=2026-07-07 00:00:53

> Roses are pruned above an outward bud.

## Context

_(none yet)_
','2026-07-07 10:01:28');
INSERT INTO "summary_snapshots" VALUES('g_roses',2,'---
condensed: false
scope_id: g_roses
updated_at: ''2026-07-07T10:01:26+00:00''
version: 2
---

# Scope: g_roses

## Directives

### [c_000000000000004d] Roses are pruned above an outward bud.
- subject: 
- source: scope=g_roses · at=2026-07-07 00:00:53

> Roses are pruned above an outward bud.

## Context

The climbing roses flower ten days later than the shrubs.
','2026-07-07 10:01:28');
INSERT INTO "summary_snapshots" VALUES('g_seeds',1,'---
condensed: false
scope_id: g_seeds
updated_at: ''2026-07-07T03:01:05+00:00''
version: 1
---

# Scope: g_seeds

## Directives

### [c_0000000000000054] Seed packets are dated by hand.
- subject: 
- source: scope=g_seeds · at=2026-07-07 03:01:00

> Seed packets are dated by hand.

## Context

_(none yet)_
','2026-07-07 15:01:50');
INSERT INTO "summary_snapshots" VALUES('g_seeds',2,'---
condensed: false
scope_id: g_seeds
updated_at: ''2026-07-07T15:01:48+00:00''
version: 2
---

# Scope: g_seeds

## Directives

### [c_0000000000000054] Seed packets are dated by hand.
- subject: 
- source: scope=g_seeds · at=2026-07-07 03:01:00

> Seed packets are dated by hand.

## Context

Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.
','2026-07-07 17:01:57');
INSERT INTO "summary_snapshots" VALUES('g_seeds',3,'---
condensed: false
scope_id: g_seeds
updated_at: ''2026-07-07T17:01:55+00:00''
version: 3
---

# Scope: g_seeds

## Directives

### [c_0000000000000054] Seed packets are dated by hand.
- subject: 
- source: scope=g_seeds · at=2026-07-07 03:01:00

> Seed packets are dated by hand.

## Context

Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.
Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.
','2026-07-07 19:02:04');
INSERT INTO "summary_snapshots" VALUES('g_seeds',4,'---
condensed: false
scope_id: g_seeds
updated_at: ''2026-07-07T19:02:02+00:00''
version: 4
---

# Scope: g_seeds

## Directives

### [c_0000000000000054] Seed packets are dated by hand.
- subject: 
- source: scope=g_seeds · at=2026-07-07 03:01:00

> Seed packets are dated by hand.

## Context

Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.
Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.
Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.
','2026-07-07 21:02:11');
INSERT INTO "summary_snapshots" VALUES('g_seeds',5,'---
condensed: false
scope_id: g_seeds
updated_at: ''2026-07-07T21:02:09+00:00''
version: 5
---

# Scope: g_seeds

## Directives

### [c_0000000000000054] Seed packets are dated by hand.
- subject: 
- source: scope=g_seeds · at=2026-07-07 03:01:00

> Seed packets are dated by hand.

## Context

Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.
Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.
Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.
Drawer 3 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 4.
','2026-07-07 23:02:18');
INSERT INTO "summary_snapshots" VALUES('g_seeds',6,'---
condensed: false
scope_id: g_seeds
updated_at: ''2026-07-07T23:02:16+00:00''
version: 6
---

# Scope: g_seeds

## Directives

### [c_0000000000000054] Seed packets are dated by hand.
- subject: 
- source: scope=g_seeds · at=2026-07-07 03:01:00

> Seed packets are dated by hand.

## Context

Drawer 0 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 1.
Drawer 1 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 2.
Drawer 2 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 3.
Drawer 3 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 4.
Drawer 4 holds seed that needs a cold month, a layer of damp sand, a label on both sides, and a check for mould every second week of month 5.
','2026-07-07 23:02:18');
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
CREATE INDEX review_reports_by_recipient ON review_reports (recipient_scope, created_at);
CREATE INDEX review_reports_by_pass ON review_reports (pass_id);
CREATE INDEX idx_restore_requests_scope ON restore_requests(scope_id, disposition);
CREATE INDEX idx_directive_drops_scope ON directive_drops(scope_id, created_at);
CREATE INDEX idx_directive_drops_directive ON directive_drops(directive_id);
CREATE INDEX idx_context_line_drops_scope ON context_line_drops(scope_id, created_at);
CREATE INDEX idx_contribution_supersedes_target ON contribution_supersedes(superseded_id);
COMMIT;
