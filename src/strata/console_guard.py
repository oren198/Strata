"""Request checks for the Console's HTTP API (ADR 0019).

``strata start`` serves the Console and its API behind :func:`protect_console`. The checks refuse a
request that another web site caused a browser to send, and (with ``--require-token``) any request
without the token. They read headers a browser sets and a page cannot forge: ``Sec-Fetch-Site``,
``Origin`` and ``Host``.

``create_app()`` and ``strata.app:app`` are NOT changed: an embedding host has its own clients and
its own authentication, and these checks could refuse them. **An embedder is not protected unless it
calls** ``protect_console(app, allowed_hosts=(...), token=None)`` **itself.**

The checks cover every route except the Console's static files (``/ui/...``) and the redirect from
``/``, which hold no memory.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import socket
from collections.abc import Awaitable, Callable, Iterable, MutableMapping
from typing import Any
from urllib.parse import urlsplit

from strata.console_marks import TOKEN_VERIFIED_KEY

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

#: How ``strata start`` hands its settings to the module uvicorn imports (``--reload`` needs an
#: import string). The token is read once and taken out of the environment of the server.
ALLOWED_HOSTS_ENV = "STRATA_CONSOLE_ALLOWED_HOSTS"
TOKEN_ENV = "STRATA_CONSOLE_TOKEN"  # noqa: S105 (a variable name, not a secret)


#: Host names under these suffixes are taken to be this machine's own network.
PRIVATE_SUFFIXES = ("localhost", "local", "internal", "lan", "home", "corp", "test", "home.arpa")


def _hostname(netloc: str) -> str:
    """The lower-case host of a ``host[:port]`` string, without a trailing dot, or ``""``."""
    try:
        return (urlsplit("//" + netloc).hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def _is_local_name(host: str) -> bool:
    """An IP address, a name without a dot, or a name under a private suffix."""
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if "." not in host:
        return True
    return any(host == s or host.endswith("." + s) for s in PRIVATE_SUFFIXES)


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.endswith(".localhost")


def _own_names() -> frozenset[str]:
    """This machine's own names. ``socket.getfqdn`` can wait on DNS, so this runs only when a Host
    is accepted by no other rule, and the result is kept (see :class:`_ProtectedConsole`)."""
    names: set[str] = set()
    for lookup in (socket.gethostname, socket.getfqdn):
        try:
            name = lookup().rstrip(".").lower()
        except OSError:
            continue
        if name:
            names.add(name)
    return frozenset(names)


def normalize_allowed_hosts(allowed_hosts: Iterable[str]) -> tuple[str, ...]:
    """Host names as the checks compare them: lower case, no port, no trailing dot."""
    return tuple(h for h in (_hostname(str(a).strip()) for a in allowed_hosts) if h)


def _without_default_port(netloc: str, scheme: str) -> str:
    """*netloc* without ``:80`` (an http origin) or ``:443`` (https). Any other port stays."""
    default = {"http": ":80", "https": ":443"}.get(scheme)
    return netloc[: -len(default)] if default and netloc.endswith(default) else netloc


def _is_exempt(path: str) -> bool:
    return path == "/" or path.startswith("/ui/")


def _header_values(headers: Iterable[tuple[bytes, bytes]], name: bytes) -> list[str]:
    return [v.decode("latin-1") for k, v in headers if k.lower() == name]


def check_request(
    method: str,
    path: str,
    headers: Iterable[tuple[bytes, bytes]],
    *,
    allowed_hosts: tuple[str, ...] = (),
    own_names: frozenset[str] | Callable[[], frozenset[str]] = frozenset(),
) -> str | None:
    """Why the request is refused (plain words, naming the setting that would allow it), or None."""
    if _is_exempt(path):
        return None
    headers = list(headers)
    site = (_header_values(headers, b"sec-fetch-site") or [None])[0]
    mode = (_header_values(headers, b"sec-fetch-mode") or [None])[0]
    dest = (_header_values(headers, b"sec-fetch-dest") or [None])[0]
    hosts = _header_values(headers, b"host")

    # Host: stops DNS rebinding. `same-origin` and `none` are sent only over HTTPS or to this
    # machine itself, so their presence shows the name was not rebound.
    for raw in hosts:
        name = _hostname(raw)
        if not (
            _is_local_name(name)
            or name in allowed_hosts
            or site in ("same-origin", "none")
            or name in (own_names() if callable(own_names) else own_names)
        ):
            return (
                f"Refused: the Host {raw!r} is not recognised as this machine. This stops a web "
                "site from pointing its own name at this machine (DNS rebinding). If this is the "
                f"name you use for the Console, restart with --allowed-host {name} "
                f"(an embedding host: protect_console(app, allowed_hosts=({name!r},)))."
            )

    # Sec-Fetch-Site: another site, or another port of this machine, caused this request.
    if site in ("cross-site", "same-site"):
        if method in ("GET", "HEAD") and mode == "navigate" and dest == "document":
            return None  # a person opening a page
        return (
            f"Refused: this request was sent by another web site (Sec-Fetch-Site: {site}). "
            "No setting allows it."
        )

    # Origin, when the browser sent no Sec-Fetch-Site (an older browser, or a plain-HTTP proxy).
    if site is None:
        for origin in _header_values(headers, b"origin"):
            try:
                parts = urlsplit(origin)
                netloc = parts.netloc.lower()
            except ValueError:
                parts, netloc = None, ""
            # The same address, written with or without its scheme's default port.
            scheme = parts.scheme.lower() if parts is not None else ""
            netloc = _without_default_port(netloc, scheme)
            lowered_hosts = [_without_default_port(h.lower(), scheme) for h in hosts]
            origin_host = _hostname(netloc)
            if netloc and (
                netloc in lowered_hosts
                # A different local Origin is accepted only when Host is this machine's loopback:
                # browsers always send Sec-Fetch-Site there, so its absence means a plain-HTTP
                # proxy rewrote Host.
                or (
                    _is_local_name(origin_host)
                    and bool(hosts)
                    and all(_is_loopback(_hostname(h)) for h in hosts)
                )
                or origin_host in allowed_hosts
            ):
                continue
            return (
                f"Refused: the Origin {origin!r} does not match this Console's Host "
                f"({', '.join(hosts) or 'none'}). If a proxy in front of the Console changes the "
                f"Host header, restart with --allowed-host {origin_host or '<proxy name>'} "
                "(an embedding host: protect_console(app, allowed_hosts=(...)))."
            )
    return None


def _bearer(headers: Iterable[tuple[bytes, bytes]]) -> str | None:
    for value in _header_values(headers, b"authorization"):
        scheme, _, credential = value.partition(" ")
        if scheme.lower() == "bearer" and credential.strip():
            return credential.strip()
    return None


async def _refuse(
    send: Send, status: int, error: str, detail: str, *, bearer: bool = False
) -> None:
    body = json.dumps({"detail": {"error": error, "detail": detail}}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if bearer:
        headers.append((b"www-authenticate", b"Bearer"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class _ProtectedConsole:
    def __init__(self, app: ASGIApp, allowed_hosts: tuple[str, ...], token: str | None) -> None:
        self.app = app
        self.allowed_hosts = allowed_hosts
        self.token = token
        self._own_names: frozenset[str] | None = None

    def own_names(self) -> frozenset[str]:
        if self._own_names is None:
            self._own_names = _own_names()
        return self._own_names

    def __getattr__(self, name: str) -> Any:
        # `.state`, `.routes`, ... of the wrapped app stay reachable (tests and embedders).
        return getattr(self.app, name)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        is_http = scope["type"] == "http"
        path = scope.get("path", "")
        if not _is_exempt(path):
            why = check_request(
                scope.get("method", "GET"),
                path,
                scope["headers"],
                allowed_hosts=self.allowed_hosts,
                own_names=self.own_names,
            )
            if why is not None:
                if is_http:
                    await _refuse(send, 403, "request_refused", why)
                else:
                    await send({"type": "websocket.close", "code": 1008})
                return
            if self.token is not None:
                given = _bearer(scope["headers"])
                if given is None or not hmac.compare_digest(
                    given.encode("utf-8"), self.token.encode("utf-8")
                ):
                    if is_http:
                        await _refuse(
                            send,
                            401,
                            "token_required",
                            "This Console was started with --require-token. Open the link that "
                            "`strata start` printed (it ends in #token=...), or send the header "
                            "'Authorization: Bearer <token>'.",
                            bearer=True,
                        )
                    else:
                        await send({"type": "websocket.close", "code": 1008})
                    return
                scope = {**scope, TOKEN_VERIFIED_KEY: True}
        await self.app(scope, receive, send)


def protect_console(
    app: ASGIApp, allowed_hosts: Iterable[str] = (), token: str | None = None
) -> ASGIApp:
    """Wrap *app* in the Console's request checks (ADR 0019). ``strata start`` uses this call.

    Refuses a request another web site caused (``Sec-Fetch-Site``, ``Origin``), and a ``Host`` that
    is not this machine's own network (DNS rebinding), on every route except ``/`` and ``/ui/...``.
    *allowed_hosts* names further hosts to accept, for example a proxy's name. With *token*, every
    such route also needs ``Authorization: Bearer <token>``.

    An app that is not wrapped, an embedding host included, is not checked.
    """
    return _ProtectedConsole(app, normalize_allowed_hosts(allowed_hosts), token or None)


# ---------------------------------------------------------------------------
# The warning `strata start` prints when --host is not a loopback address (ADR 0019 D3).
# The README's limits quote NETWORK_RISK_SENTENCE; a test keeps the two the same.
# ---------------------------------------------------------------------------

NETWORK_RISK_SENTENCE = (
    "Anyone who can reach that port can read every scope, change directives and rewrite the fleet."
)
NETWORK_UNENCRYPTED_SENTENCE = "Traffic is not encrypted."
NETWORK_TOKEN_SENTENCE = "Traffic, the token included, is not encrypted."


def url_host(host: str) -> str:
    """*host* as it is written in a URL: an IPv6 address goes in brackets."""
    bare = host.strip().strip("[]")
    return f"[{bare}]" if ":" in bare else host


def is_loopback_host(host: str) -> bool:
    """Whether a ``--host`` value binds only this machine (``127.0.0.0/8``, ``::1``, localhost)."""
    name = host.strip().strip("[]").lower()
    return _is_loopback(name)


def network_warning(
    host: str, port: int, *, token_required: bool = False, accept_risk: bool = False
) -> list[str]:
    """The lines printed for a non-loopback *host*; empty for a loopback one.

    ``accept_risk`` (``--accept-network-risk``) makes it one line; it never removes it, changes no
    check. With the token on, the warning says only that traffic, the token included, is not
    encrypted.
    """
    if is_loopback_host(host):
        return []
    where = f"{url_host(host)}:{port}"
    if token_required:
        return [
            f"WARNING: the Console is reachable from the network on {where}. "
            f"{NETWORK_TOKEN_SENTENCE}"
        ]
    if accept_risk:
        return [
            f"WARNING: the Console is reachable from the network on {where}. "
            f"{NETWORK_RISK_SENTENCE} {NETWORK_UNENCRYPTED_SENTENCE}"
        ]
    return [
        f"WARNING: the Console is reachable from the network on {where}.",
        f"  {NETWORK_RISK_SENTENCE}",
        f"  {NETWORK_UNENCRYPTED_SENTENCE}",
        "  --require-token makes the Console ask for a token; --accept-network-risk shortens "
        "this warning to one line.",
    ]
