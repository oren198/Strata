"""Markdown persistence layer for scope summaries.

Each scope's summary is stored as a single human-readable, diff-friendly
markdown file under a shared summaries directory.  The layout is:

    <summaries_dir>/<scope_id>.md

Writes are atomic: the file is first written to a ``<scope_id>.md.tmp``
sibling and then renamed into place via :func:`os.replace`, so a crashed
writer never leaves a partial summary visible to readers.

Vocabulary follows ``CONTEXT.md`` verbatim: *scope*, *scope summary*,
*directive*, *context*, *contribution*, *provenance*.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from strata.single_line import collapse

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class EndCondition(BaseModel):
    """The end condition a directive was created with (v1.20, directive forgetting).

    Set only when the directive is written, by the authority that writes it; nothing else
    ever changes it. ``kind == "date"``: the directive binds through 23:59:59 UTC on
    ``until`` (``YYYY-MM-DD``) and is then retired by mechanism. ``kind == "judged"``: the
    directive binds until the owning scope's judge or a session bound to that scope confirms
    ``condition``; it never lapses by itself.
    """

    kind: Literal["date", "judged"]
    until: str | None = None
    condition: str | None = None


class Directive(BaseModel):
    """A single binding decision within a scope summary.

    Each directive retains its identity (``id``) so it can be cited,
    superseded, or retired independently.  Provenance fields are preserved
    through composition into perspectives — see ``CONTEXT.md``.
    """

    id: str
    """The contribution ID this directive originated from."""

    content: str
    """The directive text."""

    subject: str | None = None
    """Optional subject tag carried from the contribution."""

    source_scope_id: str
    """The scope where this directive was published."""

    source_skill: str | None = None
    """The skill of the agent that published this directive, or ``None`` when
    the contribution carried no skill (issue #121) — provenance is scope +
    session; a bare skill name adds nothing, so it is omitted rather than
    stored as a placeholder."""

    created_at: str
    """ISO 8601 timestamp of when the directive was created."""

    adopted_from: str | None = None
    """The id of the held proposal this directive was adopted from, when a session
    bound to this scope admitted it by adopting another position's proposal;
    ``None`` otherwise (and for every directive written before the field
    existed). Rendered as a short suffix on the source line only when set."""

    end_condition: EndCondition | None = None
    """The end condition written into the directive when it was created, or ``None``
    (and for every directive written before the field existed). Rendered as one
    ``- ends:`` line only when set."""

    set_by: str | None = None
    """The id of the contribution that wrote :attr:`end_condition`; ``None`` with it."""


class ScopeSummary(BaseModel):
    """The curated, condensed working view of a scope.

    A scope summary has two sections:

    * **directives** — listed individually, each retaining its identity.
    * **context** — a condensed digest of relevant non-binding knowledge.

    This is what gets composed into agents' *perspectives* when they inherit
    from this scope.  The raw record is consulted only for accountability,
    recovery, or forensics.

    Version stamps (ADR 0004 Decision 4):

    * ``version`` — incremented on each write; used by descendant scopes to
      detect staleness. ``0`` is reserved as the sentinel for a *synthesized*
      summary that has never actually been written to disk (see ``exists``)
      — real writes start at ``1`` and increase monotonically from there, so
      any real write is always newer than the "no summary yet" sentinel.

    Issue #59: callers that read a scope with no on-disk summary yet (e.g.
    ``GET /scopes/{id}/summary``, ``strata_read_scope_summary``) synthesize
    an empty :class:`ScopeSummary` for display. Without ``exists``, that
    synthesized summary is indistinguishable from a genuine first write —
    both would otherwise report ``version=1``. Synthesized summaries must
    set ``version=0, exists=False`` explicitly; :meth:`SummaryStore.write`
    always produces ``version >= 1, exists=True``.
    """

    scope_id: str
    directives: list[Directive]
    context: str
    """Free-form prose digest of non-binding knowledge.  May be empty."""

    updated_at: str
    """ISO 8601 timestamp of the last summary rewrite."""

    version: int = 1
    """Monotonically increasing write counter.  Bumped on every :meth:`SummaryStore.write`.

    ``0`` is the sentinel for a synthesized (never-written) summary — see
    ``exists`` and the class docstring."""

    exists: bool = True
    """Whether this summary corresponds to a real on-disk write.

    ``False`` marks a summary synthesized on the fly for a scope with no
    summary file yet (paired with ``version=0``) — this lets API and MCP
    consumers distinguish "no summary yet" from a genuine first write
    (``version=1``, ``exists=True``), which otherwise look identical.
    :meth:`SummaryStore.write` always forces this to ``True``."""

    condensed: bool = False
    """Whether the write that produced this ``context`` shortened it (issue #202).

    A derived, deliberately over-approximate signal: :func:`derive_condensed`
    sets it when an accepted amendment replaced a non-empty context with a
    shorter non-empty one (by word count). "Shorter" is the only mechanical
    evidence that material was condensed away rather than never admitted, and
    the benchmark rule behind issue #202 is that both owe the reader the same
    disclosure.

    Per-write, not sticky: an amendment that grows the context writes
    ``False`` even though an earlier write may have dropped material. The
    cumulative half of the answer is the perspective's
    ``context_contributions_absent`` count (see
    :func:`strata.perspective.compose_perspective`), not this flag. A write
    that leaves ``context`` untouched (an operator supersede, a directive
    retirement) carries the flag forward unchanged, because what it claims —
    "this context is a condensation" — is still true of that same text.
    """


# ---------------------------------------------------------------------------
# Markdown serialisation helpers
# ---------------------------------------------------------------------------

_NONE_YET = "_(none yet)_"


def _word_count(text: str) -> int:
    """Words in *text*, whitespace-separated — the condensation measure (issue #202)."""
    return len(text.split())


def derive_condensed(previous_context: str | None, new_context: str) -> bool:
    """Whether replacing *previous_context* with *new_context* condensed it (issue #202).

    ``True`` when both are non-empty and *new_context* has strictly fewer
    words. Nothing else: no judge is asked, no paraphrase is detected. The
    rule is over-approximate on purpose — a rewrite that is merely tighter
    reads as condensation, which is the safe direction to err in for a
    disclosure signal. It is also incomplete on its own (a same-length
    rewrite can still drop material), which is why the perspective pairs it
    with the count of accepted-as-context contributions absent from the
    context.

    ``None`` (no summary on disk yet) is not a shortening: a first write
    condenses nothing, it admits.
    """
    if previous_context is None:
        return False
    if not previous_context.strip() or not new_context.strip():
        return False
    return _word_count(new_context) < _word_count(previous_context)


# Matches:  ### [c_abc123] the directive heading text
_DIRECTIVE_HEADING_RE = re.compile(r"^###\s+\[([^\]]+)\]\s*(.*)")
# Matches:  - subject: value
_SUBJECT_LINE_RE = re.compile(r"^-\s+subject:\s*(.*)")
# Matches:  - source: scope=... · skill=... · at=...
# The skill segment is optional (issue #121) — a skill-less directive renders
# ``- source: scope=... · at=...`` and group(2) comes back None.
# An adopted directive carries a trailing ``(adopted from proposal <id>)`` —
# group(4), None when absent, so every older line parses exactly as before.
_SOURCE_LINE_RE = re.compile(
    r"^-\s+source:\s+scope=([^\s·]+)(?:\s+·\s+skill=([^\s·]+))?\s+·\s+at=(.+?)"
    r"(?:\s+\(adopted from proposal ([^\s)]+)\))?$"
)


def adopted_suffix(directive: Directive) -> str:
    """The provenance suffix for an adopted directive, or ``""`` when it is not one."""
    if directive.adopted_from is None:
        return ""
    return f" (adopted from proposal {directive.adopted_from})"


# Matches:  - ends: until=2026-11-30 · set_by=c_abc   or   - ends: when="<json text>" · set_by=c_abc
# Absent on a directive with no end condition, so every older file parses and renders as before.
_ENDS_LINE_RE = re.compile(
    r"^-\s+ends:\s+(?:until=(\d{4}-\d{2}-\d{2})|when=(\"(?:[^\"\\]|\\.)*\"))"
    r"(?:\s+·\s+set_by=(\S+))?$"
)


def ends_line(end: EndCondition | None, set_by: str | None) -> str | None:
    """The ``- ends:`` line for something that carries an end condition, else ``None``.

    A judged condition is written as a JSON string so quotes and newlines round-trip on
    one line. Shared by scope directives and operator items."""
    if end is None:
        return None
    if end.kind == "date":
        body = f"until={end.until}"
    else:
        body = f"when={json.dumps(end.condition or '', ensure_ascii=False)}"
    suffix = f" · set_by={set_by}" if set_by else ""
    return f"- ends: {body}{suffix}"


def ends_line_for(directive: Directive) -> str | None:
    """:func:`ends_line` for a scope directive."""
    return ends_line(directive.end_condition, directive.set_by)


def parse_ends_line(line: str) -> tuple[EndCondition, str | None] | None:
    """Parse a ``- ends:`` line back to ``(end condition, set_by)``, or ``None`` if it is not
    one."""
    match = _ENDS_LINE_RE.match(line)
    return _parse_ends(match) if match else None


def _parse_ends(match: re.Match[str]) -> tuple[EndCondition, str | None]:
    until, when, set_by = match.groups()
    if until is not None:
        return EndCondition(kind="date", until=until), set_by
    return EndCondition(kind="judged", condition=json.loads(when)), set_by


# Matches:  > blockquote body
_BLOCKQUOTE_RE = re.compile(r"^>\s*(.*)")


def _render_summary(summary: ScopeSummary) -> str:
    """Serialise a :class:`ScopeSummary` to the canonical markdown format."""
    lines: list[str] = []

    # --- YAML frontmatter ---
    frontmatter: dict = {
        "scope_id": summary.scope_id,
        "version": summary.version,
        "updated_at": summary.updated_at,
        # Issue #202: persisted like `version`, so a reader holding only the
        # file still learns that this context is a condensation.
        "condensed": summary.condensed,
    }
    lines.append("---")
    lines.append(yaml.dump(frontmatter, default_flow_style=False).rstrip())
    lines.append("---")
    lines.append("")

    # --- H1 title ---
    lines.append(f"# Scope: {summary.scope_id}")
    lines.append("")

    # --- Directives section ---
    lines.append("## Directives")
    lines.append("")

    if not summary.directives:
        lines.append(_NONE_YET)
        lines.append("")
    else:
        for directive in summary.directives:
            # Heading shows the first line only (headings cannot span lines);
            # the blockquote below carries the full content and is what the
            # parser treats as canonical.
            heading_content = directive.content.splitlines()[0] if directive.content else ""
            lines.append(f"### [{directive.id}] {heading_content}")
            subject_value = collapse(directive.subject) or ""  # one line (spec 03a)
            lines.append(f"- subject: {subject_value}")
            # Skill is optional (issue #121): omit the skill segment entirely
            # when absent rather than emitting ``skill=None``, so round-tripping
            # never resurrects a placeholder name.
            if collapse(directive.source_skill):
                lines.append(
                    f"- source: scope={directive.source_scope_id}"
                    f" · skill={collapse(directive.source_skill)}"
                    f" · at={directive.created_at}{adopted_suffix(directive)}"
                )
            else:
                lines.append(
                    f"- source: scope={directive.source_scope_id} · at={directive.created_at}"
                    f"{adopted_suffix(directive)}"
                )
            ends_line = ends_line_for(directive)
            if ends_line is not None:
                lines.append(ends_line)
            lines.append("")
            # Blockquote every line so multi-line directives round-trip
            # instead of being truncated to their first line.
            for content_line in directive.content.splitlines() or [""]:
                lines.append(f"> {content_line}")
            lines.append("")

    # --- Context section ---
    lines.append("## Context")
    lines.append("")
    if not summary.context:
        lines.append(_NONE_YET)
        lines.append("")
    else:
        lines.append(summary.context)
        lines.append("")

    return "\n".join(lines)


def parse_rendered(text: str) -> ScopeSummary:
    """Parse a summary's canonical markdown (a stored snapshot) back to a :class:`ScopeSummary`."""
    return _parse_summary(text)


def _parse_summary(text: str) -> ScopeSummary:
    """Parse a scope summary from its canonical markdown representation."""
    # Split frontmatter from body
    if text.startswith("---"):
        # Find closing ---
        end = text.index("\n---\n", 3)
        fm_text = text[4:end]
        body = text[end + 5 :]
    else:
        raise ValueError("Missing YAML frontmatter")

    fm = yaml.safe_load(fm_text)
    scope_id: str = fm["scope_id"]
    updated_at: str = fm["updated_at"]
    version: int = int(fm.get("version", 1))
    # Absent from every file written before issue #202 — such a file asserts
    # nothing, which reads as False rather than as a decided "not condensed".
    condensed: bool = bool(fm.get("condensed", False))

    # Parse body line by line using a simple state machine.
    # States: OUTSIDE, IN_DIRECTIVES, IN_DIRECTIVE_BLOCK, IN_CONTEXT
    State = str  # keep it simple
    state: State = "OUTSIDE"

    directives: list[Directive] = []
    context_lines: list[str] = []

    # Current directive-in-progress fields
    cur_id: str | None = None
    cur_content_from_heading: str | None = None
    cur_subject: str | None = None
    cur_source_scope: str | None = None
    cur_source_skill: str | None = None
    cur_created_at: str | None = None
    cur_adopted_from: str | None = None
    cur_end: EndCondition | None = None
    cur_set_by: str | None = None
    cur_blockquote_lines: list[str] = []

    def _flush_directive() -> None:
        """Save the current in-progress directive to the list."""
        nonlocal cur_id, cur_content_from_heading, cur_subject
        nonlocal cur_source_scope, cur_source_skill, cur_created_at, cur_blockquote_lines
        nonlocal cur_adopted_from, cur_end, cur_set_by
        if cur_id is None:
            return
        # Use blockquote as canonical content (as spec requires); the heading
        # carries only the first line for display.
        if cur_blockquote_lines:
            content = "\n".join(cur_blockquote_lines)
        else:
            content = cur_content_from_heading or ""
        directives.append(
            Directive(
                id=cur_id,
                content=content,
                subject=cur_subject if cur_subject else None,
                source_scope_id=cur_source_scope or "",
                # None (no skill segment on the source line) is a legitimate
                # value now (issue #121), distinct from an empty placeholder.
                source_skill=cur_source_skill,
                created_at=cur_created_at or "",
                adopted_from=cur_adopted_from,
                end_condition=cur_end,
                set_by=cur_set_by,
            )
        )
        cur_id = None
        cur_content_from_heading = None
        cur_subject = None
        cur_source_scope = None
        cur_source_skill = None
        cur_created_at = None
        cur_adopted_from = None
        cur_end = None
        cur_set_by = None
        cur_blockquote_lines = []

    for raw_line in body.splitlines():
        line = raw_line.rstrip()

        # Detect section headers — but only from states where a header is
        # structurally expected. Once IN_CONTEXT, header-lookalike lines are
        # content: context text quoting "## Directives" must not flip the
        # state machine back and silently drop the rest of the section.
        if line == "## Directives" and state == "OUTSIDE":
            state = "IN_DIRECTIVES"
            continue

        if line == "## Context" and state in ("OUTSIDE", "IN_DIRECTIVES", "IN_DIRECTIVE_BLOCK"):
            _flush_directive()
            state = "IN_CONTEXT"
            continue

        if state == "IN_DIRECTIVES":
            m_heading = _DIRECTIVE_HEADING_RE.match(line)
            if m_heading:
                # Start a new directive — flush any previous one
                _flush_directive()
                cur_id = m_heading.group(1)
                cur_content_from_heading = m_heading.group(2)
                state = "IN_DIRECTIVE_BLOCK"
                continue

        if state == "IN_DIRECTIVE_BLOCK":
            m_heading = _DIRECTIVE_HEADING_RE.match(line)
            if m_heading:
                _flush_directive()
                cur_id = m_heading.group(1)
                cur_content_from_heading = m_heading.group(2)
                continue

            m_subject = _SUBJECT_LINE_RE.match(line)
            if m_subject:
                cur_subject = m_subject.group(1).strip() or None
                continue

            m_source = _SOURCE_LINE_RE.match(line)
            if m_source:
                cur_source_scope = m_source.group(1)
                cur_source_skill = m_source.group(2)
                cur_created_at = m_source.group(3).strip()
                cur_adopted_from = m_source.group(4)
                continue

            m_ends = _ENDS_LINE_RE.match(line)
            if m_ends:
                cur_end, cur_set_by = _parse_ends(m_ends)
                continue

            m_bq = _BLOCKQUOTE_RE.match(line)
            if m_bq:
                cur_blockquote_lines.append(m_bq.group(1))
                continue

        if state == "IN_CONTEXT":
            context_lines.append(raw_line)

    # Any trailing directive not yet flushed
    _flush_directive()

    # Collapse context lines and strip sentinel
    raw_context = "\n".join(context_lines).strip()
    context = "" if raw_context == _NONE_YET else raw_context

    return ScopeSummary(
        scope_id=scope_id,
        directives=directives,
        context=context,
        updated_at=updated_at,
        version=version,
        condensed=condensed,
    )


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


def _fsync_directory(directory: Path) -> None:
    """Flush a directory entry (the rename) to disk. Not possible on every platform: a platform
    that cannot open a directory for reading keeps the atomic rename without the flush."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class SummaryStore:
    """Owns the on-disk markdown files for all scope summaries.

    Each scope's summary lives at ``<summaries_dir>/<scope_id>.md``.
    Files are written atomically (write to ``.tmp``, then
    :func:`os.replace`) so readers never see a partial file.

    Args:
        summaries_dir: Root directory that holds the per-scope markdown files.
            Created on construction if it does not already exist.
    """

    def __init__(self, summaries_dir: str) -> None:
        self._dir = Path(summaries_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        #: 1.25 A2: ``(scope_id, version, rendered)`` called after each write, so the record DB can
        #: keep the version history a delta read needs. Best effort; see :meth:`attach_snapshots`.
        self._snapshot_sink: Callable[[str, int, str], None] | None = None
        #: 1.25 B3: ``(scope_id, version, dropped directive ids)`` called after each write that
        #: drops a directive, so the record DB keeps a ``directive_drops`` row for each. Best
        #: effort; see :meth:`attach_directive_drops`.
        self._drop_sink: Callable[[str, int, list[str]], None] | None = None

    def attach_snapshots(self, sink: Callable[[str, int, str], None] | None) -> None:
        """Have every :meth:`write` also hand its rendered text to *sink* (the record DB's
        ``summary_snapshots``). A sink that raises is logged and never fails the write."""
        self._snapshot_sink = sink

    def attach_directive_drops(self, sink: Callable[[str, int, list[str]], None] | None) -> None:
        """Have every :meth:`write` also hand *sink* the ids of the directives it dropped (in
        the summary before the write, absent after it), with the version it wrote (the record DB's
        ``directive_drops``, ADR 0021 D3). A sink that raises is logged and never fails the
        write."""
        self._drop_sink = sink

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    @property
    def summaries_dir(self) -> Path:
        """Root directory holding the per-scope summary files.

        Exposed so co-located sibling stores (e.g. the ADR 0008 operator
        working layer, one directory level below this one) can resolve their
        own paths without duplicating storage-path resolution.
        """
        return self._dir

    def path_for(self, scope_id: str) -> Path:
        """Return the deterministic path for *scope_id*'s summary file.

        Pure — performs no I/O.
        """
        from strata.safe_paths import contained_path  # noqa: PLC0415

        return contained_path(self._dir, f"{scope_id}.md", keep_out=[self._dir / "operator"])

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def read(self, scope_id: str) -> ScopeSummary | None:
        """Return the parsed :class:`ScopeSummary` for *scope_id*, or ``None``.

        Returns ``None`` if no summary file exists for the scope.
        """
        path = self.path_for(scope_id)
        if not path.exists():
            return None
        try:
            return _parse_summary(path.read_text(encoding="utf-8"))
        except (KeyError, ValueError):
            from strata.safe_paths import ScopeFileConflict, file_owner  # noqa: PLC0415

            owner = file_owner(path)
            if owner is not None and owner != scope_id:
                raise ScopeFileConflict(
                    f"{path.name} holds the memory of scope {owner!r}, not a summary of "
                    f"{scope_id!r}: the two ids lead to the same file name. Rename one of them "
                    "in fleet.yaml."
                ) from None
            raise

    def write(self, scope_id: str, summary: ScopeSummary) -> ScopeSummary:
        """Persist *summary* to disk, overwriting any existing file.

        Bumps ``summary.version`` by reading the current on-disk version first
        (or defaulting to 0 if no file exists) and writing ``current + 1`` —
        so the first real write is always ``version=1``, never the ``0``
        sentinel reserved for synthesized (never-written) summaries (issue
        #59). Also forces ``exists=True``, since a real write is by
        definition not a synthesized placeholder. Returns the summary as
        actually written (with the bumped version).

        Writes atomically: the new content lands in a ``.tmp`` sibling first,
        then :func:`os.replace` renames it to the final path so readers never
        observe a partial write.

        After the file is in place, an attached drop sink gets the ids of the directives this write
        dropped (1.25 B3): the record's ``directive_drops`` rows come from here, for every caller.
        """
        final = self.path_for(scope_id)
        final.parent.mkdir(parents=True, exist_ok=True)

        # Determine the next version.
        existing = self.read(scope_id)
        next_version = (existing.version if existing is not None else 0) + 1
        if existing is not None and self._snapshot_sink is not None:
            # 1.25 B1: the text being replaced is recorded first (a no-op when already recorded),
            # so the first write after an upgrade keeps the old lines' ids and sources
            self._snapshot(scope_id, existing.version, _render_summary(existing))

        # Build the summary that will actually be written.
        to_write = summary.model_copy(update={"version": next_version, "exists": True})
        # 1.25 B3 (ADR 0021 D3): the ONE place every summary write passes, so the one place that
        # sees which directives a write drops, whoever the caller is.
        kept = {d.id for d in to_write.directives}
        dropped = [
            d.id for d in (existing.directives if existing is not None else []) if d.id not in kept
        ]

        tmp = final.with_suffix(".md.tmp")
        # Durable, not only atomic: fsync the temp file before the rename and the directory after
        # it, so a power loss or an OS crash cannot bring the renamed file back empty. The
        # amendment intent journal reads "the expected version was written" as a yes/no fact.
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write(_render_summary(to_write))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, final)
        _fsync_directory(final.parent)
        if self._snapshot_sink is not None:
            self._snapshot(scope_id, to_write.version, _render_summary(to_write))
        if dropped and self._drop_sink is not None:
            try:
                self._drop_sink(scope_id, to_write.version, dropped)
            except Exception:  # noqa: BLE001 — the summary is written; only its drop rows are missing
                logging.getLogger(__name__).warning(
                    "directive drops for %s v%s not recorded: %s",
                    scope_id,
                    to_write.version,
                    dropped,
                    exc_info=True,
                )
        return to_write

    def _snapshot(self, scope_id: str, version: int, rendered: str) -> None:
        try:
            self._snapshot_sink(scope_id, version, rendered)  # type: ignore[misc]
        except Exception:  # noqa: BLE001 — a missing record only means a full read later
            logging.getLogger(__name__).warning(
                "summary snapshot for %s v%s not recorded", scope_id, version, exc_info=True
            )

    def delete(self, scope_id: str) -> bool:
        """Remove the summary file for *scope_id*.

        Returns:
            ``True`` if a file existed and was removed; ``False`` if there was
            nothing to remove.  Idempotent.
        """
        path = self.path_for(scope_id)
        if path.exists():
            path.unlink()
            return True
        return False

    def exists(self, scope_id: str) -> bool:
        """Return ``True`` if a summary file exists for *scope_id*."""
        return self.path_for(scope_id).exists()

    def list_scopes_with_summaries(self) -> list[str]:
        """Return scope IDs that have a summary file on disk.

        Parses filenames from the summaries directory.  Ignores:

        * Hidden files (names starting with ``.``).
        * Temporary files (names ending with ``.tmp``).
        * Publication artifacts (names ending with ``.pub.md`` — ADR 0007
          D1's ``<scope_id>.pub.md`` sibling files live in this same
          directory but are a scope's OUTWARD face, never its summary; see
          :mod:`strata.publication`).
        * Anything not matching the ``<scope_id>.md`` pattern.
        """
        ids: list[str] = []
        for entry in self._dir.iterdir():
            name = entry.name
            if name.startswith("."):
                continue
            if name.endswith(".pub.md"):
                continue
            if not name.endswith(".md"):
                continue
            if entry.suffix != ".md":
                # extra guard — shouldn't be needed given the above check
                continue
            ids.append(name[:-3])  # strip ".md"
        return sorted(ids)
