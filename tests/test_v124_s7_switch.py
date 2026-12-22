"""Slice 6 (ADR 0020 D3): the operator switch ``strata review-pass enable [--every N] | disable |
status``. It edits ONLY the ``[review_pass]`` section of ``.strata/config.toml`` (the rest of the
file byte-identical), records an operator act, and a missing file or section means the defaults."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from strata import memory_settings, review_pass
from strata.__main__ import main
from strata.settings import get_settings
from tests.v124_s7_support import World, count

pytestmark = pytest.mark.usefixtures("relation_stub")

ORIGINAL = """\
# my project's strata settings
db = "strata.db"
fleet_yaml = "fleet.yaml"
summaries_dir = "summaries"

[memory]
# the budget
summary_max_words = 600   # keep it short

[alerts]
alert_failures_in_row = 5

[review_pass]
# off until I say so
enabled = false
every = 100
max_judge_calls = 7
"""


PATHS = 'db = "strata.db"\nfleet_yaml = "fleet.yaml"\nsummaries_dir = "summaries"\n\n'


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    w = World(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    yield w, tmp_path / ".strata" / "config.toml"
    w.close()


def _write(cfg: Path, text: str) -> None:
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(text, encoding="utf-8")


def _read(name: str, cfg: Path):  # noqa: ANN202
    return memory_settings.read(cfg, memory_settings.REGISTRY[name])


def test_enable_turns_it_on_and_leaves_the_rest_of_the_file_byte_identical(env) -> None:  # noqa: ANN001
    _w, cfg = env
    _write(cfg, ORIGINAL)
    assert main(["review-pass", "enable"]) == 0
    expected = ORIGINAL.replace("enabled = false", "enabled = true")
    assert cfg.read_text() == expected
    assert _read("enabled", cfg) is True and _read("every", cfg) == 100


def test_enable_with_every_sets_both(env) -> None:  # noqa: ANN001
    _w, cfg = env
    _write(cfg, ORIGINAL)
    assert main(["review-pass", "enable", "--every", "25"]) == 0
    assert cfg.read_text() == ORIGINAL.replace("enabled = false", "enabled = true").replace(
        "every = 100", "every = 25"
    )


def test_disable_turns_it_off_and_keeps_the_other_keys(env) -> None:  # noqa: ANN001
    _w, cfg = env
    _write(cfg, ORIGINAL.replace("enabled = false", "enabled = true"))
    assert main(["review-pass", "disable"]) == 0
    assert cfg.read_text() == ORIGINAL
    assert _read("max_judge_calls", cfg) == 7


def test_a_missing_section_is_appended_and_nothing_else_changes(env) -> None:  # noqa: ANN001
    _w, cfg = env
    base = PATHS.rstrip("\n") + "\n# trailing comment\n"
    _write(cfg, base)
    assert main(["review-pass", "enable", "--every", "10"]) == 0
    text = cfg.read_text()
    assert text.startswith(base) and "[review_pass]" in text
    assert _read("enabled", cfg) is True and _read("every", cfg) == 10


def test_with_no_config_file_the_switch_refuses_and_creates_nothing(env, capsys) -> None:  # noqa: ANN001
    """A config.toml with only [review_pass] would break the project (db, fleet_yaml and
    summaries_dir are required in it), so none is made; status still works on the defaults."""
    _w, cfg = env
    assert main(["review-pass", "enable"]) == 1
    assert not cfg.exists() and "config.toml" in capsys.readouterr().err
    assert main(["review-pass", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["enabled"] is False


def test_a_section_with_only_one_key_gets_the_other_added_inside_it(env) -> None:  # noqa: ANN001
    _w, cfg = env
    _write(cfg, PATHS + "[review_pass]\nevery = 40\n\n[alerts]\nalert_failures_in_row = 2\n")
    assert main(["review-pass", "enable"]) == 0
    assert cfg.read_text() == (
        PATHS + "[review_pass]\nenabled = true\nevery = 40\n\n[alerts]\nalert_failures_in_row = 2\n"
    )


def test_the_write_is_atomic_no_temp_file_is_left(env) -> None:  # noqa: ANN001
    _w, cfg = env
    _write(cfg, ORIGINAL)
    main(["review-pass", "enable"])
    assert sorted(p.name for p in cfg.parent.iterdir()) == ["config.toml"]


def test_every_switch_records_an_operator_act(env) -> None:  # noqa: ANN001
    w, cfg = env
    _write(cfg, ORIGINAL)
    main(["review-pass", "enable", "--every", "30"])
    main(["review-pass", "disable"])
    rows = [
        dict(r)
        for r in w.store._conn.execute(  # noqa: SLF001
            "SELECT action, every, actor FROM review_pass_acts ORDER BY rowid"
        )
    ]
    assert rows == [
        {"action": "enable", "every": 30, "actor": "operator"},
        {"action": "disable", "every": None, "actor": "operator"},
    ]


def test_an_invalid_every_is_refused_and_nothing_changes(env, capsys) -> None:  # noqa: ANN001
    w, cfg = env
    _write(cfg, ORIGINAL)
    assert main(["review-pass", "enable", "--every", "0"]) == 1
    assert cfg.read_text() == ORIGINAL and count(w, "review_pass_acts") == 0
    assert "every" in capsys.readouterr().err


def test_status_shows_the_switch_and_the_next_trigger_point(env, capsys, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(review_pass, "spawn_detached", lambda *_a, **_k: None)  # (no real process)
    w, cfg = env
    _write(cfg, PATHS + "[review_pass]\nenabled = true\nevery = 3\n")
    for i in range(4):
        w.propose(
            {
                "decision": "accept_as_context",
                "reasoning": "r",
                "directive_ops": [],
                "new_context": None,
            },
            content=f"Note {i}.",
            classification="context",
        )
    assert main(["review-pass", "status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["enabled"] is True and status["every"] == 3
    assert status["judgments"] == 4 and status["next_trigger_at_judgment"] == 6
    assert status["running"]["id"].startswith("rp_")  # the 3rd judgment claimed the pass


def test_the_pass_is_off_by_default_in_a_fresh_project(env, capsys) -> None:  # noqa: ANN001
    assert main(["review-pass", "status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["enabled"] is False and status["every"] == 100


def test_the_command_runs_whether_enabled_or_not(env, capsys) -> None:  # noqa: ANN001
    assert main(["review-pass", "--no-judge", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["trigger"] == "manual" and report["judge_calls"] == 0
    assert review_pass.REVIEW_TOOL_NAME == "submit_review_findings"
