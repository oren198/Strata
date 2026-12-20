"""1.24.1 S1: the aged store. A store, a fleet and summaries that look like six months of real use,
built from rows, never judged. Every operator-facing check runs against it
(``tests/test_1241_aged_store.py``). Ages are fixed OFFSETS from ``anchor`` (default PINNED,
2026-12-20 12:00 UTC), so the expected numbers do not depend on the date: a CLI check builds it with
``anchor=datetime.now(UTC)``.

Scopes in fleet.yaml: g_live (real work, a failed row, directives), g_quiet (quiet 120 days, only
processed manager-refresh rows), g_idle (an idle refresh queue), g_full (a summary near the
2000-word budget). ``g_gone`` has rows but is NOT in fleet.yaml.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from strata.fleet_config import FleetConfig
from strata.metrics import MetricEvent
from strata.migrator import run_migrations
from strata.record_store import RecordStore
from strata.summary_store import Directive, ScopeSummary, SummaryStore
from tests.lost_directive_world import contributor

PINNED = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
STAMP = "%Y-%m-%d %H:%M:%S"
REFRESH = "manager-refresh"
ENGINE_NOTE = "change-emission-failed"
WORD_BUDGET = 2000
FULL_SUMMARY_WORDS = 1950
#: What the 5 identical rows of g_live say (the 43-gRPC shape, scaled down).
DUPLICATE_TEXT = "Every service call goes through the shared gRPC client."
DISTINCT_LOST = (
    "Releases are cut on Thursdays only.",
    "Secrets are never written to the repo.",
    "Migrations ship in their own pull request.",
)
DUPLICATES = 5


@dataclass
class AgedStore:
    root: Path
    anchor: datetime
    fleet: FleetConfig
    store: RecordStore
    summaries: SummaryStore
    db: str
    ids: dict[str, Any] = field(default_factory=dict)

    @property
    def fleet_path(self) -> Path:
        return self.root / "fleet.yaml"

    def env(self, monkeypatch: Any) -> None:  # noqa: ANN401
        """Point the engine's storage at this store (the CLI checks), from a cwd with no config."""
        from strata.settings import get_settings  # noqa: PLC0415

        monkeypatch.chdir(self.root)
        monkeypatch.setenv("STRATA_FLEET_CONFIG", str(self.fleet_path))
        monkeypatch.setenv("STRATA_DB_PATH", self.db)
        monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(self.root / "summaries"))
        get_settings.cache_clear()

    def close(self) -> None:
        from strata.settings import get_settings  # noqa: PLC0415

        get_settings.cache_clear()  # nothing of this store's env leaks into the next test
        self.store.close()


def words(text: str) -> int:
    return len(text.split())


