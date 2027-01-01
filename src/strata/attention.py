"""What needs the operator (1.26 S6a, #289): every fault and every decision that waits, in one list.

``strata attention``, ``GET /attention`` and the digest's count all come from
:func:`attention_items`. It only reads, and it calls no judge. An empty list is the usual state.

Every entry names at least one command that settles it. :func:`settle` marks an entry as handled
where no other command does; it is the only function here that writes.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from strata import alerts, forgetting, memory_settings, notices, publication, review, settlements
from strata.fingerprints import ItemTexts, by_operator, canonical, fingerprint
from strata.fleet_changes import Actor, flag_phrases, list_approvable, owner_label
from strata.forgetting_surface import DISMISS_DAYS_DEFAULT, PROMPT_ONLY, present_candidate
from strata.integrity import MissingDirective, missing_directives
from strata.operator import read_operator_layer
from strata.record_store import is_engine_note, judge_queue
from strata.review_pass import dismissed_fingerprints, open_review_reports, report_fingerprint
from strata.summary_scope_check import FLAG_KIND

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.fleet_reload import FleetFileFault
    from strata.record_store import Contribution, RecordStore
    from strata.summary_store import Directive, SummaryStore

FAULT, WAITING = "fault", "waiting"

#: The kinds :func:`settle` works on. Every other kind has a command of its own.
SETTLED_BY_HAND = frozenset(
    {
        "directive_missing",
        "not_stored",
        "correction_withdrawal",
        "undelivered_notice",
        "decline_run",
        "lost_rule",
        FLAG_KIND,
    }
)

#: Text quoted in a sentence is cut to this many characters. The full texts are in the item.
_QUOTE_CHARS = 120

#: The migration that came with 1.24, the release from which a scope's own directive is stored in
#: the contributor's words. Its date tells an older judgment from a newer one.
_OWN_WORDS_SINCE = "0032_directive_proposals.sql"

#: The engine's account of the op that stored a directive: "[accept_as_directive; append c_x]".
_STORED_BY = r"^\[accept_as_directive;[^\]]*\b(append|publish) {}\b"

_ALERT_WHY = {
    alerts.FAILURES_IN_ROW: "New notes in this scope get no decision until the judge works again.",
    alerts.NO_SUCCESS_HOURS: "Notes are waiting and nothing has been judged for a long time.",
    alerts.CONTEXT_LOSS_HOLD: "The scope's context stays as it was until the rewrite is decided.",
    alerts.OVER_BUDGET_AFTER_REASK: "A context over its budget makes every session read more.",
    alerts.DAILY_TOKEN_CAP: "Nothing more is judged today unless the cap is raised.",
    alerts.CONDENSE_PARTIAL_STREAK: "The context stays over its budget.",
    alerts.REVIEW_FINDINGS: "The review pass found something in memory that may be wrong.",
    alerts.LIST_HIT: "The note may conflict with a directive from above.",
    alerts.WEAKER_UNVERIFIED: "A new rule may be weaker than a rule from above.",
    alerts.SET_ASIDE: "A clause of the note may set aside part of a directive from above.",
    alerts.AUTOMATION_INVALID: "Changes you meant to approve yourself may take effect without you.",
}

_CANDIDATE_WHY = {
    "date_near": "Its end date is near or has passed.",
    "condition_evidence": "A note reports that the condition it was to end on may have been met.",
    "age": "It has been in force for a long time.",
    "disuse": "No note has reported acting on it for a long time.",
    "judge_proposal": "The review pass found that it may no longer apply.",
}

_HELD_WHAT = {
    "judgment": "A change to {scope} is held for review: {text}",
    "retirement_request": "A session in {scope} asked to end a directive: {text}",
    "restore_request": "A session in {scope} asked to bring a directive back: {text}",
    "condense": "A shorter version of {scope}'s context is held for review: {text}",
}


def _utc(stamp: str) -> datetime:
    parsed = datetime.fromisoformat(stamp.replace(" ", "T"))
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _quote(text: str) -> str:
    flat = canonical(text)
    return f'"{flat if len(flat) <= _QUOTE_CHARS else flat[: _QUOTE_CHARS - 1].rstrip() + "…"}"'


def _action(
    label: str,
    *command: str,
    run: str | None = None,
    needs: tuple[str, ...] = (),
    spends: bool = False,
    **args: str | None,
) -> dict[str, Any]:
    """A command that resolves or explains an entry. With *run*, the Console can do it too
    (:mod:`strata.attention_actions`): *args* is what it works on, *needs* what the operator
    gives (``reason``, ``days``), *spends* that it calls the judge."""
    action: dict[str, Any] = {"label": label, "cli": shlex.join(("strata", *command))}
    if run is not None:
        action.update(run=run, needs=list(needs), spends=spends, args=args)
    return action


def _history(item_id: str) -> dict[str, Any]:
    return _action("See its history", "history", item_id)


def _settle(item_id: str, label: str = "Mark it as handled") -> dict[str, Any]:
    return _action(
        label, "operator", "attention", "settle", item_id, "--reason", "TEXT",
        run="settle", needs=("reason",), id=item_id,
    )  # fmt: skip


def _item(  # noqa: PLR0913
    kind: str,
    group: str,
    scope_id: str | None,
    texts: dict[str, str],
    *,
    what: str,
    why: str,
    actions: list[dict[str, Any]],
    created_at: str,
    mark: str | None = None,
    **extra: str,
) -> dict[str, Any]:
    """One entry about the items in *texts* (id to text)."""
    return {
        "kind": kind,
        "group": group,
        "scope_id": scope_id,
        "ids": list(texts),
        "what": what,
        "why": why,
        "actions": actions,
        "created_at": _utc(created_at).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fingerprint": mark or fingerprint(kind, texts),
        **extra,
    }


@dataclass(frozen=True)
class _Reader:
    """What every kind reads from."""

    store: RecordStore
    summaries: SummaryStore
    fleet: FleetConfig
    config_path: Path | None
    now: datetime
    texts: ItemTexts
    fleet_fault: FleetFileFault | None = None

    @cached_property
    def missing(self) -> list[MissingDirective]:
        """What the integrity check finds, once for the kinds that need it."""
        return missing_directives(
            fleet=self.fleet, record_store=self.store, summary_store=self.summaries
        )

    @property
    def scope_ids(self) -> list[str]:
        return [scope.id for scope in self.fleet.scopes]

    def setting(self, spec: memory_settings.SettingSpec) -> Any:  # noqa: ANN401
        return memory_settings.read(self.config_path, spec)


# -- a directive's stored text beside the text that was sent --------------------------------------


@dataclass(frozen=True)
class _Reworded:
    """A current directive whose stored text is not the text its contributor sent."""

    scope_id: str
    directive: Directive
    note: Contribution
    on_purpose: bool | None
    """``True``: the judge was allowed to write it in its own words. ``False``: the engine should
    have stored the sender's words. ``None``: the record does not say."""


