"""An Anthropic key is never sent to OpenRouter, and the SDK never reads the environment for the
judge's credentials: the resolved key is the only credential a judge client carries.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import strata.settings as settings_module
from strata.settings import Settings, construct_judge_client, resolve_judge

# read by name so that on a tree without the fix the TESTS fail, not the import
JUDGE_REASON_REFUSED = getattr(settings_module, "JUDGE_REASON_REFUSED", "refused_key")
REFUSED_KEY_MESSAGE = getattr(settings_module, "REFUSED_KEY_MESSAGE", "")

ANT = "sk-ant-api03-REALLOOKING"
OR_KEY = "sk-or-v1-openrouter-key"
ENV_KEY = "sk-ant-ENV-LEAK-KEY"
ENV_TOKEN = "sk-ant-oat01-env-auth-token-LEAK"


# -- resolve_judge --------------------------------------------------------------------------------


def _resolve(base_url: str | None, *, judge: str | None = None, anthropic: str | None = None):  # noqa: ANN202
    return resolve_judge(
        model=None, base_url=base_url, judge_api_key=judge, anthropic_api_key=anthropic
    )


@pytest.mark.parametrize("which", ["judge", "anthropic"])
@pytest.mark.parametrize(
    "url",
    [
        "https://openrouter.ai/api",
        "https://openrouter.ai:443/api",
        "https://OpenRouter.AI/api/v1",
        "https://openrouter.ai",
        "https://eu.openrouter.ai/api",
        "https://a.b.openrouter.ai/api",
        "openrouter.ai/api",
    ],
)
def test_an_anthropic_key_is_refused_for_openrouter_whichever_name_it_has(
    which: str, url: str
) -> None:
    resolved = _resolve(url, **{which: ANT})
    assert resolved.api_key is None
    assert resolved.reason == JUDGE_REASON_REFUSED == "refused_key"


@pytest.mark.parametrize("which", ["judge", "anthropic"])
@pytest.mark.parametrize(
    "url",
    [
        "https://openrouter.ai.evil.example/api",
        "https://notopenrouter.ai/api",
        "https://evil.example/openrouter.ai/api",
        "https://gateway.example.com/v1",
        "http://localhost:4000",
    ],
)
def test_other_hosts_keep_the_key_a_company_gateway_may_take_it(which: str, url: str) -> None:
    resolved = _resolve(url, **{which: ANT})
    assert resolved.api_key == ANT
    assert resolved.reason != JUDGE_REASON_REFUSED


def test_a_plain_anthropic_setup_is_unchanged() -> None:
    for which in ("judge", "anthropic"):
        resolved = _resolve(None, **{which: ANT})
        assert resolved.api_key == ANT and resolved.base_url is None
        assert resolved.reason == "kept_anthropic"


def test_a_plain_openrouter_setup_is_unchanged() -> None:
    resolved = _resolve(None, judge=OR_KEY)
    assert resolved.api_key == OR_KEY and resolved.reason == "default"
    assert resolved.base_url == "https://openrouter.ai/api"
    explicit = _resolve("https://openrouter.ai/api", judge=OR_KEY)
    assert explicit.api_key == OR_KEY


def test_a_non_anthropic_judge_key_still_wins_over_an_anthropic_one() -> None:
    resolved = _resolve("https://openrouter.ai/api", judge=OR_KEY, anthropic=ANT)
    assert resolved.api_key == OR_KEY and resolved.reason != JUDGE_REASON_REFUSED


def test_no_key_is_not_a_refusal() -> None:
    resolved = _resolve("https://openrouter.ai/api")
    assert resolved.api_key is None and resolved.reason != JUDGE_REASON_REFUSED


def test_the_message_names_the_cause_and_never_a_key() -> None:
    assert "JUDGE_BASE_URL points at OpenRouter" in REFUSED_KEY_MESSAGE
    assert "Strata did not send it" in REFUSED_KEY_MESSAGE
    assert "sk-ant-..." in REFUSED_KEY_MESSAGE
    assert ANT not in REFUSED_KEY_MESSAGE


# -- the SDK must not read the environment --------------------------------------------------------


class _Recorder:
    """A local HTTP server standing in for the endpoint; records every request it receives."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(length).decode("utf-8", "replace")
                recorder.requests.append({"headers": dict(self.headers), "body": body})
                payload = json.dumps(
                    {
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "model": "m",
                        "content": [{"type": "text", "text": "ok"}],
                        "stop_reason": "end_turn",
                        "usage": {"input_tokens": 1, "output_tokens": 1},
                    }
                ).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: object) -> None:  # noqa: D102
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def seen(self) -> str:
        return json.dumps(self.requests)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """The local server named as 'OpenRouter', with leak-bait credentials in the environment."""
    recorder = _Recorder()
    monkeypatch.setenv("ANTHROPIC_API_KEY", ENV_KEY)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", ENV_TOKEN)
    monkeypatch.setattr(
        settings_module, "_is_openrouter_host", lambda host: host == "127.0.0.1", raising=False
    )
    yield recorder
    recorder.close()


