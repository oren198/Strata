"""The kinds of a ``review_reports`` row, defined once: the writers and the findings route share
them (#319). No imports, so any module can use it."""

from __future__ import annotations

LOST_RULE = "lost_rule"
STUCK_ITEM = "stuck_item"
#: What the judge of a pass may report. ``expiry_passed`` also comes from the SQL checks.
JUDGE_KINDS = ("contradiction", "stale_attribution", "expiry_passed", "stale_directive")
#: The copy of a clash between siblings that goes to their closest common parent.
SIBLING_CLASH = "sibling_clash"
#: A word-list hit (strata.list_hit), filed outside a pass.
LIST_HIT = "list_hit"

#: Every kind a row can have. ``review_pass`` refuses to write any other.
REPORT_KINDS = (LOST_RULE, STUCK_ITEM, *JUDGE_KINDS, SIBLING_CLASH, LIST_HIT)
