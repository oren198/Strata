"""Slice 5a (ADR 0020 D10, CEO binding changes): the push ``alert_command``. An ARGV LIST from
``.strata/config.toml`` only, run with NO shell; alert data goes in the environment and as JSON on
stdin, never in argv. Once per alert OPENING, every run recorded, a failure never raised."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from strata import alerts
from tests.v124_s6_support import (
    ArchWorld,
    _no_condense,
    fail_once,
    hook_command,
    open_alerts,
    use_config,
    write_config,
)

pytestmark = pytest.mark.usefixtures("relation_stub")


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    world = ArchWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    monkeypatch.chdir(tmp_path)
    yield world
    alerts.wait_for_commands()
    world.close()


def _setup(w: ArchWorld, tmp_path: Path, extra: str = "") -> tuple[Path, Path]:
    command, log = hook_command(tmp_path / "hook")
    cfg = write_config(tmp_path / "cfg", f"[alerts]\n{command}{extra}")
    return cfg, log


def _lines(log: Path) -> list[dict]:
    alerts.wait_for_commands()
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def _kinds(w: ArchWorld, kind: str) -> list[dict]:
    return w.rs.list_metric_events(kind=kind)


def test_it_is_off_by_default(w: ArchWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    popen = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: popen.append(a) or None)
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    assert popen == [] and _kinds(w, "alert_command_run") == []


def test_it_runs_once_per_opening_with_json_on_stdin_and_data_in_env(
    w: ArchWorld, tmp_path: Path
) -> None:
    cfg, log = _setup(w, tmp_path)
    alert = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    (line,) = _lines(log)
    stdin = line["stdin"]
    assert stdin["id"] == alert["id"] and stdin["scope_id"] == "g_a"
    assert stdin["trigger"] == "failures_in_row" and stdin["count"] == 1
    assert stdin["detail"] == {"failures": 3} and stdin["text"]
    env = line["env"]
    assert env["STRATA_ALERT_ID"] == alert["id"] and env["STRATA_ALERT_SCOPE"] == "g_a"
    assert env["STRATA_ALERT_TRIGGER"] == "failures_in_row" and env["STRATA_ALERT_COUNT"] == "1"
    assert env["STRATA_ALERT_TEXT"] == stdin["text"]
    assert line["argv"] == [str(log)]  # only the hook's own argument: nothing of the alert


def test_a_repeat_does_not_run_it_again_but_a_new_opening_does(
    w: ArchWorld, tmp_path: Path
) -> None:
    cfg, log = _setup(w, tmp_path)
    first = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 4}, config_path=cfg)
    assert len(_lines(log)) == 1
    alerts.ack(w.rs, first["id"], reason="seen")
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    assert len(_lines(log)) == 2


def test_every_run_is_recorded(w: ArchWorld, tmp_path: Path) -> None:
    cfg, log = _setup(w, tmp_path)
    alert = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    _lines(log)
    (row,) = _kinds(w, "alert_command_run")
    assert row["detail"]["alert_id"] == alert["id"] and row["detail"]["exit_code"] == 0
    assert _kinds(w, "alert_command_failed") == []


def test_a_timeout_is_recorded_and_the_process_killed(w: ArchWorld, tmp_path: Path) -> None:
    command, _log = hook_command(tmp_path / "slow", script="import time\ntime.sleep(60)\n")
    cfg = write_config(tmp_path / "cfg", f"[alerts]\n{command}alert_command_timeout_s = 1\n")
    started = time.monotonic()
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    assert time.monotonic() - started < 2  # the judgment path is not held up
    alerts.wait_for_commands()
    assert time.monotonic() - started < 20
    (row,) = _kinds(w, "alert_command_failed")
    assert row["detail"]["reason"] == "timeout"


def test_a_failing_command_is_recorded_and_never_raised(w: ArchWorld, tmp_path: Path) -> None:
    command, _log = hook_command(tmp_path / "bad", script="import sys\nsys.exit(3)\n")
    cfg = write_config(tmp_path / "cfg", f"[alerts]\n{command}")
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)  # no raise
    alerts.wait_for_commands()
    (row,) = _kinds(w, "alert_command_failed")
    assert row["detail"]["exit_code"] == 3


def test_a_missing_program_is_recorded_and_never_raised(w: ArchWorld, tmp_path: Path) -> None:
    cfg = write_config(tmp_path / "cfg", '[alerts]\nalert_command = ["/no/such/program"]\n')
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    alerts.wait_for_commands()
    (row,) = _kinds(w, "alert_command_failed")
    assert "No such file" in row["detail"]["error"] or "FileNotFoundError" in row["detail"]["error"]


def test_a_spawn_error_never_reaches_the_caller(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, _log = _setup(w, tmp_path)

    def boom(*_a: object, **_k: object) -> None:
        raise OSError("fork failed")

    monkeypatch.setattr(subprocess, "Popen", boom)
    alert = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    assert alert["state"] == "open"  # the alert stands
    alerts.wait_for_commands()


def test_it_is_run_without_a_shell(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, _log = _setup(w, tmp_path)
    seen: dict = {}
    real = subprocess.Popen

    def spy(args, **kwargs):  # noqa: ANN001, ANN003, ANN202
        seen.update(kwargs, args=args)
        return real(args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    alerts.wait_for_commands()
    assert isinstance(seen["args"], list) and not seen.get("shell")


def test_a_string_command_is_refused_with_a_warning_and_is_off(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = write_config(tmp_path / "cfg-string", '[alerts]\nalert_command = "touch /tmp/never"\n')
    popen = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: popen.append(a) or None)
    with caplog.at_level(logging.WARNING):
        alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    assert popen == [] and "alert_command" in caplog.text


def test_only_config_toml_sets_it(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An environment variable and a fleet.yaml key are both ignored."""
    command, log = hook_command(tmp_path / "hook")
    monkeypatch.setenv("STRATA_ALERT_COMMAND", command)
    monkeypatch.setenv("ALERT_COMMAND", command)
    (w.root / "fleet.yaml").write_text(
        (w.root / "fleet.yaml").read_text() + "alert_command: [/bin/true]\n"
    )
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    assert _lines(log) == [] and _kinds(w, "alert_command_run") == []


