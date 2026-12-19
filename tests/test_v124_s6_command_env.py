"""Slice 5a review fix: ``alert_command`` gets a MINIMAL environment, never the engine's (which
holds the judge API keys): PATH, HOME, LANG/LC_ALL and TZ when set, the operator's
``alert_command_env_pass`` allowlist, and the STRATA_ALERT_* variables."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from strata import alerts, memory_settings
from tests.v124_s6_support import ArchWorld, _no_condense, hook_command, write_config

DUMP = """
import json, os, sys
with open(sys.argv[1], "a") as fh:
    fh.write(json.dumps(dict(os.environ)) + "\\n")
"""


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    world = ArchWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    monkeypatch.chdir(tmp_path)
    yield world
    alerts.wait_for_commands()
    world.close()


def _dump(w: ArchWorld, tmp_path: Path, extra: str = "") -> dict[str, str]:
    command, log = hook_command(tmp_path / "hook", script=DUMP)
    cfg = write_config(tmp_path / "cfg", f"[alerts]\n{command}{extra}")
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    alerts.wait_for_commands()
    (line,) = log.read_text().splitlines()
    return json.loads(line)


def test_the_engines_secrets_never_reach_the_command(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sentinel-xyz")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sentinel-abc")
    monkeypatch.setenv("SOME_OTHER_SECRET", "sentinel-def")
    env = _dump(w, tmp_path)
    assert "sentinel" not in json.dumps(env)
    assert not {"OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "SOME_OTHER_SECRET"} & set(env)
    assert "PATH" in env
    assert {"STRATA_ALERT_ID", "STRATA_ALERT_SCOPE", "STRATA_ALERT_TRIGGER"} <= set(env)
    assert {"STRATA_ALERT_TEXT", "STRATA_ALERT_COUNT"} <= set(env)


def test_only_the_named_variables_pass(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("HOME", "LANG", "LC_ALL", "TZ"):
        monkeypatch.setenv(name, f"v-{name}")
    monkeypatch.setenv("STRATA_DB_PATH", "/engine/db")
    env = _dump(w, tmp_path)
    assert {k: v for k, v in env.items() if k in ("HOME", "LANG", "LC_ALL", "TZ")} == {
        n: f"v-{n}" for n in ("HOME", "LANG", "LC_ALL", "TZ")
    }
    assert "STRATA_DB_PATH" not in env  # an engine setting is not an alert variable


def test_unset_optional_variables_are_not_invented(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.delenv("LC_ALL", raising=False)
    env = _dump(w, tmp_path)
    assert "TZ" not in env and "LC_ALL" not in env


def test_the_allowlist_passes_exactly_the_named_variables(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NTFY_TOKEN", "tok-1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sentinel-xyz")
    env = _dump(w, tmp_path, 'alert_command_env_pass = ["NTFY_TOKEN", "NOT_SET"]\n')
    assert env["NTFY_TOKEN"] == "tok-1" and "NOT_SET" not in env
    assert "OPENROUTER_API_KEY" not in env


def test_the_allowlist_cannot_override_the_alert_variables(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_ALERT_SCOPE", "forged")
    env = _dump(w, tmp_path, 'alert_command_env_pass = ["STRATA_ALERT_SCOPE"]\n')
    assert env["STRATA_ALERT_SCOPE"] == "g_a"


def test_the_allowlist_setting_defaults_to_empty_and_rejects_a_string(tmp_path: Path) -> None:
    spec = memory_settings.REGISTRY["alert_command_env_pass"]
    assert (spec.section, spec.default, spec.kind) == ("alerts", [], "strlist")
    cfg = tmp_path / "c.toml"
    cfg.write_text('[alerts]\nalert_command_env_pass = "OPENROUTER_API_KEY"\n', encoding="utf-8")
    assert memory_settings.read(cfg, spec) == []
