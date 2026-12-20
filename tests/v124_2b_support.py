"""Shared scaffolding for the slice 2b tests: a scripted judge whose answers are recorded-shape
responses (usage and stop_reason included), and small builders. Scratch only, no live judge."""

from __future__ import annotations

from types import SimpleNamespace

from strata.app import run_contribution

from .lost_directive_world import World, _single, contributor


def resp(
    payload: dict, *, input_tokens: int = 100, output_tokens: int = 50, stop: str = "tool_use"
):  # noqa: ANN201
    block = SimpleNamespace(type="tool_use", id="toolu_x", name="submit_judgment", input=payload)
    return SimpleNamespace(
        content=[block],
        stop_reason=stop,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


def cut(*, output_tokens: int = 4096):  # noqa: ANN201
    return resp({}, input_tokens=1200, output_tokens=output_tokens, stop="max_tokens")


def text(n: int, tag: str = "w") -> str:
    items = [f"{tag}{i}" for i in range(n)]
    return "\n".join(" ".join(items[i : i + 10]) for i in range(0, n, 10))


def answer(decision: str = "accept_as_context", new_context: str | None = None) -> dict:
    payload = _single(decision, [])
    payload["new_context"] = new_context
    return payload


class OutcomeWorld(World):
    """A World whose scripted items may be dicts (a tool answer), responses, or exceptions."""

    def _create(self, **kwargs):  # noqa: ANN003, ANN202
        self.calls.append(kwargs)
        item = self.script[min(len(self.calls), len(self.script)) - 1]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, dict):
            return resp(item)
        return item

    def contribute(self, content: str = "The deploy calendar moved to Tuesdays."):  # noqa: ANN201
        kw = self._kw(content)
        kw["proposed_classification"] = "context"
        self.calls.clear()
        return run_contribution(**kw)

    def set_context(self, context: str) -> None:
        summary = self.summaries.read(self.scope_id)
        self.summaries.write(self.scope_id, summary.model_copy(update={"context": context}))

    def context(self) -> str:
        return self.summaries.read(self.scope_id).context

    def rows(self, kind: str) -> list[dict]:
        return [r for r in self.rs.list_metric_events(kind=kind) if r["scope_id"] == self.scope_id]

    def fail(self, times: int, exc: Exception | None = None) -> list[str]:
        """Run *times* contributions that fail with *exc*; returns their error classes."""
        from strata.app import JudgeUnavailable

        classes = []
        for _ in range(times):
            self.script = [exc or RuntimeError("the judge is unreachable")]
            try:
                self.contribute()
            except JudgeUnavailable as err:
                classes.append(err.error_class)
        return classes


__all__ = ["OutcomeWorld", "answer", "contributor", "cut", "resp", "text"]
