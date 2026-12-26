"""S18: a directive retired, brought back and retired again keeps each retirement's own words."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from strata.contribution import ContributorRef

from strata.fleet_config import FleetConfig
from strata.forgetting import retire_directive
from strata.record_store import RecordStore
from strata.settings import get_settings
from strata.summary_store import SummaryStore
from tests import v126_s9_support as bakery
from tests.test_126_s9_history_page import Shop, _open
from tests.test_126_s18_restore import PANEL, _page

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

A = "The agent saw no cakes."
B = "The operator stopped cakes."
TEXT = "Wrap cakes in paper."
ONE = "/operator/scopes/g_counter/directives/c_wrap2/restore"


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    """An agent retires the rule with reason A, the operator restores it and retires it with B."""
    bakery.build(tmp_path)
    store = RecordStore(str(tmp_path / "strata.db"))
    summaries = SummaryStore(str(tmp_path / "summaries"))
    summaries.attach_directive_drops(store.directive_drop_sink())
    for served in _open(tmp_path, monkeypatch):
        retire_directive(
            "g_counter",
            "c_wrap2",
            "currency",
            A,
            ContributorRef(scope_id="g_counter", skill=None, session_id="s_wrap", ts="t"),
            fleet=FleetConfig.load(tmp_path / "fleet.yaml"),
            record_store=store,
            summary_store=summaries,
        )
        assert served.http.post(ONE, json={"reason": "Cakes are back."}).status_code == 200
        reply = served.http.post("/scopes/g_counter/directives/c_wrap2/retire", json={"reason": B})
        assert reply.status_code == 200, reply.text
        yield served
    store.close()
    get_settings.cache_clear()


def test_removals_gives_each_row_its_own_reason(shop: Shop) -> None:
    rows = shop.http.get("/removals?scope=g_counter").json()["removals"]

    assert [r["reason"] for r in rows if r["id"] == "c_wrap2"] == [A, B]


def test_the_panel_says_who_and_why_for_each(shop: Shop) -> None:
    lines = _page(shop, PANEL + "return lines();")

    new, old = [line for line in lines if TEXT in line]
    assert B in new and A not in new and "an agent of this scope" not in new
    assert A in old and B not in old and "an agent of this scope" in old


def test_history_says_why_for_each(shop: Shop) -> None:
    out = shop.history(
        f"""await chip("Counter");
        const found = cells().filter((c) => c[3].includes({TEXT!r})).map((c) => c[4]);
        await row({TEXT!r});
        return {{ found, panel: panel() }};"""
    )

    new, old = out["found"]
    assert B in new and A not in new
    assert A in old and B not in old
    # the item's own history has both retirements, in order
    assert out["panel"].index(A) < out["panel"].rindex(B)


def test_it_can_be_brought_back_after_the_second_retirement(shop: Shop) -> None:
    rows = shop.http.get("/operator/restorable?scope_id=g_counter").json()["directives"]
    assert next(r for r in rows if r["directive_id"] == "c_wrap2")["restorable"] is True

    assert shop.http.post(ONE, json={"reason": "Cakes again."}).status_code == 200
