"""1.24.1 S4: the first-try cap is a documented setting; the skipped retry warns once."""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path

import pytest

from strata import memory_settings
from tests.test_v124_2a_truncation import cut
from tests.v124_s6_support import ArchWorld, _answer, _run, write_config

ROOT = Path(__file__).resolve().parents[1]


def test_the_setting_is_in_reference_and_the_changelog() -> None:
    reference = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
    row = next(ln for ln in reference.splitlines() if ln.startswith("| `judge_max_tokens`"))
    assert "`[judge]`" in row and "4096" in row and "256" in row and "512" in row
    assert "judge_max_tokens" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_the_skipped_retry_warns_once(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    w = ArchWorld(tmp_path / "w")
    try:
        w.seed()
        w.manager.config_path = write_config(
            tmp_path / "cfg",
            "[memory]\ncondense_enabled = false\n[judge]\njudge_max_tokens = 9000\n",
        )
        with caplog.at_level(logging.WARNING, logger="strata.scope_manager"):
            for _ in range(2):
                with contextlib.suppress(Exception):  # the cut-off fails the judgment: expected
                    _run(w, [cut(), _answer(None)])
        warned = [r for r in caplog.records if "not above judge_max_tokens" in r.getMessage()]
        assert len(warned) == 1
    finally:
        w.close()


def test_a_manager_without_a_config_uses_the_library_default() -> None:
    from strata.scope_manager import JUDGE_MAX_TOKENS, ScopeManager  # noqa: PLC0415

    assert JUDGE_MAX_TOKENS == memory_settings.REGISTRY["judge_max_tokens"].default == 4096
    assert ScopeManager(client=object())._first_try_cap() == 4096  # noqa: SLF001
