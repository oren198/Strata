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

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

#: The scope key the guard sets, on a request that carried the right token. A client cannot set it:
#: it is not a header. ``POST /contribute`` reads it for the record's HTTP mark.
TOKEN_VERIFIED_KEY = "strata.console_token_verified"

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
    own_names: frozenset[str] = frozenset(),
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
            or name in own_names
            or name in allowed_hosts
            or site in ("same-origin", "none")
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
        lowered_hosts = [h.lower() for h in hosts]
        for origin in _header_values(headers, b"origin"):
            try:
                netloc = urlsplit(origin).netloc.lower()
            except ValueError:
                netloc = ""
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
        self.own_names = _own_names()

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
