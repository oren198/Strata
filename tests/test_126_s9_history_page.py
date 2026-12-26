"""The Console's History page (issues #291 and #304, S9).

The page runs in Node as in tests/test_console_graph_shell.py. Every answer it gets is the real
server's, on the invented bakery of tests/v126_s9_support.py; a test that needs a slow or a broken
server says so for one route. What a browser's layout decides is checked by eye.
"""

from __future__ import annotations

import re
import shutil
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.record_store import RecordStore
from strata.settings import get_settings
from tests import v126_s9_support as bakery
from tests.test_126_s9_left_memory import fill_with_many
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

GAP = "Left memory; no act records why"

# `answers` is the server; a page that asks for more than it has is run again with that added. A
# write of any kind is an error. Before `script` the graph is open and has everything.
PAGE = """
const missing = [], slow = {}, broken = {};
const answer = async (path, options) => {
  if (options.method && options.method !== "GET") throw new Error(`a write: ${path}`);
  if (broken[path]) return { status: 500, body: { detail: broken[path] } };
  if (!answers[path]) { missing.push(path); return { status: 404, body: { detail: "not yet" } }; }
  if (slow[path]) await page.wait(slow[path]);
  return answers[path];
};
const page = require(DOM).open(UI, { answer });
const idle = async () => {
  for (let was = -1; was !== page.asked.length;) { was = page.asked.length; await page.wait(40); }
};
const press = async (label) => { await page.click(page.button(label)); await idle(); };
const chip = async (label) => {
  const found = page.all(".ds-chips button").find((b) => b.textContent.startsWith(label));
  if (!found) throw new Error(`no chip ${label}`);
  await page.click(found); await idle();
};
const lines = () => page.all(".history-box tbody tr");
const cells = () => lines().map((tr) => tr.querySelectorAll("td").map((td) => td.textContent));
const row = async (words) => {
  const found = lines().find((tr) => tr.textContent.includes(words));
  if (!found) throw new Error(`no row with ${words}`);
  await page.click(found.querySelector("button")); await idle();
};
const box = (title) => {
  const found = page.all(".history-box").find((b) => b.querySelector("h2").textContent === title);
  if (!found) throw new Error(`no part ${title}`);
  return found;
};
const list = () => box("Left memory or never got in").textContent;
const panel = () => page.text(".ds-panel");
const find = async (id) => {
  await page.set(page.one(".history-find input"), id);
  await page.fire(page.one(".history-find"), "submit"); await idle();
};
const last = (path) => page.asked.filter((url) => url.includes(path)).pop();
const run = async () => {
  await page.until(() => page.all(".graph-node").length === 3 || missing.length, "the graph");
  await idle();
  SCRIPT
};
let out;
try { out = await run(); } catch (err) { if (!missing.length) throw err; }
return { out, missing, errors: page.errors };
"""


class Shop:
    """The served bakery, and what it has answered: the tests only read, so one is enough."""

    def __init__(self, http: TestClient, root: Path) -> None:
        self.http, self.root = http, root
        self.answers: dict[str, Any] = {}

    def page(self, script: str) -> Any:
        for _ in range(12):
            got = _node(PAGE.replace("SCRIPT", script), answers=self.answers)
            new = [path for path in got["missing"] if path not in self.answers]
            if not new:
                assert got["errors"] == []
                return got["out"]
            for path in new:
                reply = self.http.get(path)
                self.answers[path] = {"status": reply.status_code, "body": reply.json()}
        raise AssertionError(f"the page keeps asking for more: {new}")

    def history(self, script: str) -> Any:
        return self.page('await press("History");' + script)


