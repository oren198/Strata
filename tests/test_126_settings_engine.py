"""S4: one view of every setting, and the only writer of `.strata/config.toml`.

No judge is called.
"""

from __future__ import annotations

import json
import os
import threading
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

# imported before any test: a first import inside a test keeps that test's guarded project loader
import strata.config_report  # noqa: F401
from strata import file_settings, memory_settings
from strata.__main__ import _build_parser, cmd_register, main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.settings import Settings, get_settings

SECRET = "sk-or-v1-0123456789abcdef0123456789abcdef"
READ_ONLY = (
    "[judge] base_url",
    "[alerts] alert_command",
    "[alerts] alert_command_env_pass",
    "[console] require_token",
    "[console] accept_network_risk",
    "[console] allowed_hosts",
    "db",
    "fleet_yaml",
    "summaries_dir",
    "judge API key",
    "Anthropic API key",
)


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    for name in list(os.environ):
        if name.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_")):
            monkeypatch.delenv(name)
    (tmp_path / ".git").mkdir()
    args = _build_parser().parse_args(["register", str(tmp_path), "--harness", "claude-code"])
    assert cmd_register(args) == 0
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield tmp_path / ".strata" / "config.toml"
    get_settings.cache_clear()


def _rows() -> dict[str, dict]:
    from strata.settings_view import view

    return {r["key"]: r for r in view()}


def _set(key: str, value: str):  # noqa: ANN202
    from strata.config_write import set_setting

    return set_setting(key, value)


def _data(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _cli(capsys: pytest.CaptureFixture, *argv: str) -> tuple[int, str]:
    capsys.readouterr()
    code = main(["config", *argv])
    out = capsys.readouterr()
    return code, out.out + out.err


# -- the view -----------------------------------------------------------------


def test_every_registered_and_file_setting_has_a_row_with_a_plain_name_and_default(
    project: Path,
) -> None:
    rows = _rows()
    keys = [f"[{s.section}] {n}" for n, s in memory_settings.REGISTRY.items()]
    keys += [spec.dotted for spec in file_settings.FILE_KEYS]

    for key in keys:
        row = rows[key]
        assert row["title"] and "_" not in row["title"], key
        assert row["group"] and row["default"] != "", key
        assert row["source"] == "default" and row["changed"] is False, key


def test_a_row_says_where_its_value_comes_from(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_PUBLICATION_MAX_WORDS", "700")
    row = _rows()["[memory] publication_max_words"]
    assert (row["value"], row["source"]) == ("700", "environment STRATA_PUBLICATION_MAX_WORDS")
    assert row["can_copy"] is True and row["default"] == "500" and row["changed"] is True

    _set("[memory] publication_max_words", "900")
    row = _rows()["[memory] publication_max_words"]
    assert (row["value"], row["source"]) == ("900", "file")
    assert row["ignored"] == "environment STRATA_PUBLICATION_MAX_WORDS=700"
    assert row["can_copy"] is False


def test_read_only_rows_say_how_to_change_them(project: Path) -> None:
    rows = _rows()

    for key in READ_ONLY:
        assert rows[key]["editable"] is False and rows[key]["how"], key


def test_restart_settings_are_marked(project: Path) -> None:
    rows = _rows()

    assert rows["[judge] model"]["restart"] is True
    assert rows["[memory] summary_max_words"]["restart"] is False


def test_each_scopes_budget_is_a_row_with_its_source(project: Path) -> None:
    fleet = project.parent / "fleet.yaml"
    raw = yaml.safe_load(fleet.read_text(encoding="utf-8"))
    raw["scopes"][0]["settings"] = {"summary_max_words": 1200}
    fleet.write_text(yaml.safe_dump(raw), encoding="utf-8")
    scope = raw["scopes"][0]["id"]

    row = _rows()[f"[memory] summary_max_words [scope {scope}]"]

    assert (row["value"], row["source"], row["editable"]) == ("1200", "scope", False)
    assert f"strata fleet set {scope}" in row["how"]


# -- the writer ---------------------------------------------------------------


def test_setting_and_unsetting_keep_the_rest_of_the_file(project: Path) -> None:
    from strata.config_write import unset_setting

    text = project.read_text(encoding="utf-8") + (
        "\n# keep me\n[memory]\n  summary_max_words = 800  # why\n"
        'condense_notice_markers = [\n  "a",\n  "b",\n]\n\n[judge]\nmodel = "x/y"\n'
    )
    project.write_text(text, encoding="utf-8")

    _set("memory.summary_max_words", "900")
    assert project.read_text(encoding="utf-8") == text.replace(
        "summary_max_words = 800  # why", "summary_max_words = 900  # why"
    )

    _set("[memory] condense_notice_markers", "c, d")
    assert _data(project)["memory"]["condense_notice_markers"] == ["c", "d"]
    assert "# keep me" in project.read_text(encoding="utf-8")

    unset_setting("[judge] model")
    assert _data(project)["judge"] == {}
    assert "# keep me" in project.read_text(encoding="utf-8")


def test_a_new_section_is_appended(project: Path) -> None:
    before = project.read_text(encoding="utf-8")

    _set("[pending] pending_shown_max", "7")
    _set("[digest] digest_days", "9")

    assert project.read_text(encoding="utf-8").startswith(before)
    assert _data(project)["pending"]["pending_shown_max"] == 7
    assert _data(project)["digest"]["digest_days"] == 9


def test_a_backup_of_the_previous_file_is_kept(project: Path) -> None:
    before = project.read_bytes()

    _set("[memory] summary_max_words", "900")

    assert (project.parent / "config.toml.bak").read_bytes() == before


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("[memory] summary_max_words", "0"),
        ("[memory] summary_max_words", "many"),
        ("[memory] context_loss_floor", "2"),
        ("[judge] daily_token_cap", "-1"),
        ("[memory] directive_alert_words", "10"),
        ("[launch] default_harness", "vim"),
        ("[memory] condense_enabled", "maybe"),
        ("[nope] nothing", "1"),
        ("[memory] summary_max_words [scope g_root]", "900"),
    ],
)
def test_a_value_the_reader_would_not_use_is_refused(project: Path, key: str, value: str) -> None:
    from strata.config_write import ConfigWriteError

    before = project.read_bytes()

    with pytest.raises(ConfigWriteError):
        _set(key, value)

    assert project.read_bytes() == before


