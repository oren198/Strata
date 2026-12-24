"""The engine this suite runs against is this checkout's (1.25.1).

The plugin starts ``strata-mcp`` with a filtered environment, so ``PYTHONPATH`` never reaches the
server: it imports whatever Strata its interpreter has installed. A venv with an older engine
passed tests this tree would fail. Install this checkout (``pip install -e .``) before running.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import strata

REPO = Path(__file__).resolve().parents[3]
EXPECTED = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def _check(where: str, version: str, path: str) -> None:
    print(f"engine in the {where}: strata {version} from {path}")
    assert version == EXPECTED["version"], f"{where}: strata {version}, not {EXPECTED['version']}"
    assert Path(path).resolve().is_relative_to(REPO / "src"), f"{where}: not this checkout: {path}"


def test_the_test_process_imports_this_checkout() -> None:
    _check("test process", strata.__version__, strata.__file__)


def test_the_server_the_plugin_starts_imports_this_checkout(
    make_provider,  # noqa: ANN001
    strata_env: Path,
) -> None:
    make_provider()
    seen = json.loads((strata_env / "engine_under_test.json").read_text(encoding="utf-8"))
    _check("server subprocess", seen["version"], seen["path"])