def _on_purpose(r: _Reader, scope_id: str, note: Contribution, since: str | None) -> bool | None:
    """Was the judge allowed to reword *note*? The record names the op that stored a directive
    from 1.17 on: ``append`` stores the sender's words, ``publish`` the judge's. The judge could
    ``publish`` another scope's note, and before 1.24 any note."""
    judgment = r.store.get_judgment(note.id)
    stored_by = judgment and re.match(_STORED_BY.format(re.escape(note.id)), judgment.notes or "")
    if stored_by and stored_by[1] == "append":
        return False
    if note.contributor.scope_id != scope_id:
        return True
    if judgment is None or since is None:
        return None
    return _utc(judgment.created_at) < _utc(since)


def _reworded(r: _Reader) -> list[_Reworded]:
    row = r.store._conn.execute(  # noqa: SLF001
        "SELECT applied_at FROM _migrations WHERE name = ?", (_OWN_WORDS_SINCE,)
    ).fetchone()
    since = row[0] if row else None
    found = []
    for scope_id in r.scope_ids:
        summary = r.summaries.read(scope_id)
        for directive in summary.directives if summary is not None else ():
            note = None if by_operator(directive) else r.store.get_contribution(directive.id)
            if note is None or canonical(note.content) == canonical(directive.content):
                continue
            found.append(
                _Reworded(scope_id, directive, note, _on_purpose(r, scope_id, note, since))
            )
    return found


# -- faults ---------------------------------------------------------------------------------------


def _fleet_file(r: _Reader) -> Iterator[dict[str, Any]]:
    if r.fleet_fault is not None:
        yield _fleet_file_item(
            r.fleet_fault,
            "The last change to the file has no effect here, and a new session can't read it.",
        )


def _fleet_file_item(fault: FleetFileFault, why: str) -> dict[str, Any]:
    fix = "Correct what it names in" if fault.path.exists() else "Put the file back at"
    return _item(
        "fleet_file",
        FAULT,
        None,
        {"fleet.yaml": canonical(fault.text)},
        what=canonical(fault.text),
        why=f"{why} It leaves this list when the file loads.",
        actions=[
            _action(
                f"{fix} {fault.path}, then check it",
                "bootstrap", "--config", str(fault.path),
            )
        ],
        created_at=fault.since.isoformat(),
    )  # fmt: skip


def _active_texts(r: _Reader, scope_id: str) -> set[str]:
    """The texts that bind at *scope_id* now: its directives and the operator's there."""
    summary = r.summaries.read(scope_id)
    own = summary.directives if summary is not None else []
    mine = read_operator_layer(scope_id, summaries_dir=r.summaries.summaries_dir)
    return {canonical(d.content) for d in (*own, *mine)}


