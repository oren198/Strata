"""The Console's request checks (ADR 0019 D1, D2, D4): what is refused, what keeps working."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.console_guard import TOKEN_VERIFIED_KEY, check_request, protect_console
from strata.migrator import run_migrations
from tests.test_fleet_changes import _FLEET, _console_settings

LOOPBACK = "127.0.0.1:8000"
OWN = frozenset({"mybox.example.org"})


def H(host=None, origin=None, site=None, mode=None, dest=None):
    pairs = []
    for name, value in (
        ("host", host),
        ("origin", origin),
        ("sec-fetch-site", site),
        ("sec-fetch-mode", mode),
        ("sec-fetch-dest", dest),
    ):
        if value is not None:
            pairs.append((name.encode(), value.encode()))
    return pairs


def refused(method, path, headers, allowed=()):
    return check_request(method, path, headers, allowed_hosts=tuple(allowed), own_names=OWN)


# -- every row of the compatibility table under "What still works" ------------------------------
STILL_WORKS = [
    ("the Console itself", "PUT", "/fleet", H(LOOPBACK, f"http://{LOOPBACK}", "same-origin")),
    ("typed API link", "GET", "/scopes", H(LOOPBACK, None, "none", "navigate", "document")),
    ("curl on localhost", "PUT", "/fleet", H("localhost:8000")),
    ("curl on an IP", "PUT", "/fleet", H("192.168.1.5:8000")),
    ("curl without a Host", "GET", "/scopes", []),
    ("LAN address", "PUT", "/fleet", H("192.168.1.5:8000", "http://192.168.1.5:8000")),
    ("short LAN name", "PUT", "/fleet", H("mybox:8000", "http://mybox:8000")),
    ("a .lan name", "PUT", "/fleet", H("nas.lan:8000", "http://nas.lan:8000")),
    ("this machine's own name", "GET", "/scopes", H("mybox.example.org:8000")),
    (
        "HTTPS proxy, Host kept",
        "PUT",
        "/fleet",
        H("strata.example", "https://strata.example", "same-origin"),
    ),
    (
        "HTTPS proxy, Host rewritten",
        "PUT",
        "/fleet",
        H(LOOPBACK, "https://strata.example", "same-origin"),
    ),
    ("plain-HTTP proxy here, Host to loopback", "PUT", "/fleet", H(LOOPBACK, "http://nas.lan")),
    (
        "VS Code or SSH tunnel to localhost",
        "PUT",
        "/fleet",
        H("localhost:8000", "http://localhost:8000"),
    ),
    ("static file, any Host", "GET", "/ui/index.html", H("evil.example")),
    ("redirect from /, any Host", "GET", "/", H("evil.example")),
]


@pytest.mark.parametrize(("name", "method", "path", "headers"), STILL_WORKS)
def test_what_still_works(name, method, path, headers):
    assert refused(method, path, headers) is None, name


def test_a_plain_http_proxy_elsewhere_works_with_allowed_host():
    headers = H("192.168.1.5:8000", "http://nas.lan")
    assert refused("PUT", "/fleet", headers) is not None
    assert refused("PUT", "/fleet", headers, allowed=("nas.lan",)) is None


# -- every attack, on every method ----------------------------------------------------------------
ATTACKS = [
    ("DNS rebinding", H("evil.example:8000", None, None)),
    (
        "DNS rebinding, browser sends same-site",
        H("evil.example:8000", "http://evil.example:8000", "same-site"),
    ),
    (
        "page on another site -> loopback",
        H(LOOPBACK, "http://evil.example", "cross-site", "cors", "empty"),
    ),
    ("page on another site, no-cors", H(LOOPBACK, None, "cross-site", "no-cors", "empty")),
    (
        "page on another port of this machine",
        H(LOOPBACK, "http://127.0.0.1:9", "same-site", "cors", "empty"),
    ),
    (
        "page on another IP -> LAN Console",
        H("192.168.1.5:8000", "http://172.17.0.1", "cross-site", "cors", "empty"),
    ),
    (
        "page on same LAN IP, other port",
        H("192.168.1.5:8000", "http://192.168.1.5:9", "same-site", "cors", "empty"),
    ),
    ("old browser, other site (Origin only)", H("192.168.1.5:8000", "http://203.0.113.5")),
    ("old browser, other LAN machine", H("192.168.1.5:8000", "http://192.168.1.9")),
    ("Origin null", H(LOOPBACK, "null")),
    ("proxy elsewhere, Host rewritten to a LAN IP", H("192.168.1.5:8000", "http://nas.lan")),
]


@pytest.mark.parametrize(("name", "headers"), ATTACKS)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_every_attack_is_refused(name, headers, method):
    assert refused(method, "/fleet", headers) is not None, (name, method)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_form_post_from_another_site_is_refused(method):
    headers = H(LOOPBACK, "http://evil.example", "cross-site", "navigate", "document")
    assert refused(method, "/fleet", headers) is not None


def test_a_person_opening_a_page_from_a_link_on_another_site_is_not_refused():
    headers = H(LOOPBACK, None, "cross-site", "navigate", "document")
    assert refused("GET", "/scopes", headers) is None


# -- every refusal names its cause ----------------------------------------------------------------
def test_a_host_refusal_names_the_flag_and_the_value():
    why = refused("GET", "/scopes", H("strata.example.com:8000"))
    assert "--allowed-host strata.example.com" in why and "Host" in why


def test_an_origin_refusal_names_the_flag_and_the_proxy():
    why = refused("PUT", "/fleet", H("192.168.1.5:8000", "http://nas.lan"))
    assert "--allowed-host nas.lan" in why and "Origin" in why


def test_a_cross_site_refusal_says_no_setting_allows_it():
    why = refused("PUT", "/fleet", H(LOOPBACK, "http://evil.example", "cross-site"))
    assert "another web site" in why and "cross-site" in why and "No setting allows it" in why
    assert "--allowed-host" not in why


# -- the layer, route by route --------------------------------------------------------------------
class _Recorder:
    def __init__(self):
        self.calls = []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return
        self.calls.append(scope)
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})


def _routes(application):
    found = []
    for route in application.routes:
        methods = getattr(route, "methods", None)
        path = re.sub(r"\{[^}]*\}", "x", route.path)
        if methods:
            found.extend((m, path) for m in sorted(methods) if m not in ("HEAD", "OPTIONS"))
    return found


def _answer(response):
    """Status and body, with the clock's readings taken out (they differ between two calls)."""
    body = re.sub(rb"\d{4}-\d{2}-\d{2}[T ][\d:.+Z-]+", b"<time>", response.content)
    return response.status_code, body


