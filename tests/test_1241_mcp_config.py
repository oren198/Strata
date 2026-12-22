"""1.24.1 S2b (spec-1241 section 11), T11: the MCP server builds its scope manager WITH the
project config, so ``judge_retry_max_tokens``, ``condense_max_tokens``,
``d14_reason_max_edit_distance`` and ``attribution_reask`` in ``.strata/config.toml`` reach the
judge. 1.24.0 omitted ``config_path=`` there and used the four defaults."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from strata import memory_settings as ms
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
from tests.test_v124_2a_truncation import cut
from tests.v124_s6_support import ArchWorld, _answer, _run

pytestmark = pytest.mark.usefixtures("relation_stub")

FOUR = {
    "judge_retry_max_tokens": 12345,
    "condense_max_tokens": 6543,
    "d14_reason_max_edit_distance": 4,
    "attribution_reask": 3,
}
CONFIG = (
    "[memory]\ncondense_enabled = false\nd14_reason_max_edit_distance = 4\n"
    "[judge]\njudge_retry_max_tokens = 12345\ncondense_max_tokens = 6543\nattribution_reask = 3\n"
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg = tmp_path / "proj" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(CONFIG, encoding="utf-8")
    monkeypatch.chdir(tmp_path / "proj")
    return cfg


def _mcp(tmp_path: Path):  # noqa: ANN202
    db = _make_db(tmp_path)
    return _load_mcp_module(db, str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path)))


def test_t11_the_mcp_built_manager_carries_the_project_config(
    tmp_path: Path, project: Path
) -> None:
    mod = _mcp(tmp_path)
    with patch.object(type(mod._settings), "build_judge_client", return_value=object()):
        manager = mod._build_scope_manager()
    assert manager.config_path == project
    for name, value in FOUR.items():
        assert ms.read(manager.config_path, ms.REGISTRY[name]) == value, name


def test_t11_the_mcp_built_managers_retry_uses_the_configured_cap(
    tmp_path: Path, project: Path
) -> None:
    mod = _mcp(tmp_path)
    w = ArchWorld(tmp_path / "w")
    try:
        w.seed()
        client = w.manager._client  # noqa: SLF001
        with patch.object(type(mod._settings), "build_judge_client", return_value=client):
            w.manager = mod._build_scope_manager()
        _run(w, [cut(), _answer(None)])
        assert [c["max_tokens"] for c in w.calls][:2][1] == 12345
    finally:
        w.close()
