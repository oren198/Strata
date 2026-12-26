# ruff: noqa: E501  (the JavaScript harness lines are strings)
"""The Console page sends the token (ADR 0019 D2): every fetch goes through one helper, the token
lives in the tab's session storage only, and with no token the page behaves exactly as before."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import strata

UI = Path(strata.__file__).parent / "_ui"
node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _helper_source() -> str:
    text = (UI / "store.js").read_text(encoding="utf-8")
    start = text.index("  const TOKEN_KEY")
    end = text.index("  consoleToken();\n", start) + len("  consoleToken();\n")
    return text[start:end]


def test_every_api_call_in_the_page_goes_through_the_one_helper():
    """store.js defines its own `fetch` that adds the token; fleet-edit.jsx calls window.strataFetch;
    no other file calls the network at all."""
    store = (UI / "store.js").read_text(encoding="utf-8")
    assert "function fetch(url, options)" in store
    native = [ln for ln in store.splitlines() if "window.fetch" in ln]
    assert len(native) == 1 and native[0].lstrip().startswith("const nativeFetch =")
    assert store.index("function fetch(url, options)") < store.index("await fetch(")
    other = []
    for path in sorted(UI.glob("*.js")) + sorted(UI.glob("*.jsx")):
        if path.name == "store.js":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"(?<![\w.])fetch\(", line) or "window.fetch" in line:
                other.append(f"{path.name}:{number}: {line.strip()}")
    assert other == []
    assert "window.strataFetch(" in (UI / "fleet-edit.jsx").read_text("utf-8")
    for name in ("XMLHttpRequest", "EventSource", "sendBeacon"):
        assert all(name not in p.read_text("utf-8") for p in UI.glob("*.js*")), name


def test_the_token_is_never_kept_in_local_storage_or_a_cookie():
    helper = _helper_source()
    assert "sessionStorage" in helper
    assert "localStorage" not in helper and "document.cookie" not in helper


def _run(hash_value: str, script: str) -> dict:
    harness = f"""
const HASH = {json.dumps(hash_value)};
const calls = [], replaced = [], session = {{}}, local = {{}};
const window = {{
  fetch: (url, options) => {{ calls.push({{ url, options }}); return Promise.resolve({{ ok: true }}); }},
  location: {{ hash: HASH, pathname: "/ui/index.html", search: "?a=1" }},
  sessionStorage: {{
    getItem: k => (k in session ? session[k] : null),
    setItem: (k, v) => {{ session[k] = v; }},
  }},
  localStorage: {{ setItem: (k, v) => {{ local[k] = v; }} }},
  history: {{ replaceState: (a, b, url) => {{ replaced.push(url); window.location.hash = ""; }} }},
}};
(function () {{
{_helper_source()}
}})();
const strataFetch = window.strataFetch;
(async () => {{
{script}
const seen = calls.map(c => ({{
  url: c.url,
  auth: c.options && c.options.headers instanceof Headers ? c.options.headers.get("Authorization") : null,
  type: c.options && c.options.headers instanceof Headers ? c.options.headers.get("Content-Type") : null,
  method: c.options ? c.options.method || null : null,
  same: c.options === SENT[c.url],
}}));
console.log(JSON.stringify({{ seen, replaced, session, local }}));
}})();
"""
    out = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return json.loads(out.stdout)


@node
def test_a_token_in_the_link_is_kept_for_the_tab_removed_from_the_address_and_sent():
    token = "Ab_-9" * 8
    done = _run(
        f"#token={token}",
        'const SENT = {}; await strataFetch("/a"); '
        'await strataFetch("/b", {method: "PUT", headers: {"Content-Type": "application/json"}, body: "{}"}); '
        'await strataFetch("/c", {headers: new Headers({"X-One": "1"})});',
    )
    assert [c["auth"] for c in done["seen"]] == [f"Bearer {token}"] * 3
    assert done["seen"][1]["type"] == "application/json" and done["seen"][1]["method"] == "PUT"
    assert done["replaced"] == ["/ui/index.html?a=1"]  # the fragment is gone from the address
    assert done["session"] == {"strata.console.token": token} and done["local"] == {}


@node
def test_the_token_survives_a_reload_of_the_page_in_the_same_tab():
    token = "z" * 43
    done = _run(
        "",
        f'const SENT = {{}}; window.sessionStorage.setItem("strata.console.token", "{token}"); await strataFetch("/a");',
    )
    assert done["seen"][0]["auth"] == f"Bearer {token}" and done["replaced"] == []


@node
@pytest.mark.parametrize(
    "hash_value", ["", "#section", "#token=", "#token=bad value", "#x=#token=abc"]
)
def test_with_no_token_the_page_calls_fetch_exactly_as_before(hash_value):
    done = _run(
        hash_value,
        'const options = {method: "POST", headers: {"A": "b"}}; const SENT = {"/a": options, "/b": undefined}; '
        'await strataFetch("/a", options); await strataFetch("/b");',
    )
    assert [c["auth"] for c in done["seen"]] == [None, None]
    assert done["seen"][0]["same"] is True  # the very same options object, untouched
    assert done["replaced"] == [] and done["session"] == {} and done["local"] == {}


def _refusal(status: int, body: str) -> object:
    harness = f"""
const window = {{ location: {{ hash: "" }}, sessionStorage: {{ getItem: () => null, setItem: () => {{}} }},
  history: {{ replaceState: () => {{}} }} }};
(function () {{
{_helper_source()}
}})();
const resp = {{ status: {status}, json: async () => ({body}) }};
window.strataRefusalText(resp).then(t => console.log(JSON.stringify(t)));
"""
    out = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return json.loads(out.stdout)


@node
@pytest.mark.parametrize("status", [401, 403])
def test_a_refusal_shows_the_servers_own_words(status):
    said = "The Console token is missing or wrong. Open the link strata start printed."
    body = json.dumps({"detail": {"error": "token_required", "detail": said}})
    assert _refusal(status, body) == said


@node
@pytest.mark.parametrize(
    ("status", "body"),
    [(500, '{"detail": {"detail": "x"}}'), (404, "{}"), (401, "{}"), (403, '{"detail": 5}')],
)
def test_any_other_failure_keeps_the_old_text(status, body):
    assert _refusal(status, body) is None


def test_the_page_uses_the_refusal_text_only_for_a_refusal_and_keeps_the_old_message_otherwise():
    store = (UI / "store.js").read_text("utf-8")
    app = (UI / "app.jsx").read_text("utf-8")
    assert "throw Object.assign(new Error(refusal), { refused: true })" in store
    assert "throw new Error(`GET /scopes returned ${resp.status}`)" in store
    assert "state.error && state.refused" in app
    ds = (UI / "ds.jsx").read_text("utf-8")
    assert "Can't reach the Strata backend" in ds and "strata start" in ds