def _client(application, base="http://127.0.0.1:8000"):
    return TestClient(application, base_url=base, follow_redirects=False)


def test_each_attack_is_refused_on_every_route_whatever_the_caller():
    walked = _routes(create_app())
    assert len(walked) >= 30
    for allowed in ((), ("evil.example",)):  # an allowed host does not allow a cross-site page
        inner = _Recorder()
        client = _client(protect_console(inner, allowed_hosts=allowed))
        for method, path in walked:
            if path == "/":
                continue
            for name, headers in ATTACKS:
                if allowed and name == "DNS rebinding":
                    continue
                sent = {k.decode(): v.decode() for k, v in headers}
                response = client.request(method, path, headers=sent)
                assert response.status_code == 403, (method, path, name, allowed)
                assert response.json()["detail"]["error"] == "request_refused"
    assert inner.calls == []


def test_the_static_files_and_the_redirect_are_not_checked():
    inner = _Recorder()
    client = _client(protect_console(inner))
    for path in ("/", "/ui/index.html", "/ui/atlas.css"):
        assert client.get(path, headers={"host": "evil.example"}).status_code == 204
    assert [c["path"] for c in inner.calls] == ["/", "/ui/index.html", "/ui/atlas.css"]


def test_a_path_that_only_looks_like_a_static_file_is_checked():
    inner = _Recorder()
    client = _client(protect_console(inner))
    for path in ("/UI/index.html", "//ui/index.html", "/ui", "/uix/scopes"):
        assert client.get(path, headers={"host": "evil.example"}).status_code == 403, path


