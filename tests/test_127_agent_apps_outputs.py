"""The B0 (#301, #333) comparison: CLI output is what it was before the refactor.

The files under ``tests/fixtures/agent_apps_127/`` were captured from the tree
before ``strata.agent_apps`` existed. Each case runs ``python -m strata`` in a
temp project with a temp HOME and CODEX_HOME, and compares stdout, stderr and
the exit code.

``python tests/test_127_agent_apps_outputs.py --write`` rewrites the files; do
that only when a change of this output is intended.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from strata import __version__

_REPO = Path(__file__).resolve().parents[1]
_GOLDEN = Path(__file__).parent / "fixtures" / "agent_apps_127"

_SELECTIONS = {
    "claude-code": ["--harness", "claude-code"],
    "codex": ["--harness", "codex"],
    "both": ["--harness", "claude-code", "--harness", "codex"],
    # flag order reversed: the next-steps lines keep their own order
    "both-reversed": ["--harness", "codex", "--harness", "claude-code"],
}

_HELP = {
    "help-strata": ["--help"],
    "help-register": ["register", "--help"],
    "help-unregister": ["unregister", "--help"],
    "help-launch": ["launch", "--help"],
    "help-set-default-harness": ["set-default-harness", "--help"],
    "error-unknown-register": ["register", "--harness", "nope"],
    "error-unknown-unregister": ["unregister", "--harness", "nope"],
    "error-unknown-launch": ["launch", "--harness", "nope"],
    "error-unknown-default": ["set-default-harness", "nope"],
    "launch-codex": ["launch", "--harness", "codex"],
}


def _run(args: list[str], root: Path) -> str:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_", "CODEX_"))
    }
    env.update(
        HOME=str(root / "home"),
        CODEX_HOME=str(root / "home" / ".codex"),
        PYTHONPATH=str(_REPO / "src"),
        PYTHONIOENCODING="utf-8",
        COLUMNS="80",
        NO_COLOR="1",
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "strata", *args],
        cwd=root / "project",
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    text = f"exit {done.returncode}\n--- stdout\n{done.stdout}--- stderr\n{done.stderr}"
    return text.replace(str(root), "<TMP>").replace(__version__, "<VERSION>")


def _project(base: Path) -> Path:
    root = base.resolve()
    (root / "home").mkdir(parents=True)
    (root / "project" / ".git").mkdir(parents=True)
    return root


def capture_help(name: str, base: Path) -> str:
    return _run(_HELP[name], _project(base))


def capture_wiring(selection: str, base: Path) -> str:
    """diff on a fresh project, register, diff again, unregister (dry, then real)."""
    root = _project(base)
    flags = _SELECTIONS[selection]
    steps = [
        ["register", "--diff", *flags],
        ["register", "--yes", *flags],
        ["register", "--diff", *flags],
        ["unregister", "--dry-run", *flags],
        ["unregister", "--dry-run"],
        ["unregister", *flags],
        ["register", "--diff", "--bootstrap-venv", *flags],
    ]
    return "".join(f"$ strata {' '.join(step)}\n{_run(step, root)}" for step in steps)


_posix_only = pytest.mark.skipif(sys.platform == "win32", reason="captured with POSIX paths")


@_posix_only
@pytest.mark.skipif(sys.version_info >= (3, 13), reason="argparse formats help differently")
@pytest.mark.parametrize("name", sorted(_HELP))
def test_help_and_errors_unchanged(name: str, tmp_path: Path) -> None:
    assert capture_help(name, tmp_path) == (_GOLDEN / f"{name}.txt").read_text("utf-8")


@_posix_only
@pytest.mark.parametrize("selection", sorted(_SELECTIONS))
def test_register_and_unregister_output_unchanged(selection: str, tmp_path: Path) -> None:
    golden = _GOLDEN / f"wiring-{selection}.txt"
    assert capture_wiring(selection, tmp_path) == golden.read_text("utf-8")


if __name__ == "__main__" and sys.argv[1:] == ["--write"]:
    _GOLDEN.mkdir(parents=True, exist_ok=True)
    for case, capture in [(n, capture_help) for n in _HELP] + [
        (s, capture_wiring) for s in _SELECTIONS
    ]:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = "wiring-" if capture is capture_wiring else ""
            (_GOLDEN / f"{prefix}{case}.txt").write_text(capture(case, Path(tmp)), "utf-8")