def _sent_key(headers: dict[str, str]) -> str:
    """The one credential a request carried. The SDK sends a key as ``X-Api-Key`` before 2.0 and as
    ``Authorization: Bearer`` from 2.0 on; a request with both headers, or neither, fails here."""
    sent = {k.lower(): v for k, v in headers.items() if k.lower() in ("x-api-key", "authorization")}
    assert len(sent) == 1, f"expected one credential header, got {sorted(sent)}"
    if "x-api-key" in sent:
        return sent["x-api-key"]
    scheme, _, credential = sent["authorization"].partition(" ")
    assert scheme == "Bearer"
    return credential


def _assert_no_credential_reached(recorder: _Recorder) -> None:
    for secret in (ENV_KEY, ENV_TOKEN, ANT):
        assert secret not in recorder.seen(), f"{secret} reached the endpoint"


def _refused_settings(url: str) -> Settings:
    settings = Settings(judge_api_key=ANT, judge_base_url=url, _env_file=None)
    assert settings.resolved_judge.reason == JUDGE_REASON_REFUSED
    return settings


def test_the_judge_client_of_a_refused_key_sends_nothing_and_reads_no_environment(endpoint) -> None:  # noqa: ANN001
    client = _refused_settings(endpoint.url).build_judge_client()
    assert client.api_key is None and client.auth_token is None
    with pytest.raises(Exception):  # noqa: B017, PT011  no credential: the SDK refuses to send
        client.messages.create(model="m", max_tokens=1, messages=[{"role": "user", "content": "x"}])
    _assert_no_credential_reached(endpoint)


def test_a_key_with_nothing_in_the_environment_sent_reaches_the_endpoint_alone(endpoint) -> None:  # noqa: ANN001
    client = construct_judge_client(api_key=OR_KEY, base_url=endpoint.url)
    assert client.auth_token is None
    client.messages.create(model="m", max_tokens=1, messages=[{"role": "user", "content": "x"}])
    assert _sent_key(endpoint.requests[0]["headers"]) == OR_KEY
    assert ENV_TOKEN not in endpoint.seen() and ENV_KEY not in endpoint.seen()


def test_a_no_key_client_does_not_fall_back_to_the_environment(endpoint) -> None:  # noqa: ANN001
    client = construct_judge_client(api_key=None, base_url=endpoint.url)
    assert client.api_key is None and client.auth_token is None
    with pytest.raises(Exception):  # noqa: B017, PT011
        client.messages.create(model="m", max_tokens=1, messages=[{"role": "user", "content": "x"}])
    _assert_no_credential_reached(endpoint)


def test_the_doctor_probe_of_a_refused_key_sends_nothing(endpoint) -> None:  # noqa: ANN001
    from strata.__main__ import _build_probe_client, _probe_judge_live

    resolved = _refused_settings(endpoint.url).resolved_judge
    client = _build_probe_client(resolved)
    assert client.api_key is None and client.auth_token is None
    assert _probe_judge_live(resolved) is not None  # reported, not crashed
    _assert_no_credential_reached(endpoint)