# -- a default `strata start` answers a request with no browser headers as before -----------------
@pytest.fixture()
def real_app(tmp_path):
    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(_FLEET, encoding="utf-8")
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    return create_app(settings=_console_settings(str(fleet_path), db_path))


def test_a_request_with_no_browser_headers_gets_the_same_answer_on_every_route(real_app):
    guarded = protect_console(real_app)
    with _client(real_app) as bare, _client(guarded) as wrapped:
        for method, path in _routes(real_app):
            one = bare.request(method, path)
            two = wrapped.request(method, path)
            assert _answer(one) == _answer(two), (method, path)
        for path in ("/", "/ui/index.html"):
            assert bare.get(path).status_code == wrapped.get(path).status_code


def test_a_bare_create_app_answers_without_any_check(real_app):
    with _client(real_app) as bare:
        hostile = {
            "host": "evil.example",
            "origin": "http://evil.example",
            "sec-fetch-site": "cross-site",
        }
        assert bare.get("/scopes", headers=hostile).status_code == 200


def test_protect_console_on_an_embedders_app_answers_like_the_wrapped_console(real_app):
    first, second = protect_console(real_app), protect_console(real_app, allowed_hosts=())
    with _client(first) as one, _client(second) as two:
        for host in ("127.0.0.1:8000", "evil.example", "mybox", "nas.lan"):
            assert (
                one.get("/scopes", headers={"host": host}).status_code
                == two.get("/scopes", headers={"host": host}).status_code
            )


def test_the_wrapped_app_still_shows_its_state(real_app):
    assert protect_console(real_app).state is real_app.state


# -- the token -------------------------------------------------------------------------------------
def test_with_a_token_every_route_refuses_without_it_and_names_the_way_in(real_app):
    guarded = protect_console(real_app, token="t" * 43)
    with _client(guarded) as client:
        walked = [r for r in _routes(real_app) if r[1] != "/"]
        assert len(walked) >= 30
        for method, path in walked:
            response = client.request(method, path)
            assert response.status_code == 401, (method, path)
            assert response.headers["www-authenticate"] == "Bearer"
            assert "--require-token" in response.json()["detail"]["detail"]
        for header in ("Bearer wrong", "t" * 43, "Basic " + "t" * 43, "Bearer"):
            assert client.get("/scopes", headers={"authorization": header}).status_code == 401


def test_with_the_token_the_answers_are_the_unprotected_ones(real_app):
    token = "k" * 43
    with _client(real_app) as bare, _client(protect_console(real_app, token=token)) as wrapped:
        for method, path in _routes(real_app):
            if path == "/":
                continue
            one = bare.request(method, path)
            two = wrapped.request(method, path, headers={"authorization": f"Bearer {token}"})
            assert _answer(one) == _answer(two), (method, path)


def test_the_static_files_need_no_token_so_the_page_can_load(real_app):
    with _client(protect_console(real_app, token="k" * 43)) as client:
        assert client.get("/ui/index.html").status_code == 200
        assert client.get("/").status_code == 307


def test_the_token_does_not_open_a_cross_site_request():
    inner = _Recorder()
    client = _client(protect_console(inner, token="k" * 43))
    response = client.put(
        "/fleet",
        headers={
            "authorization": "Bearer " + "k" * 43,
            "sec-fetch-site": "cross-site",
            "origin": "http://evil.example",
        },
    )
    assert response.status_code == 403 and inner.calls == []


