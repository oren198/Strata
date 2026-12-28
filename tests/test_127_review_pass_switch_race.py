"""#319: several writers of ``[review_pass] enabled`` at once record one act for each real change.

Each writer is its own process running ``strata config set``. The read of the switch is slowed, so
that without the lock every writer reads the old value before any of them writes."""

from __future__ import annotations

import contextlib
import fcntl
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from strata import migrator, stores
from strata import review_pass as rp
from strata.__main__ import main
from strata.fleet_config import fleet_file_lock
from strata.migrator import run_migrations
from strata.record_store import RecordStore
from tests.test_126_settings_engine import _client, project  # noqa: F401
from tests.test_127_review_pass_enable_act import KEY, _acts, store  # noqa: F401

SRC = str(Path(__file__).resolve().parents[1] / "src")
_WRITER = """
import sys, time
from pathlib import Path
from strata import review_pass
from strata.__main__ import main
read = review_pass.switch_is_on
def slow(*args):
    on = read(*args)
    time.sleep(0.2)
    return on
review_pass.switch_is_on = slow
Path(sys.argv[2]).write_text("")
while not Path(sys.argv[1]).exists():
    time.sleep(0.001)
sys.exit(main(["config", "set", "[review_pass] enabled", sys.argv[3]]))
"""


def _at_once(root: Path, values: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONPATH", SRC + os.pathsep + os.environ.get("PYTHONPATH", ""))
    go = root / "go"
    ready = [root / f"ready{i}" for i in range(len(values))]
    for flag in [go, *ready]:
        flag.unlink(missing_ok=True)
    running = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _WRITER, str(go), str(flag), value],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for flag, value in zip(ready, values, strict=True)
    ]
    while not all(flag.exists() for flag in ready):
        assert all(p.poll() is None for p in running), "a writer died before the start"
    go.write_text("")
    done = [(p, *p.communicate(timeout=60)) for p in running]
    assert [p.returncode for p, _o, _e in done] == [0] * len(values), [e[-300:] for *_, e in done]


def test_writers_that_turn_it_on_at_once_record_one_enable(
    project: Path,  # noqa: F811
    store: RecordStore,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _at_once(project.parent, ["true"] * 4, monkeypatch)

    assert _acts(store) == ["enable"]


def test_writers_that_turn_it_on_and_off_at_once_record_every_change(
    project: Path,  # noqa: F811
    store: RecordStore,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _round in range(3):
        _at_once(project.parent, ["true", "false", "true", "false"], monkeypatch)

        acts = _acts(store)
        # a change for every act, and the last one is what the file says
        assert acts == ["enable", "disable"] * (len(acts) // 2) + ["enable"] * (len(acts) % 2)
        assert rp.switch_is_on(project) == (len(acts) % 2 == 1)


def test_the_two_console_routes_at_once_record_one_enable(
    project: Path,  # noqa: F811
    store: RecordStore,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read = rp.switch_is_on
    first = threading.Barrier(2)

    def slow(*args: object) -> bool:
        on = read(*args)
        if not on:
            # without the lock both writers get here, both having read "off"
            with contextlib.suppress(threading.BrokenBarrierError):
                first.wait(timeout=1)
        return on

    monkeypatch.setattr(rp, "switch_is_on", slow)
    answers: list[int] = []
    with _client(project) as one, _client(project) as two:
        posts = (
            (one, "/settings", {"action": "set", "key": KEY, "value": "true"}),
            (two, "/review-pass/settings", {"enabled": True}),
        )

        def post(client: object, path: str, body: dict) -> None:
            answers.append(client.post(path, json=body).status_code)

        writers = [threading.Thread(target=post, args=args) for args in posts]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join(timeout=60)

    assert answers == [200, 200] and _acts(store) == ["enable"]


@pytest.mark.parametrize("command", ["enable", "disable"])
def test_the_command_and_a_console_write_at_once_keep_the_acts_in_the_files_order(
    project: Path,  # noqa: F811
    store: RecordStore,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    other = command == "disable"  # the Console asks for the opposite
    if command == "disable":
        assert main(["review-pass", "enable"]) == 0
    write, wrote = rp.set_switch, threading.Event()

    def slow(*args: object, **kwargs: object) -> None:
        write(*args, **kwargs)
        wrote.set()  # the file is written, the act is not yet
        time.sleep(0.5)

    monkeypatch.setattr(rp, "set_switch", slow)
    codes: list[int] = []
    with _client(project) as client:
        running = threading.Thread(target=lambda: codes.append(main(["review-pass", command])))
        running.start()
        assert wrote.wait(timeout=60)
        answer = client.post("/review-pass/settings", json={"enabled": other})
        running.join(timeout=60)

    assert codes == [0] and answer.status_code == 200, answer.text
    assert rp.switch_is_on(project) is other
    words = {True: "enable", False: "disable"}
    before = ["enable"] if command == "disable" else []
    assert _acts(store) == [*before, command, words[other]]


def _lock_is_free(config: Path) -> bool:
    """Whether another thread can take the config file's lock now."""
    free: list[bool] = []

    def attempt() -> None:
        with config.with_name(config.name + ".lock").open("a") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                free.append(False)
            else:
                free.append(True)
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    other = threading.Thread(target=attempt)
    other.start()
    other.join(timeout=60)
    return free[0]


@pytest.mark.parametrize(
    "argv",
    [
        ["config", "set", KEY, "true"],
        ["config", "unset", KEY],
        ["review-pass", "enable"],
        ["review-pass", "disable"],
    ],
    ids=lambda argv: " ".join(argv[:2]),
)
def test_the_config_lock_is_not_held_while_the_store_is_migrated(
    project: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
) -> None:
    free: list[bool] = []

    def migrate(*args: object, **kwargs: object) -> list[str]:
        free.append(_lock_is_free(project))
        return run_migrations(*args, **kwargs)

    monkeypatch.setattr(migrator, "run_migrations", migrate)  # `config` imports it when it runs
    monkeypatch.setattr(stores, "run_migrations", migrate)  # `review-pass` has it bound already

    assert main(argv) == 0

    assert free and all(free), free


def test_the_lock_probe_sees_a_held_lock(project: Path) -> None:  # noqa: F811
    with fleet_file_lock(project):
        assert _lock_is_free(project) is False
    assert _lock_is_free(project) is True
