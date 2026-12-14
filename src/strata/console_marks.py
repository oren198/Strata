"""Words and keys shared by the Console's request checks and the code that records a contribution.

Kept apart from :mod:`strata.console_guard` so that the engine (the MCP server, the CLI, the hooks)
can name them without importing the Console's checks.
"""

from __future__ import annotations

#: The scope key the Console's checks set, on a request that carried the right token. A client
#: cannot set it: it is not a header. ``POST /contribute`` reads it for the record's HTTP mark.
TOKEN_VERIFIED_KEY = "strata.console_token_verified"

#: The mark on a contribution that came over HTTP (ADR 0019 D5). Shown wherever a person is shown
#: the contribution's author; never put into a prompt.
RECEIVED_OVER_HTTP = (
    "Received over HTTP. The scope is as stated in the request and was not checked against a "
    "session binding."
)
CARRIED_THE_TOKEN = " The request carried the Console token."


def received_via_mark(received_via: str | None) -> str:
    """The sentence for a ``received_via`` value ('' when the contribution did not come by HTTP)."""
    if received_via == "http":
        return RECEIVED_OVER_HTTP
    if received_via == "http+token":
        return RECEIVED_OVER_HTTP + CARRIED_THE_TOKEN
    return ""
