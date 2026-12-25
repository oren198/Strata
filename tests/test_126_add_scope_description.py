"""#210: `strata fleet add-scope` asks for the new scope's description when a person is there.

Without a terminal the command is as before.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import strata.__main__ as cli
from strata.migrator import run_migrations

_FLEET = """\
strata:
  - {id: s0, name: Root, ordinal: 0}
  - {id: s1, name: Leaf, ordinal: 1}
scopes:
  - {id: g_root, name: Root, stratum_id: s0}
edges: []
"""

WHY = "Without a description, the judge can't decline off-purpose notes."


def _add(tmp_path: Path, *flags: str) -> int:
    fleet = tmp_path / "fleet.yaml"
    if not fleet.exists():
        fleet.write_text(_FLEET, encoding="utf-8")
        run_migrations(str(tmp_path / "strata.db"))
    args = cli._build_parser().parse_args(
        ["fleet", "add-scope", "--id", "g_a", "--name", "A", "--stratum", "s1"]
        + ["--parent", "g_root", *flags]
    )
    args.db = str(tmp_path / "strata.db")
    args.fleet_path = str(fleet)
    return args.func(args)


def _entry(tmp_path: Path) -> dict | None:
    raw = yaml.safe_load((tmp_path / "fleet.yaml").read_text(encoding="utf-8"))
    return next((s for s in raw["scopes"] if s["id"] == "g_a"), None)


def _terminal(monkeypatch: pytest.MonkeyPatch, answer: object) -> list[str]:
    asked: list[str] = []

    def fake(prompt: str = "") -> str:
        asked.append(prompt)
        if isinstance(answer, type):
            raise answer
        return str(answer)

    monkeypatch.setattr(cli, "_interactive_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", fake)
    return asked


def test_a_person_is_asked_once_and_told_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _terminal(monkeypatch, "  Payments platform work.  ")

    assert _add(tmp_path) == 0

    assert len(asked) == 1 and WHY in asked[0]
    assert _entry(tmp_path)["description"] == "Payments platform work."


@pytest.mark.parametrize("answer", ["", "   ", EOFError], ids=["enter", "spaces", "eof"])
def test_a_blank_answer_adds_the_scope_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: object
) -> None:
    asked = _terminal(monkeypatch, answer)

    assert _add(tmp_path) == 0

    assert len(asked) == 1
    assert "description" not in _entry(tmp_path)


def test_ctrl_c_at_the_question_adds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _terminal(monkeypatch, KeyboardInterrupt)

    assert _add(tmp_path) == 130

    captured = capsys.readouterr()
    assert captured.err == "\nCancelled; no scope added.\n"
    assert "Traceback" not in captured.out + captured.err
    assert _entry(tmp_path) is None


@pytest.mark.parametrize("value", ["", "Given on the command line."])
def test_the_flag_means_no_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    asked = _terminal(monkeypatch, "not this")

    assert _add(tmp_path, "--description", value) == 0

    assert asked == []
    assert _entry(tmp_path).get("description") == (value or None)


def test_without_a_terminal_nothing_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def no_input(prompt: str = "") -> str:
        raise AssertionError("add-scope prompted without a terminal")

    monkeypatch.setattr(cli, "_interactive_terminal", lambda: False)
    monkeypatch.setattr("builtins.input", no_input)

    assert _add(tmp_path) == 0

    captured = capsys.readouterr()
    assert "description" not in (captured.out + captured.err).lower()
    assert "description" not in _entry(tmp_path)