def test_a_hostile_scope_id_reaches_the_env_verbatim_and_runs_nothing(
    w: ArchWorld, tmp_path: Path
) -> None:
    pwned = tmp_path / "PWNED"
    hostile = f"g_x; touch {pwned} $(id) `id`"
    cfg, log = _setup(w, tmp_path)
    alerts.raise_alert(
        w.rs, hostile, "context_loss_hold", {"rule": f"; touch {pwned}"}, config_path=cfg
    )
    (line,) = _lines(log)
    assert line["env"]["STRATA_ALERT_SCOPE"] == hostile  # verbatim
    assert line["stdin"]["scope_id"] == hostile
    assert line["argv"] == [str(log)]  # nothing from the alert in argv
    assert not pwned.exists() and not list(tmp_path.glob("PWNED*"))


# -- opened by the engine ------------------------------------------------------------------------


def test_a_context_loss_hold_through_the_engine_runs_the_command(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_v124_s6_alerts import _hold

    command, log = hook_command(tmp_path / "hook")
    use_config(monkeypatch, tmp_path / "cfg", f"[alerts]\n{command}")
    _hold(w)
    (line,) = _lines(log)
    assert line["stdin"]["trigger"] == "context_loss_hold"


def test_a_time_trigger_opened_by_an_event_runs_the_command(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command, log = hook_command(tmp_path / "hook")
    use_config(monkeypatch, tmp_path / "cfg", f"[alerts]\n{command}")
    fail_once(w)
    alerts.on_engine_event(w.rs, now=datetime.now(UTC) + timedelta(hours=25))
    assert len(open_alerts(w, "no_success_hours", own=True)) == 1
    (line,) = [x for x in _lines(log) if x["stdin"]["scope_id"] == w.scope_id]
    assert line["stdin"]["trigger"] == "no_success_hours"
    assert sys.executable  # (the hook ran under this interpreter)
