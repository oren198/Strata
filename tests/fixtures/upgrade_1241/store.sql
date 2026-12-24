BEGIN TRANSACTION;
CREATE TABLE _migrations (
            name        TEXT PRIMARY KEY,
            applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );
INSERT INTO "_migrations" VALUES('0001_initial.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0002_drop_fleet_tables.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0003_judgment_attempts.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0004_operator.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0005_publication.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0006_optional_skill.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0007_failed_judgment_marker.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0008_publication_judgment_attempts.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0009_publication_relay.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0010_change_events.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0011_change_event_kinds.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0012_directive_unspliced_kind.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0013_judgment_summary_version.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0014_self_notice.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0015_retirement_circumstance.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0016_acted_on.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0017_claim_kinds.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0018_raised_from_operator_evidence.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0019_condensation_drops.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0020_claim_carrier_checks.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0021_restore_act.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0022_adopted_from.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0023_fleet_structure_act.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0024_judge_usage.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0025_structure_change_kinds.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0026_directive_forgetting.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0027_relation_calls.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0028_human_review.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0029_amendment_intents.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0030_received_via.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0031_judge_proposal.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0032_directive_proposals.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0033_metrics_events.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0034_pending_list.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0035_held_condenses.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0036_notice_deliveries.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0037_alerts.sql','2026-11-02 09:00:00');
INSERT INTO "_migrations" VALUES('0038_review_pass.sql','2026-11-02 09:00:00');
CREATE TABLE alert_eval_state (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    last_eval_at TEXT NOT NULL
);
INSERT INTO "alert_eval_state" VALUES(1,'2026-11-12 09:07:17');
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
INSERT INTO "alerts" VALUES('al_000000000000','g_recipes','context_loss_hold','2026-11-12 09:07:29','2026-11-12 09:07:29',1,'{"contribution_ids": ["c_0000000000000263"], "lost_ids": [], "new_words": 3, "old_words": 112, "rule": "A", "source": "condense"}','open',NULL,NULL);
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
INSERT INTO "amendment_intents" VALUES('ai_0000000000000005','g_company',1,'done','{"judged_ids": ["c_0000000000000001"], "change_ids": ["chg_0000000000000004"], "hop": 0, "previous_ids": [], "new_ids": ["c_0000000000000001"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-02 09:00:06','2026-11-02 09:00:10');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000014','g_company',2,'done','{"judged_ids": ["c_000000000000000e"], "change_ids": ["chg_0000000000000013"], "hop": 0, "previous_ids": ["c_0000000000000001"], "new_ids": ["c_0000000000000001"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-02 12:00:17','2026-11-02 12:00:17');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000068','g_bakery',1,'done','{"judged_ids": ["c_0000000000000062"], "change_ids": ["chg_0000000000000067"], "hop": 0, "previous_ids": [], "new_ids": ["c_0000000000000062"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-03 14:00:57','2026-11-03 14:01:00');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000075','g_bakery',2,'done','{"judged_ids": ["c_000000000000006f"], "change_ids": ["chg_0000000000000074"], "hop": 0, "previous_ids": ["c_0000000000000062"], "new_ids": ["c_0000000000000062", "c_000000000000006f"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-03 17:01:07','2026-11-03 17:01:10');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000082','g_bakery',3,'done','{"judged_ids": ["c_000000000000007c"], "change_ids": ["chg_0000000000000081"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000006f"], "new_ids": ["c_0000000000000062", "c_000000000000007c"], "retirements": [], "removals": [["c_000000000000006f", "c_000000000000007c"]], "removed_directive_ids": ["c_000000000000006f"], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-03 20:01:17','2026-11-03 20:01:21');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000091','g_bakery',4,'done','{"judged_ids": ["c_000000000000008b"], "change_ids": ["chg_0000000000000090"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-03 20:01:28','2026-11-03 20:01:31');
INSERT INTO "amendment_intents" VALUES('ai_000000000000009e','g_bakery',5,'done','{"judged_ids": ["c_0000000000000098"], "change_ids": ["chg_000000000000009d"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-03 23:01:38','2026-11-03 23:01:41');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000ab','g_bakery',6,'done','{"judged_ids": ["c_00000000000000a5"], "change_ids": ["chg_00000000000000aa"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 02:01:48','2026-11-04 02:01:51');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000b8','g_bakery',7,'done','{"judged_ids": ["c_00000000000000b2"], "change_ids": ["chg_00000000000000b7"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 05:01:58','2026-11-04 05:02:01');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000c5','g_bakery',8,'done','{"judged_ids": ["c_00000000000000bf"], "change_ids": ["chg_00000000000000c4"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 08:02:09','2026-11-04 08:02:12');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000d2','g_bakery',9,'done','{"judged_ids": ["c_00000000000000cc"], "change_ids": ["chg_00000000000000d1"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 11:02:20','2026-11-04 11:02:23');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000df','g_bakery',10,'done','{"judged_ids": ["c_00000000000000d9"], "change_ids": ["chg_00000000000000de"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 14:02:31','2026-11-04 14:02:34');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000ec','g_bakery',11,'done','{"judged_ids": ["c_00000000000000e6"], "change_ids": ["chg_00000000000000eb"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 17:02:41','2026-11-04 17:02:44');
INSERT INTO "amendment_intents" VALUES('ai_00000000000000f9','g_bakery',12,'done','{"judged_ids": ["c_00000000000000f3"], "change_ids": ["chg_00000000000000f8"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_000000000000008b", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6", "c_00000000000000f3"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-04 20:02:51','2026-11-04 20:02:54');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000101','g_bakery',13,'done','{"type": "retire_act", "judged_ids": [], "directive_id": "c_000000000000008b", "kind": "currency", "notice": "Rye moved to another supplier.", "actor_session_id": "s-g_bakery", "retired_by": "scope-session", "cause": "act", "end_condition": null, "evidence_contribution_id": null, "before": "Rye bread is baked on Mondays.", "directive_json": "{\"id\":\"c_000000000000008b\",\"content\":\"Rye bread is baked on Mondays.\",\"subject\":null,\"source_scope_id\":\"g_bakery\",\"source_skill\":null,\"created_at\":\"2026-11-03 20:01:21\",\"adopted_from\":null,\"end_condition\":null,\"set_by\":null}", "remaining_ids": ["c_0000000000000062", "c_000000000000007c", "c_0000000000000098", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6", "c_00000000000000f3"], "change_id": "chg_0000000000000100"}','2026-11-04 23:02:54','2026-11-04 23:02:59');
INSERT INTO "amendment_intents" VALUES('ai_000000000000010c','g_bakery',14,'done','{"type": "retire_act", "judged_ids": [], "directive_id": "c_0000000000000098", "kind": "correction", "notice": "Salt was always weighed on scales.", "actor_session_id": "s-g_bakery", "retired_by": "scope-session", "cause": "act", "end_condition": null, "evidence_contribution_id": null, "before": "Salt is weighed in spoons.", "directive_json": "{\"id\":\"c_0000000000000098\",\"content\":\"Salt is weighed in spoons.\",\"subject\":null,\"source_scope_id\":\"g_bakery\",\"source_skill\":null,\"created_at\":\"2026-11-03 23:01:31\",\"adopted_from\":null,\"end_condition\":null,\"set_by\":null}", "remaining_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000a5", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6", "c_00000000000000f3"], "change_id": "chg_000000000000010b"}','2026-11-04 23:02:59','2026-11-04 23:03:04');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000121','g_bakery',16,'done','{"type": "retire_act", "judged_ids": [], "directive_id": "c_00000000000000b2", "kind": "currency", "notice": "Aprons are thrown away now.", "actor_session_id": "s-g_bakery", "retired_by": "scope-session", "cause": "act", "end_condition": null, "evidence_contribution_id": null, "before": "Aprons are changed at lunch.", "directive_json": "{\"id\":\"c_00000000000000b2\",\"content\":\"Aprons are changed at lunch.\",\"subject\":null,\"source_scope_id\":\"g_bakery\",\"source_skill\":null,\"created_at\":\"2026-11-04 05:01:51\",\"adopted_from\":null,\"end_condition\":null,\"set_by\":null}", "remaining_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6", "c_00000000000000f3"], "change_id": "chg_0000000000000120"}','2026-11-04 23:03:09','2026-11-04 23:03:14');
INSERT INTO "amendment_intents" VALUES('ai_000000000000013a','g_bakery',18,'done','{"judged_ids": ["c_0000000000000134"], "change_ids": ["chg_0000000000000139"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6", "c_00000000000000f3"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000d9", "c_00000000000000e6", "c_0000000000000134"], "retirements": [{"directive_id": "c_00000000000000f3", "reason": "Scripted verdict.", "changed_circumstance": "end condition judged met: \"the cold room is repaired\" / the repair bill of the cold room is paid", "extra": {"kind": "currency", "notice": "end condition judged met: \"the cold room is repaired\" / the repair bill of the cold room is paid", "actor_session_id": "s-g_bakery", "cause": "condition_judged", "end_condition": "{\"kind\":\"judged\",\"until\":null,\"condition\":\"the cold room is repaired\"}", "evidence_contribution_id": "c_0000000000000134"}, "directive_json": "{\"id\":\"c_00000000000000f3\",\"content\":\"Dough rests in the cellar.\",\"subject\":null,\"source_scope_id\":\"g_bakery\",\"source_skill\":null,\"created_at\":\"2026-11-04 20:02:44\",\"adopted_from\":null,\"end_condition\":{\"kind\":\"judged\",\"until\":null,\"condition\":\"the cold room is repaired\"},\"set_by\":\"c_00000000000000f3\"}"}], "removals": [["c_00000000000000f3", "c_0000000000000134"]], "removed_directive_ids": ["c_00000000000000f3"], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-05 00:03:27','2026-11-05 00:03:31');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000145','g_bakery',19,'done','{"type": "retire_act", "judged_ids": [], "directive_id": "c_00000000000000d9", "kind": "currency", "notice": "end condition set by c_00000000000000d9 (s-g_bakery): bound until 2026-11-08.", "actor_session_id": "engine", "retired_by": "engine:date-lapse", "cause": "date_lapse", "end_condition": "{\"kind\":\"date\",\"until\":\"2026-11-08\",\"condition\":null}", "evidence_contribution_id": null, "before": "Pumpkin pies go in the window.", "directive_json": "{\"id\":\"c_00000000000000d9\",\"content\":\"Pumpkin pies go in the window.\",\"subject\":null,\"source_scope_id\":\"g_bakery\",\"source_skill\":null,\"created_at\":\"2026-11-04 14:02:24\",\"adopted_from\":null,\"end_condition\":{\"kind\":\"date\",\"until\":\"2026-11-08\",\"condition\":null},\"set_by\":\"c_00000000000000d9\"}", "remaining_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "change_id": "chg_0000000000000144"}','2026-11-10 00:03:33','2026-11-10 00:03:38');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000156','g_bakery',20,'done','{"judged_ids": ["c_000000000000014f"], "change_ids": ["chg_0000000000000155"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 00:03:46','2026-11-10 00:03:46');
INSERT INTO "amendment_intents" VALUES('ai_000000000000015e','g_bakery',21,'done','{"judged_ids": ["c_0000000000000158"], "change_ids": ["chg_000000000000015d"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 02:03:53','2026-11-10 02:03:53');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000166','g_bakery',22,'done','{"judged_ids": ["c_0000000000000160"], "change_ids": ["chg_0000000000000165"], "hop": 0, "previous_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "new_ids": ["c_0000000000000062", "c_000000000000007c", "c_00000000000000b2", "c_00000000000000bf", "c_00000000000000cc", "c_00000000000000e6", "c_0000000000000134"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 04:04:00','2026-11-10 04:04:00');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001aa','g_shop',1,'done','{"judged_ids": ["c_00000000000001a4"], "change_ids": ["chg_00000000000001a9"], "hop": 0, "previous_ids": [], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 11:04:31','2026-11-10 11:04:31');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001af','g_shop',2,'done','{"judged_ids": ["c_00000000000001ab"], "change_ids": ["chg_00000000000001ae"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 14:04:37','2026-11-10 14:04:37');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001b8','g_shop',3,'done','{"judged_ids": ["c_00000000000001b0"], "change_ids": ["chg_00000000000001b7"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 16:04:44','2026-11-10 16:04:44');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001bf','g_shop',4,'done','{"judged_ids": ["c_00000000000001b9"], "change_ids": ["chg_00000000000001be"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 18:04:50','2026-11-10 18:04:50');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001c8','g_shop',5,'done','{"judged_ids": ["c_00000000000001c4"], "change_ids": ["chg_00000000000001c7"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-10 22:05:01','2026-11-10 22:05:01');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001d1','g_shop',6,'done','{"judged_ids": ["c_00000000000001c9"], "change_ids": ["chg_00000000000001d0"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 00:05:10','2026-11-11 00:05:10');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001d7','g_shop',7,'done','{"judged_ids": ["c_00000000000001d2"], "change_ids": ["chg_00000000000001d6"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 02:05:16','2026-11-11 02:05:16');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001de','g_ovens',1,'done','{"judged_ids": ["c_00000000000001d8"], "change_ids": ["chg_00000000000001dd"], "hop": 0, "previous_ids": [], "new_ids": ["c_00000000000001d8"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 06:05:24','2026-11-11 06:05:24');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001e6','g_ovens',2,'done','{"judged_ids": ["c_00000000000001e0"], "change_ids": ["chg_00000000000001e5"], "hop": 0, "previous_ids": ["c_00000000000001d8"], "new_ids": ["c_00000000000001d8", "c_00000000000001e0"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 08:05:32','2026-11-11 08:05:32');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001ee','g_ovens',3,'done','{"judged_ids": ["c_00000000000001e8"], "change_ids": ["chg_00000000000001ed"], "hop": 0, "previous_ids": ["c_00000000000001d8", "c_00000000000001e0"], "new_ids": ["c_00000000000001d8", "c_00000000000001e0", "c_00000000000001e8"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 10:05:40','2026-11-11 10:05:40');
INSERT INTO "amendment_intents" VALUES('ai_00000000000001f6','g_ovens',4,'done','{"judged_ids": ["c_00000000000001f0"], "change_ids": ["chg_00000000000001f5"], "hop": 0, "previous_ids": ["c_00000000000001d8", "c_00000000000001e0", "c_00000000000001e8"], "new_ids": ["c_00000000000001d8", "c_00000000000001e0", "c_00000000000001e8", "c_00000000000001f0"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 12:05:48','2026-11-11 12:05:48');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000200','g_ovens',5,'done','{"type": "retire_act", "judged_ids": [], "directive_id": "c_00000000000001f0", "kind": "currency", "notice": "The logs moved to a screen.", "actor_session_id": "s-g_ovens", "retired_by": "scope-session", "cause": "act", "end_condition": null, "evidence_contribution_id": null, "before": "Oven logs are kept on paper.", "directive_json": "{\"id\":\"c_00000000000001f0\",\"content\":\"Oven logs are kept on paper.\",\"subject\":null,\"source_scope_id\":\"g_ovens\",\"source_skill\":null,\"created_at\":\"2026-11-11 10:05:40\",\"adopted_from\":null,\"end_condition\":null,\"set_by\":null}", "remaining_ids": ["c_00000000000001d8", "c_00000000000001e0", "c_00000000000001e8"], "change_id": "chg_00000000000001ff"}','2026-11-11 14:05:55','2026-11-11 14:05:57');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000229','g_shop',8,'done','{"judged_ids": ["c_0000000000000222"], "change_ids": ["chg_0000000000000228"], "hop": 0, "previous_ids": ["c_00000000000001a4"], "new_ids": ["c_00000000000001a4"], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict. [Engine: a context note can''t change c_00000000000001a4; supersede or retire it explicitly. Ops dropped: retire(c_00000000000001a4).]", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 23:06:41','2026-11-11 23:06:41');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000231','g_recipes',1,'done','{"judged_ids": ["c_000000000000022b"], "change_ids": ["chg_0000000000000230"], "hop": 0, "previous_ids": [], "new_ids": [], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-11 23:06:48','2026-11-11 23:06:48');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000239','g_recipes',2,'done','{"judged_ids": ["c_0000000000000233"], "change_ids": ["chg_0000000000000238"], "hop": 0, "previous_ids": [], "new_ids": [], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-12 01:06:55','2026-11-12 01:06:55');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000241','g_recipes',3,'done','{"judged_ids": ["c_000000000000023b"], "change_ids": ["chg_0000000000000240"], "hop": 0, "previous_ids": [], "new_ids": [], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-12 03:07:02','2026-11-12 03:07:02');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000249','g_recipes',4,'done','{"judged_ids": ["c_0000000000000243"], "change_ids": ["chg_0000000000000248"], "hop": 0, "previous_ids": [], "new_ids": [], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-12 05:07:09','2026-11-12 05:07:09');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000251','g_recipes',5,'done','{"judged_ids": ["c_000000000000024b"], "change_ids": ["chg_0000000000000250"], "hop": 0, "previous_ids": [], "new_ids": [], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-12 07:07:16','2026-11-12 07:07:16');
INSERT INTO "amendment_intents" VALUES('ai_0000000000000261','g_recipes',7,'done','{"judged_ids": ["c_0000000000000253"], "change_ids": ["chg_0000000000000260"], "hop": 0, "previous_ids": [], "new_ids": [], "retirements": [], "removals": [], "removed_directive_ids": [], "withdraw_published": [], "withdraw_reasoning": "Scripted verdict.", "withdraw_notice_kind": "withdrawn", "withdraw_correcting_after": null, "withdraw_correcting_claim_id": null}','2026-11-12 09:07:25','2026-11-12 09:07:25');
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
INSERT INTO "change_events" VALUES('ce_0000000000000007','chg_0000000000000004','c_0000000000000006','g_bakery','g_company','c_0000000000000001','directive_appended',NULL,'c_0000000000000001',0,NULL,'2026-11-02 09:00:07',0,'2026-11-02 09:00:07',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000009','chg_0000000000000004','c_0000000000000008','g_ovens','g_company','c_0000000000000001','directive_appended',NULL,'c_0000000000000001',0,NULL,'2026-11-02 09:00:08',0,'2026-11-02 09:00:08',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000000b','chg_0000000000000004','c_000000000000000a','g_recipes','g_company','c_0000000000000001','directive_appended',NULL,'c_0000000000000001',0,NULL,'2026-11-02 09:00:09',0,'2026-11-02 09:00:09',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000000d','chg_0000000000000004','c_000000000000000c','g_shop','g_company','c_0000000000000001','directive_appended',NULL,'c_0000000000000001',0,NULL,'2026-11-02 09:00:10',0,'2026-11-02 09:00:10',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000019','chg_0000000000000017','c_0000000000000018','g_bakery','g_company','op_0000000000000016','operator_directive_changed',NULL,'Customer names stay inside the company.',0,NULL,'2026-11-02 14:00:18',0,'2026-11-02 14:00:18',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000001b','chg_0000000000000017','c_000000000000001a','g_company','g_company','op_0000000000000016','operator_directive_changed',NULL,'Customer names stay inside the company.',0,NULL,'2026-11-02 14:00:19',0,'2026-11-02 14:00:19',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000001d','chg_0000000000000017','c_000000000000001c','g_ovens','g_company','op_0000000000000016','operator_directive_changed',NULL,'Customer names stay inside the company.',0,NULL,'2026-11-02 14:00:20',0,'2026-11-02 14:00:20',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000001f','chg_0000000000000017','c_000000000000001e','g_recipes','g_company','op_0000000000000016','operator_directive_changed',NULL,'Customer names stay inside the company.',0,NULL,'2026-11-02 14:00:21',0,'2026-11-02 14:00:21',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000021','chg_0000000000000017','c_0000000000000020','g_shop','g_company','op_0000000000000016','operator_directive_changed',NULL,'Customer names stay inside the company.',0,NULL,'2026-11-02 14:00:22',0,'2026-11-02 14:00:22',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000025','chg_0000000000000023','c_0000000000000024','g_bakery','g_company','op_0000000000000022','operator_directive_changed',NULL,'Deliveries leave before noon.',0,NULL,'2026-11-02 14:00:23',0,'2026-11-02 14:00:23',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000027','chg_0000000000000023','c_0000000000000026','g_company','g_company','op_0000000000000022','operator_directive_changed',NULL,'Deliveries leave before noon.',0,NULL,'2026-11-02 14:00:24',0,'2026-11-02 14:00:24',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000029','chg_0000000000000023','c_0000000000000028','g_ovens','g_company','op_0000000000000022','operator_directive_changed',NULL,'Deliveries leave before noon.',0,NULL,'2026-11-02 14:00:25',0,'2026-11-02 14:00:25',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000002b','chg_0000000000000023','c_000000000000002a','g_recipes','g_company','op_0000000000000022','operator_directive_changed',NULL,'Deliveries leave before noon.',0,NULL,'2026-11-02 14:00:26',0,'2026-11-02 14:00:26',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000002d','chg_0000000000000023','c_000000000000002c','g_shop','g_company','op_0000000000000022','operator_directive_changed',NULL,'Deliveries leave before noon.',0,NULL,'2026-11-02 14:00:27',0,'2026-11-02 14:00:27',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000031','chg_000000000000002f','c_0000000000000030','g_bakery','g_company','op_000000000000002e','operator_directive_changed','Deliveries leave before noon.','Deliveries leave before ten.',0,NULL,'2026-11-02 14:00:28',0,'2026-11-02 14:00:28',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000033','chg_000000000000002f','c_0000000000000032','g_company','g_company','op_000000000000002e','operator_directive_changed','Deliveries leave before noon.','Deliveries leave before ten.',0,NULL,'2026-11-02 14:00:29',0,'2026-11-02 14:00:29',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000035','chg_000000000000002f','c_0000000000000034','g_ovens','g_company','op_000000000000002e','operator_directive_changed','Deliveries leave before noon.','Deliveries leave before ten.',0,NULL,'2026-11-02 14:00:30',0,'2026-11-02 14:00:30',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000037','chg_000000000000002f','c_0000000000000036','g_recipes','g_company','op_000000000000002e','operator_directive_changed','Deliveries leave before noon.','Deliveries leave before ten.',0,NULL,'2026-11-02 14:00:31',0,'2026-11-02 14:00:31',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000039','chg_000000000000002f','c_0000000000000038','g_shop','g_company','op_000000000000002e','operator_directive_changed','Deliveries leave before noon.','Deliveries leave before ten.',0,NULL,'2026-11-02 14:00:32',0,'2026-11-02 14:00:32',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000003d','chg_000000000000003b','c_000000000000003c','g_bakery','g_bakery','op_000000000000003a','operator_directive_changed',NULL,'The old mixer stays off.',0,NULL,'2026-11-02 14:00:33',0,'2026-11-02 14:00:33',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000003f','chg_000000000000003b','c_000000000000003e','g_ovens','g_bakery','op_000000000000003a','operator_directive_changed',NULL,'The old mixer stays off.',0,NULL,'2026-11-02 14:00:34',0,'2026-11-02 14:00:34',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000041','chg_000000000000003b','c_0000000000000040','g_recipes','g_bakery','op_000000000000003a','operator_directive_changed',NULL,'The old mixer stays off.',0,NULL,'2026-11-02 14:00:35',0,'2026-11-02 14:00:35',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000043','chg_000000000000003b','c_0000000000000042','g_shop','g_bakery','op_000000000000003a','operator_directive_changed',NULL,'The old mixer stays off.',0,NULL,'2026-11-02 14:00:36',0,'2026-11-02 14:00:36',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000047','chg_0000000000000045','c_0000000000000046','g_bakery','g_bakery','op_000000000000003a','operator_directive_changed','The old mixer stays off.',NULL,0,NULL,'2026-11-02 14:00:37',0,'2026-11-02 14:00:37',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000049','chg_0000000000000045','c_0000000000000048','g_ovens','g_bakery','op_000000000000003a','operator_directive_changed','The old mixer stays off.',NULL,0,NULL,'2026-11-02 14:00:38',0,'2026-11-02 14:00:38',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000004b','chg_0000000000000045','c_000000000000004a','g_recipes','g_bakery','op_000000000000003a','operator_directive_changed','The old mixer stays off.',NULL,0,NULL,'2026-11-02 14:00:39',0,'2026-11-02 14:00:39',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000004d','chg_0000000000000045','c_000000000000004c','g_shop','g_bakery','op_000000000000003a','operator_directive_changed','The old mixer stays off.',NULL,0,NULL,'2026-11-02 14:00:40',0,'2026-11-02 14:00:40',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000051','chg_000000000000004f','c_0000000000000050','g_bakery','g_bakery','op_000000000000004e','operator_directive_changed',NULL,'Gift boxes are packed twice.',0,NULL,'2026-11-02 14:00:42',0,'2026-11-02 14:00:42',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000053','chg_000000000000004f','c_0000000000000052','g_ovens','g_bakery','op_000000000000004e','operator_directive_changed',NULL,'Gift boxes are packed twice.',0,NULL,'2026-11-02 14:00:43',0,'2026-11-02 14:00:43',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000055','chg_000000000000004f','c_0000000000000054','g_recipes','g_bakery','op_000000000000004e','operator_directive_changed',NULL,'Gift boxes are packed twice.',0,NULL,'2026-11-02 14:00:44',0,'2026-11-02 14:00:44',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000057','chg_000000000000004f','c_0000000000000056','g_shop','g_bakery','op_000000000000004e','operator_directive_changed',NULL,'Gift boxes are packed twice.',0,NULL,'2026-11-02 14:00:45',0,'2026-11-02 14:00:45',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000005b','chg_0000000000000059','c_000000000000005a','g_bakery','g_bakery','op_0000000000000058','operator_directive_changed',NULL,'Visitors sign the guest book.',0,NULL,'2026-11-02 14:00:47',0,'2026-11-02 14:00:47',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000005d','chg_0000000000000059','c_000000000000005c','g_ovens','g_bakery','op_0000000000000058','operator_directive_changed',NULL,'Visitors sign the guest book.',0,NULL,'2026-11-02 14:00:48',0,'2026-11-02 14:00:48',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000005f','chg_0000000000000059','c_000000000000005e','g_recipes','g_bakery','op_0000000000000058','operator_directive_changed',NULL,'Visitors sign the guest book.',0,NULL,'2026-11-02 14:00:49',0,'2026-11-02 14:00:49',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000061','chg_0000000000000059','c_0000000000000060','g_shop','g_bakery','op_0000000000000058','operator_directive_changed',NULL,'Visitors sign the guest book.',0,NULL,'2026-11-02 14:00:50',0,'2026-11-02 14:00:50',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000006a','chg_0000000000000067','c_0000000000000069','g_ovens','g_bakery','c_0000000000000062','directive_appended',NULL,'c_0000000000000062',0,NULL,'2026-11-03 14:00:58',0,'2026-11-03 14:00:58',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000006c','chg_0000000000000067','c_000000000000006b','g_recipes','g_bakery','c_0000000000000062','directive_appended',NULL,'c_0000000000000062',0,NULL,'2026-11-03 14:00:59',0,'2026-11-03 14:00:59',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000006e','chg_0000000000000067','c_000000000000006d','g_shop','g_bakery','c_0000000000000062','directive_appended',NULL,'c_0000000000000062',0,NULL,'2026-11-03 14:01:00',0,'2026-11-03 14:01:00',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000077','chg_0000000000000074','c_0000000000000076','g_ovens','g_bakery','c_000000000000006f','directive_appended','c_0000000000000062','c_0000000000000062, c_000000000000006f',0,NULL,'2026-11-03 17:01:08',0,'2026-11-03 17:01:08',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000079','chg_0000000000000074','c_0000000000000078','g_recipes','g_bakery','c_000000000000006f','directive_appended','c_0000000000000062','c_0000000000000062, c_000000000000006f',0,NULL,'2026-11-03 17:01:09',0,'2026-11-03 17:01:09',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000007b','chg_0000000000000074','c_000000000000007a','g_shop','g_bakery','c_000000000000006f','directive_appended','c_0000000000000062','c_0000000000000062, c_000000000000006f',0,NULL,'2026-11-03 17:01:10',0,'2026-11-03 17:01:10',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000084','chg_0000000000000081','c_0000000000000083','g_ovens','g_bakery','c_000000000000006f','directive_superseded','c_0000000000000062, c_000000000000006f','c_0000000000000062, c_000000000000007c',0,NULL,'2026-11-03 20:01:18',0,'2026-11-03 20:01:18',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000086','chg_0000000000000081','c_0000000000000085','g_recipes','g_bakery','c_000000000000006f','directive_superseded','c_0000000000000062, c_000000000000006f','c_0000000000000062, c_000000000000007c',0,NULL,'2026-11-03 20:01:19',0,'2026-11-03 20:01:19',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000088','chg_0000000000000081','c_0000000000000087','g_shop','g_bakery','c_000000000000006f','directive_superseded','c_0000000000000062, c_000000000000006f','c_0000000000000062, c_000000000000007c',0,NULL,'2026-11-03 20:01:20',0,'2026-11-03 20:01:20',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000008a','chg_0000000000000081','c_0000000000000089','g_bakery','g_bakery','c_000000000000006f','directive_superseded','c_0000000000000062, c_000000000000006f','c_0000000000000062, c_000000000000007c',0,'2026-11-03 20:01:21','2026-11-03 20:01:21',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000093','chg_0000000000000090','c_0000000000000092','g_ovens','g_bakery','c_000000000000008b','directive_appended','c_0000000000000062, c_000000000000007c','c_0000000000000062, c_000000000000007c, c_000000000000008b',0,NULL,'2026-11-03 20:01:29',0,'2026-11-03 20:01:29',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000095','chg_0000000000000090','c_0000000000000094','g_recipes','g_bakery','c_000000000000008b','directive_appended','c_0000000000000062, c_000000000000007c','c_0000000000000062, c_000000000000007c, c_000000000000008b',0,NULL,'2026-11-03 20:01:30',0,'2026-11-03 20:01:30',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000097','chg_0000000000000090','c_0000000000000096','g_shop','g_bakery','c_000000000000008b','directive_appended','c_0000000000000062, c_000000000000007c','c_0000000000000062, c_000000000000007c, c_000000000000008b',0,NULL,'2026-11-03 20:01:31',0,'2026-11-03 20:01:31',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000a0','chg_000000000000009d','c_000000000000009f','g_ovens','g_bakery','c_0000000000000098','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098',0,NULL,'2026-11-03 23:01:39',0,'2026-11-03 23:01:39',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000a2','chg_000000000000009d','c_00000000000000a1','g_recipes','g_bakery','c_0000000000000098','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098',0,NULL,'2026-11-03 23:01:40',0,'2026-11-03 23:01:40',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000a4','chg_000000000000009d','c_00000000000000a3','g_shop','g_bakery','c_0000000000000098','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098',0,NULL,'2026-11-03 23:01:41',0,'2026-11-03 23:01:41',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000ad','chg_00000000000000aa','c_00000000000000ac','g_ovens','g_bakery','c_00000000000000a5','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5',0,NULL,'2026-11-04 02:01:49',0,'2026-11-04 02:01:49',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000af','chg_00000000000000aa','c_00000000000000ae','g_recipes','g_bakery','c_00000000000000a5','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5',0,NULL,'2026-11-04 02:01:50',0,'2026-11-04 02:01:50',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000b1','chg_00000000000000aa','c_00000000000000b0','g_shop','g_bakery','c_00000000000000a5','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5',0,NULL,'2026-11-04 02:01:51',0,'2026-11-04 02:01:51',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000ba','chg_00000000000000b7','c_00000000000000b9','g_ovens','g_bakery','c_00000000000000b2','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2',0,NULL,'2026-11-04 05:01:59',0,'2026-11-04 05:01:59',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000bc','chg_00000000000000b7','c_00000000000000bb','g_recipes','g_bakery','c_00000000000000b2','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2',0,NULL,'2026-11-04 05:02:00',0,'2026-11-04 05:02:00',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000be','chg_00000000000000b7','c_00000000000000bd','g_shop','g_bakery','c_00000000000000b2','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2',0,NULL,'2026-11-04 05:02:01',0,'2026-11-04 05:02:01',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000c7','chg_00000000000000c4','c_00000000000000c6','g_ovens','g_bakery','c_00000000000000bf','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf',0,NULL,'2026-11-04 08:02:10',0,'2026-11-04 08:02:10',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000c9','chg_00000000000000c4','c_00000000000000c8','g_recipes','g_bakery','c_00000000000000bf','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf',0,NULL,'2026-11-04 08:02:11',0,'2026-11-04 08:02:11',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000cb','chg_00000000000000c4','c_00000000000000ca','g_shop','g_bakery','c_00000000000000bf','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf',0,NULL,'2026-11-04 08:02:12',0,'2026-11-04 08:02:12',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000d4','chg_00000000000000d1','c_00000000000000d3','g_ovens','g_bakery','c_00000000000000cc','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc',0,NULL,'2026-11-04 11:02:21',0,'2026-11-04 11:02:21',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000d6','chg_00000000000000d1','c_00000000000000d5','g_recipes','g_bakery','c_00000000000000cc','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc',0,NULL,'2026-11-04 11:02:22',0,'2026-11-04 11:02:22',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000d8','chg_00000000000000d1','c_00000000000000d7','g_shop','g_bakery','c_00000000000000cc','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc',0,NULL,'2026-11-04 11:02:23',0,'2026-11-04 11:02:23',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000e1','chg_00000000000000de','c_00000000000000e0','g_ovens','g_bakery','c_00000000000000d9','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9',0,NULL,'2026-11-04 14:02:32',0,'2026-11-04 14:02:32',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000e3','chg_00000000000000de','c_00000000000000e2','g_recipes','g_bakery','c_00000000000000d9','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9',0,NULL,'2026-11-04 14:02:33',0,'2026-11-04 14:02:33',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000e5','chg_00000000000000de','c_00000000000000e4','g_shop','g_bakery','c_00000000000000d9','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9',0,NULL,'2026-11-04 14:02:34',0,'2026-11-04 14:02:34',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000ee','chg_00000000000000eb','c_00000000000000ed','g_ovens','g_bakery','c_00000000000000e6','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6',0,NULL,'2026-11-04 17:02:42',0,'2026-11-04 17:02:42',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000f0','chg_00000000000000eb','c_00000000000000ef','g_recipes','g_bakery','c_00000000000000e6','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6',0,NULL,'2026-11-04 17:02:43',0,'2026-11-04 17:02:43',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000f2','chg_00000000000000eb','c_00000000000000f1','g_shop','g_bakery','c_00000000000000e6','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6',0,NULL,'2026-11-04 17:02:44',0,'2026-11-04 17:02:44',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000fb','chg_00000000000000f8','c_00000000000000fa','g_ovens','g_bakery','c_00000000000000f3','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3',0,NULL,'2026-11-04 20:02:52',0,'2026-11-04 20:02:52',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000fd','chg_00000000000000f8','c_00000000000000fc','g_recipes','g_bakery','c_00000000000000f3','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3',0,NULL,'2026-11-04 20:02:53',0,'2026-11-04 20:02:53',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000000ff','chg_00000000000000f8','c_00000000000000fe','g_shop','g_bakery','c_00000000000000f3','directive_appended','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6','c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3',0,NULL,'2026-11-04 20:02:54',0,'2026-11-04 20:02:54',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000104','chg_0000000000000100','c_0000000000000103','g_ovens','g_bakery','c_000000000000008b','directive_retired','Rye bread is baked on Mondays.',NULL,0,NULL,'2026-11-04 23:02:56',0,'2026-11-04 23:02:56',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000106','chg_0000000000000100','c_0000000000000105','g_recipes','g_bakery','c_000000000000008b','directive_retired','Rye bread is baked on Mondays.',NULL,0,NULL,'2026-11-04 23:02:57',0,'2026-11-04 23:02:57',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000108','chg_0000000000000100','c_0000000000000107','g_shop','g_bakery','c_000000000000008b','directive_retired','Rye bread is baked on Mondays.',NULL,0,NULL,'2026-11-04 23:02:58',0,'2026-11-04 23:02:58',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000010a','chg_0000000000000100','c_0000000000000109','g_bakery','g_bakery','c_000000000000008b','directive_retired','Rye bread is baked on Mondays.',NULL,0,'2026-11-04 23:02:59','2026-11-04 23:02:59',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_000000000000010f','chg_000000000000010b','c_000000000000010e','g_ovens','g_bakery','c_0000000000000098','directive_retired','Salt is weighed in spoons.',NULL,0,NULL,'2026-11-04 23:03:01',0,'2026-11-04 23:03:01',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000111','chg_000000000000010b','c_0000000000000110','g_recipes','g_bakery','c_0000000000000098','directive_retired','Salt is weighed in spoons.',NULL,0,NULL,'2026-11-04 23:03:02',0,'2026-11-04 23:03:02',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000113','chg_000000000000010b','c_0000000000000112','g_shop','g_bakery','c_0000000000000098','directive_retired','Salt is weighed in spoons.',NULL,0,NULL,'2026-11-04 23:03:03',0,'2026-11-04 23:03:03',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000115','chg_000000000000010b','c_0000000000000114','g_bakery','g_bakery','c_0000000000000098','directive_retired','Salt is weighed in spoons.',NULL,0,'2026-11-04 23:03:04','2026-11-04 23:03:04',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000119','chg_0000000000000117','c_0000000000000118','g_bakery','g_bakery','c_00000000000000a5','directive_retired','The back door stays locked.',NULL,0,NULL,'2026-11-04 23:03:06',0,'2026-11-04 23:03:06',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000011b','chg_0000000000000117','c_000000000000011a','g_ovens','g_bakery','c_00000000000000a5','directive_retired','The back door stays locked.',NULL,0,NULL,'2026-11-04 23:03:07',0,'2026-11-04 23:03:07',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000011d','chg_0000000000000117','c_000000000000011c','g_recipes','g_bakery','c_00000000000000a5','directive_retired','The back door stays locked.',NULL,0,NULL,'2026-11-04 23:03:08',0,'2026-11-04 23:03:08',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000011f','chg_0000000000000117','c_000000000000011e','g_shop','g_bakery','c_00000000000000a5','directive_retired','The back door stays locked.',NULL,0,NULL,'2026-11-04 23:03:09',0,'2026-11-04 23:03:09',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000124','chg_0000000000000120','c_0000000000000123','g_ovens','g_bakery','c_00000000000000b2','directive_retired','Aprons are changed at lunch.',NULL,0,NULL,'2026-11-04 23:03:11',0,'2026-11-04 23:03:11',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000126','chg_0000000000000120','c_0000000000000125','g_recipes','g_bakery','c_00000000000000b2','directive_retired','Aprons are changed at lunch.',NULL,0,NULL,'2026-11-04 23:03:12',0,'2026-11-04 23:03:12',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000128','chg_0000000000000120','c_0000000000000127','g_shop','g_bakery','c_00000000000000b2','directive_retired','Aprons are changed at lunch.',NULL,0,NULL,'2026-11-04 23:03:13',0,'2026-11-04 23:03:13',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000012a','chg_0000000000000120','c_0000000000000129','g_bakery','g_bakery','c_00000000000000b2','directive_retired','Aprons are changed at lunch.',NULL,0,'2026-11-04 23:03:14','2026-11-04 23:03:14',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_000000000000012d','chg_000000000000012b','c_000000000000012c','g_ovens','g_bakery','c_00000000000000b2','directive_restored',NULL,'Aprons are changed at lunch.',0,NULL,'2026-11-05 00:03:16',0,'2026-11-05 00:03:16',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000012f','chg_000000000000012b','c_000000000000012e','g_recipes','g_bakery','c_00000000000000b2','directive_restored',NULL,'Aprons are changed at lunch.',0,NULL,'2026-11-05 00:03:17',0,'2026-11-05 00:03:17',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000131','chg_000000000000012b','c_0000000000000130','g_shop','g_bakery','c_00000000000000b2','directive_restored',NULL,'Aprons are changed at lunch.',0,NULL,'2026-11-05 00:03:18',0,'2026-11-05 00:03:18',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000133','chg_000000000000012b','c_0000000000000132','g_bakery','g_bakery','c_00000000000000b2','directive_restored',NULL,'Aprons are changed at lunch.',0,'2026-11-05 00:03:19','2026-11-05 00:03:19',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_000000000000013d','chg_0000000000000139','c_000000000000013c','g_ovens','g_bakery','c_00000000000000f3','directive_superseded','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134',0,NULL,'2026-11-05 00:03:28',0,'2026-11-05 00:03:28',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000013f','chg_0000000000000139','c_000000000000013e','g_recipes','g_bakery','c_00000000000000f3','directive_superseded','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134',0,NULL,'2026-11-05 00:03:29',0,'2026-11-05 00:03:29',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000141','chg_0000000000000139','c_0000000000000140','g_shop','g_bakery','c_00000000000000f3','directive_superseded','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134',0,NULL,'2026-11-05 00:03:30',0,'2026-11-05 00:03:30',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000143','chg_0000000000000139','c_0000000000000142','g_bakery','g_bakery','c_00000000000000f3','directive_superseded','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134',0,'2026-11-05 00:03:31','2026-11-05 00:03:31',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000148','chg_0000000000000144','c_0000000000000147','g_ovens','g_bakery','c_00000000000000d9','directive_retired','Pumpkin pies go in the window.',NULL,0,NULL,'2026-11-10 00:03:35',0,'2026-11-10 00:03:35',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000014a','chg_0000000000000144','c_0000000000000149','g_recipes','g_bakery','c_00000000000000d9','directive_retired','Pumpkin pies go in the window.',NULL,0,NULL,'2026-11-10 00:03:36',0,'2026-11-10 00:03:36',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000014c','chg_0000000000000144','c_000000000000014b','g_shop','g_bakery','c_00000000000000d9','directive_retired','Pumpkin pies go in the window.',NULL,0,NULL,'2026-11-10 00:03:37',0,'2026-11-10 00:03:37',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000014e','chg_0000000000000144','c_000000000000014d','g_bakery','g_bakery','c_00000000000000d9','directive_retired','Pumpkin pies go in the window.',NULL,0,'2026-11-10 00:03:38','2026-11-10 00:03:38',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_000000000000016d','chg_000000000000016b','c_000000000000016c','g_ovens','g_bakery','pub_0000000000000168','published',NULL,'Flour is stored in sealed bins.',0,NULL,'2026-11-10 06:04:02',0,'2026-11-10 06:04:02',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000016f','chg_000000000000016b','c_000000000000016e','g_recipes','g_bakery','pub_0000000000000168','published',NULL,'Flour is stored in sealed bins.',0,NULL,'2026-11-10 06:04:03',0,'2026-11-10 06:04:03',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000171','chg_000000000000016b','c_0000000000000170','g_shop','g_bakery','pub_0000000000000168','published',NULL,'Flour is stored in sealed bins.',0,NULL,'2026-11-10 06:04:04',0,'2026-11-10 06:04:04',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000017a','chg_0000000000000178','c_0000000000000179','g_ovens','g_bakery','pub_0000000000000172','published',NULL,'The bakery opens at six.',0,NULL,'2026-11-10 07:04:07',0,'2026-11-10 07:04:07',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000017c','chg_0000000000000178','c_000000000000017b','g_recipes','g_bakery','pub_0000000000000172','published',NULL,'The bakery opens at six.',0,NULL,'2026-11-10 07:04:08',0,'2026-11-10 07:04:08',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000017e','chg_0000000000000178','c_000000000000017d','g_shop','g_bakery','pub_0000000000000172','published',NULL,'The bakery opens at six.',0,NULL,'2026-11-10 07:04:09',0,'2026-11-10 07:04:09',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000187','chg_0000000000000185','c_0000000000000186','g_ovens','g_bakery','pub_000000000000017f','published',NULL,'The bakery sells rye bread.',0,NULL,'2026-11-10 08:04:12',0,'2026-11-10 08:04:12',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000189','chg_0000000000000185','c_0000000000000188','g_recipes','g_bakery','pub_000000000000017f','published',NULL,'The bakery sells rye bread.',0,NULL,'2026-11-10 08:04:13',0,'2026-11-10 08:04:13',NULL);
INSERT INTO "change_events" VALUES('ce_000000000000018b','chg_0000000000000185','c_000000000000018a','g_shop','g_bakery','pub_000000000000017f','published',NULL,'The bakery sells rye bread.',0,NULL,'2026-11-10 08:04:14',0,'2026-11-10 08:04:14',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000191','chg_000000000000018f','c_0000000000000190','g_ovens','g_bakery','pub_000000000000017f','withdrawn','The bakery sells rye bread.',NULL,0,NULL,'2026-11-10 09:04:16',0,'2026-11-10 09:04:16',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000193','chg_000000000000018f','c_0000000000000192','g_recipes','g_bakery','pub_000000000000017f','withdrawn','The bakery sells rye bread.',NULL,0,NULL,'2026-11-10 09:04:17',0,'2026-11-10 09:04:17',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000195','chg_000000000000018f','c_0000000000000194','g_shop','g_bakery','pub_000000000000017f','withdrawn','The bakery sells rye bread.',NULL,0,NULL,'2026-11-10 09:04:18',0,'2026-11-10 09:04:18',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000197','chg_000000000000018f','c_0000000000000196','g_bakery','g_bakery','pub_000000000000017f','withdrawn','The bakery sells rye bread.',NULL,0,'2026-11-10 09:04:19','2026-11-10 09:04:19',1,NULL,NULL);
INSERT INTO "change_events" VALUES('ce_00000000000001a3','chg_00000000000001a1','c_00000000000001a2','g_shop','g_ovens','pub_000000000000019b','published',NULL,'The east oven is free after noon.',0,NULL,'2026-11-10 10:04:24',0,'2026-11-10 10:04:24',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000001b4','chg_00000000000001b2','c_00000000000001b0','g_shop','g_bakery','c_0000000000000158','claim_corrected','The west oven runs twenty degrees too hot.','Measured the west oven: it runs five degrees cold.',0,'2026-11-10 16:04:43','2026-11-10 16:04:43',0,'2026-11-10 16:04:43',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000001b6','chg_00000000000001b2','c_00000000000001b5','g_bakery','g_bakery','c_0000000000000158','claim_corrected','The west oven runs twenty degrees too hot.','Measured the west oven: it runs five degrees cold.',0,NULL,'2026-11-10 16:04:44',0,'2026-11-10 16:04:44',NULL);
INSERT INTO "change_events" VALUES('ce_00000000000001bd','chg_00000000000001bb','c_00000000000001b9','g_shop','g_bakery','c_0000000000000160','claim_superseded','The van holds forty crates.','Loaded the new van: it holds sixty crates.',0,'2026-11-10 18:04:50','2026-11-10 18:04:50',0,'2026-11-10 18:04:50',NULL);
INSERT INTO "change_events" VALUES('ce_0000000000000203','chg_00000000000001ff','c_0000000000000202','g_ovens','g_ovens','c_00000000000001f0','directive_retired','Oven logs are kept on paper.',NULL,0,'2026-11-11 14:05:57','2026-11-11 14:05:57',1,NULL,NULL);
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
INSERT INTO "condensation_drops" VALUES('cd_0000000000000256','g_recipes',6,'c_000000000000024b','unexamined',205,108,150,'2026-11-12 09:07:20');
INSERT INTO "condensation_drops" VALUES('cd_0000000000000257','g_recipes',6,'c_000000000000022b','unexamined',205,108,150,'2026-11-12 09:07:20');
INSERT INTO "condensation_drops" VALUES('cd_0000000000000258','g_recipes',6,'c_0000000000000233','unexamined',205,108,150,'2026-11-12 09:07:20');
INSERT INTO "condensation_drops" VALUES('cd_0000000000000259','g_recipes',6,'c_000000000000023b','unexamined',205,108,150,'2026-11-12 09:07:20');
INSERT INTO "condensation_drops" VALUES('cd_000000000000025a','g_recipes',6,'c_0000000000000243','unexamined',205,108,150,'2026-11-12 09:07:20');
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
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000015','g_company',2,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-11-02 12:00:17');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000157','g_bakery',20,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-11-10 00:03:46');
INSERT INTO "condensation_order_checks" VALUES('coc_000000000000015f','g_bakery',21,1,NULL,0,1,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000014f"], "unattributed": 0}','2026-11-10 02:03:53');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000167','g_bakery',22,1,NULL,0,2,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000014f", "c_0000000000000158"], "unattributed": 0}','2026-11-10 04:04:00');
INSERT INTO "condensation_order_checks" VALUES('coc_000000000000022a','g_shop',8,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-11-11 23:06:41');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000232','g_recipes',1,1,NULL,0,0,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": [], "unattributed": 0}','2026-11-11 23:06:48');
INSERT INTO "condensation_order_checks" VALUES('coc_000000000000023a','g_recipes',2,1,NULL,0,1,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000022b"], "unattributed": 0}','2026-11-12 01:06:55');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000242','g_recipes',3,1,NULL,0,2,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000022b", "c_0000000000000233"], "unattributed": 0}','2026-11-12 03:07:02');
INSERT INTO "condensation_order_checks" VALUES('coc_000000000000024a','g_recipes',4,1,NULL,0,3,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000022b", "c_0000000000000233", "c_000000000000023b"], "unattributed": 0}','2026-11-12 05:07:09');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000252','g_recipes',5,1,NULL,0,4,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000022b", "c_0000000000000233", "c_000000000000023b", "c_0000000000000243"], "unattributed": 0}','2026-11-12 07:07:16');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000255','g_recipes',6,1,NULL,1,4,0,1,'{"dropped": ["c_000000000000024b"], "inversions_n": 1, "inversions_recency": [["c_000000000000024b", "c_000000000000022b"]], "inversions_tier": [], "kept": ["c_000000000000022b", "c_0000000000000233", "c_000000000000023b", "c_0000000000000243"], "unattributed": 0}','2026-11-12 09:07:20');
INSERT INTO "condensation_order_checks" VALUES('coc_0000000000000262','g_recipes',7,1,NULL,0,4,0,0,'{"dropped": [], "inversions_n": 0, "inversions_recency": [], "inversions_tier": [], "kept": ["c_000000000000022b", "c_0000000000000233", "c_000000000000023b", "c_0000000000000243"], "unattributed": 0}','2026-11-12 09:07:25');
CREATE TABLE context_lineage (
    scope_id         TEXT NOT NULL,
    context_hash     TEXT NOT NULL,
    line_no          INTEGER NOT NULL,
    contribution_ids TEXT NOT NULL DEFAULT '[]',
    summary_version  INTEGER,
    stored_at        TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope_id, context_hash, line_no)
);
INSERT INTO "context_lineage" VALUES('g_company','f4b25247ea86a7018b7918972e2d5cb9721a156952477c97ae4ab9c26e83a6f1',1,'["c_000000000000000e"]',2,'2026-11-02 12:00:17');
INSERT INTO "context_lineage" VALUES('g_bakery','ae1e3e55e12e336792c908910988dbc2f4bb996337a571cf63af23bb7c169f5d',1,'["c_000000000000014f"]',20,'2026-11-10 00:03:46');
INSERT INTO "context_lineage" VALUES('g_bakery','a534eb9aab3529418d3ccfcb5f2f4424bcd984a1beafb5a601cd31494bb770aa',1,'["c_000000000000014f"]',21,'2026-11-10 02:03:53');
INSERT INTO "context_lineage" VALUES('g_bakery','a534eb9aab3529418d3ccfcb5f2f4424bcd984a1beafb5a601cd31494bb770aa',2,'["c_0000000000000158"]',21,'2026-11-10 02:03:53');
INSERT INTO "context_lineage" VALUES('g_bakery','907724cfcfdae37dff79d88d59b171c53df187ae24aed922defc90be0a44adb9',1,'["c_000000000000014f"]',22,'2026-11-10 04:04:00');
INSERT INTO "context_lineage" VALUES('g_bakery','907724cfcfdae37dff79d88d59b171c53df187ae24aed922defc90be0a44adb9',2,'["c_0000000000000158"]',22,'2026-11-10 04:04:00');
INSERT INTO "context_lineage" VALUES('g_bakery','907724cfcfdae37dff79d88d59b171c53df187ae24aed922defc90be0a44adb9',3,'["c_0000000000000160"]',22,'2026-11-10 04:04:00');
INSERT INTO "context_lineage" VALUES('g_shop','369159f5076fbd34051213609cae5ba030ea6a913d1ce125f7b99eef9e6e9498',1,'["c_0000000000000222"]',8,'2026-11-11 23:06:41');
INSERT INTO "context_lineage" VALUES('g_recipes','9cb0463df80456f455899ab84e932a9a9c80948cc077a0aafc1a443efcc542f4',1,'["c_000000000000022b"]',1,'2026-11-11 23:06:48');
INSERT INTO "context_lineage" VALUES('g_recipes','8ca75494d6aa6911dfedc6a15c80db24e31cefa46824a43a6c346bfdc7dc15c7',1,'["c_000000000000022b"]',2,'2026-11-12 01:06:55');
INSERT INTO "context_lineage" VALUES('g_recipes','8ca75494d6aa6911dfedc6a15c80db24e31cefa46824a43a6c346bfdc7dc15c7',2,'["c_0000000000000233"]',2,'2026-11-12 01:06:55');
INSERT INTO "context_lineage" VALUES('g_recipes','ffe1e0ce2ae81c73a61e3ace7726a057b32ca02a51f24f7f918c433b2a3ad34b',1,'["c_000000000000022b"]',3,'2026-11-12 03:07:02');
INSERT INTO "context_lineage" VALUES('g_recipes','ffe1e0ce2ae81c73a61e3ace7726a057b32ca02a51f24f7f918c433b2a3ad34b',2,'["c_0000000000000233"]',3,'2026-11-12 03:07:02');
INSERT INTO "context_lineage" VALUES('g_recipes','ffe1e0ce2ae81c73a61e3ace7726a057b32ca02a51f24f7f918c433b2a3ad34b',3,'["c_000000000000023b"]',3,'2026-11-12 03:07:02');
INSERT INTO "context_lineage" VALUES('g_recipes','fafaef4daf285705c7c18186444330a5568cbbabdbd42863717bf7c35dc34c54',1,'["c_000000000000022b"]',4,'2026-11-12 05:07:09');
INSERT INTO "context_lineage" VALUES('g_recipes','fafaef4daf285705c7c18186444330a5568cbbabdbd42863717bf7c35dc34c54',2,'["c_0000000000000233"]',4,'2026-11-12 05:07:09');
INSERT INTO "context_lineage" VALUES('g_recipes','fafaef4daf285705c7c18186444330a5568cbbabdbd42863717bf7c35dc34c54',3,'["c_000000000000023b"]',4,'2026-11-12 05:07:09');
INSERT INTO "context_lineage" VALUES('g_recipes','fafaef4daf285705c7c18186444330a5568cbbabdbd42863717bf7c35dc34c54',4,'["c_0000000000000243"]',4,'2026-11-12 05:07:09');
INSERT INTO "context_lineage" VALUES('g_recipes','17d81b135b2a582500c8439d6d7135011486e99df93bd57dfed8b9612232c8e2',1,'["c_000000000000022b"]',5,'2026-11-12 07:07:16');
INSERT INTO "context_lineage" VALUES('g_recipes','17d81b135b2a582500c8439d6d7135011486e99df93bd57dfed8b9612232c8e2',2,'["c_0000000000000233"]',5,'2026-11-12 07:07:16');
INSERT INTO "context_lineage" VALUES('g_recipes','17d81b135b2a582500c8439d6d7135011486e99df93bd57dfed8b9612232c8e2',3,'["c_000000000000023b"]',5,'2026-11-12 07:07:16');
INSERT INTO "context_lineage" VALUES('g_recipes','17d81b135b2a582500c8439d6d7135011486e99df93bd57dfed8b9612232c8e2',4,'["c_0000000000000243"]',5,'2026-11-12 07:07:16');
INSERT INTO "context_lineage" VALUES('g_recipes','17d81b135b2a582500c8439d6d7135011486e99df93bd57dfed8b9612232c8e2',5,'["c_000000000000024b"]',5,'2026-11-12 07:07:16');
INSERT INTO "context_lineage" VALUES('g_recipes','90d2f92845c2f55f54cbbf905a8614e50e081f1721fc2ab5e1554fdb26db69c8',1,'["c_000000000000022b"]',6,'2026-11-12 09:07:20');
INSERT INTO "context_lineage" VALUES('g_recipes','90d2f92845c2f55f54cbbf905a8614e50e081f1721fc2ab5e1554fdb26db69c8',2,'["c_0000000000000233"]',6,'2026-11-12 09:07:20');
INSERT INTO "context_lineage" VALUES('g_recipes','90d2f92845c2f55f54cbbf905a8614e50e081f1721fc2ab5e1554fdb26db69c8',3,'["c_000000000000023b"]',6,'2026-11-12 09:07:20');
INSERT INTO "context_lineage" VALUES('g_recipes','90d2f92845c2f55f54cbbf905a8614e50e081f1721fc2ab5e1554fdb26db69c8',4,'["c_0000000000000243"]',6,'2026-11-12 09:07:20');
INSERT INTO "context_lineage" VALUES('g_recipes','798a7667fa157759d6a3497b2d3a292a4fc0dbe03f08dfa07fc0636c86cf7e98',1,'["c_000000000000022b"]',7,'2026-11-12 09:07:25');
INSERT INTO "context_lineage" VALUES('g_recipes','798a7667fa157759d6a3497b2d3a292a4fc0dbe03f08dfa07fc0636c86cf7e98',2,'["c_0000000000000233"]',7,'2026-11-12 09:07:25');
INSERT INTO "context_lineage" VALUES('g_recipes','798a7667fa157759d6a3497b2d3a292a4fc0dbe03f08dfa07fc0636c86cf7e98',3,'["c_000000000000023b"]',7,'2026-11-12 09:07:25');
INSERT INTO "context_lineage" VALUES('g_recipes','798a7667fa157759d6a3497b2d3a292a4fc0dbe03f08dfa07fc0636c86cf7e98',4,'["c_0000000000000243"]',7,'2026-11-12 09:07:25');
INSERT INTO "context_lineage" VALUES('g_recipes','798a7667fa157759d6a3497b2d3a292a4fc0dbe03f08dfa07fc0636c86cf7e98',5,'["c_0000000000000253"]',7,'2026-11-12 09:07:25');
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
INSERT INTO "contributions" VALUES('c_0000000000000001','g_company','Every price change is agreed by a second person.','directive',NULL,NULL,'g_company',NULL,'s-g_company','2026-11-02T09:00:00+00:00','2026-11-02 09:00:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000006','g_bakery','[Input change chg_0000000000000004 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000001
- source scope: g_company
- before: (nothing — this is an addition)
- after: c_0000000000000001','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T09:00:07+00:00','2026-11-02 09:00:07',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000008','g_ovens','[Input change chg_0000000000000004 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000001
- source scope: g_company
- before: (nothing — this is an addition)
- after: c_0000000000000001','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T09:00:08+00:00','2026-11-02 09:00:08',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000000a','g_recipes','[Input change chg_0000000000000004 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000001
- source scope: g_company
- before: (nothing — this is an addition)
- after: c_0000000000000001','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T09:00:09+00:00','2026-11-02 09:00:09',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000000c','g_shop','[Input change chg_0000000000000004 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000001
- source scope: g_company
- before: (nothing — this is an addition)
- after: c_0000000000000001','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T09:00:10+00:00','2026-11-02 09:00:10',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000000e','g_company','The company moved to the harbour building in October.','context',NULL,NULL,'g_company',NULL,'s-g_company','2026-11-02T09:00:00+00:00','2026-11-02 12:00:10',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000018','g_bakery','[Input change chg_0000000000000017 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000016
- source scope: g_company
- before: (nothing — this is an addition)
- after: Customer names stay inside the company.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:18+00:00','2026-11-02 14:00:18',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000001a','g_company','[Input change chg_0000000000000017 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000016
- source scope: g_company
- before: (nothing — this is an addition)
- after: Customer names stay inside the company.','context','manager-refresh',NULL,'g_company','scope-manager','change-event','2026-11-02T14:00:19+00:00','2026-11-02 14:00:19',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000001c','g_ovens','[Input change chg_0000000000000017 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000016
- source scope: g_company
- before: (nothing — this is an addition)
- after: Customer names stay inside the company.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:20+00:00','2026-11-02 14:00:20',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000001e','g_recipes','[Input change chg_0000000000000017 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000016
- source scope: g_company
- before: (nothing — this is an addition)
- after: Customer names stay inside the company.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:21+00:00','2026-11-02 14:00:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000020','g_shop','[Input change chg_0000000000000017 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000016
- source scope: g_company
- before: (nothing — this is an addition)
- after: Customer names stay inside the company.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:22+00:00','2026-11-02 14:00:22',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000024','g_bakery','[Input change chg_0000000000000023 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000022
- source scope: g_company
- before: (nothing — this is an addition)
- after: Deliveries leave before noon.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:23+00:00','2026-11-02 14:00:23',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000026','g_company','[Input change chg_0000000000000023 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000022
- source scope: g_company
- before: (nothing — this is an addition)
- after: Deliveries leave before noon.','context','manager-refresh',NULL,'g_company','scope-manager','change-event','2026-11-02T14:00:24+00:00','2026-11-02 14:00:24',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000028','g_ovens','[Input change chg_0000000000000023 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000022
- source scope: g_company
- before: (nothing — this is an addition)
- after: Deliveries leave before noon.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:25+00:00','2026-11-02 14:00:25',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000002a','g_recipes','[Input change chg_0000000000000023 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000022
- source scope: g_company
- before: (nothing — this is an addition)
- after: Deliveries leave before noon.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:26+00:00','2026-11-02 14:00:26',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000002c','g_shop','[Input change chg_0000000000000023 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000022
- source scope: g_company
- before: (nothing — this is an addition)
- after: Deliveries leave before noon.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:27+00:00','2026-11-02 14:00:27',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000030','g_bakery','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000002e
- source scope: g_company
- before: Deliveries leave before noon.
- after: Deliveries leave before ten.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:28+00:00','2026-11-02 14:00:28',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000032','g_company','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000002e
- source scope: g_company
- before: Deliveries leave before noon.
- after: Deliveries leave before ten.','context','manager-refresh',NULL,'g_company','scope-manager','change-event','2026-11-02T14:00:29+00:00','2026-11-02 14:00:29',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000034','g_ovens','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000002e
- source scope: g_company
- before: Deliveries leave before noon.
- after: Deliveries leave before ten.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:30+00:00','2026-11-02 14:00:30',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000036','g_recipes','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000002e
- source scope: g_company
- before: Deliveries leave before noon.
- after: Deliveries leave before ten.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:31+00:00','2026-11-02 14:00:31',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000038','g_shop','[Input change chg_000000000000002f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000002e
- source scope: g_company
- before: Deliveries leave before noon.
- after: Deliveries leave before ten.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:32+00:00','2026-11-02 14:00:32',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000003c','g_bakery','[Input change chg_000000000000003b — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The old mixer stays off.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:33+00:00','2026-11-02 14:00:33',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000003e','g_ovens','[Input change chg_000000000000003b — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The old mixer stays off.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:34+00:00','2026-11-02 14:00:34',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000040','g_recipes','[Input change chg_000000000000003b — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The old mixer stays off.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:35+00:00','2026-11-02 14:00:35',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000042','g_shop','[Input change chg_000000000000003b — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The old mixer stays off.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:36+00:00','2026-11-02 14:00:36',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000046','g_bakery','[Input change chg_0000000000000045 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: The old mixer stays off.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:37+00:00','2026-11-02 14:00:37',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000048','g_ovens','[Input change chg_0000000000000045 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: The old mixer stays off.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:38+00:00','2026-11-02 14:00:38',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000004a','g_recipes','[Input change chg_0000000000000045 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: The old mixer stays off.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:39+00:00','2026-11-02 14:00:39',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000004c','g_shop','[Input change chg_0000000000000045 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000003a
- source scope: g_bakery
- before: The old mixer stays off.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:40+00:00','2026-11-02 14:00:40',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000050','g_bakery','[Input change chg_000000000000004f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000004e
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Gift boxes are packed twice.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:42+00:00','2026-11-02 14:00:42',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000052','g_ovens','[Input change chg_000000000000004f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000004e
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Gift boxes are packed twice.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:43+00:00','2026-11-02 14:00:43',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000054','g_recipes','[Input change chg_000000000000004f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000004e
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Gift boxes are packed twice.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:44+00:00','2026-11-02 14:00:44',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000056','g_shop','[Input change chg_000000000000004f — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_000000000000004e
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Gift boxes are packed twice.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:45+00:00','2026-11-02 14:00:45',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000005a','g_bakery','[Input change chg_0000000000000059 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000058
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Visitors sign the guest book.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-02T14:00:47+00:00','2026-11-02 14:00:47',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000005c','g_ovens','[Input change chg_0000000000000059 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000058
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Visitors sign the guest book.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-02T14:00:48+00:00','2026-11-02 14:00:48',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000005e','g_recipes','[Input change chg_0000000000000059 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000058
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Visitors sign the guest book.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-02T14:00:49+00:00','2026-11-02 14:00:49',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000060','g_shop','[Input change chg_0000000000000059 — an input this scope''s memory rests on has changed.]
- change: operator_directive_changed
- item: op_0000000000000058
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Visitors sign the guest book.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-02T14:00:50+00:00','2026-11-02 14:00:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000062','g_bakery','Flour is stored in sealed bins.','directive','storage',NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-03 14:00:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000069','g_ovens','[Input change chg_0000000000000067 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000062
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: c_0000000000000062','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-03T14:00:58+00:00','2026-11-03 14:00:58',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000006b','g_recipes','[Input change chg_0000000000000067 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000062
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: c_0000000000000062','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-03T14:00:59+00:00','2026-11-03 14:00:59',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000006d','g_shop','[Input change chg_0000000000000067 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000062
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: c_0000000000000062','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-03T14:01:00+00:00','2026-11-03 14:01:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000006f','g_bakery','Trays are washed every evening.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-03 17:01:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000076','g_ovens','[Input change chg_0000000000000074 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062
- after: c_0000000000000062, c_000000000000006f','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-03T17:01:08+00:00','2026-11-03 17:01:08',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000078','g_recipes','[Input change chg_0000000000000074 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062
- after: c_0000000000000062, c_000000000000006f','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-03T17:01:09+00:00','2026-11-03 17:01:09',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000007a','g_shop','[Input change chg_0000000000000074 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062
- after: c_0000000000000062, c_000000000000006f','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-03T17:01:10+00:00','2026-11-03 17:01:10',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000007c','g_bakery','Trays are washed after every batch.','directive',NULL,'c_000000000000006f','g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-03 20:01:10',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000083','g_ovens','[Input change chg_0000000000000081 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000006f
- after: c_0000000000000062, c_000000000000007c','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-03T20:01:18+00:00','2026-11-03 20:01:18',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000085','g_recipes','[Input change chg_0000000000000081 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000006f
- after: c_0000000000000062, c_000000000000007c','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-03T20:01:19+00:00','2026-11-03 20:01:19',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000087','g_shop','[Input change chg_0000000000000081 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000006f
- after: c_0000000000000062, c_000000000000007c','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-03T20:01:20+00:00','2026-11-03 20:01:20',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000089','g_bakery','[Input change chg_0000000000000081 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_000000000000006f
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000006f
- after: c_0000000000000062, c_000000000000007c
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-03T20:01:21+00:00','2026-11-03 20:01:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000008b','g_bakery','Rye bread is baked on Mondays.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-03 20:01:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000092','g_ovens','[Input change chg_0000000000000090 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000008b
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-03T20:01:29+00:00','2026-11-03 20:01:29',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000094','g_recipes','[Input change chg_0000000000000090 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000008b
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-03T20:01:30+00:00','2026-11-03 20:01:30',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000096','g_shop','[Input change chg_0000000000000090 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_000000000000008b
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-03T20:01:31+00:00','2026-11-03 20:01:31',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000098','g_bakery','Salt is weighed in spoons.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-03 23:01:31',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000009f','g_ovens','[Input change chg_000000000000009d — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000098
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-03T23:01:39+00:00','2026-11-03 23:01:39',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000a1','g_recipes','[Input change chg_000000000000009d — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000098
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-03T23:01:40+00:00','2026-11-03 23:01:40',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000a3','g_shop','[Input change chg_000000000000009d — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_0000000000000098
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-03T23:01:41+00:00','2026-11-03 23:01:41',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000a5','g_bakery','The back door stays locked.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 02:01:41',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000ac','g_ovens','[Input change chg_00000000000000aa — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000a5
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T02:01:49+00:00','2026-11-04 02:01:49',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000ae','g_recipes','[Input change chg_00000000000000aa — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000a5
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T02:01:50+00:00','2026-11-04 02:01:50',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000b0','g_shop','[Input change chg_00000000000000aa — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000a5
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T02:01:51+00:00','2026-11-04 02:01:51',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000b2','g_bakery','Aprons are changed at lunch.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 05:01:51',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000b9','g_ovens','[Input change chg_00000000000000b7 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000b2
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T05:01:59+00:00','2026-11-04 05:01:59',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000bb','g_recipes','[Input change chg_00000000000000b7 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000b2
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T05:02:00+00:00','2026-11-04 05:02:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000bd','g_shop','[Input change chg_00000000000000b7 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000b2
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T05:02:01+00:00','2026-11-04 05:02:01',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000bf','g_bakery','The night shift bakes stollen.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 08:02:02',NULL,NULL,NULL,NULL,'{"kind":"date","until":"2026-12-05","condition":null}',NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000c6','g_ovens','[Input change chg_00000000000000c4 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000bf
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T08:02:10+00:00','2026-11-04 08:02:10',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000c8','g_recipes','[Input change chg_00000000000000c4 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000bf
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T08:02:11+00:00','2026-11-04 08:02:11',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000ca','g_shop','[Input change chg_00000000000000c4 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000bf
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T08:02:12+00:00','2026-11-04 08:02:12',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000cc','g_bakery','Invoices carry a paper copy.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 11:02:13',NULL,NULL,NULL,NULL,'{"kind":"date","until":"2999-12-31","condition":null}',NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000d3','g_ovens','[Input change chg_00000000000000d1 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000cc
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T11:02:21+00:00','2026-11-04 11:02:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000d5','g_recipes','[Input change chg_00000000000000d1 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000cc
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T11:02:22+00:00','2026-11-04 11:02:22',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000d7','g_shop','[Input change chg_00000000000000d1 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000cc
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T11:02:23+00:00','2026-11-04 11:02:23',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000d9','g_bakery','Pumpkin pies go in the window.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 14:02:24',NULL,NULL,NULL,NULL,'{"kind":"date","until":"2026-11-08","condition":null}',NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000e0','g_ovens','[Input change chg_00000000000000de — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000d9
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T14:02:32+00:00','2026-11-04 14:02:32',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000e2','g_recipes','[Input change chg_00000000000000de — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000d9
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T14:02:33+00:00','2026-11-04 14:02:33',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000e4','g_shop','[Input change chg_00000000000000de — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000d9
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T14:02:34+00:00','2026-11-04 14:02:34',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000e6','g_bakery','Orders are written on paper.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 17:02:34',NULL,NULL,NULL,NULL,'{"kind":"judged","until":null,"condition":"the ordering tablet is installed"}',NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000ed','g_ovens','[Input change chg_00000000000000eb — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000e6
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T17:02:42+00:00','2026-11-04 17:02:42',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000ef','g_recipes','[Input change chg_00000000000000eb — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000e6
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T17:02:43+00:00','2026-11-04 17:02:43',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000f1','g_shop','[Input change chg_00000000000000eb — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000e6
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T17:02:44+00:00','2026-11-04 17:02:44',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000f3','g_bakery','Dough rests in the cellar.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-04 20:02:44',NULL,NULL,NULL,NULL,'{"kind":"judged","until":null,"condition":"the cold room is repaired"}',NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000fa','g_ovens','[Input change chg_00000000000000f8 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T20:02:52+00:00','2026-11-04 20:02:52',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000fc','g_recipes','[Input change chg_00000000000000f8 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T20:02:53+00:00','2026-11-04 20:02:53',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000000fe','g_shop','[Input change chg_00000000000000f8 — an input this scope''s memory rests on has changed.]
- change: directive_appended
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6
- after: c_0000000000000062, c_000000000000007c, c_000000000000008b, c_0000000000000098, c_00000000000000a5, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T20:02:54+00:00','2026-11-04 20:02:54',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000103','g_ovens','[Input change chg_0000000000000100 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_000000000000008b
- source scope: g_bakery
- before: Rye bread is baked on Mondays.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T23:02:56+00:00','2026-11-04 23:02:56',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000105','g_recipes','[Input change chg_0000000000000100 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_000000000000008b
- source scope: g_bakery
- before: Rye bread is baked on Mondays.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T23:02:57+00:00','2026-11-04 23:02:57',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000107','g_shop','[Input change chg_0000000000000100 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_000000000000008b
- source scope: g_bakery
- before: Rye bread is baked on Mondays.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T23:02:58+00:00','2026-11-04 23:02:58',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000109','g_bakery','[Input change chg_0000000000000100 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_000000000000008b
- source scope: g_bakery
- before: Rye bread is baked on Mondays.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-04T23:02:59+00:00','2026-11-04 23:02:59',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000010e','g_ovens','[Input change chg_000000000000010b — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000098
- source scope: g_bakery
- before: Salt is weighed in spoons.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T23:03:01+00:00','2026-11-04 23:03:01',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000110','g_recipes','[Input change chg_000000000000010b — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000098
- source scope: g_bakery
- before: Salt is weighed in spoons.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T23:03:02+00:00','2026-11-04 23:03:02',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000112','g_shop','[Input change chg_000000000000010b — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000098
- source scope: g_bakery
- before: Salt is weighed in spoons.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T23:03:03+00:00','2026-11-04 23:03:03',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000114','g_bakery','[Input change chg_000000000000010b — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_0000000000000098
- source scope: g_bakery
- before: Salt is weighed in spoons.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-04T23:03:04+00:00','2026-11-04 23:03:04',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000118','g_bakery','[Input change chg_0000000000000117 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000a5
- source scope: g_bakery
- before: The back door stays locked.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-04T23:03:06+00:00','2026-11-04 23:03:06',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000011a','g_ovens','[Input change chg_0000000000000117 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000a5
- source scope: g_bakery
- before: The back door stays locked.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T23:03:07+00:00','2026-11-04 23:03:07',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000011c','g_recipes','[Input change chg_0000000000000117 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000a5
- source scope: g_bakery
- before: The back door stays locked.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T23:03:08+00:00','2026-11-04 23:03:08',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000011e','g_shop','[Input change chg_0000000000000117 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000a5
- source scope: g_bakery
- before: The back door stays locked.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T23:03:09+00:00','2026-11-04 23:03:09',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000123','g_ovens','[Input change chg_0000000000000120 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000b2
- source scope: g_bakery
- before: Aprons are changed at lunch.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-04T23:03:11+00:00','2026-11-04 23:03:11',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000125','g_recipes','[Input change chg_0000000000000120 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000b2
- source scope: g_bakery
- before: Aprons are changed at lunch.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-04T23:03:12+00:00','2026-11-04 23:03:12',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000127','g_shop','[Input change chg_0000000000000120 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000b2
- source scope: g_bakery
- before: Aprons are changed at lunch.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-04T23:03:13+00:00','2026-11-04 23:03:13',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000129','g_bakery','[Input change chg_0000000000000120 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000b2
- source scope: g_bakery
- before: Aprons are changed at lunch.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-04T23:03:14+00:00','2026-11-04 23:03:14',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000012c','g_ovens','[Input change chg_000000000000012b — an input this scope''s memory rests on has changed.]
- change: directive_restored
- item: c_00000000000000b2
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Aprons are changed at lunch.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-05T00:03:16+00:00','2026-11-05 00:03:16',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000012e','g_recipes','[Input change chg_000000000000012b — an input this scope''s memory rests on has changed.]
- change: directive_restored
- item: c_00000000000000b2
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Aprons are changed at lunch.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-05T00:03:17+00:00','2026-11-05 00:03:17',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000130','g_shop','[Input change chg_000000000000012b — an input this scope''s memory rests on has changed.]
- change: directive_restored
- item: c_00000000000000b2
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Aprons are changed at lunch.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-05T00:03:18+00:00','2026-11-05 00:03:18',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000132','g_bakery','[Input change chg_000000000000012b — an input this scope''s memory rests on has changed.]
- change: directive_restored
- item: c_00000000000000b2
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Aprons are changed at lunch.
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-05T00:03:19+00:00','2026-11-05 00:03:19',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000134','g_bakery','Dough rests in the cold room.','directive',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-05 00:03:19',NULL,NULL,NULL,NULL,NULL,'c_00000000000000f3',NULL);
INSERT INTO "contributions" VALUES('c_000000000000013c','g_ovens','[Input change chg_0000000000000139 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3
- after: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-05T00:03:28+00:00','2026-11-05 00:03:28',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000013e','g_recipes','[Input change chg_0000000000000139 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3
- after: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-05T00:03:29+00:00','2026-11-05 00:03:29',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000140','g_shop','[Input change chg_0000000000000139 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3
- after: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-05T00:03:30+00:00','2026-11-05 00:03:30',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000142','g_bakery','[Input change chg_0000000000000139 — an input this scope''s memory rests on has changed.]
- change: directive_superseded
- item: c_00000000000000f3
- source scope: g_bakery
- before: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_00000000000000f3
- after: c_0000000000000062, c_000000000000007c, c_00000000000000b2, c_00000000000000bf, c_00000000000000cc, c_00000000000000d9, c_00000000000000e6, c_0000000000000134
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-05T00:03:31+00:00','2026-11-05 00:03:31',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000147','g_ovens','[Input change chg_0000000000000144 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000d9
- source scope: g_bakery
- before: Pumpkin pies go in the window.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-10T00:03:35+00:00','2026-11-10 00:03:35',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000149','g_recipes','[Input change chg_0000000000000144 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000d9
- source scope: g_bakery
- before: Pumpkin pies go in the window.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-10T00:03:36+00:00','2026-11-10 00:03:36',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000014b','g_shop','[Input change chg_0000000000000144 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000d9
- source scope: g_bakery
- before: Pumpkin pies go in the window.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-10T00:03:37+00:00','2026-11-10 00:03:37',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000014d','g_bakery','[Input change chg_0000000000000144 — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000000d9
- source scope: g_bakery
- before: Pumpkin pies go in the window.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-10T00:03:38+00:00','2026-11-10 00:03:38',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000014f','g_bakery','The flour supplier delivers on Wednesdays.','context',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 00:03:38',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000158','g_bakery','The west oven runs twenty degrees too hot.','context',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 02:03:46',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000160','g_bakery','The van holds forty crates.','context',NULL,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 04:03:53',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000016c','g_ovens','[Input change chg_000000000000016b — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000168
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Flour is stored in sealed bins.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-10T06:04:02+00:00','2026-11-10 06:04:02',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000016e','g_recipes','[Input change chg_000000000000016b — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000168
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Flour is stored in sealed bins.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-10T06:04:03+00:00','2026-11-10 06:04:03',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000170','g_shop','[Input change chg_000000000000016b — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000168
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: Flour is stored in sealed bins.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-10T06:04:04+00:00','2026-11-10 06:04:04',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000179','g_ovens','[Input change chg_0000000000000178 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000172
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The bakery opens at six.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-10T07:04:07+00:00','2026-11-10 07:04:07',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000017b','g_recipes','[Input change chg_0000000000000178 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000172
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The bakery opens at six.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-10T07:04:08+00:00','2026-11-10 07:04:08',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000017d','g_shop','[Input change chg_0000000000000178 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_0000000000000172
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The bakery opens at six.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-10T07:04:09+00:00','2026-11-10 07:04:09',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000186','g_ovens','[Input change chg_0000000000000185 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_000000000000017f
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The bakery sells rye bread.','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-10T08:04:12+00:00','2026-11-10 08:04:12',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000188','g_recipes','[Input change chg_0000000000000185 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_000000000000017f
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The bakery sells rye bread.','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-10T08:04:13+00:00','2026-11-10 08:04:13',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000018a','g_shop','[Input change chg_0000000000000185 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_000000000000017f
- source scope: g_bakery
- before: (nothing — this is an addition)
- after: The bakery sells rye bread.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-10T08:04:14+00:00','2026-11-10 08:04:14',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000190','g_ovens','[Input change chg_000000000000018f — an input this scope''s memory rests on has changed.]
- change: withdrawn
- item: pub_000000000000017f
- source scope: g_bakery
- before: The bakery sells rye bread.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-10T09:04:16+00:00','2026-11-10 09:04:16',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000192','g_recipes','[Input change chg_000000000000018f — an input this scope''s memory rests on has changed.]
- change: withdrawn
- item: pub_000000000000017f
- source scope: g_bakery
- before: The bakery sells rye bread.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_recipes','scope-manager','change-event','2026-11-10T09:04:17+00:00','2026-11-10 09:04:17',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000194','g_shop','[Input change chg_000000000000018f — an input this scope''s memory rests on has changed.]
- change: withdrawn
- item: pub_000000000000017f
- source scope: g_bakery
- before: The bakery sells rye bread.
- after: (nothing — this input is gone)','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-10T09:04:18+00:00','2026-11-10 09:04:18',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000196','g_bakery','[Input change chg_000000000000018f — an input this scope''s memory rests on has changed.]
- change: withdrawn
- item: pub_000000000000017f
- source scope: g_bakery
- before: The bakery sells rye bread.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-10T09:04:19+00:00','2026-11-10 09:04:19',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001a2','g_shop','[Input change chg_00000000000001a1 — an input this scope''s memory rests on has changed.]
- change: published
- item: pub_000000000000019b
- source scope: g_ovens
- before: (nothing — this is an addition)
- after: The east oven is free after noon.','context','manager-refresh',NULL,'g_shop','scope-manager','change-event','2026-11-10T10:04:24+00:00','2026-11-10 10:04:24',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001a4','g_shop','The till is counted by two people.','directive',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-10 11:04:24',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001ab','g_shop','Waited for flour on Wednesday and it arrived.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-10 14:04:31','c_000000000000014f',NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001b0','g_shop','Measured the west oven: it runs five degrees cold.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-10 16:04:37','c_0000000000000158',NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001b5','g_bakery','[Input change chg_00000000000001b2 — an input this scope''s memory rests on has changed.]
- change: claim_corrected
- item: c_0000000000000158
- source scope: g_bakery
- before: The west oven runs twenty degrees too hot.
- after: Measured the west oven: it runs five degrees cold.','context','manager-refresh',NULL,'g_bakery','scope-manager','change-event','2026-11-10T16:04:44+00:00','2026-11-10 16:04:44',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001b9','g_shop','Loaded the new van: it holds sixty crates.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-10 18:04:44','c_0000000000000160',NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001c0','g_shop','Someone may have looked at the flour.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-10 20:04:50','c_000000000000014f',NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001c4','g_shop','Kept flour in sealed bins and found no moths.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-10 22:04:55','c_0000000000000062',NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001c9','g_shop','Sealed bins trapped moisture and flour clumped.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 00:05:01','c_0000000000000062',NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001cc','g_bakery','evidence from g_shop: following c_0000000000000062 went wrong: Sealed bins trapped moisture and flour clumped.','context','storage',NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 00:05:07','c_0000000000000062',NULL,'c_00000000000001c9',NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001d2','g_shop','Left before ten and the customer was closed.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 02:05:10',NULL,'op_000000000000002e',NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001d8','g_ovens','Oven doors stay shut while baking.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 04:05:16',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001e0','g_ovens','Ovens are cleaned monthly.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 06:05:24',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001e8','g_ovens','The spare oven is kept warm.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 08:05:32',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001f0','g_ovens','Oven logs are kept on paper.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 10:05:40',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_00000000000001f8','g_ovens','Ovens are painted green.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 12:05:48',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000202','g_ovens','[Input change chg_00000000000001ff — an input this scope''s memory rests on has changed.]
- change: directive_retired
- item: c_00000000000001f0
- source scope: g_ovens
- before: Oven logs are kept on paper.
- after: (nothing — this input is gone)
- note: this scope''s own retraction — recorded for its readers, not enqueued for a refresh: the scope''s judge authored it (ADR 0014 D1, as amended by issue #197)','context','manager-refresh',NULL,'g_ovens','scope-manager','change-event','2026-11-11T14:05:57+00:00','2026-11-11 14:05:57',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000207','g_ovens','Oven gloves hang by the door.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 15:05:57',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000020c','g_ovens','Ovens are named after rivers.','directive',NULL,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 17:06:04',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000211','g_ovens','Ovens are cleaned weekly.','directive',NULL,'c_00000000000001e0','g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-11 19:06:11',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000216','g_shop','The shop feels cosy.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 21:06:18',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000021a','g_shop','Mondays are slow.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 22:06:23',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000021e','g_shop','The awning is repaired.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 22:06:28',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000221','g_shop','The bell above the door is new.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 22:06:33',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000222','g_shop','The till now counts itself.','context',NULL,NULL,'g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','2026-11-11 23:06:33',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000022b','g_recipes','Recipe card 0 says the crust needs a slow start and a hot finish, a rest of at least one hour on shelf 0, a brush of cold water before the last rise, and a steady hand at the oven door.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-11 23:06:41',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000233','g_recipes','Recipe card 1 says the crust needs a slow start and a hot finish, a rest of at least one hour on shelf 1, a brush of cold water before the last rise, and a steady hand at the oven door.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-12 01:06:48',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000023b','g_recipes','Recipe card 2 says the crust needs a slow start and a hot finish, a rest of at least one hour on shelf 2, a brush of cold water before the last rise, and a steady hand at the oven door.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-12 03:06:55',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000243','g_recipes','Recipe card 3 says the crust needs a slow start and a hot finish, a rest of at least one hour on shelf 3, a brush of cold water before the last rise, and a steady hand at the oven door.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-12 05:07:02',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000024b','g_recipes','Recipe card 4 says the crust needs a slow start and a hot finish, a rest of at least one hour on shelf 4, a brush of cold water before the last rise, and a steady hand at the oven door.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-12 07:07:09',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000253','g_recipes','Recipe card 7 is laminated.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-12 09:07:16',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_000000000000025b','g_recipes','[Condensed the context from 205 to 108 words before judging c_0000000000000253. Notes dropped: c_000000000000024b.]','context','change-emission-failed',NULL,'g_recipes','scope-manager','condense','2026-11-12T09:07:21+00:00','2026-11-12 09:07:21',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "contributions" VALUES('c_0000000000000263','g_recipes','Recipe card 9 is missing.','context',NULL,NULL,'g_recipes',NULL,'s-g_recipes','2026-11-02T09:00:00+00:00','2026-11-12 09:07:25',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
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
INSERT INTO "directive_size_state" VALUES('g_company','warn',0,'2026-11-02 09:00:06');
INSERT INTO "directive_size_state" VALUES('g_company','alert',0,'2026-11-02 09:00:06');
INSERT INTO "directive_size_state" VALUES('g_bakery','warn',0,'2026-11-03 14:00:57');
INSERT INTO "directive_size_state" VALUES('g_bakery','alert',0,'2026-11-03 14:00:57');
INSERT INTO "directive_size_state" VALUES('g_shop','warn',0,'2026-11-10 11:04:31');
INSERT INTO "directive_size_state" VALUES('g_shop','alert',0,'2026-11-10 11:04:31');
INSERT INTO "directive_size_state" VALUES('g_ovens','warn',0,'2026-11-11 06:05:24');
INSERT INTO "directive_size_state" VALUES('g_ovens','alert',0,'2026-11-11 06:05:24');
INSERT INTO "directive_size_state" VALUES('g_recipes','warn',0,'2026-11-11 23:06:48');
INSERT INTO "directive_size_state" VALUES('g_recipes','alert',0,'2026-11-11 23:06:48');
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
INSERT INTO "held_condenses" VALUES('hc_0000000000000266','g_recipes','["c_0000000000000263"]','Crusts start slow.','[{"line": 1, "sources": ["c_000000000000022b"]}]','[]',112,3,7,'112 -> 3 words (rule A)','2026-11-12 09:07:29','held',NULL,NULL);
CREATE TABLE held_judgments (
    contribution_id TEXT PRIMARY KEY REFERENCES contributions(id),
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO "held_judgments" VALUES('c_00000000000001d8','{"summary_version": 0, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T04:05:21+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_00000000000001d8", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_00000000000000bf", "origin": "g_bakery", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_00000000000001d8", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001d8. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 04:05:23');
INSERT INTO "held_judgments" VALUES('c_00000000000001e0','{"summary_version": 1, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e0", "content": "Ovens are cleaned monthly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 06:05:24", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T06:05:29+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_00000000000001e0", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_0000000000000001", "origin": "g_company", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_00000000000001e0", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001e0. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 06:05:31');
INSERT INTO "held_judgments" VALUES('c_00000000000001e8','{"summary_version": 2, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e0", "content": "Ovens are cleaned monthly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 06:05:24", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e8", "content": "The spare oven is kept warm.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 08:05:32", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T08:05:37+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_00000000000001e8", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_0000000000000001", "origin": "g_company", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_00000000000001e8", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001e8. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 08:05:39');
INSERT INTO "held_judgments" VALUES('c_00000000000001f0','{"summary_version": 3, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e0", "content": "Ovens are cleaned monthly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 06:05:24", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e8", "content": "The spare oven is kept warm.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 08:05:32", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001f0", "content": "Oven logs are kept on paper.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 10:05:40", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T10:05:45+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_00000000000001f0", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_00000000000000cc", "origin": "g_bakery", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_00000000000001f0", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001f0. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 10:05:47');
INSERT INTO "held_judgments" VALUES('c_00000000000001f8','{"summary_version": 4, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e0", "content": "Ovens are cleaned monthly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 06:05:24", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e8", "content": "The spare oven is kept warm.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 08:05:32", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001f0", "content": "Oven logs are kept on paper.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 10:05:40", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001f8", "content": "Ovens are painted green.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 12:05:48", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T12:05:53+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_00000000000001f8", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_0000000000000001", "origin": "g_company", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_00000000000001f8", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001f8. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 12:05:55');
INSERT INTO "held_judgments" VALUES('c_0000000000000207','{"summary_version": 5, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e0", "content": "Ovens are cleaned monthly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 06:05:24", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e8", "content": "The spare oven is kept warm.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 08:05:32", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_0000000000000207", "content": "Oven gloves hang by the door.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 15:05:57", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T15:06:02+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_0000000000000207", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_0000000000000001", "origin": "g_company", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_0000000000000207", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_0000000000000207. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 15:06:04');
INSERT INTO "held_judgments" VALUES('c_000000000000020c','{"summary_version": 5, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e0", "content": "Ovens are cleaned monthly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 06:05:24", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e8", "content": "The spare oven is kept warm.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 08:05:32", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_000000000000020c", "content": "Ovens are named after rivers.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 17:06:04", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T17:06:09+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_000000000000020c", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_000000000000007c", "origin": "g_bakery", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_000000000000020c", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_000000000000020c. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 17:06:11');
INSERT INTO "held_judgments" VALUES('c_0000000000000211','{"summary_version": 5, "judgment": {"new_summary": {"scope_id": "g_ovens", "directives": [{"id": "c_00000000000001d8", "content": "Oven doors stay shut while baking.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 04:05:16", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_00000000000001e8", "content": "The spare oven is kept warm.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 08:05:32", "adopted_from": null, "end_condition": null, "set_by": null}, {"id": "c_0000000000000211", "content": "Ovens are cleaned weekly.", "subject": null, "source_scope_id": "g_ovens", "source_skill": null, "created_at": "2026-11-11 19:06:11", "adopted_from": null, "end_condition": null, "set_by": null}], "context": "", "updated_at": "2026-11-11T19:06:16+00:00", "version": 1, "exists": true, "condensed": false}, "directive_ops": [{"op": "append", "content": null, "subject": null, "supersedes": null, "id": null, "changed_circumstance": null, "contribution_id": null}, {"op": "supersede", "content": null, "subject": null, "supersedes": null, "id": "c_00000000000001e0", "changed_circumstance": null, "contribution_id": null}], "new_context": null, "dropped_ops": [], "departure_label_restored": 0, "departure_label_lost": 0, "attribution_gap_kept": [], "engine_notes": [], "protocol_notes": ["directive relation: admit, answered unrelated; no relaxation marker on an inherited subject"], "dropped_new_context": false, "dropped_superseded_context": false, "held_directive_changes": [], "held_ops": [], "held_context": null, "flag_directives": [], "metric_events": [{"kind": "attribution_reask_counts.accepts_checked", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": null}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "append", "requester": "g_ovens", "level": "own", "contribution_id": null}}, {"kind": "rule_change", "scope_id": "g_ovens", "session_id": "s-g_ovens", "value": 1.0, "detail": {"op": "supersede", "requester": "g_ovens", "level": "own", "contribution_id": null}}], "not_stored": {}, "removal_proposals": [], "directive_proposals": [], "withdraw_published": [], "change_id": null, "hop": 0, "context_sources": [], "context_lineage": null, "lineage_offered": false, "dropped_context_sources": [], "decision": "accept_as_directive", "reasoning": "Scripted verdict.", "inherited_relation": null, "directive_relation": {"contribution_id": "c_0000000000000211", "relation": "unrelated", "verdict": "admit", "fallback": true, "inherited_id": "c_0000000000000001", "origin": "g_company", "reason": "answered unrelated; no relaxation marker on an inherited subject"}, "inherited_holds": [], "position_held": false, "already_held": null, "contribution_id": "c_0000000000000211", "position_provenance": "[Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_0000000000000211; supersede c_00000000000001e0\u2192c_0000000000000211. This line, not the reasoning above, is the record''s account of who changed the directives.]", "outcome_disposition": null, "disposition_unreadable": false, "judge_failure": false, "replaced_context": null, "interior_assertion": null, "attribution_recheck": null, "relation_recheck": null}}','2026-11-11 19:06:18');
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
INSERT INTO "judge_usage" VALUES('jus_0000000000000002','2026-11-02T09:00:04+00:00','g_company','judgment','c_0000000000000001','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000000f','2026-11-02T12:00:14+00:00','g_company','judgment','c_000000000000000e','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000010','2026-11-02T12:00:16+00:00',NULL,'own_directive_relation',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000063','2026-11-03T14:00:54+00:00','g_bakery','judgment','c_0000000000000062','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000064','2026-11-03T14:00:56+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000070','2026-11-03T17:01:04+00:00','g_bakery','judgment','c_000000000000006f','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000071','2026-11-03T17:01:06+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000007d','2026-11-03T20:01:14+00:00','g_bakery','judgment','c_000000000000007c','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000007e','2026-11-03T20:01:16+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000008c','2026-11-03T20:01:25+00:00','g_bakery','judgment','c_000000000000008b','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000008d','2026-11-03T20:01:27+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000099','2026-11-03T23:01:35+00:00','g_bakery','judgment','c_0000000000000098','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000009a','2026-11-03T23:01:37+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000a6','2026-11-04T02:01:45+00:00','g_bakery','judgment','c_00000000000000a5','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000a7','2026-11-04T02:01:47+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000b3','2026-11-04T05:01:55+00:00','g_bakery','judgment','c_00000000000000b2','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000b4','2026-11-04T05:01:57+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000c0','2026-11-04T08:02:06+00:00','g_bakery','judgment','c_00000000000000bf','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000c1','2026-11-04T08:02:08+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000cd','2026-11-04T11:02:17+00:00','g_bakery','judgment','c_00000000000000cc','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000ce','2026-11-04T11:02:19+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000da','2026-11-04T14:02:28+00:00','g_bakery','judgment','c_00000000000000d9','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000db','2026-11-04T14:02:30+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000e7','2026-11-04T17:02:38+00:00','g_bakery','judgment','c_00000000000000e6','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000e8','2026-11-04T17:02:40+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000f4','2026-11-04T20:02:48+00:00','g_bakery','judgment','c_00000000000000f3','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000000f5','2026-11-04T20:02:50+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000135','2026-11-05T00:03:23+00:00','g_bakery','judgment','c_0000000000000134','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000136','2026-11-05T00:03:25+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000150','2026-11-10T00:03:42+00:00','g_bakery','judgment','c_000000000000014f','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000151','2026-11-10T00:03:44+00:00','g_bakery','attribution_echo_recheck','c_000000000000014f','claude-haiku-4-5',NULL,0,NULL,NULL);
INSERT INTO "judge_usage" VALUES('jus_0000000000000152','2026-11-10T00:03:45+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000159','2026-11-10T02:03:50+00:00','g_bakery','judgment','c_0000000000000158','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000015a','2026-11-10T02:03:52+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000161','2026-11-10T04:03:57+00:00','g_bakery','judgment','c_0000000000000160','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000162','2026-11-10T04:03:59+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000169','2026-11-10T06:04:01+00:00','g_bakery','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000173','2026-11-10T07:04:05+00:00','g_bakery','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000175','2026-11-10T07:04:06+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000180','2026-11-10T08:04:10+00:00','g_bakery','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000182','2026-11-10T08:04:11+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000018d','2026-11-10T09:04:15+00:00','g_bakery','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000199','2026-11-10T09:04:21+00:00','g_bakery','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000019c','2026-11-10T10:04:22+00:00','g_ovens','publication',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000019e','2026-11-10T10:04:23+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001a5','2026-11-10T11:04:28+00:00','g_shop','judgment','c_00000000000001a4','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001a6','2026-11-10T11:04:30+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001ac','2026-11-10T14:04:35+00:00','g_shop','judgment','c_00000000000001ab','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001b1','2026-11-10T16:04:41+00:00','g_shop','judgment','c_00000000000001b0','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001ba','2026-11-10T18:04:48+00:00','g_shop','judgment','c_00000000000001b9','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001c1','2026-11-10T20:04:54+00:00','g_shop','judgment','c_00000000000001c0','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001c5','2026-11-10T22:04:59+00:00','g_shop','judgment','c_00000000000001c4','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001ca','2026-11-11T00:05:05+00:00','g_shop','judgment','c_00000000000001c9','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001cd','2026-11-11T00:05:09+00:00','g_bakery','judgment','c_00000000000001cc','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001d3','2026-11-11T02:05:14+00:00','g_shop','judgment','c_00000000000001d2','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001d9','2026-11-11T04:05:20+00:00','g_ovens','judgment','c_00000000000001d8','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001da','2026-11-11T04:05:22+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001e1','2026-11-11T06:05:28+00:00','g_ovens','judgment','c_00000000000001e0','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001e2','2026-11-11T06:05:30+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001e9','2026-11-11T08:05:36+00:00','g_ovens','judgment','c_00000000000001e8','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001ea','2026-11-11T08:05:38+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001f1','2026-11-11T10:05:44+00:00','g_ovens','judgment','c_00000000000001f0','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001f2','2026-11-11T10:05:46+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001f9','2026-11-11T12:05:52+00:00','g_ovens','judgment','c_00000000000001f8','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_00000000000001fa','2026-11-11T12:05:54+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000208','2026-11-11T15:06:01+00:00','g_ovens','judgment','c_0000000000000207','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000209','2026-11-11T15:06:03+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000020d','2026-11-11T17:06:08+00:00','g_ovens','judgment','c_000000000000020c','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000020e','2026-11-11T17:06:10+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000212','2026-11-11T19:06:15+00:00','g_ovens','judgment','c_0000000000000211','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000213','2026-11-11T19:06:17+00:00',NULL,'directive_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000217','2026-11-11T21:06:22+00:00','g_shop','judgment','c_0000000000000216','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000021b','2026-11-11T22:06:27+00:00','g_shop','judgment','c_000000000000021a','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000021f','2026-11-11T22:06:32+00:00','g_shop','judgment','c_000000000000021e','claude-haiku-4-5',NULL,0,NULL,NULL);
INSERT INTO "judge_usage" VALUES('jus_0000000000000223','2026-11-11T23:06:37+00:00','g_shop','judgment','c_0000000000000222','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000224','2026-11-11T23:06:40+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000022c','2026-11-11T23:06:45+00:00','g_recipes','judgment','c_000000000000022b','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000022d','2026-11-11T23:06:47+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000234','2026-11-12T01:06:52+00:00','g_recipes','judgment','c_0000000000000233','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000235','2026-11-12T01:06:54+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000023c','2026-11-12T03:06:59+00:00','g_recipes','judgment','c_000000000000023b','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000023d','2026-11-12T03:07:01+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000244','2026-11-12T05:07:06+00:00','g_recipes','judgment','c_0000000000000243','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000245','2026-11-12T05:07:08+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000024c','2026-11-12T07:07:13+00:00','g_recipes','judgment','c_000000000000024b','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000024d','2026-11-12T07:07:15+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000254','2026-11-12T09:07:20+00:00',NULL,'condense',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000025c','2026-11-12T09:07:22+00:00','g_recipes','judgment','c_0000000000000253','claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_000000000000025d','2026-11-12T09:07:24+00:00',NULL,'inherited_relation_recheck',NULL,'claude-haiku-4-5',NULL,0,100,20);
INSERT INTO "judge_usage" VALUES('jus_0000000000000264','2026-11-12T09:07:29+00:00',NULL,'condense',NULL,'claude-haiku-4-5',NULL,0,100,20);
CREATE TABLE judgment_attempts (
    id              TEXT PRIMARY KEY,
    contribution_id TEXT NOT NULL REFERENCES contributions(id),
    error_class     TEXT NOT NULL,
    message         TEXT,
    attempted_at    TEXT NOT NULL DEFAULT (datetime('now')),
    outcome         TEXT CHECK (outcome IS NULL OR outcome = 'judge_failed')
);
INSERT INTO "judgment_attempts" VALUES('ja_0000000000000220','c_000000000000021e','RuntimeError','no answer','2026-11-11 22:06:32','judge_failed');
INSERT INTO "judgment_attempts" VALUES('ja_0000000000000267','c_0000000000000263','CondenseFailed','ContextLossHold: the condensed context: 112 words became 3 (rule A); it was not written','2026-11-12 09:07:29','judge_failed');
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
INSERT INTO "judgments" VALUES('j_0000000000000003','c_0000000000000001','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000001] Scripted verdict. [Engine: same-scope change by (no skill) (session s-g_company), bound to g_company: append c_0000000000000001. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-02 09:00:06',1,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000011','c_000000000000000e','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-02 12:00:17',2,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000065','c_0000000000000062','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000062] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_0000000000000062. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-03 14:00:57',1,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000072','c_000000000000006f','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000006f] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_000000000000006f. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-03 17:01:07',2,NULL);
INSERT INTO "judgments" VALUES('j_000000000000007f','c_000000000000007c','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000007c; supersede c_000000000000006f→c_000000000000007c] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_000000000000007c; supersede c_000000000000006f→c_000000000000007c. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-03 20:01:17',3,NULL);
INSERT INTO "judgments" VALUES('j_000000000000008e','c_000000000000008b','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000008b] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_000000000000008b. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-03 20:01:28',4,NULL);
INSERT INTO "judgments" VALUES('j_000000000000009b','c_0000000000000098','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000098] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_0000000000000098. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-03 23:01:38',5,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000a8','c_00000000000000a5','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000a5] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000a5. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 02:01:48',6,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000b5','c_00000000000000b2','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000b2] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000b2. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 05:01:58',7,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000c2','c_00000000000000bf','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000bf] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000bf. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 08:02:09',8,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000cf','c_00000000000000cc','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000cc] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000cc. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 11:02:20',9,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000dc','c_00000000000000d9','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000d9] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000d9. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 14:02:31',10,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000e9','c_00000000000000e6','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000e6] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000e6. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 17:02:41',11,NULL);
INSERT INTO "judgments" VALUES('j_00000000000000f6','c_00000000000000f3','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000000f3] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_00000000000000f3. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-04 20:02:51',12,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000137','c_0000000000000134','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000134; retire c_00000000000000f3] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_bakery), bound to g_bakery: append c_0000000000000134; retire c_00000000000000f3. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-05 00:03:27',18,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000153','c_000000000000014f','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-10 00:03:46',20,NULL);
INSERT INTO "judgments" VALUES('j_000000000000015b','c_0000000000000158','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-10 02:03:53',21,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000163','c_0000000000000160','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-10 04:04:00',22,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001a7','c_00000000000001a4','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000001a4] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_shop), bound to g_shop: append c_00000000000001a4. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-10 11:04:31',1,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001ad','c_00000000000001ab','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict.','2026-11-10 14:04:37',2,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001b3','c_00000000000001b0','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict.','2026-11-10 16:04:43',3,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001bc','c_00000000000001b9','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict.','2026-11-10 18:04:50',4,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001c2','c_00000000000001c0','decline','scope-manager','[decline] Scripted verdict.','2026-11-10 20:04:55',NULL,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001c6','c_00000000000001c4','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict.','2026-11-10 22:05:01',5,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001cb','c_00000000000001c9','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict.','2026-11-11 00:05:07',6,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001ce','c_00000000000001cc','decline','scope-manager','[decline] Scripted verdict.','2026-11-11 00:05:10',NULL,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001d4','c_00000000000001d2','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict.','2026-11-11 02:05:16',7,NULL);
INSERT INTO "judgments" VALUES('j_00000000000001db','c_00000000000001d8','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000001d8] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001d8. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 04:05:23',1,'approved');
INSERT INTO "judgments" VALUES('j_00000000000001e3','c_00000000000001e0','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000001e0] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001e0. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 06:05:31',2,'approved');
INSERT INTO "judgments" VALUES('j_00000000000001eb','c_00000000000001e8','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000001e8] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001e8. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 08:05:39',3,'approved');
INSERT INTO "judgments" VALUES('j_00000000000001f3','c_00000000000001f0','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000001f0] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001f0. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 10:05:47',4,'approved');
INSERT INTO "judgments" VALUES('j_00000000000001fb','c_00000000000001f8','accept_as_directive','scope-manager','[accept_as_directive; append c_00000000000001f8] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_00000000000001f8. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 12:05:55',NULL,'rejected');
INSERT INTO "judgments" VALUES('j_000000000000020a','c_0000000000000207','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000207] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_0000000000000207. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 15:06:04',NULL,'held');
INSERT INTO "judgments" VALUES('j_000000000000020f','c_000000000000020c','accept_as_directive','scope-manager','[accept_as_directive; append c_000000000000020c] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_000000000000020c. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 17:06:11',NULL,'held');
INSERT INTO "judgments" VALUES('j_0000000000000214','c_0000000000000211','accept_as_directive','scope-manager','[accept_as_directive; append c_0000000000000211; supersede c_00000000000001e0→c_0000000000000211] Scripted verdict. [directive relation: admit, answered unrelated; no relaxation marker on an inherited subject] [Engine: same-scope change by (no skill) (session s-g_ovens), bound to g_ovens: append c_0000000000000211; supersede c_00000000000001e0→c_0000000000000211. This line, not the reasoning above, is the record''s account of who changed the directives.]','2026-11-11 19:06:18',NULL,'held');
INSERT INTO "judgments" VALUES('j_0000000000000218','c_0000000000000216','decline','scope-manager','[decline] Scripted verdict.','2026-11-11 21:06:23',NULL,NULL);
INSERT INTO "judgments" VALUES('j_000000000000021c','c_000000000000021a','decline','scope-manager','[decline] Scripted verdict.','2026-11-11 22:06:28',NULL,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000226','c_0000000000000222','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [Engine: a context note can''t change c_00000000000001a4; supersede or retire it explicitly. Ops dropped: retire(c_00000000000001a4).] [context note ops dropped: [Engine: a context note can''t change c_00000000000001a4; supersede or retire it explicitly. Ops dropped: retire(c_00000000000001a4).]] [inherited relation: admit, answered unrelated; no covered exception]','2026-11-11 23:06:41',8,NULL);
INSERT INTO "judgments" VALUES('j_000000000000022e','c_000000000000022b','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-11 23:06:48',1,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000236','c_0000000000000233','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-12 01:06:55',2,NULL);
INSERT INTO "judgments" VALUES('j_000000000000023e','c_000000000000023b','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-12 03:07:02',3,NULL);
INSERT INTO "judgments" VALUES('j_0000000000000246','c_0000000000000243','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-12 05:07:09',4,NULL);
INSERT INTO "judgments" VALUES('j_000000000000024e','c_000000000000024b','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-12 07:07:16',5,NULL);
INSERT INTO "judgments" VALUES('j_000000000000025e','c_0000000000000253','accept_as_context','scope-manager','[accept_as_context; no ops] Scripted verdict. [inherited relation: admit, answered unrelated; no covered exception]','2026-11-12 09:07:25',7,NULL);
CREATE TABLE metrics_events (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    scope_id   TEXT,
    session_id TEXT,
    value      REAL NOT NULL DEFAULT 1,
    detail     TEXT,
    at         TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO "metrics_events" VALUES(1,'judgment_outcome','g_company',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000001", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_directive", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-02 09:00:05');
INSERT INTO "metrics_events" VALUES(2,'rule_change','g_company','s-g_company',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_company"}','2026-11-02 09:00:06');
INSERT INTO "metrics_events" VALUES(3,'context_size','g_company',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-11-02 09:00:06');
INSERT INTO "metrics_events" VALUES(4,'judgment_outcome','g_company',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000000e", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-02 12:00:16');
INSERT INTO "metrics_events" VALUES(5,'context_size','g_company',NULL,1.0,'{"budget": 500, "over": false, "words": 9}','2026-11-02 12:00:17');
INSERT INTO "metrics_events" VALUES(6,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000062", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-03 14:00:56');
INSERT INTO "metrics_events" VALUES(7,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-03 14:00:57');
INSERT INTO "metrics_events" VALUES(8,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-03 14:00:57');
INSERT INTO "metrics_events" VALUES(9,'context_size','g_bakery',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-11-03 14:00:57');
INSERT INTO "metrics_events" VALUES(10,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000006f", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-03 17:01:06');
INSERT INTO "metrics_events" VALUES(11,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-03 17:01:07');
INSERT INTO "metrics_events" VALUES(12,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-03 17:01:07');
INSERT INTO "metrics_events" VALUES(13,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000007c", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-03 20:01:16');
INSERT INTO "metrics_events" VALUES(14,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-03 20:01:17');
INSERT INTO "metrics_events" VALUES(15,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-03 20:01:17');
INSERT INTO "metrics_events" VALUES(16,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "supersede", "requester": "g_bakery"}','2026-11-03 20:01:17');
INSERT INTO "metrics_events" VALUES(17,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000008b", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-03 20:01:27');
INSERT INTO "metrics_events" VALUES(18,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-03 20:01:28');
INSERT INTO "metrics_events" VALUES(19,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-03 20:01:28');
INSERT INTO "metrics_events" VALUES(20,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000098", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-03 23:01:37');
INSERT INTO "metrics_events" VALUES(21,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-03 23:01:38');
INSERT INTO "metrics_events" VALUES(22,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-03 23:01:38');
INSERT INTO "metrics_events" VALUES(23,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000a5", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 02:01:47');
INSERT INTO "metrics_events" VALUES(24,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 02:01:48');
INSERT INTO "metrics_events" VALUES(25,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 02:01:48');
INSERT INTO "metrics_events" VALUES(26,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000b2", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 05:01:57');
INSERT INTO "metrics_events" VALUES(27,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 05:01:58');
INSERT INTO "metrics_events" VALUES(28,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 05:01:58');
INSERT INTO "metrics_events" VALUES(29,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000bf", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 08:02:08');
INSERT INTO "metrics_events" VALUES(30,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 08:02:09');
INSERT INTO "metrics_events" VALUES(31,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 08:02:09');
INSERT INTO "metrics_events" VALUES(32,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000cc", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 11:02:19');
INSERT INTO "metrics_events" VALUES(33,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 11:02:20');
INSERT INTO "metrics_events" VALUES(34,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 11:02:20');
INSERT INTO "metrics_events" VALUES(35,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000d9", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 14:02:30');
INSERT INTO "metrics_events" VALUES(36,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 14:02:31');
INSERT INTO "metrics_events" VALUES(37,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 14:02:31');
INSERT INTO "metrics_events" VALUES(38,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000e6", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 17:02:40');
INSERT INTO "metrics_events" VALUES(39,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 17:02:41');
INSERT INTO "metrics_events" VALUES(40,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 17:02:41');
INSERT INTO "metrics_events" VALUES(41,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000000f3", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-04 20:02:50');
INSERT INTO "metrics_events" VALUES(42,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-04 20:02:51');
INSERT INTO "metrics_events" VALUES(43,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-04 20:02:51');
INSERT INTO "metrics_events" VALUES(44,'directive_restored','g_bakery',NULL,1.0,'{"directive_id": "c_00000000000000b2", "reason": "Cloth aprons came back.", "restored_by": "session:s-g_bakery", "retirement_id": "ret_0000000000000122"}','2026-11-05 00:03:19');
INSERT INTO "metrics_events" VALUES(45,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000134", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-05 00:03:26');
INSERT INTO "metrics_events" VALUES(46,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-05 00:03:27');
INSERT INTO "metrics_events" VALUES(47,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_bakery"}','2026-11-05 00:03:27');
INSERT INTO "metrics_events" VALUES(48,'rule_change','g_bakery','s-g_bakery',1.0,'{"contribution_id": null, "level": "own", "op": "retire", "requester": "g_bakery"}','2026-11-05 00:03:27');
INSERT INTO "metrics_events" VALUES(49,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000014f", "error_class": null, "input_tokens": 200, "judge_calls": 3, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "error", "tool_use"]}','2026-11-10 00:03:45');
INSERT INTO "metrics_events" VALUES(50,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-10 00:03:46');
INSERT INTO "metrics_events" VALUES(51,'attribution_reask_counts.reasks_fired','g_bakery','s-g_bakery',1.0,NULL,'2026-11-10 00:03:46');
INSERT INTO "metrics_events" VALUES(52,'context_size','g_bakery',NULL,1.0,'{"budget": 500, "over": false, "words": 6}','2026-11-10 00:03:46');
INSERT INTO "metrics_events" VALUES(53,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000158", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-10 02:03:52');
INSERT INTO "metrics_events" VALUES(54,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-10 02:03:53');
INSERT INTO "metrics_events" VALUES(55,'context_size','g_bakery',NULL,1.0,'{"budget": 500, "over": false, "words": 14}','2026-11-10 02:03:53');
INSERT INTO "metrics_events" VALUES(56,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000160", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-10 04:03:59');
INSERT INTO "metrics_events" VALUES(57,'attribution_reask_counts.accepts_checked','g_bakery','s-g_bakery',1.0,NULL,'2026-11-10 04:04:00');
INSERT INTO "metrics_events" VALUES(58,'context_size','g_bakery',NULL,1.0,'{"budget": 500, "over": false, "words": 19}','2026-11-10 04:04:00');
INSERT INTO "metrics_events" VALUES(59,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001a4", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-10 11:04:30');
INSERT INTO "metrics_events" VALUES(60,'attribution_reask_counts.accepts_checked','g_shop','s-g_shop',1.0,NULL,'2026-11-10 11:04:31');
INSERT INTO "metrics_events" VALUES(61,'rule_change','g_shop','s-g_shop',1.0,'{"contribution_id": null, "level": "own", "op": "append", "requester": "g_shop"}','2026-11-10 11:04:31');
INSERT INTO "metrics_events" VALUES(62,'context_size','g_shop',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-11-10 11:04:31');
INSERT INTO "metrics_events" VALUES(63,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001ab", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_context", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-10 14:04:36');
INSERT INTO "metrics_events" VALUES(64,'attribution_reask_counts.accepts_checked','g_shop','s-g_shop',1.0,NULL,'2026-11-10 14:04:37');
INSERT INTO "metrics_events" VALUES(65,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001b0", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_context", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-10 16:04:42');
INSERT INTO "metrics_events" VALUES(66,'attribution_reask_counts.accepts_checked','g_shop','s-g_shop',1.0,NULL,'2026-11-10 16:04:43');
INSERT INTO "metrics_events" VALUES(67,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001b9", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_context", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-10 18:04:49');
INSERT INTO "metrics_events" VALUES(68,'attribution_reask_counts.accepts_checked','g_shop','s-g_shop',1.0,NULL,'2026-11-10 18:04:50');
INSERT INTO "metrics_events" VALUES(69,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001c0", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "decline", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-10 20:04:54');
INSERT INTO "metrics_events" VALUES(70,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001c4", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_context", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-10 22:05:00');
INSERT INTO "metrics_events" VALUES(71,'attribution_reask_counts.accepts_checked','g_shop','s-g_shop',1.0,NULL,'2026-11-10 22:05:01');
INSERT INTO "metrics_events" VALUES(72,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001c9", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_context", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-11 00:05:06');
INSERT INTO "metrics_events" VALUES(73,'judgment_outcome','g_bakery',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001cc", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "decline", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-11 00:05:09');
INSERT INTO "metrics_events" VALUES(74,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001d2", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "accept_as_context", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-11 02:05:15');
INSERT INTO "metrics_events" VALUES(75,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001d8", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 04:05:22');
INSERT INTO "metrics_events" VALUES(76,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 04:05:23');
INSERT INTO "metrics_events" VALUES(77,'context_size','g_ovens',NULL,1.0,'{"budget": 500, "over": false, "words": 0}','2026-11-11 06:05:24');
INSERT INTO "metrics_events" VALUES(78,'rule_change','g_ovens',NULL,1.0,'{"approved_by": "operator", "contribution_id": "c_00000000000001d8", "level": "own", "op": "append", "requester": "g_ovens"}','2026-11-11 06:05:24');
INSERT INTO "metrics_events" VALUES(79,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001e0", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 06:05:30');
INSERT INTO "metrics_events" VALUES(80,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 06:05:31');
INSERT INTO "metrics_events" VALUES(81,'rule_change','g_ovens',NULL,1.0,'{"approved_by": "operator", "contribution_id": "c_00000000000001e0", "level": "own", "op": "append", "requester": "g_ovens"}','2026-11-11 08:05:32');
INSERT INTO "metrics_events" VALUES(82,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001e8", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 08:05:38');
INSERT INTO "metrics_events" VALUES(83,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 08:05:39');
INSERT INTO "metrics_events" VALUES(84,'rule_change','g_ovens',NULL,1.0,'{"approved_by": "operator", "contribution_id": "c_00000000000001e8", "level": "own", "op": "append", "requester": "g_ovens"}','2026-11-11 10:05:40');
INSERT INTO "metrics_events" VALUES(85,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001f0", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 10:05:46');
INSERT INTO "metrics_events" VALUES(86,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 10:05:47');
INSERT INTO "metrics_events" VALUES(87,'rule_change','g_ovens',NULL,1.0,'{"approved_by": "operator", "contribution_id": "c_00000000000001f0", "level": "own", "op": "append", "requester": "g_ovens"}','2026-11-11 12:05:48');
INSERT INTO "metrics_events" VALUES(88,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_00000000000001f8", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 12:05:54');
INSERT INTO "metrics_events" VALUES(89,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 12:05:55');
INSERT INTO "metrics_events" VALUES(90,'rule_change','g_ovens',NULL,1.0,'{"approved_by": "operator", "contribution_id": null, "level": "own", "op": "retire", "requester": "g_ovens"}','2026-11-11 14:05:57');
INSERT INTO "metrics_events" VALUES(91,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000207", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 15:06:03');
INSERT INTO "metrics_events" VALUES(92,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 15:06:04');
INSERT INTO "metrics_events" VALUES(93,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000020c", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 17:06:10');
INSERT INTO "metrics_events" VALUES(94,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 17:06:11');
INSERT INTO "metrics_events" VALUES(95,'judgment_outcome','g_ovens',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000211", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_directive", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 19:06:17');
INSERT INTO "metrics_events" VALUES(96,'attribution_reask_counts.accepts_checked','g_ovens','s-g_ovens',1.0,NULL,'2026-11-11 19:06:18');
INSERT INTO "metrics_events" VALUES(97,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000216", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "decline", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-11 21:06:22');
INSERT INTO "metrics_events" VALUES(98,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000021a", "error_class": null, "input_tokens": 100, "judge_calls": 1, "outcome": "decline", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-11 22:06:27');
INSERT INTO "metrics_events" VALUES(99,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000021e", "error_class": "RuntimeError", "input_tokens": 0, "judge_calls": 1, "outcome": "failed", "output_tokens": 0, "stop_reasons": ["error"]}','2026-11-11 22:06:32');
INSERT INTO "metrics_events" VALUES(100,'judgment_outcome','g_shop',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000222", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 23:06:40');
INSERT INTO "metrics_events" VALUES(101,'attribution_reask_counts.accepts_checked','g_shop','s-g_shop',1.0,NULL,'2026-11-11 23:06:41');
INSERT INTO "metrics_events" VALUES(102,'judge_proposal','g_shop','s-g_shop',1.0,'{"contribution_id": "c_0000000000000222", "directive_id": "c_00000000000001a4"}','2026-11-11 23:06:41');
INSERT INTO "metrics_events" VALUES(103,'context_size','g_shop',NULL,1.0,'{"budget": 500, "over": false, "words": 5}','2026-11-11 23:06:41');
INSERT INTO "metrics_events" VALUES(104,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000022b", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-11 23:06:47');
INSERT INTO "metrics_events" VALUES(105,'attribution_reask_counts.accepts_checked','g_recipes','s-g_recipes',1.0,NULL,'2026-11-11 23:06:48');
INSERT INTO "metrics_events" VALUES(106,'context_size','g_recipes',NULL,1.0,'{"budget": 500, "over": false, "words": 41}','2026-11-11 23:06:48');
INSERT INTO "metrics_events" VALUES(107,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000233", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-12 01:06:54');
INSERT INTO "metrics_events" VALUES(108,'attribution_reask_counts.accepts_checked','g_recipes','s-g_recipes',1.0,NULL,'2026-11-12 01:06:55');
INSERT INTO "metrics_events" VALUES(109,'context_size','g_recipes',NULL,1.0,'{"budget": 500, "over": false, "words": 82}','2026-11-12 01:06:55');
INSERT INTO "metrics_events" VALUES(110,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000023b", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-12 03:07:01');
INSERT INTO "metrics_events" VALUES(111,'attribution_reask_counts.accepts_checked','g_recipes','s-g_recipes',1.0,NULL,'2026-11-12 03:07:02');
INSERT INTO "metrics_events" VALUES(112,'context_size','g_recipes',NULL,1.0,'{"budget": 500, "over": false, "words": 123}','2026-11-12 03:07:02');
INSERT INTO "metrics_events" VALUES(113,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000243", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-12 05:07:08');
INSERT INTO "metrics_events" VALUES(114,'attribution_reask_counts.accepts_checked','g_recipes','s-g_recipes',1.0,NULL,'2026-11-12 05:07:09');
INSERT INTO "metrics_events" VALUES(115,'context_size','g_recipes',NULL,1.0,'{"budget": 500, "over": false, "words": 164}','2026-11-12 05:07:09');
INSERT INTO "metrics_events" VALUES(116,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_000000000000024b", "error_class": null, "input_tokens": 200, "judge_calls": 2, "outcome": "accept_as_context", "output_tokens": 40, "stop_reasons": ["tool_use", "tool_use"]}','2026-11-12 07:07:15');
INSERT INTO "metrics_events" VALUES(117,'attribution_reask_counts.accepts_checked','g_recipes','s-g_recipes',1.0,NULL,'2026-11-12 07:07:16');
INSERT INTO "metrics_events" VALUES(118,'context_size','g_recipes',NULL,1.0,'{"budget": 500, "over": false, "words": 205}','2026-11-12 07:07:16');
INSERT INTO "metrics_events" VALUES(119,'context_size','g_recipes',NULL,1.0,'{"budget": 150, "over": false, "words": 108}','2026-11-12 09:07:20');
INSERT INTO "metrics_events" VALUES(120,'context_shrink','g_recipes',NULL,1.0,'{"drastic": false, "dropped_note_ids": ["c_000000000000024b", "c_000000000000022b", "c_0000000000000233", "c_000000000000023b", "c_0000000000000243"], "new_words": 108, "old_words": 205, "partial": false, "ratio": 0.527, "source": "condense"}','2026-11-12 09:07:20');
INSERT INTO "metrics_events" VALUES(121,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000253", "error_class": null, "input_tokens": 300, "judge_calls": 3, "outcome": "accept_as_context", "output_tokens": 60, "stop_reasons": ["tool_use", "tool_use", "tool_use"]}','2026-11-12 09:07:24');
INSERT INTO "metrics_events" VALUES(122,'attribution_reask_counts.accepts_checked','g_recipes','s-g_recipes',1.0,NULL,'2026-11-12 09:07:25');
INSERT INTO "metrics_events" VALUES(123,'context_size','g_recipes',NULL,1.0,'{"budget": 150, "over": false, "words": 112}','2026-11-12 09:07:25');
INSERT INTO "metrics_events" VALUES(124,'context_loss_hold','g_recipes',NULL,1.0,'{"contribution_ids": ["c_0000000000000263"], "lost_ids": [], "new_words": 3, "old_words": 112, "rule": "A", "source": "condense"}','2026-11-12 09:07:29');
INSERT INTO "metrics_events" VALUES(125,'condense_failed','g_recipes',NULL,1.0,'{"budget": 80, "cause": "ContextLossHold", "contribution_ids": ["c_0000000000000263"], "message": "the condensed context: 112 words became 3 (rule A); it was not written", "old_words": 112}','2026-11-12 09:07:29');
INSERT INTO "metrics_events" VALUES(126,'judgment_outcome','g_recipes',NULL,1.0,'{"batch_size": 1, "contribution_id": "c_0000000000000263", "error_class": "CondenseFailed", "input_tokens": 100, "judge_calls": 1, "outcome": "failed", "output_tokens": 20, "stop_reasons": ["tool_use"]}','2026-11-12 09:07:29');
INSERT INTO "metrics_events" VALUES(127,'pending_shown','g_shop','s-one',1.0,'{"item_id": "pn_000000000000021d", "item_kind": "declined"}','2026-11-12 09:07:33');
INSERT INTO "metrics_events" VALUES(128,'pending_shown','g_shop','s-one',1.0,'{"item_id": "pn_0000000000000219", "item_kind": "declined"}','2026-11-12 09:07:33');
INSERT INTO "metrics_events" VALUES(129,'pending_shown','g_shop','s-one',1.0,'{"item_id": "pn_00000000000001cf", "item_kind": "declined"}','2026-11-12 09:07:33');
INSERT INTO "metrics_events" VALUES(130,'pending_shown','g_shop','s-one',1.0,'{"item_id": "pn_00000000000001c3", "item_kind": "declined"}','2026-11-12 09:07:33');
INSERT INTO "metrics_events" VALUES(131,'pending_shown','g_shop','s-one',1.0,'{"item_id": "rc_0000000000000225", "item_kind": "retire_proposal"}','2026-11-12 09:07:33');
INSERT INTO "metrics_events" VALUES(132,'pending_shown','g_ovens','s-one',1.0,'{"item_id": "held_c_0000000000000207", "item_kind": "held_review"}','2026-11-12 09:07:34');
INSERT INTO "metrics_events" VALUES(133,'pending_shown','g_ovens','s-one',1.0,'{"item_id": "held_c_000000000000020c", "item_kind": "held_review"}','2026-11-12 09:07:34');
INSERT INTO "metrics_events" VALUES(134,'pending_shown','g_ovens','s-one',1.0,'{"item_id": "held_c_0000000000000211", "item_kind": "held_review"}','2026-11-12 09:07:34');
INSERT INTO "metrics_events" VALUES(135,'pending_shown','g_recipes','s-one',1.0,'{"item_id": "mh_g_recipes_44", "item_kind": "memory_health"}','2026-11-12 09:07:35');
CREATE TABLE metrics_purge_state (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    last_purge_at TEXT NOT NULL
);
INSERT INTO "metrics_purge_state" VALUES(1,'2026-11-12 09:07:20');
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
INSERT INTO "operator_act_forgetting" VALUES('op_0000000000000044',NULL,'currency','The old mixer was sold.','act','operator');
INSERT INTO "operator_act_forgetting" VALUES('op_000000000000004e','{"kind":"date","until":"2026-12-05","condition":null}',NULL,NULL,NULL,NULL);
INSERT INTO "operator_act_forgetting" VALUES('op_0000000000000058','{"kind":"date","until":"2999-12-31","condition":null}',NULL,NULL,NULL,NULL);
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
INSERT INTO "operator_acts" VALUES('op_0000000000000016','publish','g_company','directive','Customer names stay inside the company.','privacy',NULL,NULL,'2026-11-02 14:00:17');
INSERT INTO "operator_acts" VALUES('op_0000000000000022','publish','g_company','directive','Deliveries leave before noon.','deliveries',NULL,NULL,'2026-11-02 14:00:22');
INSERT INTO "operator_acts" VALUES('op_000000000000002e','supersede','g_company','directive','Deliveries leave before ten.','deliveries','op_0000000000000022',NULL,'2026-11-02 14:00:27');
INSERT INTO "operator_acts" VALUES('op_000000000000003a','publish','g_bakery','directive','The old mixer stays off.','mixer',NULL,NULL,'2026-11-02 14:00:32');
INSERT INTO "operator_acts" VALUES('op_0000000000000044','retire','g_bakery',NULL,NULL,NULL,NULL,'op_000000000000003a','2026-11-02 14:00:36');
INSERT INTO "operator_acts" VALUES('op_000000000000004e','publish','g_bakery','directive','Gift boxes are packed twice.','gifts',NULL,NULL,'2026-11-02 14:00:41');
INSERT INTO "operator_acts" VALUES('op_0000000000000058','publish','g_bakery','directive','Visitors sign the guest book.','visitors',NULL,NULL,'2026-11-02 14:00:46');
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
INSERT INTO "operator_evidence" VALUES('oev_00000000000001d5','op_000000000000002e','c_00000000000001d2','g_shop',NULL,'s-g_shop','2026-11-02T09:00:00+00:00','evidence from g_shop: following op_000000000000002e went wrong: Left before ten and the customer was closed.','2026-11-11 02:05:16',NULL);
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
INSERT INTO "pending_notices" VALUES('pn_00000000000001c3','g_shop','declined','c_00000000000001c0','j_00000000000001c2','Scripted verdict.','2026-11-10 20:04:55','open',NULL,NULL);
INSERT INTO "pending_notices" VALUES('pn_00000000000001cf','g_shop','declined','c_00000000000001cc','j_00000000000001ce','Scripted verdict.','2026-11-11 00:05:10','open',NULL,NULL);
INSERT INTO "pending_notices" VALUES('pn_0000000000000219','g_shop','declined','c_0000000000000216','j_0000000000000218','Scripted verdict.','2026-11-11 21:06:23','open',NULL,NULL);
INSERT INTO "pending_notices" VALUES('pn_000000000000021d','g_shop','declined','c_000000000000021a','j_000000000000021c','Scripted verdict.','2026-11-11 22:06:28','open',NULL,NULL);
CREATE TABLE pending_shown (
    item_id    TEXT NOT NULL,
    session_id TEXT NOT NULL,
    scope_id   TEXT NOT NULL,
    shown_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (item_id, session_id)
);
INSERT INTO "pending_shown" VALUES('pn_000000000000021d','s-one','g_shop','2026-11-12 09:07:33');
INSERT INTO "pending_shown" VALUES('pn_0000000000000219','s-one','g_shop','2026-11-12 09:07:33');
INSERT INTO "pending_shown" VALUES('pn_00000000000001cf','s-one','g_shop','2026-11-12 09:07:33');
INSERT INTO "pending_shown" VALUES('pn_00000000000001c3','s-one','g_shop','2026-11-12 09:07:33');
INSERT INTO "pending_shown" VALUES('rc_0000000000000225','s-one','g_shop','2026-11-12 09:07:33');
INSERT INTO "pending_shown" VALUES('held_c_0000000000000207','s-one','g_ovens','2026-11-12 09:07:34');
INSERT INTO "pending_shown" VALUES('held_c_000000000000020c','s-one','g_ovens','2026-11-12 09:07:34');
INSERT INTO "pending_shown" VALUES('held_c_0000000000000211','s-one','g_ovens','2026-11-12 09:07:34');
INSERT INTO "pending_shown" VALUES('mh_g_recipes_44','s-one','g_recipes','2026-11-12 09:07:35');
INSERT INTO "pending_shown" VALUES('pn_000000000000021d','s-two','g_shop','2026-11-12 09:07:38');
INSERT INTO "pending_shown" VALUES('pn_0000000000000219','s-two','g_shop','2026-11-12 09:07:38');
INSERT INTO "pending_shown" VALUES('pn_00000000000001cf','s-two','g_shop','2026-11-12 09:07:38');
INSERT INTO "pending_shown" VALUES('pn_00000000000001c3','s-two','g_shop','2026-11-12 09:07:38');
INSERT INTO "pending_shown" VALUES('rc_0000000000000225','s-two','g_shop','2026-11-12 09:07:38');
INSERT INTO "pending_shown" VALUES('held_c_0000000000000207','s-two','g_ovens','2026-11-12 09:07:39');
INSERT INTO "pending_shown" VALUES('held_c_000000000000020c','s-two','g_ovens','2026-11-12 09:07:39');
INSERT INTO "pending_shown" VALUES('held_c_0000000000000211','s-two','g_ovens','2026-11-12 09:07:39');
INSERT INTO "pending_shown" VALUES('mh_g_recipes_44','s-two','g_recipes','2026-11-12 09:07:40');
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
INSERT INTO "publication_acts" VALUES('pub_0000000000000168','g_bakery','publish','directive','Flour is stored in sealed bins.',NULL,'["directive:c_0000000000000062"]',NULL,NULL,NULL,0,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 06:04:00',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_0000000000000172','g_bakery','publish','context','The bakery opens at six.',NULL,'["subject:opening"]',NULL,NULL,NULL,0,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 07:04:04',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_000000000000017f','g_bakery','publish','context','The bakery sells rye bread.',NULL,'["subject:rye"]',NULL,NULL,NULL,0,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 08:04:09',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_000000000000018c','g_bakery','withdraw',NULL,NULL,NULL,NULL,'pub_000000000000017f',NULL,NULL,0,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 09:04:14',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_0000000000000198','g_bakery','publish','context','The bakery is the best one.',NULL,'["subject:fame"]',NULL,NULL,NULL,0,NULL,'g_bakery',NULL,'s-g_bakery','2026-11-02T09:00:00+00:00','2026-11-10 09:04:20',NULL,NULL,NULL);
INSERT INTO "publication_acts" VALUES('pub_000000000000019b','g_ovens','publish','context','The east oven is free after noon.',NULL,'["subject:ovens"]',NULL,NULL,NULL,0,NULL,'g_ovens',NULL,'s-g_ovens','2026-11-02T09:00:00+00:00','2026-11-10 10:04:21',NULL,NULL,NULL);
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
INSERT INTO "publication_judgments" VALUES('pubj_000000000000016a','pub_0000000000000168','accept','scope-manager','Scripted verdict.','2026-11-10 06:04:01');
INSERT INTO "publication_judgments" VALUES('pubj_0000000000000176','pub_0000000000000172','accept','scope-manager','Scripted verdict.','2026-11-10 07:04:06');
INSERT INTO "publication_judgments" VALUES('pubj_0000000000000183','pub_000000000000017f','accept','scope-manager','Scripted verdict.','2026-11-10 08:04:11');
INSERT INTO "publication_judgments" VALUES('pubj_000000000000018e','pub_000000000000018c','accept','scope-manager','Rye is gone.','2026-11-10 09:04:15');
INSERT INTO "publication_judgments" VALUES('pubj_000000000000019a','pub_0000000000000198','decline','scope-manager','Scripted verdict.','2026-11-10 09:04:21');
INSERT INTO "publication_judgments" VALUES('pubj_000000000000019f','pub_000000000000019b','accept','scope-manager','Scripted verdict.','2026-11-10 10:04:23');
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
INSERT INTO "relation_calls" VALUES('rc_0000000000000012','c_000000000000000e',NULL,'context','unrelated','c_0000000000000001','g_company (this scope)',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-02 12:00:17');
INSERT INTO "relation_calls" VALUES('rc_0000000000000066','c_0000000000000062',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-03 14:00:57');
INSERT INTO "relation_calls" VALUES('rc_0000000000000073','c_000000000000006f',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-03 17:01:07');
INSERT INTO "relation_calls" VALUES('rc_0000000000000080','c_000000000000007c',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-03 20:01:17');
INSERT INTO "relation_calls" VALUES('rc_000000000000008f','c_000000000000008b',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-03 20:01:28');
INSERT INTO "relation_calls" VALUES('rc_000000000000009c','c_0000000000000098',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-03 23:01:38');
INSERT INTO "relation_calls" VALUES('rc_00000000000000a9','c_00000000000000a5',NULL,'directive','unrelated','op_0000000000000016','operator, g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 02:01:48');
INSERT INTO "relation_calls" VALUES('rc_00000000000000b6','c_00000000000000b2',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 05:01:58');
INSERT INTO "relation_calls" VALUES('rc_00000000000000c3','c_00000000000000bf',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 08:02:09');
INSERT INTO "relation_calls" VALUES('rc_00000000000000d0','c_00000000000000cc',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 11:02:20');
INSERT INTO "relation_calls" VALUES('rc_00000000000000dd','c_00000000000000d9',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 14:02:31');
INSERT INTO "relation_calls" VALUES('rc_00000000000000ea','c_00000000000000e6',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 17:02:41');
INSERT INTO "relation_calls" VALUES('rc_00000000000000f7','c_00000000000000f3',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-04 20:02:51');
INSERT INTO "relation_calls" VALUES('rc_0000000000000138','c_0000000000000134',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-05 00:03:27');
INSERT INTO "relation_calls" VALUES('rc_0000000000000154','c_000000000000014f',NULL,'context','unrelated','c_0000000000000062','g_bakery (this scope)',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-10 00:03:46');
INSERT INTO "relation_calls" VALUES('rc_000000000000015c','c_0000000000000158',NULL,'context','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-10 02:03:53');
INSERT INTO "relation_calls" VALUES('rc_0000000000000164','c_0000000000000160',NULL,'context','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-10 04:04:00');
INSERT INTO "relation_calls" VALUES('rc_0000000000000177',NULL,'pub_0000000000000172','context','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-10 07:04:06');
INSERT INTO "relation_calls" VALUES('rc_0000000000000184',NULL,'pub_000000000000017f','context','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-10 08:04:11');
INSERT INTO "relation_calls" VALUES('rc_00000000000001a0',NULL,'pub_000000000000019b','context','unrelated','c_000000000000007c','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-10 10:04:23');
INSERT INTO "relation_calls" VALUES('rc_00000000000001a8','c_00000000000001a4',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-10 11:04:31');
INSERT INTO "relation_calls" VALUES('rc_00000000000001dc','c_00000000000001d8',NULL,'directive','unrelated','c_00000000000000bf','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 04:05:23');
INSERT INTO "relation_calls" VALUES('rc_00000000000001e4','c_00000000000001e0',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 06:05:31');
INSERT INTO "relation_calls" VALUES('rc_00000000000001ec','c_00000000000001e8',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 08:05:39');
INSERT INTO "relation_calls" VALUES('rc_00000000000001f4','c_00000000000001f0',NULL,'directive','unrelated','c_00000000000000cc','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 10:05:47');
INSERT INTO "relation_calls" VALUES('rc_00000000000001fc','c_00000000000001f8',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 12:05:55');
INSERT INTO "relation_calls" VALUES('rc_000000000000020b','c_0000000000000207',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 15:06:04');
INSERT INTO "relation_calls" VALUES('rc_0000000000000210','c_000000000000020c',NULL,'directive','unrelated','c_000000000000007c','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 17:06:11');
INSERT INTO "relation_calls" VALUES('rc_0000000000000215','c_0000000000000211',NULL,'directive','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no relaxation marker on an inherited subject',NULL,'2026-11-11 19:06:18');
INSERT INTO "relation_calls" VALUES('rc_0000000000000227','c_0000000000000222',NULL,'context','unrelated','c_00000000000001a4','g_shop (this scope)',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-11 23:06:41');
INSERT INTO "relation_calls" VALUES('rc_000000000000022f','c_000000000000022b',NULL,'context','unrelated','c_0000000000000134','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-11 23:06:48');
INSERT INTO "relation_calls" VALUES('rc_0000000000000237','c_0000000000000233',NULL,'context','unrelated','c_0000000000000134','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-12 01:06:55');
INSERT INTO "relation_calls" VALUES('rc_000000000000023f','c_000000000000023b',NULL,'context','unrelated','c_0000000000000134','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-12 03:07:02');
INSERT INTO "relation_calls" VALUES('rc_0000000000000247','c_0000000000000243',NULL,'context','unrelated','c_0000000000000134','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-12 05:07:09');
INSERT INTO "relation_calls" VALUES('rc_000000000000024f','c_000000000000024b',NULL,'context','unrelated','c_0000000000000134','g_bakery',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-12 07:07:16');
INSERT INTO "relation_calls" VALUES('rc_000000000000025f','c_0000000000000253',NULL,'context','unrelated','c_0000000000000001','g_company',NULL,NULL,NULL,'admit',1,'answered unrelated; no covered exception',NULL,'2026-11-12 09:07:25');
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
INSERT INTO "retirement_candidates" VALUES('rc_0000000000000225','c_00000000000001a4','g_shop','judge_proposal','["c_0000000000000222"]','2026-11-11 23:06:41','open',NULL,'The till now counts itself');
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
INSERT INTO "retirement_requests" VALUES('rr_00000000000001fe','g_ovens','c_00000000000001f0','currency','The logs moved to a screen.','s-g_ovens','2026-11-11 14:05:55','approved',NULL);
INSERT INTO "retirement_requests" VALUES('rr_0000000000000205','g_ovens','c_00000000000001e8','currency','The spare oven was sold.','s-g_ovens','2026-11-11 14:05:57','held',NULL);
INSERT INTO "retirement_requests" VALUES('rr_0000000000000206','g_ovens','c_00000000000001d8','currency','The doors close by themselves.','s-g_ovens','2026-11-11 15:05:57','held',NULL);
CREATE TABLE retirements (
    id           TEXT PRIMARY KEY,
    scope_id     TEXT NOT NULL,
    directive_id TEXT NOT NULL,
    retired_by   TEXT NOT NULL,
    reason       TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
, changed_circumstance TEXT, kind TEXT CHECK (kind IN ('currency', 'correction')), notice TEXT, actor_session_id TEXT, cause TEXT
    CHECK (cause IN ('act', 'date_lapse', 'condition_judged')), end_condition TEXT, evidence_contribution_id TEXT REFERENCES contributions(id), intent_id TEXT, directive_json TEXT, restored_at TEXT, restored_by TEXT);
INSERT INTO "retirements" VALUES('ret_0000000000000102','g_bakery','c_000000000000008b','scope-session','Rye moved to another supplier.','2026-11-04 23:02:55',NULL,'currency','Rye moved to another supplier.','s-g_bakery','act',NULL,NULL,'ai_0000000000000101','{"id":"c_000000000000008b","content":"Rye bread is baked on Mondays.","subject":null,"source_scope_id":"g_bakery","source_skill":null,"created_at":"2026-11-03 20:01:21","adopted_from":null,"end_condition":null,"set_by":null}',NULL,NULL);
INSERT INTO "retirements" VALUES('ret_000000000000010d','g_bakery','c_0000000000000098','scope-session','Salt was always weighed on scales.','2026-11-04 23:03:00',NULL,'correction','Salt was always weighed on scales.','s-g_bakery','act',NULL,NULL,'ai_000000000000010c','{"id":"c_0000000000000098","content":"Salt is weighed in spoons.","subject":null,"source_scope_id":"g_bakery","source_skill":null,"created_at":"2026-11-03 23:01:31","adopted_from":null,"end_condition":null,"set_by":null}',NULL,NULL);
INSERT INTO "retirements" VALUES('ret_0000000000000116','g_bakery','c_00000000000000a5','operator','The back door was bricked up.','2026-11-04 23:03:04',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'{"id":"c_00000000000000a5","content":"The back door stays locked.","subject":null,"source_scope_id":"g_bakery","source_skill":null,"created_at":"2026-11-04 02:01:41","adopted_from":null,"end_condition":null,"set_by":null}',NULL,NULL);
INSERT INTO "retirements" VALUES('ret_0000000000000122','g_bakery','c_00000000000000b2','scope-session','Aprons are thrown away now.','2026-11-04 23:03:10',NULL,'currency','Aprons are thrown away now.','s-g_bakery','act',NULL,NULL,'ai_0000000000000121','{"id":"c_00000000000000b2","content":"Aprons are changed at lunch.","subject":null,"source_scope_id":"g_bakery","source_skill":null,"created_at":"2026-11-04 05:01:51","adopted_from":null,"end_condition":null,"set_by":null}','2026-11-05 00:03:15','session:s-g_bakery');
INSERT INTO "retirements" VALUES('ret_000000000000013b','g_bakery','c_00000000000000f3','scope-manager','Scripted verdict.','2026-11-05 00:03:27','end condition judged met: "the cold room is repaired" / the repair bill of the cold room is paid','currency','end condition judged met: "the cold room is repaired" / the repair bill of the cold room is paid','s-g_bakery','condition_judged','{"kind":"judged","until":null,"condition":"the cold room is repaired"}','c_0000000000000134','ai_000000000000013a','{"id":"c_00000000000000f3","content":"Dough rests in the cellar.","subject":null,"source_scope_id":"g_bakery","source_skill":null,"created_at":"2026-11-04 20:02:44","adopted_from":null,"end_condition":{"kind":"judged","until":null,"condition":"the cold room is repaired"},"set_by":"c_00000000000000f3"}',NULL,NULL);
INSERT INTO "retirements" VALUES('ret_0000000000000146','g_bakery','c_00000000000000d9','engine:date-lapse','end condition set by c_00000000000000d9 (s-g_bakery): bound until 2026-11-08.','2026-11-10 00:03:34',NULL,'currency','end condition set by c_00000000000000d9 (s-g_bakery): bound until 2026-11-08.','engine','date_lapse','{"kind":"date","until":"2026-11-08","condition":null}',NULL,'ai_0000000000000145','{"id":"c_00000000000000d9","content":"Pumpkin pies go in the window.","subject":null,"source_scope_id":"g_bakery","source_skill":null,"created_at":"2026-11-04 14:02:24","adopted_from":null,"end_condition":{"kind":"date","until":"2026-11-08","condition":null},"set_by":"c_00000000000000d9"}',NULL,NULL);
INSERT INTO "retirements" VALUES('ret_0000000000000201','g_ovens','c_00000000000001f0','scope-session','The logs moved to a screen.','2026-11-11 14:05:56',NULL,'currency','The logs moved to a screen.','s-g_ovens','act',NULL,NULL,'ai_0000000000000200','{"id":"c_00000000000001f0","content":"Oven logs are kept on paper.","subject":null,"source_scope_id":"g_ovens","source_skill":null,"created_at":"2026-11-11 10:05:40","adopted_from":null,"end_condition":null,"set_by":null}',NULL,NULL);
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
INSERT INTO "review_acts" VALUES('ra_00000000000001df','c_00000000000001d8','g_ovens','approve','operator',NULL,'c_00000000000001d8','2026-11-11 06:05:24');
INSERT INTO "review_acts" VALUES('ra_00000000000001e7','c_00000000000001e0','g_ovens','approve','operator',NULL,'c_00000000000001e0','2026-11-11 08:05:32');
INSERT INTO "review_acts" VALUES('ra_00000000000001ef','c_00000000000001e8','g_ovens','approve','operator',NULL,'c_00000000000001e8','2026-11-11 10:05:40');
INSERT INTO "review_acts" VALUES('ra_00000000000001f7','c_00000000000001f0','g_ovens','approve','operator',NULL,'c_00000000000001f0','2026-11-11 12:05:48');
INSERT INTO "review_acts" VALUES('ra_00000000000001fd','c_00000000000001f8','g_ovens','reject','operator','Colour is not a rule.',NULL,'2026-11-11 14:05:55');
INSERT INTO "review_acts" VALUES('ra_0000000000000204','rr_00000000000001fe','g_ovens','approve','operator',NULL,'c_00000000000001f0','2026-11-11 14:05:57');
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
COMMIT;
