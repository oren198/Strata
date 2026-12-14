"""The rule for a NEW scope or stratum id (ADR 0002 addendum, D1 to D3).

Ids that work today keep working: only an id that can't be used safely is refused, and only when it
is being ADDED. Every other id outside the recommended form is accepted with a warning.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from strata.safe_paths import UnsafeIdError, contained_path

#: D1, the recommended form.
RECOMMENDED_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
#: The record uses these words for the engine's own acts: a warning, never a refusal.
ENGINE_WORDS = ("engine", "scope-manager", "mechanical-propagation")
#: D2: refused as a NEW scope id, in any case. One place, so the decision is easy to switch.
REFUSED_NEW_SCOPE_IDS = ("operator",)

_PROBE = Path("/probe/summaries")


@dataclass(frozen=True)
class IdReport:
    """Refusals stop the change; warnings are shown in its result."""

    refusals: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _unsafe_character(text: str) -> bool:
    return any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in text)


def _file_refusal(scope_id: str) -> str | None:
    """Why the files of *scope_id* could not be used safely, or None."""
    from strata.operator import _OPERATOR_LAYER_DIRNAME  # noqa: PLC0415

    keep_out = [_PROBE / _OPERATOR_LAYER_DIRNAME]
    try:
        for suffix in (".md", ".pub.md"):
            contained_path(_PROBE, f"{scope_id}{suffix}", keep_out=keep_out)
        contained_path(_PROBE / _OPERATOR_LAYER_DIRNAME, f"{scope_id}.md")
    except UnsafeIdError as exc:
        return str(exc)
    return None


def check_new_id(new_id: object, *, kind: str = "scope") -> IdReport:
    """Judge one id being ADDED. *kind* is ``"scope"`` or ``"stratum"``."""
    if not isinstance(new_id, str) or not new_id:
        return IdReport(refusals=(f"{kind} id {new_id!r} must be a non-empty string.",))
    shown = repr(new_id)
    if "\x00" in new_id or _unsafe_character(new_id):
        return IdReport(
            refusals=(
                f"{kind} id {shown} holds a control or line-break character. "
                "Use letters, digits, '_' and '-'.",
            )
        )
    if kind == "scope":
        if new_id.casefold() in REFUSED_NEW_SCOPE_IDS:
            return IdReport(
                refusals=(
                    f"{kind} id {shown} is the operator's own name; a scope can't take it. "
                    "Pick another id.",
                )
            )
        reason = _file_refusal(new_id)
        if reason is not None:
            return IdReport(refusals=(f"{kind} id {shown}: {reason}",))
    warnings: list[str] = []
    if not RECOMMENDED_ID.fullmatch(new_id):
        warnings.append(
            f"{kind} id {shown} is outside the recommended form "
            "(letters, digits, '_' and '-', starting with a letter or digit, at most 64 long); "
            "it works, but a plainer id is safer."
        )
    if kind == "scope" and new_id.casefold() in ENGINE_WORDS:
        warnings.append(
            f"{kind} id {shown} is a word the record uses for the engine's own acts; "
            "a reader could take this scope for the engine."
        )
    return IdReport(warnings=tuple(warnings))


def ids_in(document: Mapping | None) -> tuple[list[str], list[str]]:
    """``(scope ids, stratum ids)`` named in a fleet document (raw YAML mapping)."""
    document = document or {}
    scopes = [s.get("id") for s in document.get("scopes") or [] if isinstance(s, Mapping)]
    strata = [s.get("id") for s in document.get("strata") or [] if isinstance(s, Mapping)]
    return scopes, strata


def check_added_ids(before: Mapping | None, after: Mapping | None) -> IdReport:
    """Check only the ids present in *after* and not in *before* (a rename counts as added)."""
    old_scopes, old_strata = ids_in(before)
    new_scopes, new_strata = ids_in(after)
    refusals: list[str] = []
    warnings: list[str] = []
    for kind, old, new in (("scope", old_scopes, new_scopes), ("stratum", old_strata, new_strata)):
        seen = set(old)
        for added in new:
            if added in seen:
                continue
            seen.add(added)
            report = check_new_id(added, kind=kind)
            refusals.extend(report.refusals)
            warnings.extend(report.warnings)
    return IdReport(tuple(refusals), tuple(warnings))


def one_line(text: str) -> str:
    """*text* with every line break or control character turned into a space (ADR 0002 D7)."""
    return "".join(" " if _unsafe_character(ch) else ch for ch in text)


def load_refusal(scope_id: str) -> str | None:
    """Why a scope id already IN a fleet file can't be used safely (ADR 0002 D3), or None.

    Only an id whose files would leave the store, land in the operator's folder, or that holds a
    null character. Every other id loads.
    """
    if "\x00" in scope_id:
        return "it contains a null character, which no file name can hold"
    reason = _file_refusal(scope_id)
    return None if reason is None else reason


def unusual_id_warnings(config: object) -> list[str]:
    """The warnings `strata doctor` shows for ids that work but are outside the recommended form."""
    warnings: list[str] = []
    for scope in getattr(config, "scopes", []):
        report = check_new_id(scope.id)
        warnings.extend(report.warnings)
        if scope.id.startswith("operator, "):
            warnings.append(
                f"scope id {scope.id!r} starts with 'operator, '; the record reads an origin "
                "written that way as the operator's own. Rename it."
            )
        if scope.id.casefold() in REFUSED_NEW_SCOPE_IDS:
            warnings.append(
                f"scope id {scope.id!r} is the operator's own name; the record writes this scope "
                "as 'scope:operator', and the judge may still read it as the operator."
            )
    return warnings