@pytest.mark.parametrize("key", READ_ONLY)
def test_read_only_settings_are_never_written(
    project: Path, capsys: pytest.CaptureFixture, key: str
) -> None:
    before = project.read_bytes()

    code, out = _cli(capsys, "set", key, "x")

    # an API key never goes in the file, so its message points at the environment instead
    want = (
        "in the environment or .env"
        if "API key" in key
        else "--allowed-host"  # the file doesn't hold it
        if "allowed_hosts" in key
        else "edit .strata/config.toml for this one"
    )
    assert code != 0 and want in out
    assert project.read_bytes() == before


@pytest.mark.parametrize(
    "text",
    [
        "[memory]\nsummary_max_words = 1\nsummary_max_words = 2\n",
        "memory = { summary_max_words = 1 }\n",
        "memory.summary_max_words = 1\n",
        "[memory\n",
    ],
    ids=["duplicate key", "inline table", "dotted key", "parse error"],
)
def test_a_file_that_cannot_be_round_tripped_is_left_alone(project: Path, text: str) -> None:
    from strata.config_write import ConfigWriteError

    whole = text + project.read_text(encoding="utf-8")  # at the top level
    project.write_text(whole, encoding="utf-8")

    with pytest.raises(ConfigWriteError) as err:
        _set("[memory] summary_max_words", "900")

    assert "config.toml" in err.value.message
    assert project.read_text(encoding="utf-8") == whole