class _Builder:
    def __init__(self, root: Path, anchor: datetime) -> None:
        self.root, self.anchor = root, anchor
        root.mkdir(parents=True, exist_ok=True)
        fleet = {
            "strata": [
                {"id": "L0", "name": "executive", "ordinal": 0},
                {"id": "L1", "name": "team", "ordinal": 1},
            ],
            "scopes": [
                {"id": "g_live", "name": "Live", "stratum_id": "L0"},
                {"id": "g_quiet", "name": "Quiet", "stratum_id": "L1"},
                {"id": "g_idle", "name": "Idle", "stratum_id": "L1"},
                {"id": "g_full", "name": "Full", "stratum_id": "L1"},
            ],
            "edges": [
                {"from": "g_quiet", "to": "g_live"},
                {"from": "g_idle", "to": "g_live"},
                {"from": "g_full", "to": "g_live"},
            ],
        }
        (root / "fleet.yaml").write_text(yaml.dump(fleet), encoding="utf-8")
        self.fleet = FleetConfig.load(root / "fleet.yaml")
        self.db = str(root / "strata.db")
        run_migrations(self.db)
        self.rs = RecordStore(self.db)
        self.summaries = SummaryStore(str(root / "summaries"))
        self.conn = self.rs._conn  # noqa: SLF001
        self.ids: dict[str, Any] = {}

    def at(self, **age: float) -> str:
        return (self.anchor - timedelta(**age)).strftime(STAMP)

    # -- rows ---------------------------------------------------------------------------------
    def contribution(
        self, scope: str, content: str, stamp: str, *, subject: str | None = None,
        kind: str = "context", supersedes: str | None = None,
    ) -> str:  # fmt: skip
        c = self.rs.append_contribution(
            scope_id=scope, content=content, proposed_classification=kind,  # type: ignore[arg-type]
            subject=subject, supersedes=supersedes, contributor=contributor(scope),
        )  # fmt: skip
        with self.conn:
            self.conn.execute("UPDATE contributions SET created_at = ? WHERE id = ?", (stamp, c.id))
        return c.id

    def verdict(self, cid: str, stamp: str, decision: str = "accept_as_context") -> None:
        self.rs.record_judgment(contribution_id=cid, decision=decision, judged_by="scope-manager")  # type: ignore[arg-type]
        with self.conn:
            self.conn.execute("UPDATE judgments SET created_at = ? WHERE contribution_id = ?",
                              (stamp, cid))  # fmt: skip

    def attempt(self, cid: str, stamp: str, error_class: str) -> None:
        self.rs.record_judgment_attempt(
            contribution_id=cid, error_class=error_class, message="m", outcome="judge_failed"
        )
        with self.conn:
            self.conn.execute(
                "UPDATE judgment_attempts SET attempted_at = ? "
                "WHERE rowid = (SELECT MAX(rowid) FROM judgment_attempts)",
                (stamp,),
            )

    def refresh(self, scope: str, stamp: str, *, processed: bool, self_notice: bool) -> str:
        cid = self.contribution(scope, "an input changed", stamp, subject=REFRESH)
        self.rs.append_change_event(
            change_id=f"chg_{cid}", contribution_id=cid, scope_id=scope, item_id=f"c_item_{cid}",
            kind="directive_appended", source_scope_id="g_live",
        )  # fmt: skip
        with self.conn:
            self.conn.execute(
                "UPDATE change_events SET created_at = ?, self_notice = ?, processed_at = ? "
                "WHERE contribution_id = ?",
                (stamp, int(self_notice), stamp if processed else None, cid),
            )
        return cid

    def metric(self, kind: str, scope: str, stamp: str, detail: dict[str, Any]) -> None:
        self.rs.record_metric_events(
            [MetricEvent(kind, scope_id=scope, detail=detail)], retention_days=3650
        )
        with self.conn:
            self.conn.execute(
                "UPDATE metrics_events SET at = ? WHERE id = (SELECT MAX(id) FROM metrics_events)",
                (stamp,),
            )

    def usage(self, scope: str, cid: str | None, stamp: str, out: int, kind: str = "judge") -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, contribution_id, "
                "model, provider, latency_ms, input_tokens, output_tokens) "
                "VALUES (?, ?, ?, ?, ?, 'm', 'p', ?, 3000, ?)",
                (f"ju_{self.conn.total_changes}_{out}", stamp, scope, kind, cid, out // 2, out),
            )

    def outcome(self, scope: str, cid: str, stamp: str, outcome: str, error: str | None) -> None:
        self.metric(
            "judgment_outcome", scope, stamp,
            {"contribution_id": cid, "outcome": outcome, "error_class": error, "judge_calls": 1,
             "input_tokens": 3000, "output_tokens": 800, "stop_reasons": ["tool_use"],
             "batch_size": 1},
        )  # fmt: skip


def _directive(cid: str, text: str, scope: str, stamp: str) -> Directive:
    return Directive(id=cid, content=text, subject=None, source_scope_id=scope, created_at=stamp)


def _write_summary(b: _Builder, scope: str, directives: list[Directive], context: str) -> None:
    b.summaries.write(
        scope,
        ScopeSummary(
            scope_id=scope, directives=directives, context=context,
            updated_at=b.at(days=1).replace(" ", "T") + "+00:00",
        ),
    )  # fmt: skip


