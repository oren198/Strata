# Forgetting

A directive stops binding only when someone with authority over it ends it. Being old or unused never ends it.

**No grace period.** When a scope ends one of its directives, the directive leaves every reader's binding layers on that reader's next read.

**Readers are told.** Each reader gets a notice. The notice stays in the reader's perspective until the reader's next refresh has processed it. It also stays in the record.

**One path, two labels.** A directive ends either because it no longer applies or because it was wrong. Both go through the same path, and readers see both as an ordinary input change. Only the label differs: a release (kind `currency`) is labelled *retired*, and a retraction (kind `correction`) is labelled *retracted*.

**End dates and end conditions.** A directive proposal can say when it ends, with `ends`: a date, or a condition that has to be judged. The owner decides whether a judged condition was met. The owning scope's judge confirms it, from a contribution made in that scope that carries `fulfils` with evidence. A session bound to the owning scope can also end the directive at any time with `strata_retire`. The operator can rule on a scope's directive with `strata operator retire`. Everyone else can only suggest: a `fulfils` from another scope opens a candidate for the owner, and another scope's judge cannot end the directive. An operator item belongs to the operator, so only the operator ends it; evidence for it shows up in `strata operator candidates`.

**Candidates.** A directive that is old or unused can show up as a candidate. A candidate only asks the owner whether the directive should end. It never ends anything by itself.

**Tools for a bound session:**

- `strata_retire` ends one of the scope's own directives, and `strata_restore_directive` brings a retired one back.
- `strata_retirement_candidates` lists candidates, and `strata_dismiss_candidate` dismisses one.
- `strata_contribute` carries `ends` on a directive proposal, and `fulfils` with evidence that a judged condition was met.

**Restore and acknowledgements (1.24.0).** `strata_restore_directive(directive_id, reason)` brings a retired directive back under its original id and bytes. Only a session bound to the scope that issued the directive may restore it (the operator does it with `strata operator restore-directive <scope> <directive_id> --reason`, or with "Bring it back…" in the Console); any other session, a parent or a child included, gets `RestoreNotAuthority` and nothing is written. Under supervised or manual automation (or a `human_review` scope) the issuing session's restore WAITS for the operator (1.25): the tool answers `held: true` with a request id (`rs_...`), a `restore_held` metric row records it, and nothing changes until the operator approves (the directive comes back, with a `rule_change` row), rejects (with a reason) or it lapses (the directive is no longer retired), through `strata operator review`, `approve` and `reject` like a held retire; it is on the scope's pending list meanwhile. `RestoreNeedsOperator` is deprecated: still importable, no longer raised. A directive the OPERATOR retired, or whose retire the operator approved (provenance `operator-approved`), can be restored only through the operator's door, at every level (`RestoreNotAuthority`). A directive retired by a scope session, the judge or a date lapse is restored by its own scope at `auto`. The same mechanical checks an addition meets apply, the inherited-conflict check included: a conflict refuses with the reason. An unknown id, a directive that is not retired, or one that was superseded (restore its superseder's target instead) is refused. A restore records the act and sends a `directive_restored` notice to the audience of the retirement. (`strata_restore` and `strata operator restore` are for publications, not directives.) A directive retired before 1.24.0 kept no copy of its text: it is rebuilt from its contribution, or the restore says it cannot be done.

A read that delivers a `directive_retired`, `directive_superseded` or `directive_restored` notice is its acknowledgement (setting `acknowledgements`; no tool, no action by the agent). `strata stats memory` shows notices, deliveries per notice, sessions reached and date lapses per period. A date lapse is announced and acknowledged exactly like a manual retire.

**Declared notices.** A contribution that supersedes something, or the evidence note of a retirement, is a declared notice. A scope the notice reached counts as having received it once ONE of its sessions was delivered it. While a reached scope has had it delivered to no session, a condense that drops the notice is held (`declared notice not yet acknowledged`; the held item is in `strata operator review`), and a verdict that loses it has it written back (appended to the context, or written as the context when the verdict clears it). After every reached scope has it, the drop is allowed. Nothing blocks forever: past `pending_escalate_days` the hold shows as escalated to the operator in `strata operator pending`, the review list and `strata stats memory`. This is worked out whenever those are read, so it needs no retry and no sweep; the operator can approve the drop. An UNDECLARED correction (ordinary context that says something was corrected) is protected only by the marker heuristic (`condense_notice_markers`) and the prompt; 1.25's notes contract makes correction a declared kind.

**Commands for the operator:**

- `strata operator publish` and `strata operator supersede` take `--until` or `--when`. On `supersede`, they work only with an `op_` id; a `c_` id with either flag is refused and nothing is written. `supersede` also takes `--reason TEXT` for either id (1.26; `reason` in the body of `POST /scopes/{id}/directives/{id}/supersede`, which the Console requires). It is optional, and `strata history` shows it for both the old and the new id. When it cannot be written, the replacement stands: the route answers with `reason_kept: false`, and the command says so.
- `strata operator retire-item` ends an operator item.
- `strata operator candidates` lists candidates, and `strata operator dismiss-candidate` dismisses one.
- `strata operator restore-directive <scope> <directive_id> --reason TEXT` brings a retired directive back.
- `strata operator clear-end <scope_id> <id>` removes the end date or end condition from one of a scope's own directives (a `c_` id). The directive stays, and no judge is asked. The scope's record gets a line that names the directive, the end it had and who set it. It exits 1 when the scope is unknown, the directive isn't in that scope, or the directive has no end.
- `strata stats forgetting` counts scope retirements and candidates. It does not count operator items.

**Evidence about operator directives.** When a contribution names an operator directive in `acted_on` and the judge finds the report shows that following it went wrong, the engine raises a row for the operator. The row is not judged and changes nothing by itself. `strata operator show` prints how many are unseen, and `strata operator evidence` has two subcommands:

- `strata operator evidence list [scope_id]` prints the unseen rows under the directive each one is about, with the row's id, the scope that reported it, the time and the text. `scope_id` keeps only the directives attached at that scope now. `--all` adds the rows already marked seen.
- `strata operator evidence seen <evidence_id>` marks one row seen. Listing rows never marks them.
