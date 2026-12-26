"""Write what an agent read in 1.25.1, for the test that 1.26 gives it the same bytes (#136).

Run it in a venv that holds the published 1.25.1, never this repo's code::

    python -m venv /tmp/v1251 && /tmp/v1251/bin/pip install strata-mem==1.25.1
    /tmp/v1251/bin/python tests/fixtures/perspective_1251/generate.py

It builds the store of ``tests/v126_s6b_support.py``, asks 1.25.1's own MCP server for the
perspective of each scope in :data:`SCOPES`, and writes the answer's text to ``<scope>.json``
beside this file. Every date and id in it is fixed. No network, no key.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCOPES = ("g_farm", "g_till", "g_site")


def read_as(scope: str) -> bytes:
    """The text ``strata_read_perspective`` answers in *scope*, from the installed engine."""
    support = HERE.parent.parent / "v126_s6b_support.py"
    spec = importlib.util.spec_from_file_location("s6b_support", support)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = Path(tempfile.mkdtemp())
    db = module.build(root)
    os.chdir(root)
    os.environ.update(
        STRATA_DB_PATH=db,
        STRATA_SUMMARIES_DIR=str(root / "summaries"),
        STRATA_FLEET_CONFIG=str(root / "fleet.yaml"),
        STRATA_AGENT_SCOPE=scope,
        STRATA_AGENT_SESSION_ID="sess_golden",
    )
    from strata.mcp import server  # noqa: PLC0415 — it reads the environment when imported
    from strata.project_config import resolve_storage_paths  # noqa: PLC0415

    server._set_paths(resolve_storage_paths())  # noqa: SLF001
    server._init_stores()  # noqa: SLF001
    answer = asyncio.run(server.mcp.call_tool("strata_read_perspective", {}))
    (content,) = answer[0] if isinstance(answer, tuple) else answer
    return content.text.encode("utf-8")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        (HERE / f"{sys.argv[1]}.json").write_bytes(read_as(sys.argv[1]))
    else:
        for each in SCOPES:  # a process per scope: the server binds its scope once
            subprocess.run([sys.executable, __file__, each], check=True)
