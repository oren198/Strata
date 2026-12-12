"""A file belongs to one scope (ADR 0002 addendum, D5): before a summary or a publication is
overwritten, the scope the existing file names must be the one writing. ``x`` and ``x.pub`` lead to
the same file name; ids that differ by case do on a case-insensitive file system.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.publication import PublishedItem, _write_publication, read_publication
from strata.safe_paths import ScopeFileConflict
from strata.summary_store import ScopeSummary, SummaryStore


def _summary(scope_id: str, text: str = "c") -> ScopeSummary:
    return ScopeSummary(
        scope_id=scope_id, directives=[], context=text, updated_at="2026-12-12T00:00:00+00:00"
    )


def _item() -> PublishedItem:
    return PublishedItem(
        id="p_1",
        kind="context",
        subject=None,
        anchors=[],
        content="a published fact",
        published_at="2026-12-12T00:00:00+00:00",
    )


def test_publishing_from_x_no_longer_destroys_the_summary_of_x_pub(tmp_path: Path) -> None:
    root = tmp_path / "summaries"
    store = SummaryStore(str(root))
    store.write("x.pub", _summary("x.pub", "the summary of x.pub"))
    before = (root / "x.pub.md").read_bytes()
    with pytest.raises(ScopeFileConflict) as raised:
        _write_publication("x", [_item()], summaries_dir=str(root))
    assert "'x'" in str(raised.value) and "'x.pub'" in str(raised.value)
    assert (root / "x.pub.md").read_bytes() == before
    assert store.read("x.pub").context == "the summary of x.pub"


def test_a_summary_write_for_x_pub_does_not_overwrite_the_publication_of_x(tmp_path: Path) -> None:
    root = tmp_path / "summaries"
    _write_publication("x", [_item()], summaries_dir=str(root))
    before = (root / "x.pub.md").read_bytes()
    with pytest.raises(ScopeFileConflict) as raised:
        SummaryStore(str(root)).write("x.pub", _summary("x.pub"))
    assert "'x'" in str(raised.value) and "'x.pub'" in str(raised.value)
    assert (root / "x.pub.md").read_bytes() == before
    assert len(read_publication("x", summaries_dir=str(root))) == 1


def test_a_scope_overwrites_its_own_files_as_before(tmp_path: Path) -> None:
    root = tmp_path / "summaries"
    store = SummaryStore(str(root))
    store.write("g_a", _summary("g_a", "one"))
    store.write("g_a", _summary("g_a", "two"))
    assert store.read("g_a").context == "two"
    _write_publication("g_a", [_item()], summaries_dir=str(root))
    _write_publication("g_a", [_item(), _item()], summaries_dir=str(root))
    assert len(read_publication("g_a", summaries_dir=str(root))) == 2


def test_x_beside_x_pub_both_keep_working_when_they_do_not_collide(tmp_path: Path) -> None:
    root = tmp_path / "summaries"
    store = SummaryStore(str(root))
    store.write("x", _summary("x"))
    store.write(
        "x.pub", _summary("x.pub")
    )  # x.pub.md: a summary; x's publication would be x.pub.md
    assert store.read("x").scope_id == "x" and store.read("x.pub").scope_id == "x.pub"


def test_ids_that_differ_only_by_case_on_a_case_insensitive_file_system(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Faked: the folder's names are folded, as on macOS or Windows (not run on either)."""
    root = tmp_path / "summaries"
    original = SummaryStore.path_for
    monkeypatch.setattr(
        SummaryStore,
        "path_for",
        lambda self, scope_id: original(self, scope_id.casefold()),
    )
    monkeypatch.setattr("strata.safe_paths._fs_ignores_case", lambda directory: True)
    store = SummaryStore(str(root))
    store.write("Team", _summary("Team", "the first scope"))
    with pytest.raises(ScopeFileConflict) as raised:
        store.write("team", _summary("team", "the second scope"))
    assert "'Team'" in str(raised.value) and "'team'" in str(raised.value)
    assert (root / "team.md").read_text("utf-8").count("the first scope") == 1


def test_a_file_that_merely_names_another_scope_is_not_a_collision(tmp_path: Path) -> None:
    """Unchanged behaviour: a relabelled or copied file is overwritten as it always was."""
    root = tmp_path / "summaries"
    store = SummaryStore(str(root))
    store.write("g_backend", _summary("g_arch", "mislabelled"))
    store.write("g_backend", _summary("g_backend", "now correct"))
    assert store.read("g_backend").context == "now correct"
