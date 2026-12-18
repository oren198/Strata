"""1.24 slice 1c: judge-check runs set v2, and nothing it prints or stores names v1.

The set differs from v1 only on a2-002, a2-007 and a2-010 (they expect the contribution's own
words to be admitted). No live judge: the offline guards replace the runner.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from strata.judgecheck.items import SET_V2_SHA256, load_set
from tests.judgecheck_peripherals_support import install_offline_guards, invoke, report_json

_SET_DIR = Path(__file__).parent.parent / "src" / "strata" / "_judgecheck"


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    return install_offline_guards(monkeypatch, tmp_path)


def test_the_report_header_says_v2_and_no_rendered_text_says_v1(
    _offline, capsys: pytest.CaptureFixture[str]
) -> None:
    _box, state = _offline
    rc, out, err = invoke(capsys, ["judge-check", "--yes", "--price", "0.2,0.8", "--reps", "1"])
    assert rc == 0, err
    report = json.loads(report_json(state).read_text(encoding="utf-8"))
    assert report["header"]["set_version"] == "v2"
    assert report["header"]["set_sha256"] == SET_V2_SHA256
    rendered = out + json.dumps(report["verdict"])
    # the schema name and the model/provider URLs are not set versions; the words of the report are
    words = re.sub(r"judgecheck_score_v1|https?://\S+|sk-[\w-]+", "", rendered)
    assert not re.search(r"\bv1\b", words), words


def test_the_package_ships_only_set_v2():
    assert (_SET_DIR / "set-v2.jsonl").is_file()
    assert not (_SET_DIR / "set-v1.jsonl").exists()


def test_the_three_a2_items_expect_append_in_v2():
    expected = {i.id: i.golden["expected_admit_op"] for i in load_set() if i.suite == "a2"}
    for item_id in ("a2-002", "a2-007", "a2-010"):
        assert expected[item_id] == "append", item_id
    assert "publish" not in expected.values()
