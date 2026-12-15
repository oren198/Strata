"""The fake Strata server plus one tool, ``env_probe``, that returns the server's OWN environment.

Used only to assert on what the engine subprocess really receives (the allowlist test).
"""

from __future__ import annotations

import os

import strata.mcp.server as server
from strata.scope_manager import ScopeManagerJudgment


class _NoJudge:
    def judge(self, **_kwargs):  # noqa: ANN003, ANN201
        return ScopeManagerJudgment(decision="decline", reasoning="unused", new_summary=None)


server._build_scope_manager = lambda: _NoJudge()  # noqa: SLF001


@server.mcp.tool()
def env_probe() -> dict:
    """Return this process's environment."""
    return {"environ": dict(os.environ)}


server.main()
