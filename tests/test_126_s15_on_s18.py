"""S15 on S18: the review line under Needs you's filters, and the panel's own address."""

from __future__ import annotations

import shutil
import socket
import threading
import time

import pytest
import uvicorn

from strata.app import create_app
from strata.console_guard import protect_console
from tests.test_126_real_answers_pages import OPEN
from tests.test_126_s6a_attention import _note
from tests.test_126_s15_review_reports import _accept, _pass, world  # noqa: F401
from tests.test_console_graph_shell import _node
from tests.v121_126_support import World

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_the_line_filters_by_kind_and_leads_to_an_address(world: World) -> None:  # noqa: F811
    _accept(world, "c_1")
    _pass(world)
    _note(world, "c_f", "failed", scope="g_web")
    world.store.record_judgment_attempt(
        contribution_id="c_f", error_class="APIError", outcome="judge_failed"
    )
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(protect_console(create_app()), port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(500):
        if server.started:
            break
        time.sleep(0.01)

    out = _node(
        OPEN
        + """
        await page.click(page.one(".shell-top .ds-needs-you"));
        const line = '[data-item="lost_rule"]';
        await page.until(() => page.all(line).length > 0, "the line");
        const chips = page.all('.ds-needs-page [aria-label="Kind"] button');
        const words = chips.map((b) => b.textContent);
        await page.click(
          chips.find((b) => b.textContent.startsWith("Rules in no summary")) || chips[0]);
        const left = page.all(".ds-needs-page [data-item]").map((n) => n.getAttribute("data-item"));
        await page.click(page.all(line + " button").find((b) => b.textContent === "See them"));
        const rows = () => page.all('[data-part="review-reports"] li');
        await page.until(() => rows().length > 0, "the section");
        return { words, left, hash: location.hash };
        """,
        base=f"http://127.0.0.1:{port}",
    )
    server.should_exit = True
    thread.join(timeout=10)

    assert "Rules in no summary 1" in out["words"]
    assert not any("lost" in words.lower() for words in out["words"])
    assert out["left"] == ["lost_rule"]
    assert out["hash"] == "#graph/g_org/holds/review"
