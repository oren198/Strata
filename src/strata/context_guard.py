"""The context-loss guard (1.24.0 slice 2a): HOLD a context write that would silently destroy the
scope's context.

A judge that rewrites a context can lose most of it without anyone noticing (the 2026-12-19 g_arch
collapse: 1741 words became 33). Every context write is checked against the context it replaces,
before anything is recorded or written. A hold writes nothing and leaves the contribution pending.

Rule A: the context shrank by at least ``min_words`` AND the new context is below ``floor`` times
the smaller of the old context and the word budget.
Rule B: the context shrank by at least ``min_words`` and notes the old context rested on are gone
with no drop of them recorded.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field


class ContextLossHold(Exception):  # noqa: N818 — the recorded error_class name is the contract
    """The write would lose the context; nothing was applied and the contribution stays pending."""

    def __init__(self, hold: ContextLossFinding) -> None:
        self.hold = hold
        if hold.rule == "A":
            detail = f"{hold.old_words} words became {hold.new_words}"
        else:
            detail = f"it would lose {len(hold.lost_ids)} note(s) the old context rested on"
        super().__init__(
            f"The rewritten context was held (rule {hold.rule}): {detail}. Nothing was applied; "
            "the contribution stays pending."
        )


@dataclass(frozen=True)
class ContextLossFinding:
    rule: str
    old_words: int
    new_words: int
    lost_ids: list[str] = field(default_factory=list)


def is_drastic(
    old_words: int, new_words: int, *, budget: int, min_words: int, floor: float
) -> bool:
    """Rule A's predicate: the context lost at least *min_words* words and the new context is below
    *floor* of the smaller of the old context and the budget."""
    return old_words > 0 and (
        old_words - new_words >= min_words and new_words < floor * min(old_words, budget)
    )


def evaluate(
    old_context: str | None,
    new_context: str | None,
    *,
    budget: int,
    min_words: int,
    floor: float,
    rested_ids: Collection[str] = (),
    carried_ids: Collection[str] = (),
    recorded_ids: Collection[str] = (),
) -> ContextLossFinding | None:
    """The finding when the write must be held, else ``None``. An empty old context, or a context
    that did not change, is never held."""
    old_words = len((old_context or "").split())
    new_words = len((new_context or "").split())
    if old_words == 0 or (old_context or "").strip() == (new_context or "").strip():
        return None
    if is_drastic(old_words, new_words, budget=budget, min_words=min_words, floor=floor):
        return ContextLossFinding("A", old_words, new_words)
    # Rule B only for a rewrite that shrank by `min_words`: a small tidy-up that rewords away a
    # note's line is ordinary condensation, and holding it would stop flows that work today.
    if old_words - new_words < min_words:
        return None
    lost = [i for i in rested_ids if i not in set(carried_ids) and i not in set(recorded_ids)]
    if lost:
        return ContextLossFinding("B", old_words, new_words, sorted(lost))
    return None


class NoticeLossHold(Exception):  # noqa: N818 — the recorded error_class name is the contract
    """The write would drop a line that records a correction, retirement or withdrawal (the
    heuristic ``condense_notice_markers`` lexicon); nothing was applied and the contribution stays
    pending."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = list(lines)
        shown = " | ".join(" ".join(ln.split())[:120] for ln in self.lines[:3])
        super().__init__(
            f"The rewritten context was held: it would drop {len(self.lines)} notice line(s) "
            f"(a correction, retirement or withdrawal): {shown}. Nothing was applied; the "
            "contribution stays pending."
        )