def _directive_missing(r: _Reader) -> Iterator[dict[str, Any]]:
    for gone in r.missing:
        note = r.store.get_contribution(gone.directive_id)
        if canonical(note.content) in _active_texts(r, gone.scope_id):  # it is back, however
            continue
        drops = r.store.list_directive_drops(scope_id=gone.scope_id, directive_id=gone.directive_id)
        yield _item(
            "directive_missing",
            FAULT,
            gone.scope_id,
            {gone.directive_id: note.content},
            what=f"A directive is gone from {gone.scope_id}: {_quote(note.content)}",
            why="Nobody retired or replaced it, so sessions stopped following it without a reason.",
            actions=[
                _history(gone.directive_id),
                _action(
                    "Set it again as your own directive",
                    "operator", "publish", gone.scope_id, "--content", note.content,
                    run="publish_back", scope_id=gone.scope_id, content=note.content,
                    subject=note.subject,
                ),
                _settle(gone.directive_id),
            ],
            created_at=max([d.created_at for d in drops], key=_utc, default=note.created_at),
        )  # fmt: skip


def _text_differs(r: _Reader) -> Iterator[dict[str, Any]]:
    for row in _reworded(r):
        if row.on_purpose:
            continue
        sent, stored = row.note.content, row.directive.content
        judgment = r.store.get_judgment(row.note.id)
        why = "Sessions follow the stored text, which is not what the contributor sent."
        if row.on_purpose is None:
            why = f"{why[:-1]}, and the reason isn't recorded."
        yield _item(
            "text_differs",
            FAULT,
            row.scope_id,
            {row.directive.id: stored},
            what=f"A directive in {row.scope_id} says {_quote(stored)} but was sent as "
            f"{_quote(sent)}",
            why=why,
            actions=[
                _history(row.directive.id),
                _action(
                    "Store the text that was sent",
                    "operator", "supersede", row.scope_id, row.directive.id, "--content", sent,
                    run="use_sent_text", needs=("reason",),
                    scope_id=row.scope_id, directive_id=row.directive.id,
                    content=sent, subject=row.directive.subject,
                ),
                _action(
                    "Retire it", "operator", "retire", row.scope_id, row.directive.id,
                    run="retire_directive", needs=("reason",),
                    scope_id=row.scope_id, directive_id=row.directive.id,
                ),
            ],
            created_at=judgment.created_at if judgment else row.note.created_at,
            sent_text=sent,
            stored_text=stored,
        )  # fmt: skip


def _not_stored(r: _Reader) -> Iterator[dict[str, Any]]:
    for scope_id in r.scope_ids:
        for notice in r.store.list_pending_notices(scope_id=scope_id):
            if notice.kind != "not_stored":
                continue
            note = r.store.get_contribution(notice.contribution_id)
            yield _item(
                "not_stored",
                FAULT,
                scope_id,
                {notice.id: note.content},
                what=f"A note from {scope_id} was admitted but nothing was stored: "
                f"{_quote(note.content)}",
                why="Its author was told it was admitted, and no session will ever read it.",
                actions=[
                    _action("Read the note", "contribution", note.id),
                    _history(note.id),
                    _settle(notice.id),
                ],
                created_at=notice.created_at,
                sent_text=note.content,
                stored_text="",
            )


def _judge_failed(r: _Reader) -> Iterator[dict[str, Any]]:
    for row in judge_queue(r.store._conn, scope_ids=r.scope_ids):  # noqa: SLF001
        if row["error_class"] is None:
            continue
        note = r.store.get_contribution(row["id"])
        yield _item(
            "judge_failed",
            FAULT,
            row["scope_id"],
            {note.id: note.content},
            what=f"The judge gave no usable answer on a note in {row['scope_id']}: "
            f"{_quote(note.content)}",
            why=f"It has no decision and is not in memory (last error: {row['error_class']}).",
            actions=[
                _action("Read the note and the error", "contribution", note.id),
                _action(
                    "Have it judged again",
                    "operator",
                    "rejudge",
                    note.id,
                    run="rejudge",
                    spends=True,
                    id=note.id,
                ),
                _action(
                    "Dismiss it",
                    "operator",
                    "dismiss-note",
                    note.id,
                    "--reason",
                    "TEXT",
                    run="dismiss_note",
                    needs=("reason",),
                    id=note.id,
                ),
            ],
            created_at=row["created_at"],
        )


def _alert(r: _Reader) -> Iterator[dict[str, Any]]:
    for alert in alerts.list_alerts(r.store):
        yield _item(
            "alert",
            FAULT,
            alert["scope_id"],
            {alert["id"]: alert["trigger"]},
            # the fleet's alerts begin "the fleet:", a scope's with its id, which stays as it is
            what=re.sub(r"^the fleet", "The fleet", alert["text"]),
            why=_ALERT_WHY.get(alert["trigger"], "The engine raised an alert."),
            actions=[
                _action(
                    "Acknowledge it",
                    "operator",
                    "alerts",
                    "ack",
                    alert["id"],
                    "--reason",
                    "TEXT",
                    run="ack_alert",
                    needs=("reason",),
                    id=alert["id"],
                )
            ],
            created_at=alert["first_seen"],
        )


# -- waiting for a decision -----------------------------------------------------------------------


