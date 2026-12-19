"""Scaffolding for the slice 2c tests: a scripted judge that routes by tool name, so the condense
call and the verdict call each get their own script. Scratch only, no live judge."""

from __future__ import annotations

from .lost_directive_world import _single
from .v124_2b_support import OutcomeWorld, cut, resp, text

__all__ = ["CondenseWorld", "condensed", "cut", "resp", "text", "verdict"]


def condensed(
    words: int,
    *,
    tag: str = "n",
    lineage: list[list[str]] | None = None,
    dropped: tuple[str, ...] = (),
    reasoning: str = "kept the current state of each topic",
) -> dict:
    """A ``submit_condensed_context`` answer of exactly *words* words, ten to a line."""
    body = text(words, tag)
    lines = [ln for ln in body.split("\n") if ln.strip()]
    per_line = lineage if lineage is not None else [[] for _ in lines]
    return {
        "new_context": body,
        "context_lineage": [{"line": i + 1, "sources": s} for i, s in enumerate(per_line)],
        "dropped_note_ids": list(dropped),
        "reasoning": reasoning,
    }


def verdict(decision: str = "accept_as_context", new_context: str | None = None) -> dict:
    payload = _single(decision, [])
    payload["new_context"] = new_context
    return payload


class CondenseWorld(OutcomeWorld):
    """``condense_script`` answers ``submit_condensed_context`` calls in order (the last repeats);
    ``script`` answers every other call, as in OutcomeWorld. ``order`` is the tool names in the
    order they were called."""

    def __init__(self, root):  # noqa: ANN001, ANN204
        super().__init__(root)
        # condense-first is OFF by default in 1.24: these tests turn it on explicitly
        self.config_on = self.root / ".strata" / "config_on.toml"
        self.config_on.parent.mkdir(parents=True, exist_ok=True)
        self.config_on.write_text("[memory]\ncondense_enabled = true\n")
        self.manager.config_path = self.config_on
        self.condense_script: list[object] = []
        self.order: list[str] = []
        self._condense_calls = 0

    def _create(self, **kwargs):  # noqa: ANN003, ANN202
        name = (kwargs.get("tool_choice") or {}).get("name", "")
        self.order.append(name)
        if name == "submit_condensed_context":
            self.calls.append(kwargs)
            self._condense_calls += 1
            item = self.condense_script[min(self._condense_calls, len(self.condense_script)) - 1]
            if isinstance(item, Exception):
                raise item
            return resp(item) if isinstance(item, dict) else item
        return super()._create(**kwargs)

    def contribute(self, content: str = "The deploy calendar moved to Tuesdays."):  # noqa: ANN201
        self.order.clear()
        self._condense_calls = 0
        return super().contribute(content)

    def rs_context_before_verdict(self) -> str:
        """The context the verdict was shown (the condensed one): read from the verdict call."""
        for call in self.calls:
            if (call.get("tool_choice") or {}).get("name") == "submit_judgment":
                return str(call["messages"])
        return ""

    def condense_calls(self) -> list[dict]:
        return [
            c
            for c in self.calls
            if (c.get("tool_choice") or {}).get("name") == "submit_condensed_context"
        ]

    def reset_calls(self) -> None:
        self.calls.clear()
        self.order.clear()
        self._condense_calls = 0
