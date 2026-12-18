"""strata.memory_settings: the one loader for the memory settings in ``.strata/config.toml``.

Rules (plan 1.24.0, "Settings rule"): a missing file, section or key is the documented default; a
bad value is rejected with a warning and the default (load-lenient, ADR 0010 D5); the file is
re-read only when it changes (mtime and size are the cache key); environment variables never set
these values.
"""

from __future__ import annotations

import logging
import os
import tomllib
from pathlib import Path

import pytest

from strata import memory_settings as ms

INT = ms.SettingSpec(name="demo_words", section="memory", default=300, kind="int", minimum=0)
BOOL = ms.SettingSpec(name="demo_flag", section="notices", default=True, kind="bool")
CHOICE = ms.SettingSpec(
    name="demo_mode", section="fleet", default="auto", kind="str", choices=("auto", "manual")
)


def _config(tmp_path: Path, text: str | None) -> Path:
    path = tmp_path / ".strata" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return path


# -- defaults ---------------------------------------------------------------------------------


def test_a_missing_file_is_every_default(tmp_path) -> None:  # noqa: ANN001
    path = _config(tmp_path, None)
    assert ms.read(path, INT) == 300
    assert ms.read(path, BOOL) is True
    assert ms.read(path, CHOICE) == "auto"


def test_a_missing_section_or_key_is_the_default(tmp_path) -> None:  # noqa: ANN001
    path = _config(tmp_path, 'db = "x"\n[memory]\nother = 5\n')
    assert ms.read(path, INT) == 300  # section present, key absent
    assert ms.read(path, BOOL) is True  # section absent


def test_no_path_at_all_is_the_default() -> None:
    assert ms.read(None, INT) == 300


# -- a changed value takes effect -------------------------------------------------------------


def test_a_value_in_the_file_takes_effect(tmp_path) -> None:  # noqa: ANN001
    path = _config(
        tmp_path,
        '[memory]\ndemo_words = 123\n[notices]\ndemo_flag = false\n[fleet]\ndemo_mode = "manual"\n',
    )
    assert ms.read(path, INT) == 123
    assert ms.read(path, BOOL) is False
    assert ms.read(path, CHOICE) == "manual"


def test_zero_is_a_value_not_a_missing_key(tmp_path) -> None:  # noqa: ANN001
    assert ms.read(_config(tmp_path, "[memory]\ndemo_words = 0\n"), INT) == 0


# -- bad values: a warning and the default ----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "spec"),
    [
        ('[memory]\ndemo_words = "many"\n', INT),
        ("[memory]\ndemo_words = true\n", INT),  # a bool is not a count
        ("[memory]\ndemo_words = -1\n", INT),  # below the minimum
        ("[memory]\ndemo_words = 1.5\n", INT),
        ("[notices]\ndemo_flag = 1\n", BOOL),
        ('[fleet]\ndemo_mode = "turbo"\n', CHOICE),
        ("[fleet]\ndemo_mode = 3\n", CHOICE),
    ],
)
def test_a_bad_value_is_rejected_with_a_warning_and_the_default(
    tmp_path, caplog, text, spec
) -> None:  # noqa: ANN001
    caplog.set_level(logging.WARNING)
    path = _config(tmp_path, text)
    assert ms.read(path, spec) == spec.default
    assert any(spec.name in m and "default" in m for m in caplog.messages)


def test_a_broken_file_is_every_default_with_one_warning(tmp_path, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.WARNING)
    path = _config(tmp_path, "[memory\nbroken")
    assert ms.read(path, INT) == 300 and ms.read(path, BOOL) is True
    assert sum("config.toml" in m for m in caplog.messages) == 1


def test_a_bad_value_warns_once_not_on_every_read(tmp_path, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.WARNING)
    path = _config(tmp_path, '[memory]\ndemo_words = "many"\n')
    for _ in range(5):
        ms.read(path, INT)
    assert len([m for m in caplog.messages if "demo_words" in m]) == 1


# -- the cache: the file's mtime -------------------------------------------------------------


def test_a_changed_file_is_read_again(tmp_path) -> None:  # noqa: ANN001
    path = _config(tmp_path, "[memory]\ndemo_words = 10\n")
    assert ms.read(path, INT) == 10
    path.write_text("[memory]\ndemo_words = 20\n", encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    assert ms.read(path, INT) == 20


def test_an_unchanged_file_is_parsed_once(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    path = _config(tmp_path, "[memory]\ndemo_words = 10\n")
    real = tomllib.loads
    calls: list[int] = []

    def counting(text, *a, **k):  # noqa: ANN001, ANN002, ANN003, ANN202
        calls.append(1)
        return real(text, *a, **k)

    monkeypatch.setattr(ms.tomllib, "loads", counting)
    for _ in range(4):
        assert ms.read(path, INT) == 10
    assert len(calls) == 1


def test_a_deleted_file_goes_back_to_the_default(tmp_path) -> None:  # noqa: ANN001
    path = _config(tmp_path, "[memory]\ndemo_words = 10\n")
    assert ms.read(path, INT) == 10
    path.unlink()
    assert ms.read(path, INT) == 300


# -- where the file is, and what does not set a value -----------------------------------------


def test_the_project_file_is_found_by_walking_up(tmp_path) -> None:  # noqa: ANN001
    _config(tmp_path, "[memory]\ndemo_words = 77\n")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert ms.find_config(deep) == tmp_path / ".strata" / "config.toml"
    assert ms.read(ms.find_config(deep), INT) == 77


def test_find_config_is_none_without_a_project(tmp_path) -> None:  # noqa: ANN001
    assert ms.find_config(tmp_path / "nowhere", stop_at=tmp_path) is None


def test_an_environment_variable_never_sets_a_value(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("DEMO_WORDS", "5")
    monkeypatch.setenv("STRATA_DEMO_WORDS", "5")
    assert ms.read(_config(tmp_path, None), INT) == 300


def test_the_registry_holds_a_setting_once() -> None:
    spec = ms.SettingSpec(name="demo_registry_once", section="memory", default=1, kind="int")
    assert ms.register(spec) is spec
    with pytest.raises(ValueError, match="demo_registry_once"):
        ms.register(ms.SettingSpec(name="demo_registry_once", section="x", default=2, kind="int"))
    assert ms.REGISTRY["demo_registry_once"] is spec
    del ms.REGISTRY["demo_registry_once"]