def test_the_doctor_probe_of_a_good_key_does_not_add_the_environment_token(endpoint) -> None:  # noqa: ANN001
    from strata.__main__ import _probe_judge_live

    resolved = Settings(judge_api_key=OR_KEY, judge_base_url=endpoint.url, _env_file=None)
    _probe_judge_live(resolved.resolved_judge)
    assert endpoint.requests and ENV_TOKEN not in endpoint.seen()
    assert ENV_KEY not in endpoint.seen()
    assert _sent_key(endpoint.requests[0]["headers"]) == OR_KEY


def test_the_evaluators_drafter_never_reads_the_environment(endpoint) -> None:  # noqa: ANN001
    from strata.freshness import _default_draft_fn
    from strata.settings import resolve_judge_credentials

    env = {"JUDGE_API_KEY": ANT, "JUDGE_BASE_URL": endpoint.url}
    api_key, base_url = resolve_judge_credentials(env)
    assert api_key is None  # refused: the drafter then does nothing
    assert (
        _default_draft_fn(
            "some transcript tail", api_key=api_key, base_url=base_url, model="m", provider=None
        )
        is None
    )
    good_key, good_url = resolve_judge_credentials(
        {"JUDGE_API_KEY": OR_KEY, "JUDGE_BASE_URL": endpoint.url}
    )
    _default_draft_fn(
        "some transcript tail", api_key=good_key, base_url=good_url, model="m", provider=None
    )
    assert ENV_TOKEN not in endpoint.seen() and ENV_KEY not in endpoint.seen()


# -- every "is there a key" check and message -----------------------------------------------------


def test_preflight_names_the_cause_for_a_refused_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from strata import preflight

    settings = Settings(
        judge_api_key=ANT, judge_base_url="https://openrouter.ai/api", _env_file=None
    )
    with patch("strata.settings.get_settings", return_value=settings):
        check = preflight._check_anthropic_api_key()
    assert check.passed is False
    assert "JUDGE_BASE_URL points at OpenRouter" in check.message
    assert ANT not in check.message


def test_a_judge_with_a_refused_key_says_why_not_just_that_no_key_is_set() -> None:
    from strata.scope_manager import ScopeManager

    client = _refused_settings("https://openrouter.ai/api").build_judge_client()
    manager = ScopeManager(client=client)
    with pytest.raises(RuntimeError) as raised:
        manager.judge(
            scope=MagicMock(),
            stratum=MagicMock(),
            ancestor_directives=None,
            current_summary=None,
            recent_contributions=[],
            new_contribution=MagicMock(),
        )
    assert "JUDGE_BASE_URL points at OpenRouter" in str(raised.value)
    assert ANT not in str(raised.value)


def test_a_judge_with_no_key_keeps_the_existing_message() -> None:
    import anthropic

    from strata.scope_manager import ScopeManager

    manager = ScopeManager(client=anthropic.Anthropic(api_key=None))
    with pytest.raises(RuntimeError, match="JUDGE_API_KEY is not set"):
        manager.judge(
            scope=MagicMock(),
            stratum=MagicMock(),
            ancestor_directives=None,
            current_summary=None,
            recent_contributions=[],
            new_contribution=MagicMock(),
        )


def test_refresh_and_launch_name_the_cause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import argparse

    from strata.__main__ import _run_manager_refresh, cmd_refresh

    settings = Settings(
        judge_api_key=ANT, judge_base_url="https://openrouter.ai/api", _env_file=None
    )
    with patch("strata.settings.get_settings", return_value=settings):
        assert cmd_refresh(argparse.Namespace(scope="g_x", all=False)) == 1
        _run_manager_refresh("g_x", skip=False)
    err = capsys.readouterr().err
    assert err.count("JUDGE_BASE_URL points at OpenRouter") == 2
    assert ANT not in err