def _replaced_by_approving(r: _Reader, held: Any) -> list[str]:  # noqa: ANN401
    """The directives that approving *held* removes or replaces."""
    if held.kind == "retirement_request":
        request = r.store.get_retirement_request(held.id)
        return [request.directive_id] if request is not None else []
    if held.kind != "judgment":
        return []
    stored = json.loads(r.store.get_held_payload(held.id) or "{}")
    ops = stored.get("judgment", stored).get("directive_ops") or []
    return [op["id"] for op in ops if op["op"] in ("supersede", "retire") and op.get("id")]


def _held(r: _Reader) -> Iterator[dict[str, Any]]:
    for held in review.list_held(record_store=r.store, now=r.now).items:
        replaces = _replaced_by_approving(r, held)
        actions = [
            _action(
                "Approve it",
                "operator",
                "review",
                "approve",
                held.id,
                run="held_approve",
                spends=held.kind == "condense",
                needs=("reason",) if replaces else (),
                replaces=",".join(replaces),
                id=held.id,
            ),
            _action(
                "Reject it",
                "operator",
                "review",
                "reject",
                held.id,
                "--reason",
                "TEXT",
                run="held_reject",
                needs=("reason",),
                spends=held.kind == "condense",
                id=held.id,
            ),
        ]
        if held.weaker_than:
            actions.insert(
                1,
                _action(
                    "Store it as context",
                    "operator",
                    "review",
                    "keep-context",
                    held.id,
                    run="held_keep_context",
                    id=held.id,
                ),
            )
        if held.kind == "condense":
            actions.insert(0, _action("Read it", "operator", "review", "show", held.id))
        # a request has no text of its own to look up: its summary is what it asks for
        text = r.texts.of([held.id])[held.id] or held.summary
        yield _item(
            "held",
            WAITING,
            held.scope_id,
            {held.id: text},
            what=_HELD_WHAT[held.kind].format(scope=held.scope_id, text=_quote(held.summary)),
            why="It takes effect only when you approve it."
            + (f" {held.meaning}." if held.meaning else ""),
            actions=actions,
            created_at=held.held_at,
        )


def _correction_withdrawal(r: _Reader) -> Iterator[dict[str, Any]]:
    for scope_id in r.scope_ids:
        for row in publication.list_correction_withdrawals(scope_id, record_store=r.store):
            item_id = row.act.withdraws
            published = r.store.get_publication_act(item_id)
            text = published.content if published and published.content else ""
            yield _item(
                "correction_withdrawal",
                WAITING,
                scope_id,
                {item_id: text},
                what=f"{scope_id} no longer publishes {_quote(text)}",
                why="Strata withdrew it because a claim it carried was corrected, which you can "
                "check.",
                actions=[
                    _action("Compare it with the correction", "record", scope_id, "--swept"),
                    _action(
                        "Restore it",
                        "operator",
                        "restore",
                        scope_id,
                        item_id,
                        run="restore_publication",
                        scope_id=scope_id,
                        id=item_id,
                    ),
                    _settle(item_id, "Keep it withdrawn"),
                ],
                created_at=row.act.created_at,
            )


def _review_report(r: _Reader) -> Iterator[dict[str, Any]]:
    rows = r.store._conn.execute(  # noqa: SLF001
        "SELECT id, kind, item_ids_json, reason, payload_json, fingerprint, created_at "
        "FROM review_reports WHERE recipient_scope = 'operator' AND state = 'open' "
        "ORDER BY rowid DESC"
    ).fetchall()
    about = [
        (row, scope_id)
        for row in rows
        for scope_id in [_operator_scope(r, json.loads(row["item_ids_json"] or "[]"))]
        if scope_id is not None
    ]
    if not about:
        return
    seen = {mark for who, mark in dismissed_fingerprints(r.store, r.texts) if who == "operator"}
    for row, scope_id in about:
        mark = report_fingerprint(row, r.texts)
        if mark in seen:  # dismissed before, or listed already from a newer pass
            continue
        seen.add(mark)
        mine = next(
            i for i in json.loads(row["item_ids_json"]) if r.texts.operator_scope(i) is not None
        )
        rule = canonical(r.texts.of([mine])[mine])
        yield _item(
            "review_report",
            WAITING,
            scope_id,
            r.texts.of(json.loads(row["item_ids_json"])),
            what=f'The review pass has a question about your directive in {scope_id}, "{rule}": '
            f"{_quote(row['reason'] or row['kind'])}",
            why="Only you can change or retire a directive you set.",
            actions=[
                _action("Read your directives there", "operator", "show", scope_id),
                _action(
                    "Retire it",
                    "operator",
                    "retire-item",
                    scope_id,
                    mine,
                    run="retire_item",
                    needs=("reason",),
                    scope_id=scope_id,
                    id=mine,
                    report=row["id"],
                ),
                _action(
                    "Dismiss it",
                    "review-pass",
                    "reports",
                    "dismiss",
                    row["id"],
                    "--reason",
                    "TEXT",
                    run="dismiss_report",
                    needs=("reason",),
                    id=row["id"],
                ),
            ],
            created_at=row["created_at"],
            mark=mark,
        )


def _operator_scope(r: _Reader, item_ids: Iterable[str]) -> str | None:
    return next((s for s in map(r.texts.operator_scope, item_ids) if s is not None), None)


