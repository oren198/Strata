"""Old rows with a line break behave as they did (spec 03a)."""

from __future__ import annotations

from pathlib import Path

import yaml

import strata.scope_manager as sm
from strata.app import run_contribution
from strata.fleet_config import FleetConfig, Scope
from strata.summary_store import Directive, ScopeSummary

from .lost_directive_world import NEW_TEXT, World


def test_a_multi_line_description_in_the_fleet_loads_and_its_prompt_text_is_unchanged(tmp_path):
    description = "Owns checkout.\nAlso owns refunds.\n  Indented line."
    path = tmp_path / "fleet.yaml"
    path.write_text(
        yaml.dump(
            {
                "strata": [{"id": "s0", "name": "Root", "ordinal": 0}],
                "scopes": [
                    {"id": "g_a", "name": "A\nB", "stratum_id": "s0", "description": description}
                ],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    fleet = FleetConfig.load(path)
    scope: Scope = fleet.get_scope("g_a")
    assert scope.description == description
    assert scope.name == "A\nB"
    block = sm._render_relevance(scope, mode="ordinary")
    assert f"SCOPE PURPOSE: {description}\n" in block


def _run(tmp_path: Path, old_label: str, new_label: str):
    w = World(tmp_path)
    try:
        w.seed()
        existing = w.summaries.read(w.scope_id)
        old = Directive(
            id="c_old_multi",
            content="Keep the changelog tidy.",
            subject=old_label,
            source_scope_id=w.scope_id,
            source_skill=old_label,
            created_at="2026-10-01T09:00:00+00:00",
        )
        w.summaries.write(
            w.scope_id,
            ScopeSummary(
                scope_id=w.scope_id,
                directives=[*existing.directives, old],
                context=existing.context,
                updated_at=existing.updated_at,
            ),
        )
        w.script = [sm_reply("accept_as_directive", [{"op": "append"}])]
        w.calls.clear()
        kwargs = w._kw(NEW_TEXT)
        kwargs["subject"] = new_label
        outcome = run_contribution(**kwargs)
        summary = w.summaries.read(w.scope_id)
        return outcome.decision, [(d.content, d.subject) for d in summary.directives]
    finally:
        w.close()


def sm_reply(decision: str, ops: list[dict]):
    from .lost_directive_world import single_reply

    return single_reply(decision, ops)


def test_an_old_directive_with_a_multi_line_subject_then_the_same_subject_gives_todays_result(
    tmp_path,
):
    multi = _run(tmp_path / "multi", "release\nrule", "release\nrule")
    plain = _run(tmp_path / "plain", "release rule", "release rule")
    assert multi[0] == plain[0] == "accept_as_directive"
    # the stored row keeps what was written; the new directive is on one line
    assert [c for c, _ in multi[1]] == [c for c, _ in plain[1]]
    assert multi[1][-1][1] == "release rule"
