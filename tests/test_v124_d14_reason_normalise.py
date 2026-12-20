"""ADR 0020 D14, release gates R1 and R4: the engine writes the D14 decline reason itself.

A D14-SHAPED decline ("This restates operator directive <x> without citing it. Add 'per operator
directive <y>' ...") is rewritten as ``ungiven_operator_reason(ids)``, each id chosen
mechanically per part: (a) the first-slot id if rendered, else (b) the Add-slot id if rendered,
else (c) the unique rendered id within ``d14_reason_max_edit_distance`` (default 2) of the
first-slot id; otherwise the whole reason stays as the judge wrote it, with a warning row. The
rewrite happens BEFORE the 1i cited-decline check and applies to the retry too. No live judge."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import memory_settings
from strata.scope_manager import OperatorItem, ScopeManager, ungiven_operator_reason
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)
from tests.test_v19_138_attribution import EMPTY, TAG, UNRELATED, _accept, _judge, _judge_calls
from tests.test_v124_cited_not_uncited import CITED, MEMORY, _batch, _decline, _verdicts

UNCITED = "Releases are tagged before they are published."
TWIN = OperatorItem(
    id="op_tag002",
    kind="directive",
    content="Every hotfix must be tagged too.",
    subject="hotfix-tagging",
    created_at="2026-01-01T00:00:00+00:00",
)
MEMORY_TWINS = [("g_exec", [TAG, TWIN])]
EXACT = ungiven_operator_reason([TAG.id])


def _reason(first: str, add: str) -> str:
    return (
        f"This restates operator directive {first} without citing it. "
        f"Add 'per operator directive {add}' and contribute again."
    )


def _rows(judgment, kind: str) -> list[dict]:  # noqa: ANN001
    return [e.detail for e in judgment.metric_events if e.kind == kind]


def test_r4_a_typo_in_the_add_slot_only_is_rewritten_with_the_first_slot_id_rule_a() -> None:
    judgment, client = _judge(_decline(_reason(TAG.id, "op_tag00")), content=UNCITED)
    assert judgment.decision == "decline" and judgment.reasoning == EXACT
    assert len(_judge_calls(client)) == 1
    (row,) = _rows(judgment, "d14_reason_normalised")
    assert row["rules"] == ["a"] and row["chosen_ids"] == [TAG.id]
    assert row["original_ids"] == [TAG.id]


def test_r1_a_typo_in_the_first_slot_with_a_correct_add_slot_is_rule_b_and_the_1i_reask_fires() -> (
    None
):
    judgment, client = _judge(_decline(_reason("op_tag00", TAG.id)), _accept(CITED), content=CITED)
    calls = _judge_calls(client)
    assert len(calls) == 2 and judgment.decision == "accept_as_context"
    (row,) = _rows(judgment, "d14_reason_normalised")
    assert row["rules"] == ["b"] and row["chosen_ids"] == [TAG.id]


def test_both_slots_mistyped_at_distance_one_from_one_rendered_id_is_rule_c() -> None:
    judgment, _client = _judge(_decline(_reason("op_tag01", "op_tag09")), content=UNCITED)
    assert judgment.reasoning == EXACT
    (row,) = _rows(judgment, "d14_reason_normalised")
    assert row["rules"] == ["c"] and row["original_ids"] == ["op_tag01"]


def test_a_tie_between_two_rendered_ids_stays_unchanged_with_a_warning_row() -> None:
    reason = _reason("op_tag00", "op_tag0")  # distance 1 from BOTH op_tag001 and op_tag002
    judgment, _client = _judge(_decline(reason), memory=MEMORY_TWINS, content=UNCITED)
    assert judgment.reasoning == reason
    assert _rows(judgment, "d14_reason_normalised") == []
    (row,) = _rows(judgment, "d14_reason_unresolved")
    assert row["original_ids"] == ["op_tag00"]


def test_distance_three_stays_unchanged_with_a_warning_row() -> None:
    reason = _reason("op_zzz001", "op_zzz00")  # three edits from op_tag001
    judgment, _client = _judge(_decline(reason), content=UNCITED)
    assert judgment.reasoning == reason
    assert len(_rows(judgment, "d14_reason_unresolved")) == 1


def test_no_operator_directive_rendered_stays_unchanged() -> None:
    reason = _reason("op_tag01", "op_tag09")
    judgment, _client = _judge(_decline(reason), memory=[], content=UNCITED)
    assert judgment.reasoning == reason
    assert _rows(judgment, "d14_reason_normalised") == []


def test_a_multi_part_reason_is_rewritten_part_by_part_and_deduplicated() -> None:
    reason = f"{_reason('op_tag01', TAG.id)} {_reason(TAG.id, 'op_x')}"
    judgment, _client = _judge(_decline(reason), content=UNCITED)
    assert judgment.reasoning == EXACT  # both parts name TAG: one id
    (row,) = _rows(judgment, "d14_reason_normalised")
    assert row["chosen_ids"] == [TAG.id] and row["rules"] == ["b", "a"]


def test_one_unresolvable_part_leaves_the_whole_reason_unchanged() -> None:
    reason = f"{_reason(TAG.id, TAG.id)} {_reason('op_zzz001', 'op_zzz00')}"
    judgment, _client = _judge(_decline(reason), content=UNCITED)
    assert judgment.reasoning == reason and len(_rows(judgment, "d14_reason_unresolved")) == 1


def test_a_non_d14_reason_and_an_exact_reason_are_untouched() -> None:
    for reason in ("Not a fit for this scope.", EXACT):
        judgment, _client = _judge(_decline(reason), content=UNCITED)
        assert judgment.reasoning == reason
        assert _rows(judgment, "d14_reason_normalised") == []
        assert _rows(judgment, "d14_reason_unresolved") == []


def test_the_batch_member_is_rewritten_the_same_way() -> None:
    echoing = replace(NEW_CONTRIBUTION, content=UNCITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, _reason(TAG.id, "op_tag00"), UNRELATED)
    judgment, _client, echoing, _other = _batch(first, None, text=UNCITED)
    verdict = {v.contribution_id: v for v in judgment.verdicts}[echoing.id]
    assert verdict.decision == "decline" and verdict.reasoning == EXACT
    assert [e.kind for e in judgment.metric_events].count("d14_reason_normalised") == 1


def test_the_retry_is_normalised_before_the_stands_check() -> None:
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(_decline(_reason("op_tag00", TAG.id))),  # normalised: 1i re-ask fires
        _fake_response(_decline(_reason(TAG.id, "op_tag00"))),  # the retry's own typo
    ]
    manager = ScopeManager(client=client)
    judgment = manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=CITED, proposed_classification="context"
        ),
        operator_memory=MEMORY,
    )
    assert judgment.decision == "decline" and judgment.reasoning == EXACT
    assert manager.cited_decline_counts == {"reasks_fired": 1, "declined_twice": 1}


# -- the setting -------------------------------------------------------------------------------


def _config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_the_setting_defaults_to_two_in_memory() -> None:
    spec = memory_settings.D14_REASON_MAX_EDIT_DISTANCE
    assert (spec.name, spec.section, spec.default, spec.minimum) == (
        "d14_reason_max_edit_distance",
        "memory",
        2,
        0,
    )
    assert memory_settings.read(None, spec) == 2


def test_an_invalid_setting_falls_back_to_the_default(tmp_path: Path) -> None:
    path = _config(tmp_path, '[memory]\nd14_reason_max_edit_distance = "far"\n')
    assert memory_settings.read(path, memory_settings.D14_REASON_MAX_EDIT_DISTANCE) == 2


@pytest.mark.parametrize(
    ("body", "rewritten"), [("", True), ("[memory]\nd14_reason_max_edit_distance = 0\n", False)]
)
def test_zero_means_exact_only_so_rule_c_is_off(tmp_path: Path, body: str, rewritten: bool) -> None:
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(_decline(_reason("op_tag01", "op_tag09")))]
    judgment = ScopeManager(client=client, config_path=_config(tmp_path, body)).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=UNCITED, proposed_classification="context"
        ),
        operator_memory=MEMORY,
    )
    assert (judgment.reasoning == EXACT) is rewritten


def test_a_reason_with_other_words_around_the_d14_part_is_left_as_written() -> None:
    reason = "Sorry. " + _reason("op_tag01", "op_tag09")
    judgment, _client = _judge(_decline(reason), content=UNCITED)
    assert judgment.reasoning == reason
    assert _rows(judgment, "d14_reason_normalised") == []
