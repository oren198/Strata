"""Suite-wide test isolation guards.

`strata register` / `strata unregister` fall back to
:func:`strata.install.detect_harnesses` when no explicit ``--harness`` flag
is given, and Codex wiring reads/writes ``$CODEX_HOME/config.toml``
(default ``~/.codex/config.toml`` when ``$CODEX_HOME`` is unset). Before this
fixture existed, a test that forgot to pin harness selection or
``$CODEX_HOME`` could fall through to real-machine detection and land a
write in the developer's actual ``~/.codex/config.toml`` — the suite once
did exactly that.

This autouse fixture is a structural backstop, not a substitute for tests
that care about the real values: it

  (a) monkeypatches ``strata.install.detect_harnesses`` to return ``[]``, so
      any code path that resolves harnesses via detection (and not an
      explicit ``--harness``/``harness=[...]`` pin) falls back to
      claude-code-only instead of fanning out onto whatever happens to be
      installed on the machine running the suite, and
  (b) points ``$CODEX_HOME`` at a private location under this test's own
      ``tmp_path``, so any code path that still reaches for the Codex
      config default never finds — or writes to — the real one.

Both are plain defaults, applied via ``monkeypatch``: a test that requests
its own ``codex_home`` fixture (tests/test_register_codex.py,
tests/test_register_multi_harness.py) or otherwise calls
``monkeypatch.setenv("CODEX_HOME", ...)`` / ``monkeypatch.setattr(install,
"detect_harnesses", ...)`` itself simply overrides these defaults from
within the test body, which always runs after fixture setup — no marker
needed. A test that must exercise the real, unpatched machine (there are
none today) can opt out with ``@pytest.mark.real_machine``.
"""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

from strata import install


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "weaker_cases(*ids): cases that use no_weaker_claim")
    config.addinivalue_line(
        "markers",
        "real_machine: opt this test out of the autouse harness/CODEX_HOME isolation guard "
        "(tests/conftest.py) so it can exercise real-machine detection/env.",
    )


@pytest.fixture(autouse=True)
def _isolate_harness_detection_and_codex_home(
    request: pytest.FixtureRequest,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Structural guard: never detect or write against the real machine.

    See module docstring. Skipped only for tests marked ``real_machine``.
    """
    if request.node.get_closest_marker("real_machine") is not None:
        return

    monkeypatch.setattr(install, "detect_harnesses", lambda *a, **k: [])
    # `strata doctor` probes the resolved judge over the network; never in the suite.
    # Tests of the probe call `_probe_judge_live` with a fake client.
    import strata.__main__ as _cli

    monkeypatch.setattr(_cli, "_probe_judge", lambda resolved: None)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "_autouse_codex_home_guard"))

    # (d) The `strata` on PATH is the install running the suite. `strata doctor`
    # fails when the `strata` that PATH resolves to is not the one that registered
    # the project (issue #207), and register records the install beside the running
    # interpreter; on a machine with another strata first on PATH (a pipx install)
    # that comparison would depend on whoever runs the suite. Tests of the check
    # itself set their own PATH.
    bin_dir = os.path.dirname(sys.executable)
    monkeypatch.setenv("PATH", bin_dir + os.pathsep + os.environ.get("PATH", ""))

    # (c) Run each test from a private directory (issue #181).
    #
    # ``project_config.load_project_config`` walks UP from the current
    # working directory looking for ``.strata/config.toml``, and
    # ``resolve_storage_paths`` gives whatever it finds precedence over env
    # settings. With the suite's cwd inside a checkout that has been
    # registered against itself — which the README encourages for
    # dogfooding — every test that resolves storage without an explicit
    # override finds the developer's real config and reads their live store.
    # On 2026-08-31 that produced 23 failures in tests/test_app.py alone,
    # asserting against the developer's own scope ids.
    #
    # tmp_path is empty and its ancestors are pytest's own tmp root, so the
    # walk-up terminates having found nothing — the same state a bare
    # machine is in. Tests that want a project config still build one and
    # pass its path explicitly; only the ambient default is pinned.
    guard_cwd = tmp_path / "_autouse_cwd_guard"
    guard_cwd.mkdir(exist_ok=True)
    monkeypatch.chdir(guard_cwd)


@pytest.fixture
def relation_stub(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """1.25 B5: an unreadable relation answer now leaves the note pending, and the older judge
    stubs answer the relation call with the verdict (or nothing). For tests whose point is NOT the
    relation: such an answer is read as "touches no rule" (what "unreadable, so admit" gave
    them). Set ``relation_stub[rule_id] = relation`` to answer otherwise. A readable answer, and a
    transport failure, pass through unchanged."""
    from strata import scope_manager  # noqa: PLC0415

    per_rule: dict[str, str] = {}
    original = scope_manager.ScopeManager._reask_create

    def answer() -> SimpleNamespace:
        rows = [
            {"rule_id": rule, "relation": relation, "names_specific_occurrence": False}
            for rule, relation in per_rule.items()
        ]
        block = SimpleNamespace(type="tool_use", id="toolu_stub", input={"rules": rows})
        return SimpleNamespace(content=[block], stop_reason="tool_use", usage=None)

    def stubbed(manager: object, **kwargs: object) -> object:
        try:
            response = original(manager, **kwargs)
            given = manager._extract_tool_use_block(response).input
        except scope_manager.InheritedReaskUnavailable:
            raise
        except Exception:  # noqa: BLE001 — a stub that has no answer for this call
            return answer()
        if isinstance(given, dict) and {"rules", "kind", "relation"} & given.keys():
            return response
        return answer()

    monkeypatch.setattr(scope_manager.ScopeManager, "_reask_create", stubbed)
    return per_rule


@pytest.fixture
def no_weaker_claim(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Answers #321's new question, ``compare_rule_strength``, with "no weakness claimed".

    For tests written before that question whose scripted judge cannot answer it: without an
    answer the note waits, and the test's own point is never reached. Only that question is
    stubbed; every other call reaches the test's own judge. ``weaker_cases`` names the parameter
    cases that need it, so the other cases keep the real path. Not autouse, on purpose."""
    marker = request.node.get_closest_marker("weaker_cases")
    if marker is not None and request.node.callspec.id not in marker.args:
        return
    from strata import scope_manager  # noqa: PLC0415

    monkeypatch.setattr(
        scope_manager.ScopeManager, "_compare_strength", lambda self, note, rule: (False, None)
    )


@pytest.fixture
def batches_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """#317: batches are off in 1.26; this reaches the batch path, which stays for #144."""
    monkeypatch.setattr("strata.app.BATCHES_ENABLED", True)


@pytest.fixture
def set_aside_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """#322: switched on, the set-aside check asks the judge one more question for each admitted
    context note. It ships off by default; this pins it ``off`` in this process for tests written
    before it, whose judge stubs or call counts have no room for that question. Not autouse."""
    from strata import set_aside  # noqa: PLC0415

    monkeypatch.setattr(set_aside, "mode", lambda config_path: set_aside.OFF)


@pytest.fixture
def set_aside_off_child(set_aside_off, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``set_aside_off``, and the same in a Python process the test starts, through a
    ``sitecustomize`` on its ``PYTHONPATH``. Only for the upgrade tests that need it."""
    child = tmp_path / "_set_aside_off"
    child.mkdir()
    (child / "sitecustomize.py").write_text(
        "try:\n"
        "    from strata import set_aside\n"
        "except ImportError:  # a release that has no check\n"
        "    pass\n"
        "else:\n"
        "    set_aside.mode = lambda config_path: set_aside.OFF\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(child), prepend=os.pathsep)
