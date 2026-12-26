"""S14 item 4: [judge] batch_cap is read-only on Settings and config set, while still loading."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from strata.settings import Settings, get_settings
from tests.test_126_settings_engine import _cli, _client, _rows, project  # noqa: F401
from tests.test_126_settings_page import _page

NOTICE = "No effect in 1.26: every note is judged on its own."


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_batch_cap_row_is_read_only_in_view_and_on_the_settings_page(project: Path) -> None:  # noqa: F811
    rows = _rows()
    batch = rows["[judge] batch_cap"]
    assert batch["title"] == "Notes judged together"
    assert batch["editable"] is False
    assert batch["how"] == NOTICE
    assert batch["can_copy"] is False

    out = _page(
        list(rows.values()),
        """
        const cell = row("judge.batch_cap");
        return {
          inputs: cell.querySelectorAll("input").length,
          buttons: cell.querySelectorAll("button").length,
          text: cell.textContent,
        };
        """,
    )

    assert out["inputs"] == 0
    assert out["buttons"] == 0
    assert NOTICE in out["text"]


def test_an_existing_batch_cap_in_config_still_loads_without_error(project: Path) -> None:  # noqa: F811
    with project.open("a", encoding="utf-8") as handle:
        handle.write("\n[judge]\nbatch_cap = 8\n")
    get_settings.cache_clear()

    assert Settings().judgment_batch_cap == 8
    row = _rows()["[judge] batch_cap"]
    assert (row["value"], row["source"], row["editable"], row["how"]) == (
        "8",
        "file",
        False,
        NOTICE,
    )


def test_config_set_and_api_refuse_batch_cap_like_other_read_only_keys(
    project: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("STRATA_JUDGMENT_BATCH_CAP", "6")
    before = project.read_bytes()

    for argv in (
        ("set", "judge.batch_cap", "8"),
        ("set", "[judge] batch_cap", "--from-environment"),
        ("unset", "judge.batch_cap"),
    ):
        code, out = _cli(capsys, *argv)
        assert code != 0, argv
        assert "read-only" in out and NOTICE in out, out
        assert ".." not in out, out

    with _client(project) as client:
        for action in ("set", "unset", "copy"):
            resp = client.post(
                "/settings", json={"action": action, "key": "[judge] batch_cap", "value": "8"}
            )
            assert resp.status_code == 400, action
            assert NOTICE in resp.text

    assert project.read_bytes() == before
