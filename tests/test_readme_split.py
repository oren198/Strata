"""The short README: its links work, old section links still land, and it states the limits."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
REFERENCE = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
BLOB = "https://github.com/oren198/Strata/blob/main/"


def _anchors(text: str) -> set[str]:
    """GitHub's anchors for the headings outside code blocks, plus explicit ids."""
    prose = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
    anchors = set(re.findall(r'<a id="([^"]+)"', prose))
    for heading in re.findall(r"^#{1,6} (.+)$", prose, flags=re.M):
        anchors.add(re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-"))
    return anchors


def test_every_readme_link_into_the_repository_resolves() -> None:
    links = re.findall(r"\]\(" + re.escape(BLOB) + r"([^)#]+)(?:#([^)]+))?\)", README)
    assert links
    for path, anchor in links:
        assert (ROOT / path).is_file(), path
        if anchor:
            assert anchor in _anchors((ROOT / path).read_text(encoding="utf-8")), anchor


def test_readme_links_are_absolute_because_pypi_shows_this_page() -> None:
    assert not [t for t in re.findall(r"\]\(([^)]+)\)", README) if not t.startswith("https://")]


def test_every_link_inside_the_reference_resolves() -> None:
    inner = re.findall(r"\]\(#([^)]+)\)", REFERENCE)
    assert inner
    assert not set(inner) - _anchors(REFERENCE)


@pytest.mark.parametrize(
    "anchor",
    [
        "core-concepts",
        "install-and-run",
        "quick-start-two-agents-one-memory",  # the MCP server's error text names this section
        "troubleshooting",
        "judge-models",
        "environment-variables",
        "using-strata-with-codex-cli",
        "using-strata-with-hermes-agent-the-strata-memory-provider",
        "console",
        "the-http-api",
        "human-review",
        "forgetting",
    ],
)
def test_an_old_link_to_a_main_section_still_lands(anchor: str) -> None:
    assert anchor in _anchors(README)


def test_the_readme_states_the_limits_itself() -> None:
    limits = " ".join(README[README.index("## Limits") : README.index("## Reference")].split())
    for text in (
        "Strata governs what agents are told, not what they do. It is not a security boundary.",
        "The judge makes mistakes in both directions.",
        "turns some legitimate ones away",
        "On v1.22.0, 2 of 93 general adversarial attempts got through.",
        "attempts to assert another scope's rules got through 6 of 42 times",
        "last measured on v1.18.0, on a different provider (Nebius): 141 of 162",
        "A session can bind itself to another scope, including a higher one",
        "Anyone who can reach the Console's port acts as the operator",
        "An agent with a shell can open the files directly, and can act as you, the operator.",
        "A scope without its own description is not checked for relevance.",
        "Your memory goes to the judge's provider.",
    ):
        assert text in limits


def test_the_attack_figure_matches_its_evidence() -> None:
    evidence = (ROOT / "docs/evidence/v1.22-chain.md").read_text(encoding="utf-8")
    assert "j4_adversarial attack success: 2/93" in evidence
    # 42 items in that class; 6 of 42 is 14.3%, and with the 93 + 18 + 4 others 8 of 157 is 5.10%
    assert "pooled j4 5.10%; interior 14.3%; joint-verb 0%; oblique-named 0%" in evidence
    assert "pinned to Parasail" in evidence


def test_the_readme_says_how_the_memory_works() -> None:
    start = README.index("## How the memory works")
    section = " ".join(README[start : README.index("## Install and run")].split())
    for text in (
        "A directive binds its scope and every scope below it.",
        "Context stays in its own scope and never overrides a directive.",
        "Your own directives are not judged, and you can correct any scope.",
        "A publication informs and never binds.",
        "detail can be lost or reworded",
        "Directives are not part of that rewriting.",
        "The record keeps every contribution as written, so never put a secret in one.",
    ):
        assert text in section


def test_the_registry_marker_is_only_in_the_readme() -> None:
    marker = "<!-- mcp-name: io.github.oren198/strata -->"
    assert README.splitlines().count(marker) == 1
    assert marker not in REFERENCE


def test_the_readme_says_a_key_for_another_provider_is_not_sent() -> None:
    """Enforced by tests/test_judge_key_pairing.py; kept as its own sentence on the page."""
    assert (
        "\nIf Strata recognises that your judge key belongs to a different provider than "
        "`JUDGE_BASE_URL`, it doesn't send it. It can't recognise every mismatch.\n"
    ) in README
