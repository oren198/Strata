"""The docs check for environment variables (website/docs_checks.py, `check_environment`)."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"

pytestmark = pytest.mark.skipif(
    not (WEBSITE / "docs_checks.py").exists(), reason="website/ is not shipped in the sdist"
)


@pytest.fixture(scope="module")
def checks():
    if str(WEBSITE) not in sys.path:
        sys.path.insert(0, str(WEBSITE))
    return importlib.import_module("docs_checks")


def test_names_built_from_settings_fields_and_their_aliases_are_found(checks) -> None:
    names = checks.environment_names()
    # no string in settings.py spells the first one: pydantic builds it from the field's name
    assert names["STRATA_RECORD_PAGE_SIZE"] == "src/strata/settings.py"
    assert {"JUDGE_API_KEY", "STRATA_JUDGE_API_KEY", "STRATA_FLEET_CONFIG"} <= set(names)
    # an alias replaces the built name, so this one is never read
    assert "STRATA_FLEET_CONFIG_PATH" not in names


def test_every_way_the_engine_looks_a_name_up_is_found(checks, tmp_path) -> None:
    (tmp_path / "keys.py").write_text('HELD = "IN_A_CONSTANT"\n', encoding="utf-8")
    (tmp_path / "reads.py").write_text(
        "import os\n"
        'os.environ.get("BY_GET")\n'
        'os.environ["BY_INDEX"]\n'
        '"BY_IN" in os.environ\n'
        'os.getenv("BY_GETENV")\n'
        "os.environ.get(keys.HELD)\n"
        "def f(env):\n"
        '    return env.get("FROM_A_MAPPING")\n'
        'def g(key="STRATA_PASSED_AROUND"):\n'
        '    return {"NOT_A_NAME": "STRATA_"}.get("NOT_READ")\n',
        encoding="utf-8",
    )
    found = {n for n, where in checks.environment_names(tmp_path).items() if "reads.py" in where}
    assert found == {
        "BY_GET",
        "BY_INDEX",
        "BY_IN",
        "BY_GETENV",
        "IN_A_CONSTANT",
        "FROM_A_MAPPING",
        "STRATA_PASSED_AROUND",
    }


def test_a_missing_variable_fails_and_says_where_to_add_it(checks) -> None:
    names = {"STRATA_A": "src/strata/a.py", "STRATA_B": "src/strata/b.py"}
    # part of a longer name, or outside a code span, is not a description
    reference = "`STRATA_A` is set. `STRATA_B_C` is another, STRATA_B is not."
    errors = checks.check_environment(reference, names, known=set())
    assert len(errors) == 1
    assert "`STRATA_B`" in errors[0] and "src/strata/b.py" in errors[0]
    assert "Environment variables" in errors[0]


def test_a_known_environment_gap_passes_until_it_is_documented(checks) -> None:
    names, gap = {"STRATA_A": "src/strata/a.py"}, checks.Item("env", "STRATA_A")
    assert checks.check_environment("", names, known={gap}) == []
    stale = checks.check_environment("`STRATA_A`", names, known={gap})
    assert len(stale) == 1 and "Delete that line from website/known-gaps.txt" in stale[0]


def test_taking_a_setting_out_of_the_reference_fails(checks) -> None:
    reference = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
    assert checks.check_environment(reference) == []
    without = reference.replace("STRATA_RECORD_PAGE_SIZE", "")
    errors = checks.check_environment(without)
    assert len(errors) == 1 and "`STRATA_RECORD_PAGE_SIZE`" in errors[0]
