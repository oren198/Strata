# 20. Memory consistency: only authority removes a rule; the judge and the review pass flag

**Status:** Accepted (2026-12-17: the operator's decisions, after review by the philosopher and the architect; 2026-12-18: the operator decided the twelve open items, D13 to D17). Nothing is built yet.

## Context

In a live fleet, the judge retired 24 directives over August and September 2026. 19 of those retirements happened while it was judging an ordinary status note, and none of them recorded a reason of its own. The count comes from the maintainers' read-only analysis (2026-12-14) of a copy of that fleet's store taken on 2026-10-04: its summary files and record, compared retirement by retirement. The operator recalls no retirement, and nobody noticed for months.

The judge can still remove a directive without anyone with authority asking, in three places on main (1.23.1):

1. **The budget re-ask.** When a summary is over its word budget, the judge is asked to "`retire` directives that no longer earn their words".
2. **The refresh on an input change (ADR 0014).** The prompt tells the judge to supersede or retire the scope's own directives that the change undercuts.
3. **The retire reason.** A retire op's reason (`changed_circumstance`) is advisory, so a bare "remove it" can pass (#209).

Since 1.19.0 a context note without `supersedes` can no longer retire or supersede the scope's own directives, but a directive contribution and a refresh still can.

Much of the rest is already built:
- the explicit retire act, open only to a session bound to the owning scope or to the operator;
- retirement candidates and their dismissal, which only flag;
- end dates and conditions (1.20);
- held directive changes (ADR 0018, level 1);
- directives stored as items with ids, which the judge changes only through named ops (ADR 0011 D1).

## Decisions

### D1. Authority is the scope

A directive is removed, retired or replaced only by an explicit act of the scope that holds it, or by the operator. Explicit means a request that names the directive: a retire act (`strata_retire`, `strata operator retire`), a contribution that names the directive it supersedes (`supersedes=<id>`), or the scope's own contribution confirming that a directive's end condition is met (`fulfils=<id>`, with evidence; owner-only, as in 1.20). Being bound to the scope is not enough. Every contribution to a scope's own memory comes from a bound session, so a status note that happens to come back with a retire op is not an act of authority:
- **the scope's act** means a session bound to that scope (any session, not the one that wrote it);
- **the operator** is the person who defined the fleet.

The act carries a reason, and the record keeps it.

- **The judge never removes a directive.** It may flag it, or propose its retirement.
- **This covers all three places named above:**
  - the budget re-ask may not retire;
  - the refresh on an input change flags an undercut directive and leaves it binding;
  - any op the judge returns that would remove a directive (`retire`, `supersede`, or a `publish` carrying `supersedes`) is applied only when the scope's authority asked for that removal explicitly, as above. Otherwise the removal becomes a flag or a proposal (D2, D8); an addition in the same op still stands.
- **"Newer wins" is precedence between context items, not between directives** (Concept 5). A newer directive replaces an older one only when it names the one it replaces, or when a bound session confirms the replacement.
- **A parent never deletes a child's rule.** The parent's directive outranks it at read time, and retiring the child's rule stays the child's act or the operator's.

### D2. Pending items are shown first

When a removal or another decision waits for a scope's authority, it is shown first to the next session bound to that scope, at session start, and the session is asked to handle it. The engine can show it first but can't enforce the order, so whether sessions act on pending items is measured (D17).
- A held item never acts on its own while it waits.
- The rule it concerns stays binding until the authority acts.

### D3. The review pass ("dreaming") flags and never deletes

A periodic pass audits the store and reports. It never retires, deletes or rewrites anything. Retiring stays with the scope or the operator (D1). It checks:
- **lost rules:** every directive the record admitted is in the current summary, or has a retirement, supersede or lapse row. This check needs no model call;
- **stuck items:** unjudged contributions, held reviews and unprocessed change events. This check needs no model call either;
- **contradictions** (as defined in D5);
- **stale "according to X" attributions;**
- **expired rules** (D7);
- **the size of a scope's rules** (D4).

**Runtime.** The pass holds no scope lock while a model thinks: it reads unlocked, judges, and files proposals through the existing acts, which re-check the version.

**Who gets its reports:**
- the operator gets everything, because the operator reads the whole store;
- a scope gets reports about its own memory, quoting only what its perspective already holds;
- a parent gets a clash only as D5 allows.

**When it runs** (the operator, 2026-12-18). The pass is triggered by a counter, not a clock: it runs after a set number of judgments (a setting), so the engine needs no scheduler and stays standalone. It runs after the judgment that triggers it has completed, never inside it, so no contribution waits for it. It can also be run as a command.

**Defaults** (the operator, 2026-12-18). The pass is off by default in 1.24.0 (`review_pass.enabled = false`), and runs every 100 judgments when enabled (`review_pass.every = 100`). The release notes say so and give the enable command.

**Shipped 2026-12-19 (slice 6).** Off by default (`[review_pass] enabled = false`), `every = 100`, `max_judge_calls = 0` (no limit); switch with `strata review-pass enable [--every N] | disable | status`, which edits only that section of `.strata/config.toml`.

**Cost.** The pass has no spending cap, by the operator's decision. This is a deliberate exception to the mission directive that every unbounded cost is hard-metered: the pass's cost is measured and shown, not capped. Each pass's cost is measured and shown in the operator's digest, and how often the pass runs is a setting.

**Sources.** Unlike the judge (D14), the pass reads across scopes, so its reports may name where a claim came from in another scope. That is a report to the operator or to a scope entitled to it (above), never a source written into any scope's memory.

### D4. Directives sit outside the word budget; size raises an alert, never a trim

- **The budget.** The summary's word budget (500 by default) bounds context only. Space pressure may condense context, but never a directive.
- **The alert.** When a scope's own directives grow large, the operator gets an alert: a warning at 300 words and a second alert at 400 (both settings; the operator, 2026-12-18).
- **The review list.** The review pass may list that scope's oldest rules for review only.
- **No refusal, no trim.** Nothing is ever trimmed, and no write is ever refused, for size.

### D5. Siblings may differ; a clash goes to the parent with what it needs

Sibling scopes may hold different rules. That is what scoping is for, and no reader is bound by both. A difference counts as a conflict only when it concerns a common or shared issue, for example when both apply the same ancestor directive and disagree about what it requires.

**Where a conflict goes:**
- **Parent and child:** the parent's directive outranks the child's. The child's authority narrows or retires its rule.
- **Siblings:** the conflict goes to their closest common parent, with the notes it needs to decide, or to the operator.
- **The parent's role:** it decides how its own directive is read.

**ADR 0013 and the report.** Carrying the needed notes to the parent doesn't break ADR 0013. ADR 0013 keeps a child's context out of its parent to keep the parent's context small, not to keep it secret (see the clarification added to ADR 0013, D1).

The clash report is a report, not a contribution. The parent's memory doesn't absorb the child's notes unless the parent's own authority contributes them.

### D6. Condensing context is not a deletion

The judge keeps condensing context into the budget. That is forgetting (Concept 7), not a retirement:
- the automation level (D8) doesn't govern it;
- it isn't announced;
- condensing never drops an item's source while keeping its claim.

We revisit this only if real drift in context shows up.

### D7. Self-expiring rules

Two kinds of expiry:
- **Set by the rule's author** (the end date of 1.20): it keeps lapsing automatically, because the author decided it in advance. Each lapse is recorded and announced like a retirement (D9).
- **Tagged by the judge**, when a directive's text bounds itself in time or by a condition: the tag never changes the directive's text, and it is recorded as set by the judge, the way `set_by` records the contributor today. The review pass flags directives whose tagged expiry has passed, and the scope or the operator retires them.

### D8. One automation level, built on ADR 0018

One fleet-wide level governs changes to rules (directives) only, whatever proposed them. Context notes are not on the dial (D6). The default is **Auto**.

| Level | What happens |
|---|---|
| **Auto** (default) | Nothing is held for the operator; the system runs on its own, and the operator gets a digest. Auto never skips the act of the scope's own authority (D1): a removal nobody asked for stays a flag or a proposal. |
| **Supervised** | Adding a rule runs on its own. Retiring or replacing a rule waits for the operator. |
| **Manual** | Every rule change waits for the operator, additions included. This is ADR 0018 level 1. |

Three rules hold at every level:
- **Stricter only.** A scope may be set stricter than the fleet's level, never looser. ADR 0018's per-scope `human_review` stays valid as the scope's setting, so a scope at level 1 is Manual even when the fleet is Auto.
- **Operator memory.** Nothing automatic changes operator memory.
- **The record.** Every decision is recorded with its reason.

### D9. Retirement is soft, and restore is checked

**A retirement removes an item from working memory and nothing more:**
- the record keeps it, with its reason;
- the retirement is announced to the scopes it reached (ADR 0014 D3 already sends `directive_retired` down the chain);
- each agent the announcement reaches acknowledges it automatically: when a session's read delivers the notice, the delivery is recorded for that session (the operator, 2026-12-18). This proves delivery, not reading; a separate acknowledge tool is added only if the metric shows a need. Today reads are recorded per scope only, so per-agent acknowledgements are new. Like D2, the engine can ask but can't enforce: acknowledgements are measured (D16), and a missing one blocks nothing, so older harnesses and sessions that never acknowledge keep working (op_fec8fe38b9659c43).

**A retired directive can be restored, as an act of its authority.**
- Today's `strata_restore` restores only published items that a correction sweep withdrew (a deliberate `strata_withdraw` is re-published, not restored), so restoring a directive is new.
- A restored or re-added directive runs the same checks as adding a new one, including the conflict check against inherited rules.
- Re-adding a retired directive is allowed. It isn't a duplicate.

### D10. Directives are stored verbatim; the judge changes one only when authority asks

- **Verbatim storage.** Directives stay items with ids, stored byte for byte (ADR 0011 D1).
- **Rewording.** The judge rewords a directive (`publish` in its own words) only when that scope's authority asked for it. Otherwise it leaves the text alone or shows its rewording to the authority.

### D11. A decline never drops silently

A declined contribution goes to the contributing scope, where its next session sees it (D2), or to the operator in the digest. The same holds for a contribution the record shows as accepted while nothing was stored.

### D12. Build on what exists

The work builds on the 1.23 retire act, retirement candidates, end dates and conditions, ADR 0018's review holds, and ADR 0014's change notices. It adds no new memory kind and no new concept to the theory.

### D13. The judge's charter (Concept 3 wording)

Agreed with the philosopher, with the operator's additions:

> "The judge manages the scope's memory. It creates, rewords or retires a rule only on the explicit request of a session bound to that scope or of the operator, or when the rule's own end date has passed. Every change records who asked for it."

Naming the requester is required. It serves the audit trail, monitoring (D17), and finding contradictions (D3). The lapse of an author-set end date is the engine's mechanical act (D7), recorded as the engine's, not the judge's. This wording will replace Concept 3's "ratifying what rises from below" in `docs/philosophy.md`; the philosopher applied it there in a separate change (2521db0).

### D14. The judge writes a source only if it was given

The judge never invents an attribution ("per operator directive <id>", "according to X"). An attribution stays in context only if the contribution gave it, the prior context already held it (D6 keeps existing sources through condensing), or it names a publication rendered to the judge in that same call (the "according to <scope>" citation ADR 0013 requires). This fixes the false source the judge added to an operator rule, when material only seemed to echo it.

**An uncited operator echo is sent back** (the operator, 2026-12-18, option b). ADR 0008 D3 requires an echo of an operator directive to carry "per operator directive X". When a contribution restates an operator directive without citing it, the judge doesn't add the citation itself: it declines the contribution with "cite the operator directive <id>", and the decline goes back to the writer (D11), who resubmits with the citation. So nothing false is written, and ADR 0008's O3 still holds: no echo is stored unattributed.

The judge still decides what counts as an echo. Over-matching now costs a decline the writer can answer, not a false source in memory. Declines for this reason are counted (D16).

The review pass is different (D3), because it reads across scopes.

### D15. No limit on inherited rules; measure them

An agent receives every ancestor's directives. There is no size limit or warning on that total. Instead, the total an agent inherits is collected as a metric. D4's alert on a scope's own rules stays.

### D16. Features get metrics

Every feature this ADR adds collects metrics, so later decisions rest on data. At least: the total inherited per agent (D15); each review pass's cost and findings (D3); rule changes by requester and by level (D8, D13); pending items shown and how long until they were handled (D2); acknowledgements per retirement (D9); echoes declined for a missing citation (D14).

### D17. Pending items are measured

D2 can't be enforced, so its metric (D16) shows whether sessions handle what they are shown first.

## Consequences

- **Rules survive.** A directive can no longer disappear because a model judged it surplus, and every removal has an author and a reason.
- **Behaviour change for upgraded users.** A refresh that today retires an undercut rule will leave it binding and flagged. This needs the operator's yes under the compatibility rule (op_fec8fe38b9659c43). The operator's D1 makes that call. It ships with a CHANGELOG note.
- **Context gets the whole budget.** On upgrade a scope's context may grow to fill it. Nothing breaks.
- **Unbounded rules.** Directives can grow without bound. The safeguard is D4's alert, followed by the authority's own retirements.
- **The default level is Auto** (D8). Auto keeps today's operator approvals; D1's change applies at every level.
- **New for upgraded users:** per-agent acknowledgements (D9), and uncited operator echoes declined with a request to cite (D14). Both ship with a CHANGELOG note.

## Open

None. The operator decided the twelve open items on 2026-12-18 (D2, D3, D6 to D9, D13 to D17).

## Later, not part of this ADR

Annotations attached to specific content, such as a rule's reasoning or an exception to it (the operator, 2026-12-18).
