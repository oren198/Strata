# 20. Memory consistency: only authority removes a rule; the judge and the review pass flag

**Status:** Accepted (2026-12-17: the operator's decisions, after review by the philosopher and the architect). Nothing is built yet. The open items at the end are still the operator's to decide.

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

A directive is removed, retired or replaced only by an explicit act of the scope that holds it, or by the operator. Explicit means a request that names the directive: a retire act (`strata_retire`, `strata operator retire`), or a contribution that names the directive it supersedes (`supersedes=<id>`). Being bound to the scope is not enough. Every contribution to a scope's own memory comes from a bound session, so a status note that happens to come back with a retire op is not an act of authority:
- **the scope's act** means a session bound to that scope (any session, not the one that wrote it);
- **the operator** is the person who defined the fleet.

The act carries a reason, and the record keeps it.

- **The judge never removes a directive.** It may flag it, or propose its retirement.
- **This covers all three places named above:**
  - the budget re-ask may not retire;
  - the refresh on an input change flags an undercut directive and leaves it binding;
  - a retire or supersede op the judge returns is applied only when the scope's authority asked for that removal explicitly, as above. Any other such op becomes a flag or a proposal (D2, D8).
- **"Newer wins" is precedence between context items, not between directives** (Concept 5). A newer directive replaces an older one only when it names the one it replaces, or when a bound session confirms the replacement.
- **A parent never deletes a child's rule.** The parent's directive outranks it at read time, and retiring the child's rule stays the child's act or the operator's.

### D2. Pending items are dealt with before real work

When a removal or another decision waits for a scope's authority, it is shown to the next session bound to that scope. That session deals with it before it starts real work.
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

**Cost.** The pass has no spending cap, by the operator's decision. See Open item 6.

### D4. Directives sit outside the word budget; size raises an alert, never a trim

- **The budget.** The summary's word budget (500 by default) bounds context only. Space pressure may condense context, but never a directive.
- **The alert.** When a scope's own directives grow large, the operator gets an alert.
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
- each item keeps its source.

We revisit this only if real drift in context shows up.

### D7. Self-expiring rules

When a directive's text bounds itself in time or by a condition, the judge may tag an expiry on it. The tag never changes the directive's text.

The review pass flags directives whose expiry has passed, and the scope or the operator retires them. See Open item 1 for date-bounded directives, which lapse mechanically today.

### D8. One automation level, built on ADR 0018

One fleet-wide level governs every retirement of a rule or a note, whatever proposed it (the judge, the review pass or an expiry):

| Level | What happens |
|---|---|
| **Auto** | The deciding authority acts, and the operator gets a digest. "Auto" skips only the operator's approval; it never skips the act of the scope's own authority (D1). |
| **Supervised** | Retiring a context note runs on its own. Directive changes wait for the operator. |
| **Manual** | The operator approves every retirement. |

Three rules hold at every level:
- **Stricter only.** A scope may be set stricter than the fleet's level, never looser. ADR 0018's per-scope `human_review` stays valid as the scope's setting.
- **Operator memory.** Nothing automatic changes operator memory.
- **The record.** Every decision is recorded with its reason.

### D9. Retirement is soft, and restore is checked

**A retirement removes an item from working memory and nothing more:**
- the record keeps it, with its reason;
- the retirement is announced to the scopes it reached (ADR 0014 D3 already sends `directive_retired` down the chain).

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

## Consequences

- **Rules survive.** A directive can no longer disappear because a model judged it surplus, and every removal has an author and a reason.
- **Behaviour change for upgraded users.** A refresh that today retires an undercut rule will leave it binding and flagged. This needs the operator's yes under the compatibility rule (op_fec8fe38b9659c43). The operator's D1 makes that call. It ships with a CHANGELOG note.
- **Context gets the whole budget.** On upgrade a scope's context may grow to fill it. Nothing breaks.
- **Unbounded rules.** Directives can grow without bound. The safeguard is D4's alert, followed by the authority's own retirements.
- **The default level.** It must match today's behaviour, so an upgraded fleet behaves the same until someone changes it (see Open item 2).

## Open (the operator's to decide)

1. **Date-bounded directives** (1.20) lapse mechanically today, because the author set the date in advance. D7 would make them wait for the authority, which changes what upgraded users see. The philosopher's reading: a date lapse is the issuer's own act made in advance, so it may keep running mechanically if recorded and shown. Recommendation: keep authority-set dates mechanical, and apply D7 to expiries that the judge tagged.
2. **The fleet's default automation level.** Recommended: Auto, with ADR 0018 at 0, equal to today.
3. **A size warning for inherited rules.** An agent also receives every ancestor's directives. Should there be a warning on that total, as well as D4's per-scope alert?
4. **Receipts.** Should retirement notices have per-agent receipts, or is per scope enough? Reads are recorded per scope today.
5. **The judge's operator attributions.** The judge writes "per operator directive <id>" into context when material seems to echo an operator directive, and it over-matches. Proposed mechanical fix: keep an attribution only if the contribution or the prior context already states it. This isn't in the operator's concept, but it is the cause of a false source seen in a live fleet.
6. **Cost and the mission.** The operator directive on bounded economics says every unbounded cost is hard-metered. D3 has no cap. At minimum, the pass's spend should be measured and shown in the digest, and how often it runs should be a setting.
7. **Philosophy wording.** Concept 3's "ratifying what rises from below" can be read as the judge making directives. The philosopher proposes: the judge admits and surfaces, and bound sessions ratify.
8. **Condensing and sources.** D6 should state that condensing context must never drop an item's source while keeping its claim.
9. **What "retiring a context note" means in D8.** No act retires a context note today: context changes only through the judge's rewrite (D6), and published items through withdrawal. Supervised and Manual differ only on that object, so it must be named: a published item's withdrawal, or a context item once context items have ids.
10. **D8 and ADR 0018.** ADR 0018 level 1 holds every directive-changing op, additions included, while D8 governs retirements only. Presumed: a scope at level 1 keeps holding additions, which is stricter than Supervised and so allowed.
11. **Who set an expiry (D7).** Today only the contributor sets an end condition. A judge-set expiry tag is a new write by the judge onto a directive's metadata; it leaves the text alone (D10) and must be recorded as the judge's, as `set_by` records the contributor today.
12. **D2's order.** The engine can show pending items first, at session start and in the perspective, but it can't enforce that a session deals with them before other work. The spec should say "shown first" and measure whether sessions act on them.