def test_two_writes_at_once_lose_neither(project: Path) -> None:
    keys = [
        "[memory] summary_max_words",
        "[memory] publication_max_words",
        "[memory] recency_window_size",
        "[memory] implied_purpose_min_words",
        "[pending] pending_shown_max",
        "[digest] digest_days",
        "[forgetting] date_near_days",
        "[judge] attribution_reask",
    ]
    failures: list[BaseException] = []
    gate = threading.Barrier(len(keys))

    def write(key: str) -> None:
        try:
            gate.wait()
            _set(key, "9")
        except BaseException as exc:  # noqa: BLE001
            failures.append(exc)

    threads = [threading.Thread(target=write, args=(k,)) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert failures == []
    data = _data(project)
    for key in keys:
        section, name = key[1:].split("] ")
        assert data[section][name] == 9, key


# -- API keys -----------------------------------------------------------------


@pytest.fixture()
def secrets(project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STRATA_JUDGE_API_KEY", SECRET)
    monkeypatch.setenv("STRATA_MANAGER_MODEL", SECRET)  # a key in the wrong variable
    get_settings.cache_clear()
    return project


def test_no_writer_path_writes_a_key(secrets: Path, capsys: pytest.CaptureFixture) -> None:
    from strata.config_write import ConfigWriteError, copy_from_environment

    before = secrets.read_bytes()

    with pytest.raises(ConfigWriteError):
        copy_from_environment("[judge] model")
    for key in ("[judge] model", "[judge] provider", "[judge] price_table"):
        with pytest.raises(ConfigWriteError):
            _set(key, SECRET)
    code, out = _cli(capsys, "set", "[judge] model", "--from-environment")

    assert code != 0 and SECRET not in out
    assert secrets.read_bytes() == before


def test_a_key_is_shown_only_as_set(secrets: Path, capsys: pytest.CaptureFixture) -> None:
    shown = json.dumps(_rows())
    shown += _cli(capsys, "show")[1] + _cli(capsys, "show", "--json")[1]
    shown += _cli(capsys, "get", "[judge] model")[1] + _cli(capsys, "get", "judge API key")[1]
    with _client(secrets) as client:
        shown += client.get("/settings").text

    assert SECRET not in shown
    assert _rows()["judge API key"]["value"] == "set"
    assert _rows()["[judge] model"]["can_copy"] is False


# -- the command line ---------------------------------------------------------


def test_cli_set_get_unset_and_the_restart_mark(
    project: Path, capsys: pytest.CaptureFixture
) -> None:
    code, out = _cli(capsys, "set", "[judge] model", "vendor/model")
    assert code == 0 and "takes effect after restart" in out
    assert _data(project)["judge"]["model"] == "vendor/model"

    code, out = _cli(capsys, "get", "judge.model")
    assert code == 0 and "vendor/model" in out and "file" in out
    assert "takes effect after restart" in out

    code, out = _cli(capsys, "set", "[memory] summary_max_words", "900")
    assert code == 0 and "restart" not in out

    assert _cli(capsys, "unset", "judge.model")[0] == 0
    assert "model" not in _data(project).get("judge", {})


def test_cli_copies_from_the_environment(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("STRATA_SUMMARY_MAX_WORDS", "700")
    get_settings.cache_clear()

    assert _cli(capsys, "set", "[memory] summary_max_words", "--from-environment")[0] == 0

    assert _data(project)["memory"]["summary_max_words"] == 700


def test_cli_outside_a_project_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)

    code, out = _cli(capsys, "set", "[memory] summary_max_words", "900")

    assert code != 0 and "strata register" in out


# -- the API ------------------------------------------------------------------


def _client(config: Path, *, protect: bool = False, token: str | None = None) -> TestClient:
    root = config.parent
    app: object = create_app(
        settings=Settings(
            db_path=str(root / "strata.db"),
            summaries_dir=str(root / "summaries"),
            fleet_yaml_path=str(root / "fleet.yaml"),
            anthropic_api_key="test-key",
        )
    )
    if protect:
        app = protect_console(app, allowed_hosts=("testserver",), token=token)
    return TestClient(app)


def test_api_reads_sets_unsets_and_copies(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRATA_PUBLICATION_MAX_WORDS", "700")
    get_settings.cache_clear()
    key = "[memory] publication_max_words"
    with _client(project) as client:
        first = client.get("/settings").json()
        assert first["config_path"].endswith("config.toml")
        assert {r["key"] for r in first["settings"]} == set(_rows())

        copied = client.post("/settings", json={"action": "copy", "key": key})
        assert copied.status_code == 200 and _data(project)["memory"] == {
            "publication_max_words": 700
        }
        done = client.post("/settings", json={"action": "set", "key": key, "value": "900"})
        assert done.json()["setting"]["value"] == "900" and done.json()["restart"] is False
        assert client.post("/settings", json={"action": "unset", "key": key}).status_code == 200

    assert "publication_max_words" not in _data(project).get("memory", {})


@pytest.mark.parametrize("key", READ_ONLY)
def test_api_refuses_read_only_settings(project: Path, key: str) -> None:
    before = project.read_bytes()
    with _client(project) as client:
        for action in ("set", "unset", "copy"):
            body = {"action": action, "key": key, "value": "x"}
            response = client.post("/settings", json=body)
            assert response.status_code == 400, action

    assert project.read_bytes() == before


def test_api_is_behind_the_console_checks(project: Path) -> None:
    before = project.read_bytes()
    body = {"action": "set", "key": "[memory] summary_max_words", "value": "900"}

    with _client(project, protect=True) as client:
        other = client.post("/settings", json=body, headers={"Origin": "http://evil.example"})
    with _client(project, protect=True, token="t0ken") as client:
        no_token = client.post("/settings", json=body)
        read = client.get("/settings")

    assert other.status_code == 403
    assert no_token.status_code in (401, 403) and read.status_code in (401, 403)
    assert project.read_bytes() == before


@pytest.mark.parametrize("value", ["None", "NONE"])
def test_the_cap_refusal_says_how_to_write_no_cap(
    project: Path, capsys: pytest.CaptureFixture, value: str
) -> None:
    code, out = _cli(capsys, "set", "[judge] daily_token_cap", value)

    assert code != 0 and "write none (lower case) for no cap" in out


def test_api_refuses_a_key_the_view_does_not_have(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import strata.app

    monkeypatch.setattr(strata.app, "view_settings", lambda: [])
    before = project.read_bytes()
    body = {"action": "set", "key": "[memory] summary_max_words", "value": "900"}

    with _client(project) as client:
        response = client.post("/settings", json=body)

    assert response.status_code == 400
    assert project.read_bytes() == before
