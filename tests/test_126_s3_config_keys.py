"""1.26 S3: fifteen settings that only the environment set get a ``.strata/config.toml`` key. The
file wins only where it has the key; nothing changes for an install that sets none."""

from __future__ import annotations

import importlib
import json
import logging
from pathlib import Path

import pytest

from strata import judge_usage, memory_settings
from strata.__main__ import main
from strata.freshness import strict_enabled
from strata.install import CONFIG_TOML
from strata.settings import Settings, get_settings


class _Later:
    """A module imported when used, so that on a base without it each test fails on its own."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __getattr__(self, attribute: str) -> object:
        return getattr(importlib.import_module(self.name), attribute)


config_report = _Later("strata.config_report")
file_settings = _Later("strata.file_settings")
#: what `strata register` writes beside the three paths
REGISTERED = (
    '\n[freshness]\nstrict = true\n\n[launch]\ndefault_harness = "claude"\n'
    '\n[install]\nexecutable = "/usr/bin/strata"\nversion = "1.25.1"\n'
)
ADDRESS = "http://localhost:9999/api"
#: environment name -> (Settings field, environment text, value)
ENV = {
    "STRATA_MANAGER_MODEL": ("manager_model", "env-model", "env-model"),
    "STRATA_JUDGE_PROVIDER": ("judge_provider", "EnvCo", "EnvCo"),
    "STRATA_JUDGE_BASE_URL": ("judge_base_url", ADDRESS, ADDRESS),
    "STRATA_JUDGE_DAILY_TOKEN_CAP": ("judge_daily_token_cap", "111", 111),
    "STRATA_JUDGMENT_BATCH_CAP": ("judgment_batch_cap", "7", 7),
    "STRATA_SUMMARY_MAX_WORDS": ("summary_max_words", "601", 601),
    "STRATA_PUBLICATION_MAX_WORDS": ("publication_max_words", "602", 602),
    "STRATA_WINDOW_VERBATIM_TAIL": ("window_verbatim_tail", "4", 4),
    "STRATA_RECENCY_WINDOW_SIZE": ("recency_window_size", "21", 21),
    "STRATA_IMPLIED_PURPOSE_MIN_WORDS": ("implied_purpose_min_words", "51", 51),
    "STRATA_MIGRATION_LOCK_TIMEOUT_S": ("migration_lock_timeout_s", "9", 9.0),
    "STRATA_RECORD_PAGE_SIZE": ("record_page_size", "22", 22),
    "STRATA_SESSION_IDLE_WINDOW_SECONDS": ("session_idle_window_seconds", "33", 33),
}
FILE = """
[judge]
model = "file-model"
provider = "FileCo"
daily_token_cap = 222
batch_cap = 8
[memory]
summary_max_words = 701
publication_max_words = 702
window_verbatim_tail = 5
recency_window_size = 23
implied_purpose_min_words = 52
[store]
migration_lock_timeout_s = 10
[console]
record_page_size = 24
[freshness]
idle_window_seconds = 34
"""
FILE_VALUES = {
    "manager_model": "file-model",
    "judge_provider": "FileCo",
    "judge_daily_token_cap": 222,
    "judgment_batch_cap": 8,
    "summary_max_words": 701,
    "publication_max_words": 702,
    "window_verbatim_tail": 5,
    "recency_window_size": 23,
    "implied_purpose_min_words": 52,
    "migration_lock_timeout_s": 10.0,
    "record_page_size": 24,
    "session_idle_window_seconds": 34,
}
KEYS = ("STRATA_JUDGE_API_KEY", "JUDGE_API_KEY", "STRATA_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """A working directory with no config and none of the settings in the environment."""
    for name in (*ENV, *KEYS, "JUDGE_MODEL", "JUDGE_PROVIDER", "JUDGE_BASE_URL",
                 "STRATA_FRESHNESS_STRICT", "STRATA_JUDGE_PRICE_TABLE",
                 "STRATA_EVALUATOR_MODEL", "STRATA_DB_PATH", "STRATA_SUMMARIES_DIR",
                 "STRATA_FLEET_CONFIG"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    memory_settings._WARNED.clear()
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _write(root: Path, text: str) -> Path:
    path = root / ".strata" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(CONFIG_TOML + text, encoding="utf-8")
    return path


def _set_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, (_field, text, _value) in ENV.items():
        monkeypatch.setenv(name, text)


def _values(settings: Settings) -> dict[str, object]:
    return {field: getattr(settings, field) for field, _t, _v in ENV.values()}


FROM_ENV = {field: value for field, _text, value in ENV.values()}


@pytest.mark.parametrize("config", [None, REGISTERED], ids=["no config", "registered today"])
def test_the_environment_alone_gives_the_values_it_always_gave(
    project: Path, monkeypatch: pytest.MonkeyPatch, config: str | None
) -> None:
    if config is not None:
        _write(project, config)
    _set_env(monkeypatch)
    assert _values(Settings()) == FROM_ENV
    assert judge_usage.configured_daily_token_cap() == 111


def test_dotenv_alone_gives_the_values_it_always_gave(project: Path) -> None:
    (project / ".env").write_text("".join(f"{n}={t}\n" for n, (_f, t, _v) in ENV.items()))
    assert _values(Settings()) == FROM_ENV


def test_the_strict_override_stays_above_the_file(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(project, "[freshness]\nstrict = true\n")
    monkeypatch.setenv("STRATA_FRESHNESS_STRICT", "0")
    assert strict_enabled({"STRATA_FRESHNESS_STRICT": "0"}, project) is False
    (row,) = [r for r in config_report.rows() if r["key"] == "[freshness] strict"]
    assert row["value"] == "False" and row["note"] == "overridden by STRATA_FRESHNESS_STRICT"


def test_a_file_key_beats_the_environment_and_is_marked(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(project, FILE)
    _set_env(monkeypatch)
    monkeypatch.delenv("STRATA_JUDGE_BASE_URL")
    values = _values(Settings())
    assert {k: values[k] for k in FILE_VALUES} == FILE_VALUES
    assert judge_usage.configured_daily_token_cap() == 222
    assert main(["config", "show", "--json"]) == 0
    table = {r["key"]: r for r in json.loads(capsys.readouterr().out)["settings"]}
    row = table["[memory] summary_max_words"]
    assert (row["value"], row["source"]) == ("701", "file")
    assert row["ignored"] == "environment STRATA_SUMMARY_MAX_WORDS=601"


def test_a_bad_file_value_falls_back_to_the_environment_with_one_warning(
    project: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _write(project, '[memory]\nsummary_max_words = "lots"\n[judge]\ndaily_token_cap = -1\n')
    _set_env(monkeypatch)
    with caplog.at_level(logging.WARNING):
        assert Settings().summary_max_words == 601 and Settings().summary_max_words == 601
        assert judge_usage.configured_daily_token_cap() == 111
    assert len([m for m in caplog.messages if "summary_max_words" in m]) == 1


def test_doctor_lists_a_newly_active_key_once_with_what_it_overrides(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(project, "[memory]\nsummary_max_words = 701\n")
    monkeypatch.setenv("STRATA_SUMMARY_MAX_WORDS", "601")
    assert config_report.file_key_notes() == [
        "[memory] summary_max_words = 701 is read from the config file; "
        "overrides environment STRATA_SUMMARY_MAX_WORDS=601"
    ]


def test_an_api_key_in_the_file_is_ignored_with_a_warning(
    project: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _write(project, '[judge]\napi_key = "sk-or-secret"\n')
    with caplog.at_level(logging.WARNING):
        assert Settings().effective_judge_key is None
        notes = config_report.file_key_notes()
    assert "[judge] api_key is ignored: keys are not read from the file" in notes
    assert "secret" not in " ".join([*caplog.messages, *notes])


def test_memory_settings_keys_are_never_read_from_the_environment(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_DIGEST_DAYS", "99")
    path = _write(project, "")
    assert memory_settings.read(path, memory_settings.DIGEST_DAYS) == 7


def test_a_running_process_sees_a_reread_key_and_not_a_restart_only_one(project: Path) -> None:
    _write(project, '[judge]\nmodel = "first"\n[console]\nrecord_page_size = 30\n')
    settings = get_settings()
    assert (settings.manager_model, settings.record_page_size) == ("first", 30)
    _write(project, '[judge]\nmodel = "second-model"\n[console]\nrecord_page_size = 4000\n')
    assert (settings.manager_model, settings.record_page_size) == ("first", 4000)
    _write(project, "")
    assert settings.record_page_size == 20


def test_a_constructor_argument_still_wins_over_the_file(project: Path) -> None:
    _write(project, '[judge]\nmodel = "file-model"\n[console]\nrecord_page_size = 30\n')
    settings = Settings(manager_model="given", record_page_size=5)
    assert (settings.manager_model, settings.record_page_size) == ("given", 5)


def test_the_registry_and_the_reference_table_list_the_same_keys() -> None:
    reference = (Path(__file__).parents[1] / "REFERENCE.md").read_text(encoding="utf-8")
    section = reference.split("#### Settings the config file can set (1.26)")[1].split("\n#")[0]
    listed = [line.split("`")[1] for line in section.splitlines() if line.startswith("| `")]
    assert listed == [spec.dotted for spec in file_settings.FILE_KEYS]
    assert len(listed) == 15


@pytest.mark.parametrize("name", KEYS)
@pytest.mark.parametrize("where", ["environment", "dotenv"])
def test_a_file_address_is_ignored_while_any_key_is_set(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    name: str,
    where: str,
) -> None:
    _write(project, '[judge]\nbase_url = "http://elsewhere.example/api"\n')
    if where == "environment":
        monkeypatch.setenv(name, "sk-or-x")
    else:
        (project / ".env").write_text(f"{name}=sk-or-x\n")
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            assert "elsewhere" not in str(Settings().judge_base_url)
        overlaid = file_settings.overlay_env(dict(__import__("os").environ))
    assert "STRATA_JUDGE_BASE_URL" not in overlaid
    assert len([m for m in caplog.messages if "elsewhere.example" in m]) == 1


def test_a_file_address_serves_a_keyless_judge(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(project, f'[judge]\nbase_url = "{ADDRESS}"\n')
    assert Settings().judge_base_url == ADDRESS
    assert file_settings.overlay_env({})["STRATA_JUDGE_BASE_URL"] == ADDRESS
    monkeypatch.setenv("JUDGE_BASE_URL", "http://from-env/api")
    assert Settings().judge_base_url == "http://from-env/api"


def test_the_start_lines_name_model_provider_and_cap_with_their_sources(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(project, '[judge]\nmodel = "file-model"\nprovider = "FileCo"\n')
    _set_env(monkeypatch)
    assert config_report.judge_lines() == [
        "Judge model: file-model (file)",
        "Judge provider: FileCo (file)",
        "Judge daily token cap: 111 (environment STRATA_JUDGE_DAILY_TOKEN_CAP)",
    ]


def test_none_lifts_an_environment_cap_and_zero_still_refuses(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_JUDGE_DAILY_TOKEN_CAP", "111")
    _write(project, '[judge]\ndaily_token_cap = "none"\n')
    assert judge_usage.configured_daily_token_cap() is None
    assert Settings().judge_daily_token_cap is None
    assert config_report.judge_lines()[2] == "Judge daily token cap: none (no limit) (file)"
    _write(project, "[judge]\ndaily_token_cap = 0\n")
    assert judge_usage.configured_daily_token_cap() == 0


def test_the_price_table_and_evaluator_model_keys(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "prices.json").write_text('{"m": {"input_per_million": 1, "output_per_million": 2}}')
    _write(project, '[judge]\nprice_table = "prices.json"\n[freshness]\nevaluator_model = "e1"\n')
    monkeypatch.setenv("STRATA_JUDGE_PRICE_TABLE", "/nowhere.json")
    assert judge_usage.load_price_table()[0] == {"m": (1.0, 2.0)}
    assert (
        file_settings.overlay_env({"STRATA_EVALUATOR_MODEL": "e0"})["STRATA_EVALUATOR_MODEL"]
        == "e1"
    )
