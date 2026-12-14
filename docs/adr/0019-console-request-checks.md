# 19. The Console API refuses requests from other web sites, and can require a token

**Status:** Accepted (2026-12-14, shipped in 1.23.0)
**Related:** ADR 0002 (addendum 2026-12-12), ADR 0008 (the operator), ADR 0009 (remote boundaries)

## Context

`strata start` serves the Console and its HTTP API. Whoever can call that API holds the operator's
powers: reading every scope, replacing directives, rewriting the fleet. A web page open in the
operator's browser could reach that API.

Two constraints:
- **The engine stands alone.** The MCP server, the CLI, the hooks and the judge never need the Console.
- **What works today keeps working.** Opening the Console, local scripts and embedding hosts must not
  need a change.

## Decision

**D1. `strata start` refuses requests that another web site sent.** These checks are always on there.
They cover every route except the Console's static files and the redirect from `/`, which hold no
memory. They read headers that a browser sets and a page cannot forge.

1. **`Sec-Fetch-Site`.** `cross-site` and `same-site` are refused, unless the request is a person
   opening a page. `same-site` includes a page on another port of this machine.
2. **`Origin`,** when `Sec-Fetch-Site` is absent. An `Origin` must match `Host`, or name a
   host given with `--allowed-host`. A different local `Origin` is accepted only when `Host` is this
   machine's loopback address: browsers always send `Sec-Fetch-Site` there, so its absence means a
   plain-HTTP proxy rewrote `Host`. (A browser from before about 2023 doesn't send it, and is the
   exception.)
3. **`Host`.** This stops DNS rebinding, where a site makes its own name point at this machine. Accepted:
   IP addresses; names without a dot; names under `.localhost`, `.local`, `.internal`, `.lan`, `.home`,
   `.corp`, `.test` and `.home.arpa`; this machine's own name; names given with `--allowed-host`; and
   any name when `Sec-Fetch-Site` is `same-origin` or `none`. Browsers send that header only over HTTPS
   or to this machine itself, so its presence shows that the name was not rebound.

The checks apply to every API route, whoever the caller is. A local script that sends none of the
browser headers and calls a local name or an IP address passes. Every refusal says what was refused
and why. Where a flag can allow the request, it names that flag with the value to use.

**D2. A token, if the operator asks for one.** `strata start --require-token` makes a random token
(256 bits) for that run and prints a link with the token after `#`, which browsers never send to a
server. The Console keeps it in the tab's session storage and sends it as `Authorization: Bearer ...`.
Every API route then needs it, reads included. Strata writes it to no file. There is no cookie, because
browsers send a `127.0.0.1` cookie to every port on that address.

Any script that the page loads can read the token. So every third-party script names an exact version
and carries an integrity hash, and a test enforces this.

**D3. A non-loopback `--host` starts with a warning. This is the operator's decision for now** (2026-12-12);
requiring the token there may come back. The warning says that anyone who can reach the port can read
every scope, change directives and rewrite the fleet, that traffic is not encrypted, and that
`--require-token` requires a token. `--accept-network-risk` shortens the warning to one line. It never
removes it, and it changes no check. With the token on, the warning says only that traffic, the token
included, is not encrypted. Both settings can also be stored under `[console]` in
`.strata/config.toml`, as `require_token` and `accept_network_risk`.

**D4. `create_app()` is unchanged.** The checks belong to `strata start`, not to the app. An embedding
host has its own domain, its own clients and its own authentication, and the checks could refuse them. **So
an embedding host is not protected by default.** It can turn on the same checks with one documented
call: `protect_console(app, allowed_hosts=(...), token=None)`. `strata start` uses that same call.

**D5. `POST /contribute` stays open, and the record says how the contribution came.** The mark reads:
"Received over HTTP. The scope is as stated in the request and was not checked against a session
binding." With D2 on, it adds that the request carried the Console token. The mark appears wherever a
person is shown the contribution's author. The route gains no new powers.

**D6. Agent credentials, later.** If Strata issues credentials to agents, each opens only what its one
assigned scope may read and do, and the agent's identity comes from the credential, never from the
request body. None are issued now.

## What stays open

- **By default, anyone who can reach the port has the operator's powers, reads included.** On a loopback
  host that means every program and every user on this machine. On any other host it means everyone on
  the network. `--require-token` closes this.
- **Nothing here separates the operator from a program running as the same user.** Such a program, an
  agent with a shell included, can read the token from the terminal or from the server's memory, and can
  open the database directly.
- **`POST /contribute` lets the caller name any scope,** and the caller then has that scope's rights: it
  can change the scope's directives and adopt proposals made to it, subject to the judge.
- **The judge is not shown the HTTP mark.** It judges such a contribution as if the scope had been
  checked. Whether to show it is an open question.
- On a non-loopback host over plain HTTP, another site can still cause a read whose answer it can't see.
- Another site can still show the Console inside a frame and try to trick a person into clicking.
- Running `uvicorn strata.app:app` directly skips the checks, as any embedding host does.
- Nothing is encrypted, and no check says which person acted.

## Alternatives

- **A token by default:** rejected. It would stop every script that calls the API today, and change how
  the Console opens.
- **A fixed list of allowed hosts:** rejected. It would stop access by LAN address, by container name and
  through most proxies.
- **An Origin check alone:** rejected. It misses DNS rebinding, and it refuses saves through a proxy that
  rewrites `Host`, which is nginx's default.
