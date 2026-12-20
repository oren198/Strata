"""PR #261, item 3: an unknown ``automation`` value still fails open to auto (D8), but
``strata fleet show`` says so prominently."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from strata.fleet_changes import _show
from strata.fleet_config import FleetConfig


def _fleet(tmp_path: Path, automation: object) -> FleetConfig:
    body: dict = {
        "strata": [{"id": "L0", "name": "org", "ordinal": 0}],
        "scopes": [{"id": "g_org", "name": "Org", "stratum_id": "L0"}],
        "edges": [],
    }
    if automation is not None:
        body["automation"] = automation
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.dump(body), encoding="utf-8")
    return FleetConfig.load(path)


def test_an_unknown_automation_value_is_shown_prominently(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet = _fleet(tmp_path, "superviced")
    _show(fleet)
    out = capsys.readouterr().out
    assert fleet.automation == "auto"  # still fails open (D8)
    assert "WARNING" in out and "superviced" in out and "supervised" in out
    assert out.index("WARNING") < out.index("automation: auto")


@pytest.mark.parametrize("value", [None, "auto", "supervised", "manual"])
def test_a_valid_or_absent_automation_value_shows_no_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: object
) -> None:
    _show(_fleet(tmp_path, value))
    assert "WARNING" not in capsys.readouterr().out