def _candidate_why(candidate: Any) -> str:
    why = _CANDIDATE_WHY.get(candidate.ground, "Strata found a reason to ask.")
    note = (candidate.note or "").strip()
    if note:
        why += f" {note}"
    if present_candidate(candidate)["display"] != candidate.note:  # age and disuse
        why += f" This {PROMPT_ONLY}."
    return why


def _operator_candidate(r: _Reader) -> Iterator[dict[str, Any]]:
    for candidate in forgetting.operator_candidates(r.store):
        directive_id, scope_id = candidate.directive_id, candidate.scope_id
        if r.texts.operator_scope(directive_id) is None:  # the directive no longer exists
            continue
        text = r.texts.of([directive_id])[directive_id]
        yield _item(
            "operator_candidate",
            WAITING,
            scope_id,
            {candidate.id: text, directive_id: text},
            what=f"Your directive in {scope_id} may no longer be needed: {_quote(text)}",
            why=_candidate_why(candidate),
            actions=[
                _action(
                    "Retire it", "operator", "retire-item", scope_id, directive_id,
                    run="retire_item", needs=("reason",),
                    scope_id=scope_id, id=directive_id,
                ),
                _action(
                    "Keep it, and ask again later",
                    "operator", "dismiss-candidate", candidate.id,
                    "--reason", "TEXT", "--days", str(DISMISS_DAYS_DEFAULT),
                    run="snooze_candidate", needs=("reason", "days"), id=candidate.id,
                ) | {"days": DISMISS_DAYS_DEFAULT},
            ],
            created_at=candidate.opened_at,
        )  # fmt: skip


def _fleet_change(r: _Reader) -> Iterator[dict[str, Any]]:
    for change in list_approvable(r.fleet, r.store, Actor(None)):
        if change.proposer_position == "operator":
            continue
        payload = json.dumps(change.payload, sort_keys=True)
        details = ", ".join(f"{key} {value}" for key, value in sorted(change.payload.items()))
        yield _item(
            "fleet_change",
            WAITING,
            change.owner_scope_id,
            {change.id: f"{change.change_type} {payload}"},
            what=f"A session in {change.proposer_position} proposed a change to the fleet: "
            f"{change.change_type.replace('_', ' ')}, {_quote(details)}",
            why="It changes which scopes read each other's memory, and it waits for "
            f"{owner_label(change.owner_scope_id)} to decide."
            + "".join(
                f" Warning: {flag}."
                for flag in flag_phrases(
                    widens=change.widens_proposer_reach, binds=change.changes_proposer_binding
                )
            ),
            actions=[
                _action("Apply it", "fleet", "apply", change.id, run="fleet_apply", id=change.id),
                _action(
                    "Reject it",
                    "fleet",
                    "reject",
                    change.id,
                    run="fleet_reject",
                    needs=("reason",),
                    id=change.id,
                ),
            ],
            created_at=change.created_at,
        )


def _left_the_operator_layer(r: _Reader, item_id: str) -> tuple[str | None, str, str]:
    """``(scope, words, how)`` for an operator directive that is no longer in force."""
    acts = r.store.list_operator_acts()
    made = next((a for a in acts if a.id == item_id), None)
    ended = next((a for a in acts if item_id in (a.retires, a.supersedes)), None)
    how = "replaced" if ended is not None and ended.act == "supersede" else "retired"
    if made is None:
        return None, "", how
    return made.target_scope_id, made.content or "", how


def _lost_rule(r: _Reader) -> Iterator[dict[str, Any]]:
    """One line for each scope with rules the review pass found in no summary. A rule that is
    back, was retired, or has its own entry as a missing directive is not counted."""
    dismissed = dismissed_fingerprints(r.store, r.texts)
    listed = {(gone.scope_id, gone.directive_id) for gone in r.missing}
    for scope_id in r.scope_ids:
        reports = [
            report
            for report in open_review_reports(r.store, scope_id, r.texts)
            if report["kind"] == "lost_rule"
            and ("operator", report["fingerprint"]) not in dismissed
            and (scope_id, report["fingerprint"]) not in dismissed
        ]
        if not reports:
            continue
        summary = r.summaries.read(scope_id)
        held = {d.id for d in summary.directives} if summary is not None else set()
        rules: dict[str, list[str]] = {}  # fingerprint -> the ids this line covers
        elsewhere = False
        for report in reports:
            for item_id in report["item_ids"]:
                if item_id in held or r.store.retirement_for_directive(item_id, scope_id=scope_id):
                    continue
                if (scope_id, item_id) in listed:
                    elsewhere = True
                    continue
                ids = rules.setdefault(report["fingerprint"], [])
                if item_id not in ids:
                    ids.append(item_id)
        if not rules:
            continue
        one = len(rules) == 1
        more = " more" if elsewhere else ""
        aside = " (not counted under 'missing directives')" if elsewhere else ""
        ids = sorted(i for group in rules.values() for i in group)
        yield _item(
            "lost_rule",
            WAITING,
            scope_id,
            r.texts.of(ids),
            what=f"{scope_id}: {len(rules)}{more} {'rule was' if one else 'rules were'} accepted "
            f"but {'is' if one else 'are'} in no summary and {'was' if one else 'were'} never "
            f"retired{aside}. Please look.",
            why="The review pass found this. Nothing was changed.",
            actions=[
                _action(
                    "Seen",
                    "operator", "attention", "settle", ids[0], "--reason", "Seen",
                    run="seen", id=ids[0],
                )
            ],
            created_at=max((report["created_at"] for report in reports), key=_utc),
        )  # fmt: skip


