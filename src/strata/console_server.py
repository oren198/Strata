"""The Console as ``strata start`` serves it: ``strata.app:app`` behind ``protect_console``.

uvicorn's ``--reload`` needs an import string, so this small module builds the protected app from
what ``strata start`` put in the environment. It calls the same :func:`protect_console` an embedding
host is told to call. Run ``uvicorn strata.console_server:app`` for the same checks;
``uvicorn strata.app:app`` skips them, as any embedding host does without the call.
"""

from __future__ import annotations

import json
import os

from strata.app import app as _app
from strata.console_guard import ALLOWED_HOSTS_ENV, TOKEN_ENV, protect_console


def _allowed_hosts() -> list[str]:
    try:
        loaded = json.loads(os.environ.get(ALLOWED_HOSTS_ENV, "[]"))
    except ValueError:
        return []
    return [str(h) for h in loaded] if isinstance(loaded, list) else []


# Read the token once and take it out of this process's environment, so a program the server
# starts does not inherit it.
_token = os.environ.pop(TOKEN_ENV, None) or None

app = protect_console(_app, allowed_hosts=_allowed_hosts(), token=_token)