def _open(root: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(root)
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")  # the reader's
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(root / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(root / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(root / "summaries"))
    get_settings.cache_clear()
    with TestClient(create_app(settings=get_settings())) as http:
        yield Shop(http, root)
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("bakery")
    bakery.build(root)
    with pytest.MonkeyPatch.context() as patch:
        yield from _open(root, patch)


@pytest.fixture
def busy_shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    """The bakery with as many more notes as the test asks for."""
    bakery.build(tmp_path)
    fill_with_many(tmp_path, notes=request.param)
    yield from _open(tmp_path, monkeypatch)


# -- what left memory, or never got in -------------------------------------------------------------

#: text: (scope, what became of it, kind, why). The date is the server's test's.
ROWS = {
    "Open until ten.": ("Counter", "Lapsed", "Directive",
                        "Lapsed while it was held for your review"),
    "Give the first loaf away.": ("Counter", "Rejected by you", "Directive",
                                  "Rejected in your review" "We can't afford it."),
    "Testing, please ignore.": ("Counter", "Closed unjudged", "Context",
                                "Closed before the judge looked at it, by you, the operator"
                                "Only a test."),
    "at midday.": ("Counter", "Closed unjudged", "Context",
                   "Closed before the judge looked at it, by an agent of Counter" "Said twice."),
    "at noon.": ("Counter", "Judge failed", "Context",
                 "The judge failed on it, so there is no verdict"
                 "The judge didn't answer in time, so there is no decision."),
    "Paint the counter gold.": ("Counter", "Declined", "Context",
                                "Declined by the scope's judge" "Nobody asked for gold."),
    # each `removed_by` of a directive
    "Hand out paper bags only.": ("Counter", "Removed", "Directive", GAP),
    "Rye bread costs five.": ("Counter", "Removed", "Directive",
                            "Replaced by an agent of Counter" "c_rye3"),
    "Keep one queue.": ("Counter", "Removed", "Directive",
                        "Removed by you, the operator" "Two queues are faster."
                        "Bring it back…"),
    "Close at three on Sundays.": ("Counter", "Removed", "Directive",
                                   "Lapsed on its end date" "Its end date has passed."
                                   "Bring it back…"),
    "Offer a tasting plate until the fair.": ("Counter", "Removed", "Directive", "Fulfilled"),
    "Wear the blue apron.": ("Counter", "Removed", "Directive",
                             "Retired" "Nobody wears it." "It is back since, and binds again."),
    "Count the till at closing.": ("Counter", "Removed", "Directive",
                                   "Retired" "The new till counts itself."
                                   "Bring it back…"),
    # each `removed_by` of a line of context
    "The timer runs slow.": ("Oven", "Removed", "Context line", GAP),
    "A mouse was seen in May.": ("Oven", "Removed", "Context line", GAP),
    "The salt is in the blue tin.": ("Oven", "Removed", "Context line",
                                     "Rewritten by an entry you approved" "Approved change"),
    "Flour comes on Tuesdays.": ("Oven", "Removed", "Context line",
                                 "Changed when an input changed"),
    "The left door sticks.": ("Oven", "Removed", "Context line",
                              "Shortened to fit the word budget" "It was fixed."),
    "Check it twice.": ("Oven", "Removed", "Context line",
                        "Dropped by the judge" "The line itself stayed, but no longer rests on "
                        "all of its notes."),
    # what left before 1.25
    "Rye bread costs four.": ("Counter", "Removed", "Directive",
                            "Replaced by an agent of Counter" "c_rye2"),
    "Yeast keeps for a week.": ("Oven", "Removed", "Context line",
                                "Shortened to fit the word budget"),
    "Write prices in chalk.": ("Counter", "Removed", "Directive", "Retired" "It rains."
                               "Bring it back…"),
    "Wrap cakes in foil.": ("Counter", "Removed", "Directive",
                            "Replaced by an agent of Counter" "c_wrap2"),
    "The spare key hangs by the sink.": ("Oven", "Removed", "Context", GAP),
}  # fmt: skip


def test_every_way_out_is_a_row_with_its_cause_in_plain_words(shop: Shop) -> None:
    out = shop.history("return { rows: cells(), list: list() };")
    assert len(out["rows"]) == len(ROWS) == 24
    for (when, scope, what, text, why), (words, wanted) in zip(
        out["rows"], ROWS.items(), strict=True
    ):
        assert words in text
        assert (scope, *what.split(" ", 0), why) == (
            wanted[0],
            f"{wanted[1]} {wanted[2]}",
            wanted[3],
        )
        assert re.match(r"[A-Z][a-z]{2} \d+, 2026,|No date on record,", when)
    assert "All 24 are shown." in out["list"]
    assert "1 accepted note of which the record can't say whether it is still" in out["list"]


def test_a_filter_shows_its_kind_and_every_count_stays(shop: Shop) -> None:
    out = shop.history(
        """const seen = {};
        for (const name of ["Removed", "Declined", "Rejected by you", "Lapsed", "Judge failed",
                            "Closed unjudged", "All 24"]) {
          await chip(name);
          seen[name] = { rows: cells().map((c) => c[2]),
            chips: page.all(".ds-chips button").slice(4).map((c) => c.textContent) };
        }
        return seen;"""
    )
    counts = {"Removed": 18, "Declined": 1, "Rejected by you": 1, "Lapsed": 1, "Judge failed": 1,
              "Closed unjudged": 2}  # fmt: skip
    for name, shown in out.items():
        assert shown["chips"] == ["All 24", *(f"{n} {c}" for n, c in counts.items())]
        assert len(shown["rows"]) == counts.get(name, 24)
        assert name == "All 24" or all(what.startswith(name) for what in shown["rows"])


def test_the_scope_and_the_days_are_asked_for_in_the_readers_own_time(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Asia/Jerusalem")
    out = shop.history(
        """await chip("Oven");
        const [from, until] = page.all('input[type="date"]');
        await page.set(from, "2026-10-06"); await idle();
        await page.set(until, "2026-10-08"); await idle();
        const between = { asked: last("/left-memory?scope=g_oven&since"), rows: cells(),
          list: list() };
        await press("Any date");
        return { between, all: cells().length };"""
    )
    assert out["between"]["asked"].endswith(
        "since=2026-10-05T21%3A00%3A00.000Z&until=2026-10-08T20%3A59%3A59.000Z&limit=50"
    )
    assert [row[3] for row in out["between"]["rows"]] == [
        "The salt is in the blue tin.",
        "Flour comes on Tuesdays.",
        "oven: The left door sticks.",
    ]
    assert "Not in this list: 1 note that left at a time nobody recorded." in out["between"]["list"]
    assert out["all"] == 8


@pytest.mark.parametrize("busy_shop", [210], indirect=True)
def test_no_list_is_cut_silently(busy_shop: Shop) -> None:
    out = busy_shop.history(
        """const seen = [];
        for (;;) {
          seen.push([lines().length,
            /The newest [\\d,]+ of [\\d,]+ are shown|All [\\d,]+ are shown/.exec(list())[0]]);
          const more = page.all("button").some((b) => b.textContent === "Load more");
          if (missing.length || !more) break;
          await press("Load more");
        }
        return { seen, twice: lines().length - new Set(lines().map((l) => l.textContent)).size };"""
    )
    total = busy_shop.http.get("/left-memory").json()["counts"]
    every = sum(total.values())
    assert every > 150
    assert out["seen"][0] == [50, f"The newest 50 of {every} are shown"]
    assert out["seen"][1] == [100, f"The newest 100 of {every} are shown"]
    assert out["seen"][-1] == [every, f"All {every} are shown"]


def test_an_answer_that_comes_late_does_not_replace_a_newer_filter(shop: Shop) -> None:
    out = shop.history(
        """slow["/left-memory?states=declined&limit=50"] = 300;
        const chips = () => page.all(".ds-chips button");
        await page.click(chips().find((b) => b.textContent.startsWith("Declined")));
        const meanwhile = chips().some((c) => c.textContent === "Removed 18");
        await chip("Closed");
        await page.wait(400); await idle();
        return { meanwhile, rows: cells().map((c) => c[2]) };"""
    )
    assert out == {"meanwhile": False, "rows": ["Closed unjudged Context"] * 2}


def test_a_read_that_fails_is_said_and_the_rest_stays(shop: Shop) -> None:
    out = shop.history(
        """broken["/left-memory?states=declined&limit=50"] = "The disk is full.";
        broken["/history/c_bags"] = "The disk is full.";
        await row("paper bags");
        const item = panel();
        await chip("Declined");
        return { item, list: list(), life: box("Life of each scope").textContent };"""
    )
    assert "Could not read its history." in out["item"] and "The disk is full." in out["item"]
    assert "Hand out paper bags only." in out["item"]
    assert "Could not read what left memory." in out["list"]
    assert "Mill Lane" in out["life"]


# -- one item --------------------------------------------------------------------------------------


def _panel(shop: Shop, words: str) -> dict[str, Any]:
    return shop.history(
        f"""await row({words!r});
        const said = (step) => step.textContent;
        return {{ text: panel(), steps: page.all(".ds-panel .ds-timeline li").map(said) }};"""
    )


def test_a_row_opens_its_history(shop: Shop) -> None:
    out = _panel(shop, "Count the till")
    sent, judged, retired, *_ = out["steps"]
    assert sent.startswith("Sent") and "Count the till at closing." in sent
    assert "an agent of Counter · session s_baker · c_till" in sent
    assert judged.startswith("Accepted as a directive") and "It fits." in judged
    assert retired.startswith("Retired") and "The new till counts itself." in retired
    assert "Oct 10, 2026, 10:00" in retired

    restored = _panel(shop, "blue apron")
    assert any(s.startswith("Restored") and "you, the operator" in s for s in restored["steps"])
    assert "It is back since, and binds again." in restored["text"]
    assert restored["text"].endswith("It is in memory now.")


def test_a_gap_is_shown_as_a_gap(shop: Shop) -> None:
    for words in ("paper bags", "mouse", "spare key"):
        out = _panel(shop, words)
        gaps = [s for s in out["steps"] if s.startswith("Gap in the record")]
        assert len(gaps) == 1 and GAP in gaps[0], words
        assert "Rewritten" not in out["text"] and "Dropped by" not in out["text"]
    assert "The record has no date for it" in gaps[0]  # the spare key


def test_what_the_record_cannot_say_is_said(shop: Shop) -> None:
    assert shop.http.get("/history/c_maybe").json()["in_summary"] is None
    out = shop.history('await find("c_maybe"); return panel();')
    assert out.endswith("The record can't say whether this is still in memory.")
    # The server can't say it of a note that never got in either, but there the page can.
    assert shop.http.get("/history/c_gold").json()["in_summary"] is None
    gold = _panel(shop, "Paint the counter gold")["text"]
    assert "can't say" not in gold and gold.endswith("It never got into memory.")
    assert "decorating" in gold and "Received over HTTP." in gold


def test_a_reworded_line_shows_its_closest_sentences(shop: Shop) -> None:
    out = _panel(shop, "Check it twice.")["text"]
    assert "BeforeThe oven needs an hour to heat.Closest nowThe oven needs two hours" in out
    assert "BeforeCheck it twice.Closest nowNothing close to it." in out
    assert "same" not in out.lower()


@pytest.mark.parametrize("asked", ["c_rye1", "c_rye2", "c_rye3"])
def test_the_whole_chain_from_any_id_of_it(shop: Shop, asked: str) -> None:
    out = shop.history(
        f"""await find("{asked}");
        return {{ text: panel(),
          steps: page.all(".ds-panel .ds-timeline li").map((s) => s.textContent) }};"""
    )
    sent = [s for s in out["steps"] if s.startswith(("Sent", "Replacement"))]
    assert "c_rye1" in sent[0] and "Rye bread costs four." in sent[0]
    assert sent[1].startswith("Replacement 1 sent") and sent[2].startswith("Replacement 2 sent")
    assert "Rye bread costs five." in sent[1] and "Rye bread costs six." in sent[2]
    assert sum(s.startswith("Replaced by an agent of Counter") for s in out["steps"]) == 2
    assert "3 texts in all" in out["text"] and out["text"].endswith("It is in memory now.")


@pytest.mark.parametrize("asked", ["c_nowhere", "a/b", "?", "no such thing"])
def test_an_id_that_nothing_has_is_said(shop: Shop, asked: str) -> None:
    out = shop.history(f'await find("{asked}"); return panel();')
    assert out.endswith("There is no item with this id.") and "Not Found" not in out


def test_the_scope_panel_leads_to_a_directives_history(shop: Shop) -> None:
    out = shop.page(
        """await page.click(page.one('.graph-node[data-scope="g_counter"]')); await idle();
        await page.click(page.all(".scope-open").find((b) => b.textContent.includes("costs six")));
        await idle(); await press("Full history");
        return { title: page.text("h1"), text: panel() };"""
    )
    assert out["title"] == "History"
    assert "3 texts in all" in out["text"] and "Rye bread costs four." in out["text"]


def test_a_history_leads_to_the_scope_and_the_entry_without_this_pages_filter(shop: Shop) -> None:
    out = shop.history(
        """await chip("Oven"); await chip("Removed");
        await row("mouse"); await press("c_mouse");
        const entry = { text: panel(), nodes: page.all(".graph-node").length,
          faded: page.all(".graph-dim").length };
        await press("History");
        const back = lines().length;
        await row("paper bags");
        const name = page.all(".ds-panel .ds-link").find((b) => b.textContent === "Counter");
        await page.click(name); await idle();
        const picked = page.all('[role="tab"]')
          .filter((t) => t.getAttribute("aria-selected") === "true");
        return { entry, back, scope: panel(), tab: picked.map((t) => t.textContent) };"""
    )
    assert "A mouse was seen in May." in out["entry"]["text"] and "Oven" in out["entry"]["text"]
    assert out["entry"]["nodes"] == 3
    assert out["back"] == 24
    assert out["scope"].startswith("Counter") and out["tab"] == ["Holds"]


def test_escape_closes_the_details_and_the_keyboard_goes_back_to_the_row(shop: Shop) -> None:
    out = shop.history(
        """const line = lines().find((l) => l.textContent.includes("mouse"));
        const opener = line.querySelector("button");
        await page.tabTo(opener);
        await page.click(opener); await idle();
        const inside = Boolean(document.activeElement.closest(".ds-panel"));
        await page.fire(document.activeElement, "keydown", { key: "Escape" }); await idle();
        return { spoken: opener.textContent, inside, open: page.all(".ds-panel").length,
          back: document.activeElement === opener, inView: opener.scrolledTo === true,
          rows: lines().every((l) => l.querySelector("td").querySelector("button")) };"""
    )
    assert out == {"spoken": "Oct 9, 2026, open its history", "inside": True, "open": 0,
                   "back": True, "inView": True, "rows": True}  # fmt: skip


def test_closing_goes_back_to_the_row_that_was_opened_last(shop: Shop) -> None:
    """Also where a click gives no focus to a button, as in Safari."""
    out = shop.history(
        """await row("mouse"); await row("paper bags");
        await press("Close");
        return { at: document.activeElement.closest("tr").textContent,
          inView: document.activeElement.scrolledTo };"""
    )
    assert "Hand out paper bags only." in out["at"] and out["inView"] is True


# -- the life of a scope ---------------------------------------------------------------------------


def test_every_scope_has_its_start(shop: Shop) -> None:
    out = shop.history('return box("Life of each scope").textContent;')
    for name, day in (("Mill Lane", "Mar 5"), ("Oven", "Mar 3"), ("Counter", "Mar 1")):
        assert f"{name}: Since {day}, 2026" in out


def test_the_life_of_a_scope_month_by_month(shop: Shop) -> None:
    out = shop.history(
        """await chip("Counter");
        const life = box("Counter, month by month");
        await press("Show all 12");
        return { bars: box("Life of Counter").textContent,
          months: life.querySelectorAll(".ds-section").map((month) => ({
            name: month.querySelector(".ds-section-head").textContent,
            moments: month.querySelectorAll("li").map((li) => li.textContent) })) };"""
    )
    assert "It started on Mar 1, 2026, with its first note." in out["bars"]
    assert (
        "cakes · Wrap cakes in foil.: Replaced by an agent of Counter, Apr 1, 2026" in out["bars"]
    )
    assert "cakes · Wrap cakes in paper.: Since Apr 1, 2026" in out["bars"]
    assert f"Hand out paper bags only.: {GAP}, Nov 3, 2026" in out["bars"]
    names = [re.match(r"\w+ 2026", month["name"])[0] for month in out["months"]]
    assert names == [
        "November 2026", "October 2026", "September 2026", "May 2026", "April 2026", "March 2026",
    ]  # fmt: skip
    november = [re.match(r"[A-Z][a-z]+", text)[0] for text in out["months"][0]["moments"]]
    assert november == ["Removed", "Replaced", "Added", "Removed"]
    assert "In place of c_rye2" in out["months"][0]["moments"][2]
    october = " ".join(out["months"][1]["moments"])
    assert "Retired Directive · Oct 12, 2026Wear the blue apron." in october
    assert "Lapsed Directive · Oct 31, 2026" in october
    # What was declined, rejected or never judged did not come into its memory.
    said = str(out["months"])
    assert "gold" not in said and "first loaf" not in said and "at noon" not in said


#: Reads the drawn timeline: each row's words, and the pieces of its bar in parts of the width.
BARS = """
const bars = () => page.all(".ds-life-track svg").filter((svg) => svg.getAttribute("role"))
  .map((svg) => ({ said: svg.getAttribute("aria-label"),
    pieces: svg.querySelectorAll("rect").map((r) => ["x", "width", "transform"]
      .map((name) => r.getAttribute(name))) }));
"""


def test_the_whole_life_is_in_view_with_a_bar_for_everything_that_lived(shop: Shop) -> None:
    out = shop.history(
        BARS
        + """await chip("Counter");
        const before = bars().length;
        await press("Show all 12");
        return { before, bars: bars(), now: Date.now(),
          ticks: page.all(".ds-life-track text").map((t) => t.textContent) };"""
    )
    assert out["before"] == 11 and len(out["bars"]) == 13  # the scope, and its directives
    start = datetime(2026, 2, 27, 8, tzinfo=UTC).timestamp()
    whole = out["now"] / 1000 - start

    def part(day: str) -> float:
        at = datetime.strptime(f"{day}, 2026", "%b %d, %Y").replace(tzinfo=UTC).timestamp()
        return (at - start) / whole * 100

    for drawn in out["bars"]:
        (left, width, _), (mark, wide, moved) = drawn["pieces"]
        left, width = float(left[:-1]), float(width[:-1])
        assert left >= 0 and width >= 0 and left + width <= 100.001, drawn
        # the least that is seen: 3 px at the start, moved so that it can't pass the right edge
        assert mark == drawn["pieces"][0][0] and wide == "3"
        assert float(re.match(r"translate\((\S+) ", moved)[1]) == pytest.approx(-0.03 * left)
        end = re.search(r": (?!Since).*, (\w{3} \d+), 2026$", drawn["said"])
        assert left + width == pytest.approx(part(end[1]) if end else 100, abs=0.5), drawn
    assert 2 <= len(out["ticks"]) <= 6


@pytest.mark.parametrize(
    ("days", "labels"),
    [
        (3, ["Mar 2", "Mar 3", "Mar 4"]),
        (30, ["Mar 8", "Mar 15", "Mar 22", "Mar 29"]),
        (160, ["Apr 2026", "May", "Jun", "Jul", "Aug"]),
        (400, ["Apr 2026", "Jul", "Oct", "Jan 2027", "Apr"]),
        (900, ["Jul 2026", "Jan 2027", "Jul", "Jan 2028", "Jul"]),
        (2000, ["2027", "2028", "2029", "2030", "2031"]),
        (9000, ["2030", "2035", "2040", "2045", "2050"]),
    ],
)
def test_the_scale_follows_the_age(shop: Shop, days: int, labels: list[str]) -> None:
    out = shop.page(
        f"""const at = Date.parse("2026-03-01T12:00:00Z"), host = document.createElement("div");
        const iso = (days) => new Date(at + days * 86400000).toISOString();
        const rows = [{{ id: "a", name: "A", start: iso(0) }},
          {{ id: "b", name: "B", start: iso({days} * 0.999), end: iso({days} * 0.999) }}];
        page.root.appendChild(host);
        const el = React.createElement(DS.LifeTimeline, {{ rows, from: iso(0), to: iso({days}) }});
        ReactDOM.createRoot(host).render(el); await page.wait(50);
        return host.querySelectorAll("text").map((t) => t.textContent);"""
    )
    assert out == labels


@pytest.mark.parametrize("busy_shop", [900], indirect=True)
def test_a_long_life_says_how_far_back_it_was_read(busy_shop: Shop) -> None:
    out = busy_shop.history(
        """await chip("Oven");
        const part = () => box("Oven, month by month");
        const moments = () => part().querySelectorAll("li").map((li) => li.textContent);
        const seen = [];
        while (!missing.length && part().textContent.includes("There is more before it.")) {
          seen.push(moments());
          await press("Load earlier");
        }
        return { seen, all: moments() };"""
    )
    # Two lists are behind it. What is shown early is complete: later reads only add older ones.
    assert out["seen"]
    for shown in out["seen"]:
        assert 0 < len(shown) < len(out["all"]) and out["all"][: len(shown)] == shown
    with RecordStore(str(busy_shop.root / "strata.db")) as store:
        accepted = store._conn.execute(  # noqa: SLF001
            "SELECT count(*) FROM contributions c JOIN judgments j ON j.contribution_id = c.id "
            "WHERE c.scope_id = 'g_oven' AND j.decision != 'decline'"
        ).fetchone()[0]
    removed = busy_shop.http.get("/left-memory", params={"scope": "g_oven"}).json()["counts"]
    assert len(out["all"]) == accepted + removed["removed"]


# -- the page's place ------------------------------------------------------------------------------


def test_nothing_is_written_and_no_judge_is_asked(shop: Shop) -> None:
    """A write would be an error of the page. These are the only reads it makes of its own."""
    out = shop.history(
        """await chip("Counter"); await row("costs five");
        return page.asked.map((url) => url.replace("http://127.0.0.1:8000", ""));"""
    )
    allowed = re.compile(
        r"/(scopes|attention|staleness|scope-starts|left-memory|history/\w+|operator/restorable)(\?.*)?$"
        r"|/scopes/\w+/(summary|declines|record|record/\w+|knowledge)(\?.*)?$|ds-words.json$"
    )
    assert [url for url in out if not allowed.match(url)] == []


def test_the_files_are_in_the_package_and_loaded_before_the_pages_that_use_them() -> None:
    ui = files("strata").joinpath("_ui")
    index = ui.joinpath("index.html").read_text("utf-8")
    order = [index.index(f'src="{name}"') for name in
             ("scope-parts.jsx", "history-item.jsx", "history.jsx", "app.jsx")]  # fmt: skip
    assert order == sorted(order)
    for name in ("history-item.jsx", "history.jsx"):
        assert ui.joinpath(name).is_file()
        assert "style={{" not in ui.joinpath(name).read_text("utf-8")