def _operator_report(r: _Reader) -> Iterator[dict[str, Any]]:
    """An agent's report about one of the operator's directives that has not been seen."""
    for evidence in r.store.list_operator_evidence(unseen_only=True):
        mine = evidence.operator_item_id
        scope_id = r.texts.operator_scope(mine)
        rule = r.texts.of([mine])[mine] or ""
        gone, why = "", "Only you can change or retire a directive you set."
        if scope_id is None:  # no longer in force: the record still has its words
            scope_id, rule, how = _left_the_operator_layer(r, mine)
            gone, why = f", which is already {how}", f"There is nothing to change: it is {how}."
        named = f' "{canonical(rule)}"' if rule else ""
        yield _item(
            "operator_report",
            WAITING,
            scope_id,
            {evidence.id: evidence.content, mine: rule},
            what=f"A session in {evidence.reporter_scope_id} reports on your directive{named}"
            f"{gone}: {_quote(evidence.content)}",
            why=why,
            actions=[
                _action(
                    "Mark it seen",
                    "operator",
                    "evidence",
                    "seen",
                    evidence.id,
                    run="mark_seen",
                    id=evidence.id,
                )
            ],
            created_at=evidence.created_at,
        )


_NOTICE_WHAT = {
    "directive_retired": "was retired",
    "directive_superseded": "was replaced",
    "directive_restored": "is back in force",
}


def _undelivered_notice(r: _Reader) -> Iterator[dict[str, Any]]:
    for event in notices.undelivered(r.store, r.scope_ids, config_path=r.config_path, now=r.now):
        text = event.before or event.after or ""
        yield _item(
            "undelivered_notice",
            WAITING,
            event.scope_id,
            {event.id: text, event.item_id: text},
            what=f"No session in {event.scope_id} has read that a directive "
            f"{_NOTICE_WHAT[event.kind]}: {_quote(text)}",
            why="Work in that scope may still go by the old rule.",
            actions=[
                _action(
                    "Judge the scope's pending changes now",
                    "refresh",
                    event.scope_id,
                    run="refresh",
                    spends=True,
                    scope_id=event.scope_id,
                ),
                _history(event.item_id),
                _settle(event.id),
            ],
            created_at=event.created_at,
        )