def build_aged_store(root: Path, *, anchor: datetime = PINNED) -> AgedStore:  # noqa: PLR0915
    b = _Builder(root, anchor)
    ids = b.ids

    # -- g_live: six months of real work, a judge queue, directives -----------------------------
    for n in range(12):  # verdicts spread over 6 months; the last one 10 days ago
        stamp = b.at(days=10 + n * 15)
        cid = b.contribution("g_live", f"Status note {n}: the build is stable.", stamp)
        b.verdict(cid, stamp)
        b.outcome("g_live", cid, stamp, "accept_as_context", None)
        b.usage("g_live", cid, stamp, 800)
    ids["new"] = b.contribution("g_live", "A fresh note, just recorded.", b.at(hours=2))
    ids["old"] = b.contribution("g_live", "A long note the judge cut off twice.", b.at(days=3))
    ids["never"] = b.contribution("g_live", "A note nobody ever judged.", b.at(days=150))
    for hours in (71, 70):  # two failed truncated attempts, 4096 then 8192 tokens
        stamp = b.at(hours=hours)
        b.attempt(ids["old"], stamp, "JudgeOutputTruncated")
    b.usage("g_live", ids["old"], b.at(hours=71), 4096)
    b.usage("g_live", ids["old"], b.at(hours=71), 8192)
    b.metric("judge_output_truncated", "g_live", b.at(hours=71),
             {"contribution_id": ids["old"], "retried": False})  # fmt: skip
    b.metric("judge_output_truncated", "g_live", b.at(hours=70),
             {"contribution_id": ids["old"], "retried": True})  # fmt: skip
    b.metric("judge_retry_higher_limit", "g_live", b.at(hours=70),
             {"contribution_id": ids["old"], "succeeded": False})  # fmt: skip
    b.outcome("g_live", ids["old"], b.at(hours=70), "failed", "JudgeOutputTruncated")
    for error in ("AuthenticationError", "RateLimitError", "ContextLossHold", "ValueError"):
        cid = b.contribution("g_live", f"Failed once with {error}.", b.at(days=40))
        b.attempt(cid, b.at(days=40), error)
        b.outcome("g_live", cid, b.at(days=40), "failed", error)
        b.verdict(cid, b.at(days=39))  # a verdict followed: not in the queue
    for kind in ("accept_as_directive", "decline"):
        cid = b.contribution(
            "g_live",
            f"A {kind} outcome.",
            b.at(days=20),
            kind="directive" if kind == "accept_as_directive" else "context",
        )
        b.verdict(cid, b.at(days=20), kind)
        b.outcome("g_live", cid, b.at(days=20), kind, None)
        if kind == "accept_as_directive":
            ids["outcome_directive"] = cid  # admitted AND in the summary: not a lost rule

    kept = b.contribution("g_live", "Reviews need one approval.", b.at(days=100), kind="directive")
    b.verdict(kept, b.at(days=100), "accept_as_directive")
    ids["kept"] = kept
    old_rule = b.contribution("g_live", "Deploys are manual.", b.at(days=90), kind="directive")
    b.verdict(old_rule, b.at(days=90), "accept_as_directive")
    new_rule = b.contribution(
        "g_live", "Deploys run from CI.", b.at(days=60), kind="directive", supersedes=old_rule
    )
    b.verdict(new_rule, b.at(days=60), "accept_as_directive")
    ids["superseded"], ids["superseding"] = old_rule, new_rule
    retired = b.contribution("g_live", "The freeze is on until July.", b.at(days=80),
                             kind="directive")  # fmt: skip
    b.verdict(retired, b.at(days=80), "accept_as_directive")
    with b.conn:
        b.conn.execute(
            "INSERT INTO retirements (id, scope_id, directive_id, retired_by, reason, created_at, "
            "cause) VALUES ('ret_aged', 'g_live', ?, 'operator', 'done', ?, 'act')",
            (retired, b.at(days=30)),
        )
    ids["retired"] = retired
    lost = []
    for n, text in enumerate(DISTINCT_LOST):
        cid = b.contribution("g_live", text, b.at(days=70 - n), kind="directive")
        b.verdict(cid, b.at(days=70 - n), "accept_as_directive")
        lost.append(cid)
    ids["lost"] = lost
    dupes = []
    for n in range(DUPLICATES):
        cid = b.contribution(
            "g_live", DUPLICATE_TEXT, b.at(days=50 - n), subject="grpc", kind="directive"
        )
        b.verdict(cid, b.at(days=50 - n), "accept_as_directive")
        dupes.append(cid)
    ids["dupes"] = dupes
    _write_summary(
        b, "g_live",
        [_directive(kept, "Reviews need one approval.", "g_live", b.at(days=100)),
         _directive(new_rule, "Deploys run from CI.", "g_live", b.at(days=60)),
         _directive(ids["outcome_directive"], "A accept_as_directive outcome.", "g_live",
                    b.at(days=20))],
        "The build is stable and releases are weekly.",
    )  # fmt: skip

    # an open declined notice older than pending_escalate_days (7), escalated; a held condense
    pn_c = b.contribution("g_live", "A note the judge declined.", b.at(days=31))
    b.verdict(pn_c, b.at(days=31), "decline")
    jid = b.conn.execute("SELECT id FROM judgments WHERE contribution_id = ?", (pn_c,)).fetchone()[
        0
    ]
    with b.conn:
        b.conn.execute(
            "INSERT INTO pending_notices (id, scope_id, kind, contribution_id, judgment_id, "
            "reason, created_at, state) VALUES ('pn_aged', 'g_live', 'declined', ?, ?, "
            "'it restates a rule', ?, 'open')", (pn_c, jid, b.at(days=30)),
        )  # fmt: skip
        b.conn.execute(
            "INSERT INTO pending_escalations (item_id, scope_id, kind, reason, escalated_at) "
            "VALUES ('pn_aged', 'g_live', 'declined', 'days', ?)", (b.at(days=22),),
        )  # fmt: skip
        b.conn.execute(
            "INSERT INTO held_condenses (id, scope_id, contribution_ids, new_context, "
            "lineage_json, dropped_json, old_words, new_words, summary_version, reason, "
            "created_at) VALUES ('hc_aged', 'g_live', '[]', 'short', '[]', '[]', 1700, 90, 1, "
            "'drops most of the context', ?)", (b.at(days=30),),
        )  # fmt: skip
    ids["pending_notice"], ids["held_condense"] = "pn_aged", "hc_aged"

    # an engine note of the one kind there is, in two scopes
    ids["engine_notes"] = [
        b.contribution(scope, "a notice could not be written", b.at(days=9), subject=ENGINE_NOTE)
        for scope in ("g_live", "g_idle")
    ]

    # -- g_quiet: last success 120 days ago, only processed manager-refresh rows -----------------
    q = b.contribution("g_quiet", "The last real note.", b.at(days=120))
    b.verdict(q, b.at(days=120))
    b.outcome("g_quiet", q, b.at(days=120), "accept_as_context", None)
    ids["quiet_refresh"] = [
        b.refresh("g_quiet", b.at(days=100), processed=True, self_notice=True),  # born processed
        b.refresh("g_quiet", b.at(days=60), processed=True, self_notice=False),  # drained
    ]

    # -- g_idle: last success 124 days ago, an unprocessed refresh queue of 5 --------------------
    i = b.contribution("g_idle", "The last real note.", b.at(days=124))
    b.verdict(i, b.at(days=124))
    b.outcome("g_idle", i, b.at(days=124), "accept_as_context", None)
    ids["idle_refresh"] = [
        b.refresh("g_idle", b.at(days=8 - n), processed=False, self_notice=False) for n in range(5)
    ]

    # -- g_gone: rows, and no scope in fleet.yaml ------------------------------------------------
    ids["gone"] = [
        b.contribution("g_gone", f"A note of a removed scope {n}.", b.at(days=5 + n))
        for n in range(2)
    ]

    # -- stale alerts 1.24.0 left open (the g_ceo, g_idle and g_active shapes) --------------------
    with b.conn:
        for scope, count in (("g_quiet", 3), ("g_idle", 4), ("g_gone", 12)):
            b.conn.execute(
                "INSERT INTO alerts (id, scope_id, trigger, first_seen, last_seen, count, "
                "detail_json, state) VALUES (?, ?, 'no_success_hours', ?, ?, ?, '{}', 'open')",
                (f"al_{scope}", scope, b.at(days=20), b.at(days=1), count),
            )

    # -- g_full: a summary near the 2000-word budget, with directives ----------------------------
    f = b.contribution("g_full", "A full scope's note.", b.at(days=12))
    b.verdict(f, b.at(days=12))
    b.outcome("g_full", f, b.at(days=12), "accept_as_context", None)
    full_directives = [
        _directive(
            b.contribution("g_full", f"Rule {n}: keep the changelog current and the tests green.",
                           b.at(days=60 + n), kind="directive"),
            f"Rule {n}: keep the changelog current and the tests green.", "g_full", b.at(days=60),
        )
        for n in range(4)
    ]  # fmt: skip
    for d in full_directives:
        b.verdict(d.id, b.at(days=60), "accept_as_directive")
    directive_words = sum(words(d.content) for d in full_directives)
    context = " ".join(f"w{n}" for n in range(FULL_SUMMARY_WORDS - directive_words))
    _write_summary(b, "g_full", full_directives, context)
    ids["full_words"] = directive_words + words(context)
    b.metric("context_size", "g_full", b.at(days=1),
             {"words": ids["full_words"], "budget": WORD_BUDGET})  # fmt: skip

    return AgedStore(
        root=root, anchor=anchor, fleet=b.fleet, store=b.rs, summaries=b.summaries, db=b.db, ids=ids
    )


def raw_count(db: str, sql: str, *params: Any) -> int:  # noqa: ANN401
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


__all__ = [
    "DUPLICATES", "DUPLICATE_TEXT", "FULL_SUMMARY_WORDS", "PINNED", "AgedStore",
    "build_aged_store", "raw_count", "words",
]  # fmt: skip
