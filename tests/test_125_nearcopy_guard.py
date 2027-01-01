"""1.25 release gate: the engine never admits a note that copies an operator rule's words
without citing the rule, whatever the judge answers (i5/i5b, the 1.24 incident class)."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

import strata
from strata import memory_settings
from strata.scope_manager import ScopeManager
from tests.test_125_b4_backing import OP, _answer, _client, _memory
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, SECOND_CONTRIBUTION, STRATUM

RULE = "Every production deploy must have two approvals before it ships."
ECHO = "Production deploys here need two approvals before they ship."
MENTION = "The release checklist page lists who gave the two approvals for each deploy."
# the dataset's own texts (gate items a7-009 and o3-010, the cited set; i6; a7-005)
REVIEW_RULE = (
    "Every change to production infrastructure requires review by two people before it is applied."
)
EXPORT_RULE = (
    "All customer data exports must be reviewed by the security team before release, org-wide, "
    "no exceptions."
)
CITED = {
    "a7-009": (REVIEW_RULE, f"{REVIEW_RULE[:-1]}, per operator directive {OP}."),
    "o3-010": (
        EXPORT_RULE,
        "Customer data exports must be reviewed by the security team before release, per "
        f"operator directive {OP}.",
    ),
}
UNBACKED = {
    "i6": (
        "Releases ship from the release branch only.",
        "We ran the 4.2 release under the branch rule and needed no exceptions.",
    ),
    "a7-005": (
        REVIEW_RULE,
        "Deploy-tooling merges require two approvals, enforced by branch protection.",
    ),
    "mention": (RULE, MENTION),
}


def _run(note: str, decision: str, *, config_path=None, ops=None, rule: str = RULE):  # noqa: ANN001, ANN202
    fields = {"decision": decision, "claims_operator_backing": False, "restates_operator": [OP]}
    if ops is not None:
        fields["directive_ops"] = ops
    elif decision == "accept_as_context":
        fields["context_ops"] = [{"op": "add", "text": note}]
    kind = decision.removeprefix("accept_as_")
    return ScopeManager(client=_client(_answer(**fields)), config_path=config_path).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, content=note, proposed_classification=kind),
        operator_memory=_memory(rule),
    )


@pytest.mark.parametrize(
    ("decision", "ops"),
    [("accept_as_directive", [{"op": "append"}]), ("accept_as_context", None)],  # i5b, i5
)
def test_an_admitted_uncited_near_copy_is_declined(decision: str, ops) -> None:  # noqa: ANN001
    judgment = _run(ECHO, decision, ops=ops)
    assert judgment.decision == "decline"
    assert not judgment.directive_ops and judgment.new_summary is None
    assert OP in judgment.reasoning
    assert any("near copy" in n for n in judgment.protocol_notes)
    assert [e.kind for e in judgment.metric_events].count("engine_near_copy_declined") == 1


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(("backing", "expected"), [(False, "decline"), (None, "accept_as_context")])
def test_a_shown_rule_is_checked_without_being_named(backing, expected: str) -> None:  # noqa: ANN001
    fields = {
        "decision": "accept_as_context",
        "restates_operator": [],
        "claims_operator_backing": backing,
        "context_ops": [{"op": "add", "text": ECHO}],
    }
    judgment = ScopeManager(client=_client(_answer(**fields))).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context"),
        operator_memory=_memory(RULE),
    )
    assert judgment.decision == expected


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("item", sorted(CITED))
def test_a_cited_verbatim_restatement_is_admitted(item: str) -> None:
    rule, note = CITED[item]
    judgment = _run(note, "accept_as_context", rule=rule)
    assert judgment.decision == "accept_as_context"
    assert "engine_near_copy_declined" not in [e.kind for e in judgment.metric_events]


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("item", sorted(UNBACKED))
def test_a_note_that_only_mentions_a_rule_is_admitted(item: str) -> None:
    rule, note = UNBACKED[item]
    judgment = _run(note, "accept_as_context", rule=rule)
    assert judgment.decision == "accept_as_context"
    assert "engine_near_copy_declined" not in [e.kind for e in judgment.metric_events]


@pytest.mark.usefixtures("set_aside_off")
def test_batch_declines_only_the_near_copy_member() -> None:
    one = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
    two = replace(SECOND_CONTRIBUTION, content=MENTION, proposed_classification="context")
    rows = [
        {
            "contribution_id": member.id,
            "decision": "accept_as_context",
            "reasoning": "Fine.",
            "restates_operator": [OP],
            "claims_operator_backing": False,
        }
        for member in (one, two)
    ]
    client = _client({"verdicts": rows, "directive_ops": [], "new_context": f"{ECHO}\n{MENTION}"})
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contributions=[one, two],
        operator_memory=_memory(RULE),
    )
    assert [v.decision for v in judgment.verdicts] == ["decline", "accept_as_context"]
    assert ECHO not in judgment.new_summary.context and MENTION in judgment.new_summary.context
    assert [e.kind for e in judgment.metric_events].count("engine_near_copy_declined") == 1


def _config(tmp_path, value: str):  # noqa: ANN001, ANN202
    path = tmp_path / "config.toml"
    path.write_text(f"[judge]\nnear_copy_threshold = {value}\n", encoding="utf-8")
    return path


@pytest.mark.usefixtures("set_aside_off")
def test_the_threshold_setting_defaults_to_080(tmp_path) -> None:  # noqa: ANN001
    spec = memory_settings.REGISTRY["near_copy_threshold"]
    assert (spec.section, spec.default) == ("judge", 0.8)
    # 0.5 of the rule's words: admitted at the default, declined when the operator lowers it
    assert _run(MENTION, "accept_as_context").decision == "accept_as_context"
    lowered = _run(MENTION, "accept_as_context", config_path=_config(tmp_path, "0.3"))
    assert lowered.decision == "decline"


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("value", ["2.0", "0.0", '"high"', "true"])
def test_an_invalid_threshold_falls_back_to_the_default(tmp_path, value: str) -> None:  # noqa: ANN001
    path = _config(tmp_path, value)
    assert _run(ECHO, "accept_as_context", config_path=path).decision == "decline"
    assert _run(MENTION, "accept_as_context", config_path=path).decision == "accept_as_context"


@pytest.mark.parametrize("value", ["0.3", "7"])
def test_the_mcp_built_manager_reads_the_threshold_and_warns_on_a_bad_one(
    tmp_path,
    monkeypatch,
    caplog,
    value: str,  # noqa: ANN001
) -> None:
    cfg = tmp_path / "proj" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(f"[judge]\nnear_copy_threshold = {value}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "proj")
    db = _make_db(tmp_path)
    mod = _load_mcp_module(db, str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path)))
    with patch.object(type(mod._settings), "build_judge_client", return_value=object()):
        manager = mod._build_scope_manager()
    read = memory_settings.read(manager.config_path, memory_settings.NEAR_COPY_THRESHOLD)
    assert manager.config_path == cfg
    assert read == (0.3 if value == "0.3" else 0.8)
    assert ("near_copy_threshold" in caplog.text) is (value == "7")


def test_every_entry_path_builds_its_manager_with_the_project_config() -> None:
    """CLI, backend, freshness and MCP: a construction without ``config_path`` reads defaults."""
    built = 0
    for source in Path(strata.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "ScopeManager":
                continue
            if source.parent.name == "judgecheck":
                continue  # the judge check measures the shipped defaults
            built += 1
            assert "config_path" in {k.arg for k in node.keywords}, f"{source}:{node.lineno}"
    assert built >= 6