def test_the_doctor_names_the_cause_and_warns_about_other_hosts(tmp_path: Path) -> None:
    from strata.__main__ import _check_judge, _judge_key_visible

    (tmp_path / ".env").write_text(
        f"JUDGE_API_KEY={ANT}\nJUDGE_BASE_URL=https://openrouter.ai/api\n", encoding="utf-8"
    )
    assert _judge_key_visible(tmp_path) is False
    check = _check_judge(tmp_path)
    assert "JUDGE_BASE_URL points at OpenRouter" in check.message and ANT not in check.message

    (tmp_path / ".env").write_text(
        f"JUDGE_API_KEY={ANT}\nJUDGE_BASE_URL=https://gateway.example.com/v1\n", encoding="utf-8"
    )
    assert _judge_key_visible(tmp_path) is True
    with patch("strata.__main__._probe_judge", return_value=None):
        gateway = _check_judge(tmp_path)
    assert "gateway.example.com" in gateway.message
    assert gateway.passed is True  # a warning line, never a failure
    assert ANT not in gateway.message


async def test_a_read_works_and_a_contribution_waits_unjudged_with_the_cause_named(
    tmp_path: Path,
) -> None:
    """A refused key acts like no key: nothing crashes, reads work, the contribution is recorded
    unjudged and the message says why."""
    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

    db_path = _make_db(tmp_path)
    summaries_dir = str(tmp_path / "summaries")
    fleet_path = _make_fleet_yaml(tmp_path)
    mod = _load_mcp_module(db_path, summaries_dir, str(fleet_path))
    mod._settings = Settings(
        db_path=db_path,
        summaries_dir=summaries_dir,
        fleet_yaml_path=str(fleet_path),
        judge_api_key=ANT,
        judge_base_url="https://openrouter.ai/api",
        _env_file=None,
    )
    fleet = FleetConfig.load(fleet_path)
    with (
        patch.object(mod, "_AGENT_SCOPE", "g_backend"),
        patch.object(mod, "_AGENT_SKILL", "strata-developer"),
        patch.object(mod, "_AGENT_SESSION_ID", "sess_test"),
        patch.object(mod, "_load_fleet", return_value=fleet),
    ):
        perspective = await mod.strata_read_perspective("g_backend")
        assert perspective["scope_id"] == "g_backend"
        with pytest.raises(RuntimeError) as unjudged:
            await mod.strata_contribute(
                scope_id="g_backend",
                content="The nightly build takes eleven minutes.",
                proposed_classification="context",
                subject=None,
                supersedes=None,
            )
        result = str(unjudged.value)
    with RecordStore(db_path) as rs:
        rows = rs.list_contributions(scope_id="g_backend")
    assert [r.content for r in rows] == ["The nightly build takes eleven minutes."]
    assert "has no verdict yet" in result  # recorded, waiting for a judge
    assert "JUDGE_BASE_URL points at OpenRouter" in result
    assert ANT not in result


def test_a_gateway_client_sends_exactly_what_the_sdk_sent_before(monkeypatch) -> None:  # noqa: ANN001
    """Unchanged setups: for a host that is not OpenRouter the headers are identical to a plain SDK
    client's (what 32840b5 constructed): the key alone, not the environment's credentials."""
    import anthropic

    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", ENV_TOKEN)
    monkeypatch.setenv("ANTHROPIC_API_KEY", ENV_KEY)
    recorder = _Recorder()
    try:
        old = anthropic.Anthropic(api_key=ANT, base_url=recorder.url)
        new = construct_judge_client(api_key=ANT, base_url=recorder.url)
        for client in (old, new):
            client.messages.create(
                model="m", max_tokens=1, messages=[{"role": "user", "content": "x"}]
            )
    finally:
        recorder.close()
    keep = ("X-Api-Key", "Authorization", "Anthropic-Version", "Content-Type")
    first, second = (
        {k: v for k, v in r["headers"].items() if k in keep} for r in recorder.requests
    )
    assert first == second  # whatever this SDK version sends, the client sends the same
    assert _sent_key(second) == ANT
    assert ENV_TOKEN not in recorder.seen() and ENV_KEY not in recorder.seen()


# -- review fixes: reads, the None-key client elsewhere, three more spellings ---------------------


