"""Shared helpers for the slice 6 (review pass) tests: the #126 world (g_org with two L1 siblings
g_web and g_api), rules written straight into summaries, context notes and publications as rows,
and a scripted review judge."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from strata.locks import scope_lock
from strata.summary_store import Directive, EndCondition, ScopeSummary
from tests.v121_126_support import STAMP, World  # noqa: F401

SECRET_WEB = "SECRET-WEB-CONTEXT-LINE the web team plans a layoff"
SECRET_API = "SECRET-API-CONTEXT-LINE the api team has a leaked key"
WEB_RULE = "Web services may cache access tokens for up to an hour."
API_RULE = "Api services must never cache access tokens."


def rule(rule_id: str, content: str, scope: str, **extra: Any) -> Directive:
    return Directive(id=rule_id, content=content, source_scope_id=scope, created_at=STAMP, **extra)


def put_rules(w: World, scope_id: str, rules: list[Directive], context: str = "") -> None:
    w.summaries.write(
        scope_id,
        ScopeSummary(scope_id=scope_id, directives=rules, context=context, updated_at=STAMP),
    )


def seed_siblings(w: World) -> None:
    """g_web and g_api hold rules that clash over the root's c_tokens; each has a secret line."""
    put_rules(w, "g_web", [rule("r_web", WEB_RULE, "g_web")], context=SECRET_WEB)
    put_rules(w, "g_api", [rule("r_api", API_RULE, "g_api")], context=SECRET_API)


def add_note(
    w: World, note_id: str, scope: str, content: str, created: str = "2026-12-18 10:00:00"
) -> None:
    """An admitted context note: a contribution with a judgment ``accept_as_context``."""
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) "
        "VALUES (?, ?, ?, 'context', ?, 's_seed', 't', ?)",
        (note_id, scope, content, scope, created),
    )
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes) "
        "VALUES (?, ?, 'accept_as_context', 'judge', 'seed')",
        (f"j_{note_id}", note_id),
    )
    w.store._conn.commit()  # noqa: SLF001


def add_directive_row(
    w: World, directive_id: str, scope: str, *, applied: bool = True, supersedes: str | None = None
) -> None:
    """The record side of an admitted directive: its contribution and an ``accept_as_directive``
    judgment (the summary is written separately, so a test can leave it out)."""
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, supersedes, "
        "contributor_scope_id, contributor_session_id, contributor_ts) "
        "VALUES (?, ?, ?, 'directive', ?, ?, 's_seed', 't')",
        (directive_id, scope, f"Rule {directive_id}.", supersedes, scope),
    )
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes, disposition) "
        "VALUES (?, ?, 'accept_as_directive', 'judge', 'seed', ?)",
        (f"j_{directive_id}", directive_id, None if applied else "held"),
    )
    w.store._conn.commit()  # noqa: SLF001


def judge_expiry(rule_id: str, until: str, scope: str) -> Directive:
    return rule(
        rule_id,
        f"Rule {rule_id}, tagged by the judge.",
        scope,
        end_condition=EndCondition(kind="date", until=until),
        set_by=f"judge:c_{rule_id}",
    )


class FakeJudge:
    """A scripted review judge. ``script`` maps a scope id to the findings its call returns (a list
    of ``{"kind", "item_ids", "reason"}``) or a callable taking the user message."""

    def __init__(self, script: dict[str, Any] | None = None) -> None:
        self.script = script or {}
        self.calls: list[tuple[str, str]] = []
        self.on_call: Any = None

    def review(self, *, scope_id: str, user_message: str) -> dict:
        self.calls.append((scope_id, user_message))
        if self.on_call is not None:
            self.on_call(scope_id)
        item = self.script.get(scope_id, [])
        findings = item(user_message) if callable(item) else item
        return {"findings": [dict(f) for f in findings]}


def lock_held_by_anyone(scope_id: str) -> bool:
    return scope_lock(scope_id).locked()


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def message_scope(message: str) -> str:
    found = re.search(r"SCOPE: .*\(id=([^)]+)\)", message)
    assert found, "the review message must carry the SCOPE marker"
    return found.group(1)


def count(w: World, table: str) -> int:
    return w.store._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: SLF001, S608


def write_config_file(root: Path, body: str) -> Path:
    """A ``.strata/config.toml`` under *root* with *body*."""
    path = root / ".strata" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path
