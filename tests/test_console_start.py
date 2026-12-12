"""`strata start` and the Console's checks (ADR 0019 D2, D3, D4): flags, [console] settings, the
warning, and that nothing else needs the Console."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from strata.__main__ import main
from strata.console_guard import (
    ALLOWED_HOSTS_ENV,
    NETWORK_RISK_SENTENCE,
    NETWORK_TOKEN_SENTENCE,
    NETWORK_UNENCRYPTED_SENTENCE,
    TOKEN_ENV,
    is_loopback_host,
    network_warning,
    url_host,
)


# -- the warning ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "::1", "[::1]", "127.0.0.2", "LOCALHOST"]
)
def test_a_loopback_host_has_no_warning(host):
    assert is_loopback_host(host) and network_warning(host, 8000) == []


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.5", "mybox", "strata.example.com"])  # noqa: S104
def test_any_other_host_has_the_full_warning(host):
    lines = network_warning(host, 8000)
    text = "\n".join(lines)
    assert len(lines) > 1
    assert f"{url_host(host)}:8000" in text
    assert NETWORK_RISK_SENTENCE in text and NETWORK_UNENCRYPTED_SENTENCE in text
    assert "--require-token" in text and "--accept-network-risk" in text


def test_accepting_the_risk_makes_the_warning_one_line_and_never_removes_it():
    lines = network_warning("0.0.0.0", 8000, accept_risk=True)  # noqa: S104
    assert len(lines) == 1 and lines[0].startswith("WARNING")
    assert NETWORK_RISK_SENTENCE in lines[0] and NETWORK_UNENCRYPTED_SENTENCE in lines[0]


def test_with_the_token_the_warning_says_only_that_traffic_is_not_encrypted():
    for accept in (False, True):
        lines = network_warning("0.0.0.0", 8000, token_required=True, accept_risk=accept)  # noqa: S104
        assert len(lines) == 1 and NETWORK_TOKEN_SENTENCE in lines[0]
        assert NETWORK_RISK_SENTENCE not in lines[0]


# -- strata start ---------------------------------------------------------------------------------
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, console: str = "") -> Path:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "")
    project = tmp_path / "proj"
    (project / ".git").mkdir(parents=True)
    assert main(["register", str(project), "--yes"]) == 0
    if console:
        config = project / ".strata" / "config.toml"
        config.write_text(config.read_text("utf-8") + console, encoding="utf-8")
    monkeypatch.chdir(project)
    # the suite pins project discovery to an empty directory; point it at this project
    import strata.project_config as project_config

    pinned = project_config.load_project_config
    monkeypatch.setattr(
        project_config,
        "load_project_config",
        lambda start=None, **kwargs: pinned(start=start or project, **kwargs),
    )
    for name in (TOKEN_ENV, ALLOWED_HOSTS_ENV):
        monkeypatch.delenv(name, raising=False)
    return project


def _start(*args: str):
    with patch("uvicorn.run") as run:
        rc = main(["start", "--skip-preflight", *args])
    return rc, run


def test_start_serves_the_protected_module_and_writes_the_allowed_hosts(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch)
    rc, run = _start("--allowed-host", "nas.lan", "--allowed-host", "strata.example.com")
    assert rc == 0
    assert run.call_args.args[0] == "strata.console_server:app"
    assert json.loads(os.environ[ALLOWED_HOSTS_ENV]) == ["nas.lan", "strata.example.com"]
    assert TOKEN_ENV not in os.environ


def test_start_with_reload_still_gets_an_import_string(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch)
    rc, run = _start("--reload")
    assert rc == 0 and run.call_args.args[0] == "strata.console_server:app"
    assert run.call_args.kwargs["reload"] is True


def test_the_protected_module_is_the_same_call_an_embedder_makes(monkeypatch):
    monkeypatch.setenv(ALLOWED_HOSTS_ENV, json.dumps(["Nas.LAN"]))
    monkeypatch.setenv(TOKEN_ENV, "t" * 43)
    sys.modules.pop("strata.console_server", None)
    try:
        import strata.console_server as served

        assert served.app.allowed_hosts == ("nas.lan",) and served.app.token == "t" * 43
        assert TOKEN_ENV not in os.environ  # taken out of the server's environment
    finally:
        sys.modules.pop("strata.console_server", None)


def test_require_token_makes_a_256_bit_token_and_prints_a_link_that_carries_it(
    tmp_path, monkeypatch, capsys
):
    project = _project(tmp_path, monkeypatch)
    rc, _ = _start("--require-token")
    out = capsys.readouterr().out
    token = os.environ[TOKEN_ENV]
    assert rc == 0 and len(token) >= 43  # 32 random bytes, url-safe
    assert f"http://127.0.0.1:8000/ui/index.html#token={token}" in out
    # a second run makes another one, and nothing on disk holds it
    for path in project.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            assert token.encode() not in path.read_bytes(), path
    monkeypatch.delenv(TOKEN_ENV)
    _start("--require-token")
    assert os.environ[TOKEN_ENV] != token


def test_the_config_file_can_turn_the_token_on(tmp_path, monkeypatch, capsys):
    _project(tmp_path, monkeypatch, "\n[console]\nrequire_token = true\n")
    rc, _ = _start()
    assert rc == 0 and TOKEN_ENV in os.environ
    assert "#token=" in capsys.readouterr().out


def test_nothing_on_the_command_line_turns_the_token_off(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch, "\n[console]\nrequire_token = true\n")
    for flag in ("--no-require-token", "--require-token=false"):
        with pytest.raises(SystemExit):
            main(["start", flag])
    rc, _ = _start("--allowed-host", "x")
    assert rc == 0 and TOKEN_ENV in os.environ


def test_the_warning_is_printed_for_a_network_host_and_not_for_loopback(
    tmp_path, monkeypatch, capsys
):
    _project(tmp_path, monkeypatch, "\n[console]\naccept_network_risk = true\n")
    _start("--host", "0.0.0.0")  # noqa: S104
    err = capsys.readouterr().err
    assert err.count("WARNING") == 1 and NETWORK_RISK_SENTENCE in err
    _start()
    assert "WARNING" not in capsys.readouterr().err


def test_the_flag_shortens_the_warning_too_and_changes_no_check(tmp_path, monkeypatch, capsys):
    _project(tmp_path, monkeypatch)
    _start("--host", "192.168.1.5")
    full = capsys.readouterr().err
    _start("--host", "192.168.1.5", "--accept-network-risk")
    short = capsys.readouterr().err
    assert short.count("WARNING") == 1 and len(short.splitlines()) < len(full.splitlines())
    assert json.loads(os.environ[ALLOWED_HOSTS_ENV]) == []  # nothing about the checks moved


@pytest.mark.parametrize("value", ['"yes"', "1", "'true'", "[true]"])
@pytest.mark.parametrize("key", ["require_token", "accept_network_risk"])
def test_a_value_that_is_not_a_boolean_stops_start_with_a_clear_error(
    tmp_path, monkeypatch, capsys, key, value
):
    _project(tmp_path, monkeypatch, f"\n[console]\n{key} = {value}\n")
    rc, run = _start()
    err = capsys.readouterr().err
    assert rc == 1 and key in err and "true or false" in err and "config.toml" in err
    run.assert_not_called()


def test_a_bad_console_value_affects_no_other_command(tmp_path, monkeypatch, capsys):
    project = _project(tmp_path, monkeypatch, '\n[console]\nrequire_token = "yes"\n')
    for argv in (["scopes"], ["doctor"], ["bootstrap"], ["summary", "--help"]):
        try:
            rc = main(argv)
        except SystemExit as exc:
            rc = int(exc.code or 0)
        assert "[console]" not in capsys.readouterr().err, argv
        assert rc in (0, 1), argv
    from strata.project_config import read_freshness_strict

    assert read_freshness_strict(project) is True


def test_register_keeps_the_console_table_when_it_rewrites_the_file(tmp_path, monkeypatch):
    project = _project(
        tmp_path, monkeypatch, "\n[console]\nrequire_token = true\naccept_network_risk = true\n"
    )
    config = project / ".strata" / "config.toml"
    table = "[console]\nrequire_token = true\naccept_network_risk = true\n"
    assert table in config.read_text("utf-8")
    assert main(["register", str(project), "--yes", "--no-strict"]) == 0  # rewrites [freshness]
    after = config.read_text("utf-8")
    assert table in after and "strict = false" in after
    assert main(["register", str(project), "--yes"]) == 0
    assert table in config.read_text("utf-8")


# -- standalone: nothing but the Console needs the Console -----------------------------------------
def test_the_engine_never_imports_the_console_checks(tmp_path, monkeypatch, capsys):
    """CLI, hooks and the MCP server run with no Console, no token, and without the module."""
    _project(tmp_path, monkeypatch)
    for name in ("strata.console_guard", "strata.console_server"):
        monkeypatch.setitem(sys.modules, name, None)  # importing either now fails
    for name in (TOKEN_ENV, ALLOWED_HOSTS_ENV):
        assert name not in os.environ
    assert main(["scopes"]) == 0
    from strata.session_start import run_session_start_hook

    assert run_session_start_hook(out=sys.stdout) == 0
    import strata.freshness  # noqa: F401
    import strata.mcp.server  # noqa: F401

    assert "Scopes" in capsys.readouterr().out


# -- the words are the same on every page --------------------------------------------------------
def test_the_readme_and_the_reference_say_what_the_warning_says():
    root = Path(__file__).parent.parent
    readme = " ".join((root / "README.md").read_text("utf-8").split())
    reference = " ".join((root / "REFERENCE.md").read_text("utf-8").split())
    for text in (
        f"{NETWORK_RISK_SENTENCE} {NETWORK_UNENCRYPTED_SENTENCE}",
        "Received over HTTP. The scope is as stated in the request and was not checked against a "
        "session binding.",
        "`--require-token`",
        "`--accept-network-risk`",
    ):
        assert text in readme, text
    assert NETWORK_RISK_SENTENCE in reference and NETWORK_UNENCRYPTED_SENTENCE in reference
    assert NETWORK_TOKEN_SENTENCE.split(",")[0] in reference
    assert "--allowed-host strata.example.com" in reference
    assert "protect_console(app, allowed_hosts=(...), token=None)" in reference
    security = (root / ".github/SECURITY.md").read_text("utf-8")
    assert "protect_console" in security and "--require-token" in security


def test_the_page_words_for_the_mark_are_the_ones_the_record_uses():
    from strata.console_marks import RECEIVED_OVER_HTTP

    root = Path(__file__).parent.parent
    assert RECEIVED_OVER_HTTP in " ".join((root / "README.md").read_text("utf-8").split())


# -- fixes from the review of bcc02f0 -----------------------------------------------------
def test_a_leftover_token_in_the_environment_does_not_lock_the_console(
    tmp_path, monkeypatch, capsys
):
    _project(tmp_path, monkeypatch)
    monkeypatch.setenv(TOKEN_ENV, "left-over-from-another-run")
    rc, _ = _start()
    assert rc == 0 and TOKEN_ENV not in os.environ
    assert "#token=" not in capsys.readouterr().out


def test_an_ipv6_host_is_printed_in_brackets_in_every_line(tmp_path, monkeypatch, capsys):
    _project(tmp_path, monkeypatch)
    _start("--host", "::1")
    out = capsys.readouterr().out
    assert "http://[::1]:8000" in out and "http://::1" not in out
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    _start("--host", "::1", "--require-token")
    linked = capsys.readouterr().out
    assert "http://[::1]:8000/ui/index.html#token=" in linked and "http://::1" not in linked
    assert (
        url_host("[::1]") == "[::1]" and url_host("::") == "[::]" and url_host("a.lan") == "a.lan"
    )
    assert network_warning("::", 8000)[0].endswith("[::]:8000.")
