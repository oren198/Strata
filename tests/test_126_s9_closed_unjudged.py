"""1.26 S9 (#291): a note that was closed without a verdict has one state name, ``dismissed``, in
the search, the record and the list of what left memory. No judge declined it."""

from __future__ import annotations

import re
from pathlib import Path

import strata
from strata.left_memory import STATES as LEFT
from strata.left_memory import left_memory
from strata.memory_search import STATES, search
from strata.record_store import RecordStore
from strata.summary_store import SummaryStore
from tests import v126_s9_support as bakery

UI = Path(strata.__file__).resolve().parent / "_ui"


def test_the_search_the_record_and_the_list_say_the_same(tmp_path: Path) -> None:
    bakery.build(tmp_path)
    with RecordStore(str(tmp_path / "strata.db")) as store:
        stores = {
            "fleet": bakery.fleet_of(tmp_path),
            "record_store": store,
            "summary_store": SummaryStore(str(tmp_path / "summaries")),
        }
        for note_id in ("c_dup", "c_test"):
            note = store.get_contribution(note_id)
            assert note is not None
            (found,) = [r for r in search(note.content, **stores)["record"] if r["id"] == note_id]
            assert found["state"] == "dismissed"
            states = store.list_contribution_states(scope_id=note.scope_id)
            assert {s.state for s in states if s.contribution_id == note_id} == {"dismissed"}
        closed = left_memory(**stores, states="dismissed")["rows"]
        assert {r["id"] for r in closed} == {"c_dup", "c_test"}
        declined = left_memory(**stores, states="declined")["rows"]
        assert [r["id"] for r in declined] == ["c_gold"]
        (gold,) = [r for r in search("gold", **stores)["record"] if r["id"] == "c_gold"]
        assert gold["state"] == "declined"


def test_a_person_reads_the_same_two_words_everywhere() -> None:
    assert STATES["dismissed"] == LEFT["dismissed"] == "closed unjudged"
    search_page = (UI / "scope-panel.jsx").read_text(encoding="utf-8")
    record_page = (UI / "record-trail.jsx").read_text(encoding="utf-8")
    assert 'dismissed: "Closed unjudged"' in search_page
    assert re.search(r'DISMISSED_META = \{ label: "Closed unjudged"', record_page)
    stands = re.search(r"const STANDS = \{(.*?)\};", search_page, re.DOTALL)
    assert stands and set(re.findall(r"(\w+): \"", stands.group(1))) == set(STATES)
