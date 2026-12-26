"""S14 item 5: REFERENCE.md batched-judgment known limit matches 1.26 behaviour."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = " ".join((ROOT / "REFERENCE.md").read_text(encoding="utf-8").split())


def test_reference_batched_judgment_limit_leads_with_126_truth() -> None:
    expected = (
        "In 1.26 every contributed note is judged on its own: batches are off, and no setting "
        "turns them on. Only when a scope catches up after a change above it are its waiting "
        "change notices judged in one call. When batches were on (1.25 and earlier), batched "
        "judgment was not verdict-equivalent to serial judgment: measured batch-vs-serial "
        "agreement 0.808 against a serial-repeat floor of 0.975 "
        "(qwen/qwen3-235b-a22b-2507 @ Parasail, n=120)."
    )
    assert expected in REFERENCE
    assert "has not been measured yet (#144)" in REFERENCE
    assert "Setting `judgment_batch_cap = 1` makes every judgment a single call." not in REFERENCE
