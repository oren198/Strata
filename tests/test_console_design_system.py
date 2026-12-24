"""The Console has one design system (issue #287): atlas.css tokens, ds.jsx components and
ds-words.json words, shown in reference.html.

No network and no judge calls: the files are only read.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import strata

UI = Path(strata.__file__).resolve().parent / "_ui"

# What the pages still write themselves instead of using the design system. Both numbers only go
# down: a change that removes some lowers the number here, and no change raises it.
COLOUR_RATCHET = 101
STYLE_RATCHET = 455

COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
INLINE_STYLE = "style={{"

# Labels must not claim more than Strata knows. "Applied" is said of fleet changes only.
BARRED = re.compile(r"\b(true|verified|followed|trust|score)", re.IGNORECASE)
APPLIED = re.compile(r"\bapplied\b", re.IGNORECASE)
APPLIED_ALLOWED = {"Applied changes"}

NAMED = {
    "states": {"admitted", "declined", "held", "retired", "superseded", "withdrawn"},
    "kinds": {"directive", "inherited", "operator", "context", "received"},
}
TONES = {"ok", "warn", "bad", "info"}


def _read(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def _words() -> dict[str, dict[str, dict[str, str]]]:
    return json.loads(_read("ds-words.json"))


def _tokens(selector: str) -> set[str]:
    """The names in the first `selector` block of atlas.css, which is the token block."""
    css = re.sub(r"/\*.*?\*/", "", _read("atlas.css"), flags=re.DOTALL)
    block = re.search(rf"(?:^|\}})\s*{re.escape(selector)}\s*\{{([^}}]*)\}}", css)
    assert block, f"atlas.css has no {selector} block"
    return set(re.findall(r"(--[\w-]+)\s*:", block.group(1)))


def _exports() -> set[str]:
    block = re.search(r"window\.DS = \{([^}]*)\}", _read("ds.jsx"))
    assert block, "ds.jsx no longer sets window.DS to a plain list of components"
    return set(re.findall(r"\w+", block.group(1)))


def _ratchet(counts: dict[str, int], ceiling: int, name: str) -> None:
    total = sum(counts.values())
    assert total <= ceiling, (
        f"{total} in the Console's pages, more than {name} ({ceiling}): use a component of ds.jsx "
        f"or a token of atlas.css instead. Now: {counts}"
    )


def test_colours_outside_the_tokens_only_go_down() -> None:
    counts = {p.name: len(COLOUR.findall(_read(p.name))) for p in sorted(UI.glob("*.jsx"))}
    assert counts["ds.jsx"] == 0
    _ratchet(counts, COLOUR_RATCHET, "COLOUR_RATCHET")


def test_inline_styles_only_go_down() -> None:
    counts = {p.name: _read(p.name).count(INLINE_STYLE) for p in sorted(UI.glob("*.jsx"))}
    _ratchet(counts, STYLE_RATCHET, "STYLE_RATCHET")


def test_no_label_claims_more_than_strata_knows() -> None:
    labels = [word["label"] for group in _words().values() for word in group.values()]
    assert [label for label in labels if BARRED.search(label)] == []
    assert [x for x in labels if APPLIED.search(x) and x not in APPLIED_ALLOWED] == []


def test_every_state_and_kind_has_a_label_and_one_sentence() -> None:
    words = _words()
    for group, names in NAMED.items():
        assert names <= set(words[group])
    for group in words.values():
        for name, word in group.items():
            assert word["label"], name
            assert re.fullmatch(r"[A-Z][^.!?]*\.", word["explain"]), f"{name}: not one sentence"
    assert set(words["states"]) >= TONES
    assert {word["tone"] for word in words["states"].values()} == TONES


def test_every_component_is_in_the_reference_page() -> None:
    exports = _exports()
    assert exports
    page = _read("reference.html")
    assert {name for name in exports if not re.search(rf"<DS\.{name}\b", page)} == set()


def test_light_and_dark_define_the_same_tokens() -> None:
    light = _tokens(":root")
    assert {"--bg", "--ink", "--primary", "--bad"} <= light
    assert _tokens(".dark") == light


def test_the_reference_page_shows_every_token() -> None:
    listed = re.search(r"const TOKENS = \[([^\]]*)\]", _read("reference.html"))
    assert listed
    assert {f"--{name}" for name in re.findall(r'"(\w+)"', listed.group(1))} == _tokens(":root")
