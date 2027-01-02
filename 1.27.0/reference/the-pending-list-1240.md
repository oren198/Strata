# The pending list (1.24.0)

A scope's perspective starts with ONE `pending` list, every session, until each item is handled.
It is absent when nothing is pending, so a quiet scope's perspective is unchanged. Each item has
`id`, `kind`, `since`, `about`, `reason` (verbatim) and `how_to_handle`. Kinds, in list order:
`declined` and `not_stored` (a contribution of this scope that a judge declined, or admitted
without storing anything; written whichever scope judged it, newest first), `retire_proposal`
(a judge's proposal to retire one of your directives; the directive carries a `flagged` entry and
still binds), `suggested_wording`, and `held_review` (waiting for the operator, read-only).
`count`, `shown`, `more` say how much was cut by `pending_shown_max`.

- `strata_contribute(..., answers_pending=<item id>)` (optional): the item becomes `resubmitted`
  when the new contribution is recorded, and `acted` if that contribution is then admitted. A
  decline leaves it `resubmitted` and files its own new item.
- **A note that was never judged (1.26)** is not in the `pending` list, but its id works here too:
  `strata_dismiss_pending(<contribution id>, reason)` from a session of the note's scope, or
  `strata operator dismiss-note <contribution id> --reason <why>` as the operator. The note stays
  in the record with your reason, shows as dismissed, is not judged (`strata_rejudge` refuses it),
  and no longer counts as waiting.
- `strata_dismiss_pending(item_id, reason)`: `reason` is required; only a session bound to the
  item's scope may dismiss a `declined`, `not_stored` or `suggested_wording` item. Retirement
  proposals are handled with `strata_dismiss_candidate` / `strata_retire`.
- Escalation: an item open after `pending_escalate_sessions` distinct sessions were shown it, or
  `pending_escalate_days` days, whichever comes first, is escalated and recorded. It stays in the
  scope's list. `strata operator pending [--scope ID] [--json]` lists the escalated items.
- `strata stats memory` has a pending section: open count by kind, median open age, escalated.
- Declines from before 1.24.0 are not listed.

The summary budget (`summary_max_words`) counts a scope's context only: directives are never trimmed
to fit it. A scope's own directives are watched by the two size levels above instead. The alerts
never trim, refuse or re-ask; until the digest ships, they are visible only in `strata stats memory`
(per-kind metric totals over `--since DAYS`, the open size alerts, `--scope`, `--json`).

[Judge models](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#judge-models) and [Environment variables](https://oren198.github.io/Strata/1.27.0/reference/configuration.md#environment-variables) are under
[Configuration](https://oren198.github.io/Strata/1.27.0/reference/configuration.md).
