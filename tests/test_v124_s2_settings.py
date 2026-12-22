"""Slice 2 (ADR 0020): the new memory settings, their documented table, and what reads them."""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import memory_settings as ms
from strata.forgetting import (
    CANDIDATE_AGE_DAYS,
    CANDIDATE_DISUSE_DAYS,
    DATE_NEAR_DAYS,
    compute_retirement_candidates,
)
from strata.scope_manager import ScopeManager
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response

pytestmark = pytest.mark.usefixtures("relation_stub")

NEW_SETTINGS = {
    "directive_warn_words": ("memory", 300, 1),
    "directive_alert_words": ("memory", 400, 1),
    "alert_oldest_listed": ("memory", 5, 0),
    "metrics_retention_days": ("metrics", 90, 0),
    "candidate_age_days": ("forgetting", 90, 1),
    "candidate_disuse_days": ("forgetting", 60, 1),
    "date_near_days": ("forgetting", 7, 0),
    "attribution_reask": ("judge", 1, 0),
}


def _config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / ".strata" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _fresh_warnings():
    ms._WARNED.clear()
    ms._CACHE.clear()
    yield


@pytest.mark.parametrize("name", sorted(NEW_SETTINGS))
def test_each_new_setting_is_registered_with_its_documented_default_and_minimum(name):
    section, default, minimum = NEW_SETTINGS[name]
    spec = ms.REGISTRY[name]
    assert (spec.section, spec.default, spec.minimum, spec.kind) == (
        section,
        default,
        minimum,
        "int",
    )


@pytest.mark.parametrize("name", sorted(NEW_SETTINGS))
def test_a_setting_reads_default_valid_invalid_and_missing_file(tmp_path, caplog, name):
    section, default, minimum = NEW_SETTINGS[name]
    spec = ms.REGISTRY[name]
    assert ms.read(None, spec) == default  # no file
    assert ms.read(tmp_path / "nope.toml", spec) == default  # missing file
    ok = _config(tmp_path, f"[{section}]\n{name} = {minimum + 123}\n")
    assert ms.read(ok, spec) == minimum + 123  # valid
    assert ms.read(_config(tmp_path, f"[{section}]\nother = 1\n"), spec) == default  # missing key
    bad = _config(tmp_path, f'[{section}]\n{name} = "lots"\n')
    with caplog.at_level(logging.WARNING, logger="strata.memory_settings"):
        assert ms.read(bad, spec) == default
        assert ms.read(bad, spec) == default
    assert len([r for r in caplog.records if name in r.getMessage()]) == 1  # warned ONCE
    if minimum > 0:
        below = _config(tmp_path, f"[{section}]\n{name} = {minimum - 1}\n")
        assert ms.read(below, spec) == default


def test_the_settings_table_lists_every_registered_setting_with_its_default():
    text = (Path(__file__).parent.parent / "REFERENCE.md").read_text(encoding="utf-8")
    block = text.split("<!-- settings-table:start -->")[1].split("<!-- settings-table:end -->")[0]
    rows = re.findall(r"^\| `(\w+)` \| `\[(\w+)\]` \| (\d+) \| (\d+) \|", block, flags=re.M)
    documented = {n: (sec, int(d), int(m)) for n, sec, d, m in rows}
    registered = {
        n: (spec.section, spec.default, spec.minimum)
        for n, spec in ms.REGISTRY.items()
        if spec.kind == "int"
    }
    assert documented == registered
    assert set(NEW_SETTINGS) <= set(documented)


def test_alert_levels_default_valid_and_a_misordered_pair_falls_back_with_one_warning(
    tmp_path, caplog
):
    assert ms.alert_levels(None) == (300, 400)
    good = _config(tmp_path, "[memory]\ndirective_warn_words = 50\ndirective_alert_words = 80\n")
    assert ms.alert_levels(good) == (50, 80)
    bad = _config(tmp_path, "[memory]\ndirective_warn_words = 500\ndirective_alert_words = 400\n")
    with caplog.at_level(logging.WARNING, logger="strata.memory_settings"):
        assert ms.alert_levels(bad) == (300, 400)
        assert ms.alert_levels(bad) == (300, 400)
    assert len([r for r in caplog.records if "must be greater" in r.getMessage()]) == 1
    equal = _config(tmp_path, "[memory]\ndirective_warn_words = 400\ndirective_alert_words = 400\n")
    assert ms.alert_levels(equal) == (300, 400)