def _decline_run(r: _Reader) -> Iterator[dict[str, Any]]:
    hours = r.setting(memory_settings.DECLINE_RUN_HOURS)
    enough = r.setting(memory_settings.DECLINE_RUN_COUNT)
    since = (r.now - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    rows = r.store._conn.execute(  # noqa: SLF001
        "SELECT c.id, c.scope_id, c.content, c.subject, c.contributor_session_id AS session_id, "
        "j.created_at FROM judgments j JOIN contributions c ON c.id = j.contribution_id "
        "WHERE j.decision = 'decline' AND datetime(j.created_at) >= ? "
        "AND datetime(j.created_at) <= ? ORDER BY datetime(j.created_at) DESC, j.rowid DESC",
        (since, r.now.strftime("%Y-%m-%d %H:%M:%S")),
    ).fetchall()
    sessions: dict[str, list[Any]] = {}
    for row in rows:
        if row["session_id"] in (forgetting.ENGINE_ACTOR, "operator") or is_engine_note(
            row["subject"]
        ):
            continue
        sessions.setdefault(row["session_id"], []).append(row)
    for session_id, declined in sessions.items():
        if len(declined) < enough:
            continue
        newest = declined[0]
        yield _item(
            "decline_run",
            WAITING,
            newest["scope_id"],
            {row["id"]: row["content"] for row in declined},
            what=f"The judge declined {len(declined)} notes from one session within {hours} "
            f"hours, the last one {_quote(newest['content'])}",
            why="The session may be working from a wrong idea of what belongs in this scope.",
            actions=[
                _action("Read the last note and the reason", "contribution", newest["id"]),
                _settle(newest["id"]),
            ],
            created_at=newest["created_at"],
            # the newest decline alone: older ones leave the window, which is nothing new
            mark=fingerprint("decline_run", {newest["id"]: newest["content"]}),
            session_id=session_id,
        )


def _unsourced_scope(r: _Reader) -> Iterator[dict[str, Any]]:
    """#282: a flagged line, while it still stands as it was flagged."""
    if not r.setting(memory_settings.SUMMARY_SCOPE_CHECK):
        return
    scope_ids, seen = r.scope_ids, set()
    for flag in r.store.list_summary_scope_flags():
        scope_id, line_id = flag["scope_id"], flag["line_id"]
        if (scope_id, line_id) in seen or scope_id not in scope_ids:
            continue
        seen.add((scope_id, line_id))
        line = next(
            (x for x in r.store.current_context_lines(scope_id) if x.line_id == line_id), None
        )
        if line is None or line.text != flag["line_text"]:
            continue
        yield _item(
            FLAG_KIND,
            WAITING,
            scope_id,
            {line_id: line.text},
            what=f"A line in {scope_id}'s memory names {', '.join(flag['scope_ids'])}, which no "
            f"note it rests on accounts for: {_quote(line.text)}",
            why="The summary step may have added it, so sessions may read a wrong attribution.",
            actions=[
                _action("Read a note it rests on", "contribution", line.rests_on[0]),
                _settle(line_id),
            ],
            created_at=flag["flagged_at"],
        )


_KINDS: tuple[Callable[[_Reader], Iterable[dict[str, Any]]], ...] = (
    _fleet_file,
    _directive_missing,
    _text_differs,
    _not_stored,
    _judge_failed,
    _alert,
    _held,
    _correction_withdrawal,
    _review_report,
    _lost_rule,
    _operator_report,
    _operator_candidate,
    _fleet_change,
    _undelivered_notice,
    _decline_run,
    _unsourced_scope,
)


# -- the list -------------------------------------------------------------------------------------


def _reader(
    record_store: RecordStore,
    summary_store: SummaryStore,
    fleet: FleetConfig,
    config_path: Path | None,
    now: datetime | None,
    fleet_fault: FleetFileFault | None = None,
) -> _Reader:
    texts = ItemTexts(record_store=record_store, summary_store=summary_store, fleet=fleet)
    now = now or datetime.now(tz=UTC)
    return _Reader(record_store, summary_store, fleet, config_path, now, texts, fleet_fault)


def attention_items(
    record_store: RecordStore,
    summary_store: SummaryStore,
    fleet: FleetConfig,
    *,
    config_path: Path | None,
    now: datetime | None = None,
    fleet_fault: FleetFileFault | None = None,
) -> list[dict[str, Any]]:
    """Everything that needs the operator, faults first, then newest first.

    Each item is ``{kind, group, scope_id, ids, what, why, actions, created_at, fingerprint}``;
    ``scope_id`` is ``None`` for an item about the whole fleet. ``text_differs`` and
    ``not_stored`` also carry ``sent_text`` and ``stored_text``, and ``decline_run`` its
    ``session_id``. *fleet_fault* is why the fleet file did not load, when *fleet* is an earlier
    version of it.

    An entry the operator marked as handled is left out while its fingerprint stays the same,
    unless it arose again since (a directive restored and then lost a second time).

    ``text_differs`` compares each current directive with the note it came from, whitespace
    aside. It leaves out:

    - operator directives, which have no note: the operator layer (``op_`` items), and a scope's
      directive the operator replaced in person;
    - a directive whose note is not on record, which has nothing to compare with;
    - a directive the judge was allowed to write in its own words: from another scope's note, or
      judged before 1.24. :func:`judge_worded` lists these. When the record says that the
      sender's own words were to be stored, or does not say how the directive was stored, it
      is listed here.

    No label or prefix is stripped from a directive when it is stored, so there is no exclusion
    for one."""
    reader = _reader(record_store, summary_store, fleet, config_path, now, fleet_fault)
    settled = settlements.latest(record_store)
    seen: dict[str, set[str]] = {}  # scope -> the rules of its newest "Seen"
    for row in settlements.rows(record_store):
        if row["kind"] == "lost_rule":
            seen.setdefault(row["scope_id"], set(row["ids"]))

    def open_still(item: dict[str, Any]) -> bool:
        if item["kind"] == "lost_rule":  # back only for a rule that was not in it
            return not set(item["ids"]) <= seen.get(item["scope_id"], set())
        if item["kind"] not in SETTLED_BY_HAND:
            return True
        return item["created_at"] > settled.get(item["fingerprint"], "")

    items = [item for kind in _KINDS for item in kind(reader) if open_still(item)]
    items.sort(key=lambda item: item["created_at"], reverse=True)
    items.sort(key=lambda item: item["group"] != FAULT)
    return items


def judge_worded(
    record_store: RecordStore,
    summary_store: SummaryStore,
    fleet: FleetConfig,
) -> list[dict[str, str]]:
    """``{scope_id, id}`` of every current directive that is in the judge's words on purpose. Not
    a fault, and nothing to act on."""
    reader = _reader(record_store, summary_store, fleet, None, None)
    return [
        {"scope_id": row.scope_id, "id": row.directive.id}
        for row in _reworded(reader)
        if row.on_purpose
    ]


class UnknownScope(ValueError):  # noqa: N818
    """The scope asked for is not in the fleet."""


def attention_report(
    record_store: RecordStore,
    summary_store: SummaryStore,
    fleet: FleetConfig,
    *,
    config_path: Path | None,
    scope_id: str | None = None,
    now: datetime | None = None,
    fleet_fault: FleetFileFault | None = None,
) -> dict[str, Any]:
    """What ``strata attention --json`` prints and ``GET /attention`` returns: ``{count, items,
    judge_worded}``. With *scope_id*, only what is about that scope.

    Raises:
        UnknownScope: *scope_id* is not in the fleet."""
    if scope_id is not None and fleet.get_scope(scope_id) is None:
        raise UnknownScope(scope_id)

    def wanted(row: dict[str, Any]) -> bool:
        return scope_id is None or row["scope_id"] == scope_id

    items = attention_items(
        record_store,
        summary_store,
        fleet,
        config_path=config_path,
        now=now,
        fleet_fault=fleet_fault,
    )
    items = [item for item in items if wanted(item)]
    worded = [row for row in judge_worded(record_store, summary_store, fleet) if wanted(row)]
    return {"count": len(items), "items": items, "judge_worded": worded}


def fleet_file_report(fault: FleetFileFault) -> dict[str, Any]:
    """:func:`attention_report` where there is no earlier version of the fleet to go by, as on the
    command line: the fault and nothing else."""
    why = "No command can read the fleet, so anything else that needs you isn't listed here."
    return {"count": 1, "items": [_fleet_file_item(fault, why)], "judge_worded": []}


class NothingToSettle(KeyError):  # noqa: N818
    """No entry on the list has the id."""

    def __str__(self) -> str:
        return str(self.args[0])


class HasItsOwnCommand(ValueError):  # noqa: N818
    """The entry is settled by another command, which the message names."""


def settle(
    item_id: str,
    *,
    reason: str,
    record_store: RecordStore,
    summary_store: SummaryStore,
    fleet: FleetConfig,
    config_path: Path | None,
    settled_by: str = "operator",
    now: datetime | None = None,
    fleet_fault: FleetFileFault | None = None,
) -> dict[str, Any]:
    """Mark the entry *item_id* as handled, and return the settlement as
    :func:`settled_report` lists it. *item_id* is the entry's first id.

    Memory stays as it is. A correction withdrawal is also acknowledged, which is what the
    Console's "keep withdrawn" does.

    Raises:
        ValueError: *reason* is empty.
        NothingToSettle: no entry on the list has that id.
        HasItsOwnCommand: the entry is of a kind another command settles."""
    if not reason.strip():
        raise ValueError("Marking an entry as handled needs a reason.")
    items = attention_items(
        record_store,
        summary_store,
        fleet,
        config_path=config_path,
        now=now,
        fleet_fault=fleet_fault,
    )
    found = sorted(
        (item for item in items if item["ids"][0] == item_id),
        key=lambda item: item["kind"] not in SETTLED_BY_HAND,
    )
    if not found:
        raise NothingToSettle(f"Nothing on the list has the id {item_id!r}.")
    item = found[0]
    if item["kind"] not in SETTLED_BY_HAND:
        commands = "\n".join(f"  {act['label']}: {act['cli']}" for act in item["actions"])
        raise HasItsOwnCommand(f"{item_id} is settled by its own command:\n{commands}")
    if item["kind"] == "correction_withdrawal":
        publication.acknowledge_correction_withdrawal(
            item["scope_id"], item_id, record_store=record_store
        )
    settlement_id = settlements.add(
        record_store, item, reason=reason.strip(), settled_by=settled_by
    )
    return next(row for row in settlements.rows(record_store) if row["id"] == settlement_id)


def settled_report(
    record_store: RecordStore, fleet: FleetConfig, *, scope_id: str | None = None
) -> dict[str, Any]:
    """What ``strata attention --settled --json`` prints and ``GET /attention?settled=true``
    returns: ``{count, settled}``, newest first.

    Raises:
        UnknownScope: *scope_id* is not in the fleet."""
    if scope_id is not None and fleet.get_scope(scope_id) is None:
        raise UnknownScope(scope_id)
    rows = settlements.rows(record_store, scope_id=scope_id)
    return {"count": len(rows), "settled": rows}


def format_settled(report: dict[str, Any]) -> str:
    """The settled entries as text."""
    if not report["settled"]:
        return "Nothing was marked as handled."
    lines = [f"Marked as handled: {report['count']}"]
    for row in report["settled"]:
        lines += [
            "",
            f"  {row['what']}",
            f"    {row['settled_at']}, {row['settled_by']}: {canonical(row['reason'])}",
        ]
    return "\n".join(lines)


def format_attention(report: dict[str, Any]) -> str:
    """The report as text."""
    lines = [f"Needs you: {report['count']}" if report["count"] else "Nothing needs you."]
    for group, title in ((FAULT, "Faults"), (WAITING, "Waiting for your decision")):
        items = [item for item in report["items"] if item["group"] == group]
        if not items:
            continue
        lines += ["", f"{title}:"]
        for item in items:
            lines += ["", f"  {item['what']}", f"    {item['why']}"]
            lines += [f"    {act['label']}: {act['cli']}" for act in item["actions"]]
    worded = len(report["judge_worded"])
    if worded:
        subject = "1 older directive is" if worded == 1 else f"{worded} older directives are"
        lines += ["", f"{subject} in the judge's words, not the sender's."]
    return "\n".join(lines)
