# 21. The judge answers, the engine writes: the verdict/condense split

**Status:** Accepted (2026-12-20: the operator decided D4 and D5, then D6 = split on conflict). Nothing is built yet.
**Supersedes:** ADR 0011 D1 for the CONTEXT section (directives already change only through named ops).
**Related:** ADR 0011 D1/D3 (named ops, batch judgment), ADR 0014 (refresh), ADR 0020 D1/D7 (authority, expiries), 1.24 slice 2c (condense-first), ADR 0020 D14 (citing operator directives), #242/#262 (false declines against inherited/operator rules).

## Context
In 1.24.0 a verdict that admits context still returns the WHOLE rewritten context. Three live failures come from that one fact:
- **Lost text:** the judge drops or paraphrases lines it was not asked to touch. 1.24 added guards (context-loss hold, condense-first, notice restore), but those guards detect loss after the fact. They don't prevent it.
- **Lost rules with no trace:** in a live fleet, directives left a scope's summary over several months with no drop row (the 1.24 review pass's first run found them as lost_rule findings).
- **Truncation:** a full rewrite of a scope near its 2000-word budget runs into the judge's output cap. In a live fleet, six contributions to one scope were cut off twice at 8192 output tokens on 2026-12-20.

Separately, the judge decides by spotting words in places where the engine should be applying a rule:
- D14: "does this restate an operator directive?" (the 1i/1j/1d backstops);
- the inherited-rule relation check: "contrary to" declines of a note that FOLLOWED the rule (#262), closed word lists 1e/1h, #242 markers.

## Decisions

### D1. A verdict carries the decision and the change, never the rewritten context
The verdict tool returns `decision`, `reasoning`, the directive ops (as today), and `context_ops`, a list of the following ops:
- `add {text, rests_on: [note ids]}`
- `replace {line_id, text, rests_on}`
- `remove {line_id, reason}`
The engine applies the ops to the stored lines. A line no op names is never touched, byte for byte. An op naming an unknown line id gets one corrective re-ask; after that it is dropped and noted (the ADR 0011 D1 drop-not-strand rule).

### D2. Context is stored as lines with ids (migration)
- The context becomes `{line_id, text, rests_on}` rows. The rendered summary string is derived from them.
- The upgrade splits today's context by line and seeds `rests_on` from the stored lineage, or "unknown" where there is none. Old readers keep getting the same rendered text, so no flow breaks.

### D3. Condensing is the only rewrite
The 1.24 condense call (slice 2c) becomes the ONLY place context text is rewritten. It runs when the context is over budget, and it returns line-level ops under the same D1 rules:
- every removed line gets a drop row, which exists today;
- every removed DIRECTIVE gets a drop row too, which is new: it closes the 1.24 "lost rules leave no trace" limit.

### D4. The judge answers questions; the engine applies the rule (D14 split + replacement, decided by the operator 2026-12-20)
- `restates_operator`: an enum of rendered operator ids, or none. Engine rule: a cited restatement is admitted; an uncited restatement is declined with the instruction to cite. This replaces the 1.24 1i/1j/1d backstops where it covers them.
- `replaces`: an enum of the rendered directive ids the note contradicts or replaces. Engine rule: a named replacement goes through the authority gate (ADR 0020 D1); an unnamed one gets a re-ask to name it (the a6-005 case).

### D5. The relation classifier (decided by the operator 2026-12-20)
- For a note against each inherited or operator rule it touches, the judge answers:
  - `relation`: follows | unrelated | tightens | loosens | carves_exception;
  - `names_specific_occurrence`: yes/no, with the occurrence quoted.
- Engine rules:
  - follows, unrelated or tightens: admit (subject to the other gates);
  - loosens or carves_exception without the authority: decline, or propose to the authority;
  - a departure or consequence report needs a named occurrence.
- Amendment (decided by the operator 2026-12-22): a sixth relation value, `departed`.
  - `departed`: the note reports a specific past occasion on which the rule was not followed, and names that occasion (what happened, and when or where). It is admitted as context only, never as a directive. The rule stands unchanged, and the report counts as evidence for the authority that issued the rule, which may revise it.
  - Without a named occasion the note is declined as a generalisation. This is a declared property of the system, not something the philosophy derives: a vague departure report reads as standing permission.
  - A note that says the rule may be set aside on a future occasion, or on a class of occasions, is not a departure report. It proposes an exception, which is judged on its own relation and can be made only by the rule's own authority.
  - A departure report carries no authority, and no number of them becomes an exception unless that authority acts.
  - Word-list hits while the judge answers `follows` or `unrelated` (decided by the operator 2026-12-22): at the `auto` automation level the note is admitted, with an alert and an operator review item; at `supervised` or `manual` it is held for the operator, with an alert.
- This replaces the 1e/1h closed lists and the #242 word markers, and fixes #262 by design: a note that follows a rule is `follows`, and is admitted.

### D6. Batch conflict: two members of one batch edit the same line (decided 2026-12-20: split on conflict)
In a batch (ADR 0011 D3), member A's ops and member B's ops can both name line L (replace/replace or replace/remove). Detection is mechanical: the same line_id in two members' ops.
- The engine applies every member's conflict-free ops, and the EARLIER member's (contribution order) op on L.
- It then re-judges the LATER member alone (a single judgment) against the updated context, which now shows the earlier member's line. That verdict replaces the later member's batch verdict for its context ops.
- Each member keeps its own recorded verdict, so "every contribution passes judgment" holds, and nothing is silently overwritten.
- Bounded: at most ONE re-judge per member per batch. If the re-judge still names a line that changed under it, its op on that line is dropped and noted (D1 drop-not-strand). It never loops.
- Cost: one extra single judgment per conflict; a batch with no conflict costs nothing extra.
- Rejected alternatives: (a) "the later op overwrites", because the earlier change is silently undone; (b) "re-ask the whole batch", because it costs a full extra call every time and can loop.
- Required test: two batch members edit one line. The earlier edit is applied, the later member is re-judged alone, both verdicts are recorded, and there is at most one re-judge per member.

### D7. Judge-tagged expiries (ADR 0020 D7, judge half; moved from 1.24)
Directive ops take an optional `expires` field (`until=<date>` or `when=<text>`), stored through the `ends:` line with `set_by = "judge:<contribution id>"`. It ships in the same schema change.

## Consequences
- The output size of a verdict no longer grows with the scope. That removes the truncation class on admits; condensing keeps its own cap.
- The verdict tool schema changes. The pins move as class A: test_p3_tool_schema_pins.py (4) and test_same_scope_provenance.py (2).
- There is a new door corpus in the ops schema, plus a differential on decisions and directives against 1.24.1. Every live suite is re-baselined on the current provider.
- **Bars:**
  - a6-005 declined with the replacement re-ask; a7-005 reported only (a known limit again after the unbacked-admit revert, 2026-12-22);
  - incident bars absolute: no uncited operator echo stored, on any rep;
  - a7-003, o3-006, o3-008 and o3-009 admitted 3/3;
  - I6, N03, h2, drift, refinement and cx no worse than 1.24.1.
- **Backward compatibility:** the rendered summary, the perspective shape and every tool signature agents call stay the same. Only the judge-facing tool and the storage change, behind a migration.

## Alternatives considered
- **Keep the full rewrite and strengthen the guards (1.24's path).** Every guard detects loss after the fact; none prevents it, and the truncation class stays.
- **Diff the judge's full rewrite against the old text in the engine.** The judge would still pay the output cost, and a paraphrase reads as a change with no stated reason.