@pytest.mark.parametrize(
    ("label", "key", "base", "judged"),
    [
        ("no key", None, None, False),
        ("refused key", ANT, "https://openrouter.ai/api", False),
        ("valid key", OR_KEY, "https://openrouter.ai/api", True),
    ],
)
async def test_a_read_drains_mechanically_unless_a_usable_key_exists(  # noqa: ANN201
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    label: str,
    key,
    base,
    judged: bool,  # noqa: ANN001
):
    import strata.app as app_module
    import strata.forgetting as forgetting
    from strata.fleet_config import FleetConfig
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

    db_path = _make_db(tmp_path)
    fleet_path = _make_fleet_yaml(tmp_path)
    mod = _load_mcp_module(db_path, str(tmp_path / "sum"), str(fleet_path))
    mod._settings = Settings(
        _env_file=None,
        db_path=db_path,
        summaries_dir=str(tmp_path / "sum"),
        fleet_yaml_path=str(fleet_path),
        judge_api_key=key,
        judge_base_url=base,
    )
    seen: list[object] = []
    monkeypatch.setattr(app_module, "drain_is_noop", lambda *a, **k: False)
    monkeypatch.setattr(forgetting, "sweep_for_read", lambda *a, **k: None)
    monkeypatch.setattr(
        app_module,
        "drain_scope",
        lambda *a, **kw: (
            seen.append(kw["scope_manager"]),
            MagicMock(processed_events=[], events_processed=0),
        )[1],
    )
    mod._record_store = MagicMock()
    mod._record_store.list_change_events.return_value = []
    fleet = FleetConfig.load(fleet_path)
    mod._drain_for_read(fleet, fleet.scopes[0].id)
    assert [m is not None for m in seen] == [judged], label


def _client_credentials(client: object) -> tuple[object, object]:
    return getattr(client, "api_key", None), getattr(client, "auth_token", None)


@pytest.mark.parametrize("key", [None, ANT, OR_KEY])
@pytest.mark.parametrize("where", ["no-base", "gateway"])
@pytest.mark.parametrize("env", ["none", "api-key", "auth-token", "both"])
def test_a_client_for_any_other_endpoint_is_exactly_the_plain_sdk_client(
    monkeypatch: pytest.MonkeyPatch, key: str | None, where: str, env: str
) -> None:
    import anthropic

    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    if env in ("api-key", "both"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", ENV_KEY)
    if env in ("auth-token", "both"):
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", ENV_TOKEN)
    base = None if where == "no-base" else "https://gateway.example.com/v1"
    plain_kwargs = {"api_key": key, **({"base_url": base} if base else {})}
    plain = anthropic.Anthropic(**plain_kwargs)
    ours = construct_judge_client(api_key=key, base_url=base)
    assert _client_credentials(ours) == _client_credentials(plain)
    assert str(ours.base_url) == str(plain.base_url)


@pytest.mark.parametrize("env", ["none", "api-key", "auth-token", "both"])
def test_a_none_key_toward_openrouter_carries_no_environment_credential(
    monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    if env in ("api-key", "both"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", ENV_KEY)
    if env in ("auth-token", "both"):
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", ENV_TOKEN)
    client = construct_judge_client(api_key=None, base_url="https://openrouter.ai/api")
    assert client.api_key is None and client.auth_token is None


@pytest.mark.parametrize(
    "url", ["https://openrouter.ai./api", "https://eu.openrouter.ai./api", "openrouter.ai./api"]
)
def test_a_trailing_dot_in_the_host_is_still_openrouter(url: str) -> None:
    assert _resolve(url, judge=ANT).reason == JUDGE_REASON_REFUSED
    assert _resolve(url, anthropic=ANT).api_key is None


@pytest.mark.parametrize("decorated", [" " + ANT, '"' + ANT, "'" + ANT, "\t" + ANT, ' "' + ANT])
@pytest.mark.parametrize("which", ["judge", "anthropic"])
def test_a_key_with_a_leading_space_or_quote_is_still_an_anthropic_key(
    decorated: str, which: str
) -> None:
    resolved = _resolve("https://openrouter.ai/api", **{which: decorated})
    assert resolved.api_key is None and resolved.reason == JUDGE_REASON_REFUSED


def test_the_key_that_is_sent_is_never_altered() -> None:
    odd = " " + OR_KEY
    assert _resolve("https://openrouter.ai/api", judge=odd).api_key == odd
    assert _resolve("https://gateway.example.com", judge=" " + ANT).api_key == " " + ANT
