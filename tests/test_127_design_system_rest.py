"""The rest of the Console pages use the design system (issue #287): no page copies a ds.jsx
component, and the token pairs the components write text in can be read in light and dark.

No network and no judge calls: the files are only read.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import strata

UI = Path(strata.__file__).resolve().parent / "_ui"

MOVED = ["atoms.jsx", "fleet-edit.jsx", "record-trail.jsx"]

# The class that only one component of ds.jsx renders.
SHARED_CLASSES = {
    "ds-page-header": "PageHeader",
    "ds-panel": "Panel",
    "ds-tabs": "Tabs",
    "ds-section": "Section",
    "ds-table": "Table",
    "ds-chips": "FilterChips",
    "ds-pick": "SearchablePicker",
    "ds-state": "StateLabel",
    "ds-kind": "KindTag",
    "ds-needs-you": "NeedsYouBadge",
    "ds-life": "LifeTimeline",
    "ds-timeline": "Timeline",
    "ds-diff": "TextDiff",
    "ds-empty": "EmptyState",
    "ds-error-bar": "MessageBar",
    "ds-dialog": "ConfirmDialog",
}

# Pages that wrote a shared class themselves before this check. This list only gets shorter.
OLD_COPIES = {
    ("app.jsx", "ds-empty"),
    ("fleet-forms.jsx", "ds-chips"),
    ("fleet-forms.jsx", "ds-dialog"),
    ("health.jsx", "ds-dialog"),
    ("needs-you.jsx", "ds-dialog"),
    ("scope-settings.jsx", "ds-dialog"),
    ("skill-editor.jsx", "ds-dialog"),
    ("scope-panel.jsx", "ds-panel"),
}


def _read(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def _components() -> set[str]:
    block = re.search(r"window\.DS = \{([^}]*)\}", _read("ds.jsx"))
    assert block
    return set(re.findall(r"\w+", block.group(1)))


def _own_names(source: str) -> set[str]:
    """Components the page defines under a shared name. Taking one from window.DS is not that."""
    found = re.findall(
        r"^[ \t]*(?:async[ \t]+)?(?:function|class|const|let|var)[ \t]+(\w+)(?![^\n]*window\.DS)",
        source,
        re.MULTILINE,
    )
    return set(found) & _components()


def _own_classes(source: str) -> set[str]:
    return {c for c in SHARED_CLASSES if re.search(rf"(?<![\w-]){c}(?![\w-])", source)}


def _pages() -> list[Path]:
    return [p for p in sorted(UI.glob("*.jsx")) if p.name != "ds.jsx"]


def test_no_page_defines_a_component_under_a_shared_name() -> None:
    assert [(p.name, n) for p in _pages() for n in sorted(_own_names(_read(p.name)))] == []


def test_no_page_renders_the_class_of_a_shared_component() -> None:
    found = {(p.name, c) for p in _pages() for c in _own_classes(_read(p.name))}
    assert found - OLD_COPIES == set(), "use the component of ds.jsx"
    assert OLD_COPIES - found == set(), "this copy is gone: take it off OLD_COPIES"


def test_the_copy_check_sees_a_copy() -> None:
    assert _own_names("function Table({ rows }) {\n  return null;\n}") == {"Table"}
    assert _own_names("  const EmptyState = () => null;") == {"EmptyState"}
    assert _own_names("const Table = window.DS.Table;") == set()
    assert _own_classes('<div className="ds-error-bar" role="alert">') == {"ds-error-bar"}
    assert _own_classes('<p className="ds-dialog-failure ds-empty-title">') == set()


def test_the_shared_classes_are_the_ones_ds_renders() -> None:
    assert _own_classes(_read("ds.jsx")) == set(SHARED_CLASSES)
    assert set(SHARED_CLASSES.values()) <= _components()


@pytest.mark.parametrize("name", MOVED)
def test_a_moved_file_writes_no_colour_style_or_old_class_of_its_own(name: str) -> None:
    source = _read(name)
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", source) == []
    assert source.count("style={{") == 0
    assert re.findall(r"\bat-(?:btn|pill|h1)\b|var\(--at-", source) == []


# ── Contrast ──────────────────────────────────────────────────────────

# (text token, background token, least ratio): what the components and the moved pages write.
# 3 is for large text only: none of these needs it, so every pair is held to 4.5.
PAIRS = [
    *[(fg, bg) for fg in ("ink", "soft", "muted") for bg in ("surface", "bg", "lane")],
    *[(fg, "surface") for fg in ("ok", "warn", "bad", "accent")],
    *[(fg, "bg") for fg in ("ok", "warn", "bad", "accent")],
    *[(fg, "lane") for fg in ("ok", "warn", "bad", "accent")],
    ("ink", "hi"),
    ("soft", "hi"),
    ("onp", "primary"),
    ("bad", "badbg"),
]


def _css() -> str:
    return re.sub(r"/\*.*?\*/", "", _read("atlas.css"), flags=re.DOTALL)


def _values(selector: str) -> dict[str, str]:
    block = re.search(rf"(?:^|\}})\s*{re.escape(selector)}\s*\{{([^}}]*)\}}", _css())
    assert block
    return dict(re.findall(r"--(\w+)\s*:\s*(#[0-9a-fA-F]{6})\b", block.group(1)))


def _luminance(colour: str) -> float:
    def part(at: int) -> float:
        v = int(colour[at : at + 2], 16) / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * part(1) + 0.7152 * part(3) + 0.0722 * part(5)


def _ratio(a: str, b: str) -> float:
    light, dark = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_the_contrast_ratio_is_computed_right() -> None:
    assert _ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert _ratio("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


@pytest.mark.parametrize("selector", [":root", ".dark"])
def test_every_text_and_background_pair_can_be_read(selector: str) -> None:
    tokens = _values(selector)
    low = {
        f"{fg} on {bg}": round(_ratio(tokens[fg], tokens[bg]), 2)
        for fg, bg in PAIRS
        if _ratio(tokens[fg], tokens[bg]) < 4.5
    }
    assert low == {}


def test_the_pairs_cover_every_colour_the_components_write_in() -> None:
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", _css())
    own = [
        (sel.strip(), body)
        for sel, body in rules
        if re.search(r"\.(ds|fleet-edit|strata-toast)\b|\.(ds|fleet-edit|strata-toast)-", sel)
    ]
    assert own
    texts = {fg for fg, _ in PAIRS}
    backs = {bg for _, bg in PAIRS}
    for selector, body in own:
        fg = re.search(r"(?<![\w-])color\s*:\s*var\(--([\w-]+)\)", body)
        bg = re.search(r"(?<![\w-])background\s*:\s*var\(--([\w-]+)\)", body)
        if fg:
            assert fg.group(1) in texts, selector
        if fg and bg:
            assert (fg.group(1), bg.group(1)) in PAIRS, selector
        elif bg and "primary" in bg.group(1):
            assert bg.group(1) in backs, selector
