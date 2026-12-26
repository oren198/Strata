"""What an installed engine says and does in a project, run as a process of its own.

``generate.py`` and ``tests/test_126_upgrade_from_1251.py`` run this one file with 1.25.1's
interpreter and with this repo's, in a directory that holds ``.strata/``::

    python engine.py read [SCOPE ...]    # the perspective of each scope, as its session reads it
    python engine.py write SCOPE TEXT    # one context note, admitted by a scripted judge

It prints one line of JSON. No network, no key.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def read(scopes: list[str]) -> dict[str, Any]:
    """``strata_read_perspective`` as the MCP server answers it in each scope."""
    os.environ["STRATA_AGENT_SCOPE"] = scopes[0]
    os.environ["STRATA_AGENT_SESSION_ID"] = "s-reader"
    from strata.mcp import server  # noqa: PLC0415 — it reads the environment when imported
    from strata.project_config import resolve_storage_paths  # noqa: PLC0415

    server._set_paths(resolve_storage_paths())  # noqa: SLF001
    server._init_stores()  # noqa: SLF001
    answers = {}
    for scope in scopes:
        server._AGENT_SCOPE = scope  # noqa: SLF001
        answer = asyncio.run(server.mcp.call_tool("strata_read_perspective", {}))
        # 1.25.1 answers with a list of contents, 1.26 with the SDK's result object
        (content,) = getattr(answer, "content", answer)
        answers[scope] = json.loads(content.text)
    return answers


def write(scope: str, text: str) -> dict[str, Any]:
    sys.path.insert(0, str(HERE.parent / "upgrade_1241"))
    from harness import Store, verdict  # noqa: PLC0415

    from strata.stores import open_embedded_stores  # noqa: PLC0415

    with open_embedded_stores() as opened:
        store = Store(
            root=Path.cwd() / ".strata",
            fleet=opened.fleet_config,
            rs=opened.record_store,
            summaries=opened.summary_store,
        )
        answer = verdict("accept_as_context", context_ops=[{"op": "add", "text": text}])
        note = store.contribute(scope, text, answer, session="s-writer")
        judgment = store.rs.get_judgment(note)
        return {"id": note, "decision": judgment.decision, "context": store.context(scope)}


if __name__ == "__main__":
    command, *rest = sys.argv[1:]
    print(json.dumps(read(rest) if command == "read" else write(*rest)))