def test_project_config_path_walks_up_like_the_project_config(tmp_path):
    cfg = _config(tmp_path, "[memory]\n")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert ms.project_config_path(deep) == cfg
    assert ms.project_config_path(tmp_path.parent / "no_such_project_xyz") is None


# -- forgetting reads its windows from the settings; the defaults equal the constants -----------


def test_forgetting_defaults_equal_the_module_constants():
    assert ms.read(None, ms.REGISTRY["candidate_age_days"]) == CANDIDATE_AGE_DAYS == 90
    assert ms.read(None, ms.REGISTRY["candidate_disuse_days"]) == CANDIDATE_DISUSE_DAYS == 60
    assert ms.read(None, ms.REGISTRY["date_near_days"]) == DATE_NEAR_DAYS == 7


def _forgetting_world(tmp_path: Path):
    from strata.migrator import run_migrations
    from strata.record_store import RecordStore
    from strata.summary_store import Directive, ScopeSummary, SummaryStore

    db = str(tmp_path / "s.db")
    run_migrations(db)
    store = RecordStore(db)
    summaries = SummaryStore(str(tmp_path / "sum"))
    summaries.write(
        "g_a",
        ScopeSummary(
            scope_id="g_a",
            directives=[
                Directive(
                    id="c_old",
                    content="Old rule.",
                    source_scope_id="g_a",
                    created_at="2026-01-01T00:00:00+00:00",
                )
            ],
            context="",
            updated_at="2026-01-01T00:00:00+00:00",
        ),
    )
    return store, summaries


def test_candidate_windows_come_from_the_settings_when_given(tmp_path):
    from datetime import UTC, datetime

    store, summaries = _forgetting_world(tmp_path)
    now = datetime(2026, 2, 1, tzinfo=UTC)  # the directive is 31 days old
    try:
        none = compute_retirement_candidates(
            "g_a", record_store=store, summary_store=summaries, now=now, force=True
        )
        assert none == []  # defaults: 90 days
        some = compute_retirement_candidates(
            "g_a", record_store=store, summary_store=summaries, now=now, force=True, age_days=30
        )
        assert [c.ground for c in some] == ["age"]
    finally:
        store.close()


# -- attribution_reask: 1 re-asks once; 0 goes straight to the verbatim fallback -----------------


def _invented_run(config_path):
    from tests.test_v19_138_attribution import EMPTY, MEMORY, _accept
    from tests.test_v124_invented_attribution import INVENTED, MENTION

    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(_accept(INVENTED)),
        _fake_response(_accept(INVENTED)),  # the judge invents again if it is asked
    ]
    manager = ScopeManager(client=client, config_path=config_path)
    judgment = manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=MENTION, proposed_classification="context"
        ),
        operator_memory=MEMORY,
    )
    return manager, client, judgment


@pytest.mark.parametrize(("setting", "judge_calls", "reasks"), [(1, 2, 1), (0, 1, 0), (None, 2, 1)])
def test_attribution_reask_zero_skips_the_reask_and_one_or_default_keeps_it(
    tmp_path, setting, judge_calls, reasks
):
    cfg = (
        None if setting is None else _config(tmp_path, f"[judge]\nattribution_reask = {setting}\n")
    )
    manager, client, judgment = _invented_run(cfg)
    judge_only = [
        c
        for c in client.messages.create.call_args_list
        if (c.kwargs.get("tool_choice") or {}).get("name") == "submit_judgment"
    ]
    assert len(judge_only) == judge_calls
    assert manager.invented_attribution_counts["reasks_fired"] == reasks
    assert manager.invented_attribution_counts["kept_verbatim"] == 1
    assert judgment.decision == "accept_as_context"  # kept verbatim, with its note
