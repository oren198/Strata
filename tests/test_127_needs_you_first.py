"""The "Needs you" count is read before the graph reads each scope's summary (#334)."""

from __future__ import annotations

import shutil
from typing import Any

import pytest

from tests.test_console_graph_shell import _node, forty  # noqa: F401

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

AT_ONCE = 4  # graph.jsx's READS_AT_ONCE

# `/attention` is not answered until `release()` is called; each summary takes a moment, so that the
# requests in flight can be counted. The page's 2 s timer is held, and runs only when the test runs
# it, so that no test waits for it.
OPEN = """
let release, flying = 0, most = 0;
const held = new Promise((done) => { release = done; });
const answer = async (path) => {
  if (path === "/scopes") {
    const { strata, scopes, edges } = world;
    return { status: 200, body: { strata, scopes, edges, fleet_file_warning: null } };
  }
  if (path === "/staleness") return { status: 200, body: { window_days: 30, scopes: [] } };
  if (path === "/attention") {
    await held;
    if (world.count === "fails") return { status: 500, body: {} };
    return { status: 200, body: { count: 0, items: [], judge_worded: [] } };
  }
  const scope = /^\\/scopes\\/(\\w+)\\/summary$/.exec(path);
  if (scope) {
    most = Math.max(most, ++flying);
    await new Promise((done) => setTimeout(done, 5));
    flying -= 1;
    const body = { scope_id: scope[1], exists: true, ...world.summaries[scope[1]] };
    return { status: 200, body };
  }
  return { status: 404, body: {} };
};
const late = [], timer = globalThis.setTimeout;
globalThis.setTimeout = (run, ms, ...rest) =>
  (ms === 2000 ? late.push(run) : timer(run, ms, ...rest));
const page = require(DOM).open(UI, { answer });
const summaries = () => page.asked.filter((u) => u.endsWith("/summary"));
const counted = () => !page.all(".graph-under").some((t) => t.textContent === "…");
await page.until(() => page.all(".graph-node").length === 40, "the graph's 40 scopes");
await page.wait(100);
const early = summaries().length;
const waits = late.length;
if (world.count === "never") late.forEach((run) => run());
else release();
await page.until(() => summaries().length === 40 && counted(), "every scope's counts");
const at = (end) => page.asked.findIndex((u) => u.endsWith(end));
return {
  early, most, waits,
  first: [at("/attention"), at("/summary")],
  read: new Set(summaries()).size,
  drawn: page.all(".graph-node").length,
  errors: page.errors,
};
"""


@pytest.mark.parametrize("count", ["answers", "fails", "never"])
def test_the_count_is_read_before_any_summary_and_summaries_a_few_at_a_time(
    forty: dict[str, Any],  # noqa: F811
    count: str,
) -> None:
    """With a count that never answers, the summaries start when the page's wait is over."""
    out = _node(OPEN, world={**forty, "count": count})

    assert out["early"] == 0, "a summary was asked for before the count was answered"
    assert out["waits"] == 1
    assert 0 <= out["first"][0] < out["first"][1]
    assert out["most"] == AT_ONCE
    assert out["read"] == 40
    assert out["drawn"] == 40
    assert out["errors"] == []
