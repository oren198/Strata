"""Shared helpers for the slice 5a (alerts) tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from strata import alerts
from tests.test_v124_2a_guard import ArchWorld, _answer, _no_condense, _run, _set_context, text  # noqa: F401


def write_config(root: Path, body: str) -> Path:
    """A ``.strata/config.toml`` under *root* (a fresh directory each call)."""
    path = root / ".strata" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def use_config(monkeypatch: pytest.MonkeyPatch, root: Path, body: str) -> Path:
    """Make the engine's project config resolve to a config.toml with *body*."""
    path = write_config(root, body)
    monkeypatch.chdir(root)
    return path


def fail_once(w: ArchWorld) -> None:
    """One contribution whose judge call fails: a failed outcome and a waiting contribution."""
    from strata.app import JudgeUnavailable

    try:
        _run(w, [RuntimeError("the judge is unreachable")])
    except JudgeUnavailable:
        return
    raise AssertionError("the judge failure did not surface")


def open_alerts(w: ArchWorld, trigger: str | None = None, *, own: bool = False) -> list[dict]:
    """The open alerts, optionally of one trigger and (``own``) only for the world's root scope
    (its child has a refresh contribution of its own that waits by design)."""
    rows = alerts.list_alerts(w.rs)
    return [
        r
        for r in rows
        if (trigger is None or r["trigger"] == trigger) and (not own or r["scope_id"] == w.scope_id)
    ]


#: A hook script: appends one JSON line (argv, stdin, STRATA_ALERT_* env) per run.
HOOK = """
import json, os, sys
payload = sys.stdin.read()
line = {
    "argv": sys.argv[1:],
    "stdin": json.loads(payload) if payload else None,
    "env": {k: v for k, v in os.environ.items() if k.startswith("STRATA_ALERT_")},
}
with open(sys.argv[1], "a") as fh:
    fh.write(json.dumps(line) + "\\n")
"""


def hook_command(root: Path, *, script: str = HOOK) -> tuple[str, Path]:
    """TOML text for an ``alert_command`` argv list that runs :data:`HOOK`, and its log path."""
    root.mkdir(parents=True, exist_ok=True)
    py = root / "hook.py"
    py.write_text(script, encoding="utf-8")
    log = root / "hook.log"
    argv = [sys.executable, str(py), str(log)]
    items = ", ".join('"' + a.replace("\\", "\\\\") + '"' for a in argv)
    return f"alert_command = [{items}]\n", log
