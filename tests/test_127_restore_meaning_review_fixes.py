"""1.27 (#331) review fixes: with no judge the agent's restore tool answers as in 1.26 (the "not
checked for meaning" label is for operator views only), and a judge answer that names a rule the
check did not show is read as "could not be checked", never a crash."""

from __future__ import annotations

import pytest

from tests.test_127_restore_meaning_check import (  # noqa: F401 — the autouse config fixture
    NOT_CHECKED,
    UNAVAILABLE_LABEL,
    WHY,
    config,
)


class _Names:
    """A judge answer naming the given rule id."""

    def __init__(self, inherited_id: str | None) -> None:
        self.inherited_id = inherited_id

    def _classify_directive_relation(self, *, contribution, text, covered, context_words=None):  # noqa: ANN001, ANN202
        answer = {"verdict": "decline", "reason": WHY}
        if self.inherited_id is not None:
            answer["inherited_id"] = self.inherited_id
        return answer


@pytest.mark.parametrize("named", ["c_unknown", None])
def test_an_answer_naming_no_shown_rule_is_unavailable_not_a_crash(named) -> None:  # noqa: ANN001
    from strata import meaning_check  # noqa: PLC0415

    check = meaning_check.check_directive(
        _Names(named), "Tokens last 60 minutes.", [("c_tokens", "g_root", "A rule.")]
    )
    assert check.status == meaning_check.UNAVAILABLE


async def test_with_no_judge_the_agent_tool_carries_no_meaning_label(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata import meaning_check  # noqa: PLC0415
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml  # noqa: PLC0415
    from tests.test_v120_forgetting_core import NOTICE  # noqa: PLC0415
    from tests.test_v120_forgetting_peripherals import _bound, _write_summary  # noqa: PLC0415

    summaries = str(tmp_path / "summaries")
    mod = _load_mcp_module(_make_db(tmp_path), summaries, str(_make_fleet_yaml(tmp_path)))
    _write_summary(summaries, "g_arch")
    with _bound(mod, "g_arch"):
        await mod.strata_retire("c_keep", "currency", NOTICE)
    monkeypatch.setattr(
        meaning_check, "inherited_texts", lambda *a: [("c_tokens", "g_root", "A rule.")]
    )
    with _bound(mod, "g_arch"):
        result = await mod.strata_restore_directive("c_keep", "The retirement was a mistake.")
    assert "meaning_check" not in result
    assert NOT_CHECKED not in str(result) and UNAVAILABLE_LABEL not in str(result)