def test_a_verified_token_is_marked_on_the_request_and_a_header_cannot_forge_the_mark():
    inner = _Recorder()
    token = "k" * 43
    client = _client(protect_console(inner, token=token))
    client.get("/scopes", headers={"authorization": f"Bearer {token}"})
    assert inner.calls[0].get(TOKEN_VERIFIED_KEY) is True
    open_inner = _Recorder()
    other = _client(protect_console(open_inner))
    other.get("/scopes", headers={TOKEN_VERIFIED_KEY: "1", "x-strata-token-verified": "1"})
    assert TOKEN_VERIFIED_KEY not in open_inner.calls[0]


def test_the_token_is_compared_in_constant_time():
    import inspect

    from strata import console_guard

    assert "hmac.compare_digest" in inspect.getsource(console_guard)


# -- fixes from the review of bcc02f0 -----------------------------------------------------
@pytest.mark.parametrize(
    ("host", "origin"),
    [
        ("strata.lan:80", "http://strata.lan"),
        ("strata.lan", "http://strata.lan:80"),
        ("strata.lan:80", "http://strata.lan:80"),
        ("strata.example.com:443", "https://strata.example.com"),
        ("strata.example.com", "https://strata.example.com:443"),
    ],
)
def test_the_default_port_is_the_same_address_with_or_without_it(host, origin):
    assert refused("PUT", "/fleet", H(host, origin), allowed=("strata.example.com",)) is None


@pytest.mark.parametrize(
    ("host", "origin"),
    [
        ("192.168.1.5:80", "http://192.168.1.5:8000"),  # another port
        ("192.168.1.5:8000", "http://192.168.1.5:80"),
        ("192.168.1.5:443", "http://192.168.1.5"),  # :443 is not the default of an http origin
        ("192.168.1.5:80", "https://192.168.1.5"),  # :80 is not the default of an https origin
        ("192.168.1.5:8080", "http://192.168.1.5:80"),
    ],
)
def test_any_other_port_difference_is_still_refused(host, origin):
    assert refused("PUT", "/fleet", H(host, origin)) is not None


def test_the_machines_own_names_are_looked_up_only_when_nothing_else_accepts_the_host():
    looked_up = []

    def names():
        looked_up.append(1)
        return OWN

    for host in ("127.0.0.1:8000", "mybox:8000", "nas.lan", "host.local"):
        assert check_request("GET", "/scopes", H(host), own_names=names) is None
    assert (
        check_request(
            "GET", "/scopes", H("evil.example"), allowed_hosts=("evil.example",), own_names=names
        )
        is None
    )
    assert check_request("GET", "/scopes", H("x", None, "same-origin"), own_names=names) is None
    assert looked_up == []  # nothing needed the lookup
    assert check_request("GET", "/scopes", H("mybox.example.org:8000"), own_names=names) is None
    assert looked_up == [1]


def test_creating_the_wrapper_does_not_look_up_the_machines_names(monkeypatch):
    import socket

    def boom(*a, **k):
        raise AssertionError("looked up the machine's name at start")

    monkeypatch.setattr(socket, "getfqdn", boom)
    monkeypatch.setattr(socket, "gethostname", boom)
    guarded = protect_console(_Recorder())
    client = _client(guarded)
    assert client.get("/scopes").status_code == 204  # a local Host never needs the lookup


def test_the_lookup_is_made_once_and_kept(monkeypatch):
    import socket

    calls = []
    monkeypatch.setattr(socket, "gethostname", lambda: calls.append("n") or "box")
    monkeypatch.setattr(socket, "getfqdn", lambda: calls.append("f") or "box.example.org")
    client = _client(protect_console(_Recorder()), base="http://box.example.org:8000")
    for _ in range(3):
        assert client.get("/scopes").status_code == 204
    assert sorted(calls) == ["f", "n"]
