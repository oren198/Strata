# MCP tools

Every tool exposed by the Strata MCP server, generated from `src/strata/mcp/server.py`.

## `strata_bind`

Bind (or rebind) this session to a scope (and optionally skill), right now.

THE SCOPE MUST COME FROM THE USER. Binding decides whose memory this
session reads and writes — never call this with a scope you (the agent)
picked on your own judgment, even to "just answer one question." Ask
the user which scope this session should act as, then call this tool
with their answer.

Startup binds this session to `STRATA_AGENT_SCOPE`/`STRATA_AGENT_SKILL`
once. This tool changes that binding mid-session — for the common case
where a scope was just added to fleet.yaml (by this session, an operator,
or another process) and isn't visible yet under the stale startup
binding, or where the user wants this session to act as a different
scope from here on.

Reloads fleet.yaml first (the same lazy reload-on-read path every other
tool call uses — Feature A), so a scope added moments ago is bindable
immediately, no server restart required. Validates exactly like startup
binding: the scope must exist and be active, and the skill (if given)
must be permitted for it — reusing the same checks startup binding runs,
so a binding accepted here is a binding accepted anywhere.

Your session id (`STRATA_AGENT_SESSION_ID`) NEVER changes — this is
the same session working as a different scope, not a new session.
Contributions already record their own scope/skill/session provenance
per call, so the record stays truthful regardless of how many times a
session rebinds.

SWITCHING requires an explicit ANNOUNCE-THEN-CONFIRM round trip
(self-bind guard). Binding for the FIRST time this session (currently
unbound) needs no confirmation — there is no prior identity to lose.
But once this session is ALREADY bound to a scope, a call naming a
DIFFERENT scope is a SWITCH, and a switch is never performed on the
call that first names it — not even if that call already carries
`confirm=True`. `confirm=True` is a promise from whoever is
calling, not proof the user actually answered, so it is honored ONLY on
a FOLLOW-UP call that names the SAME target scope again, within a few
minutes of the call that first announced it. The first call always
returns `switch_pending: True` with the binding UNCHANGED, so hand
that to the user, get their answer, and call again — with
`confirm=True` and the SAME `scope_id` — once they've confirmed.
Naming a different target, or waiting too long, restarts the
announcement (another `switch_pending` result, not a switch). (A call
naming the SAME scope you are already bound to is a no-op success,
never a switch — only pass `confirm` when you actually mean to change
identity.) Where the client supports server-initiated MCP elicitation,
this tool asks the user to confirm the switch itself, in the SAME call
that first names it — that one round trip replaces the announce-then-
confirm dance entirely, ONLY when the response is an explicit accept
with `confirm=True`. Anything else the elicitation comes back with
(a decline, a cancel, a timeout, or an accept with `confirm=False`)
is never treated as the user's answer — a protocol-level decline can
come back with no dialog ever shown to a human — so it falls straight
through to the SAME announce-then-confirm `switch_pending` result an
unconfirmed call gets, binding left unchanged, ready for a genuine
follow-up call.

On failure — an invalid scope/skill, or a switch pending confirmation —
the binding is left completely unchanged.

Clears ONLY the binding-class startup failures (which scope/skill this
session acts as) — never a config-class one (a broken/missing
`.strata/config.toml` or `fleet.yaml`; see `_validate_binding`'s
docstring for why: those mean the server may be running against the
WRONG storage source, and no scope pick fixes that). If a config-class
failure remains after an otherwise-successful bind, the result carries a
`config_notice` explaining that memory tools stay gated regardless —
review follow-up: strata_bind used to clear the WHOLE startup-failure
list unconditionally, so a "successful" bind after a broken config.toml
would silently look fully resolved while still writing to the wrong
(env-fallback) store.

Args:
    scope_id: The scope to bind to — the user's choice, never your own.
        Must exist in fleet.yaml and be `active` (an archived scope
        cannot be bound).
    skill: The skill to bind as, or omit it. When omitted and the scope
        declares a `default_skill`, that default is used (the same
        companion rule startup auto-bind applies) — required only when
        the scope declares skills (`default_skill` or
        `permitted_skills`) and has no `default_skill` to fall back
        on. When given, must be one of the scope's `permitted_skills`
        (any skill is allowed if that list is empty).
    confirm: Only meaningful when this session is already bound to a
        DIFFERENT scope than *scope_id* — pass `True` once the user
        has confirmed the switch, on a FOLLOW-UP call naming the same
        *scope_id* you already announced. Has NO effect on the call
        that first names a new target (that call always comes back as
        `switch_pending` regardless of this flag) — it only performs
        the switch when it matches an announcement from an earlier
        call, within a few minutes. Ignored entirely for an initial
        bind or a same-scope re-bind. Never set this to `True` on
        your own judgment; it must reflect the user's actual answer,
        given after you told them about the switch.

On a binding that actually happens, the newly bound scope's pending
input changes are drained first (ADR 0014 D6), so the session's first
read is already up to date. An unconfirmed switch drains nothing — it
bound nothing.

Returns:
    On success: `scope_id`, `skill`, `session_id` (the new
    binding — session_id unchanged), `message` (a one-line
    confirmation, noting the identity change when this was a switch),
    and `refresh_pending` when the drain left input changes still
    unprocessed (absent when nothing is owed).
    On an unconfirmed switch: the binding UNCHANGED — same `scope_id`/
    `skill` as before this call — plus `switch_pending: True` and a
    `message` explaining what to do next (ask the user, then call
    again with `confirm=True`). This is the result for EVERY reason a
    switch didn't happen yet — no confirmation offered, an elicitation
    that came back anything other than an explicit accept, or a client
    that can't be asked at all — never a claim that the user already
    said no (a protocol-level elicitation decline is indistinguishable
    from a real one, so this tool never attributes it to the user).

Raises:
    RuntimeError: The scope does not exist, is archived, or the skill is
        not permitted — the error lists the valid scopes/skills. The
        binding is left unchanged in every failure case.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `scope_id` | `string` | yes | — | The scope to bind to — the user's choice, never your own. Must exist in fleet.yaml and be `active` (an archived scope cannot be bound). |
| `skill` | `string \| null` | no | — | The skill to bind as, or omit it. When omitted and the scope declares a `default_skill`, that default is used (the same companion rule startup auto-bind applies) — required only when the scope declares skills (`default_skill` or `permitted_skills`) and has no `default_skill` to fall back on. When given, must be one of the scope's `permitted_skills` (any skill is allowed if that list is empty). |
| `confirm` | `boolean` | no | `False` | Only meaningful when this session is already bound to a DIFFERENT scope than *scope_id* — pass `True` once the user has confirmed the switch, on a FOLLOW-UP call naming the same *scope_id* you already announced. Has NO effect on the call that first names a new target (that call always comes back as `switch_pending` regardless of this flag) — it only performs the switch when it matches an announcement from an earlier call, within a few minutes. Ignored entirely for an initial bind or a same-scope re-bind. Never set this to `True` on your own judgment; it must reflect the user's actual answer, given after you told them about the switch. |

## `strata_contribute`

Submit a contribution to a scope's scope-manager for judgment.

This is how a session gives back what it learned: before finishing, record
the session's outcomes here so the fleet's memory reflects what actually
happened. If there is genuinely nothing to record, call
`strata_session_closeout` instead — leaving a session that consumed memory
silent lets that memory quietly go stale.

A contribution is a proposal — not a direct write.  The scope-manager
judges it and decides whether to accept it as a directive (binding for the
scope and all descendants), accept it as context (non-binding knowledge),
or decline it.  The proposed_classification is a hint; the scope-manager
may re-classify in either direction.

The contributor provenance block (scope, skill, session_id, ts) is
populated automatically from the agent's environment variables:
STRATA_AGENT_SCOPE, STRATA_AGENT_SKILL, STRATA_AGENT_SESSION_ID.

Write surface: `scope_id` must be this agent's bound scope
(`STRATA_AGENT_SCOPE`) or one of its inter-stratum ancestors — the same
surface shape as the entitled read surface. Contribute to
your own scope, or propose upward to an ancestor scope; that is the
mechanism of legitimate upward influence. A peer or descendant scope is
refused before any judging or recording happens — sideways flow reaches
other scopes only via ratification through a shared ancestor, or a
context-only reference edge, never a direct write.

Args:
    scope_id: Target scope to contribute to (e.g. `g_arch`). Must be
        the bound scope or one of its inter-stratum ancestors.
    content: The memory content being proposed.
    proposed_classification: Hint to the scope-manager — `directive`
        for a binding decision, `context` for an observation or
        non-binding knowledge.
    subject: Optional short label for this contribution (e.g.
        `rpc-protocol`), used for supersession matching.
    supersedes: Optional ID of a prior directive this contribution replaces (one id,
        or several separated by commas). Name each
        rule replaced (supersession pattern).
    acted_on: Optional ID of a prior contribution this one reports the
        OUTCOME of acting on (ADR 0017 P1) — "I acted on that item, and
        here is what happened." It counts as an outcome only if the
        action could have failed and did not: confirming something you
        read but never acted on is not an outcome (the judge treats that
        as ordinary context at most, never as corroboration). Mutually
        exclusive with `supersedes` — a correction is the judge's call
        from what you report, not something you assert yourself. The
        referenced contribution must exist, be within your entitled read
        surface, and have actually been admitted into memory (declined,
        pending, or judge-failed contributions were never there to act
        on). If you acted on something from memory, say which item and
        how it went — the id comes from `strata_read_perspective`'s self
        layer, `context_items` (ADR 0017 P1b): each entry there is
        `{"id", "label"}` for one piece of context you were actually
        shown, and its `id` is what you pass here.
    adopted_from: Optional ID of a held proposal to ADOPT — a contribution
        a session bound to another scope made to `scope_id`, admitted
        only as an attributed proposal ("... proposes: ... — directive
        <id> stands" / "... not adopted"). Only a session bound to
        `scope_id` itself can adopt: contribute the decision as you
        would any other (with `supersedes` if it replaces a directive)
        and pass the proposal's id here; the directive it admits records
        where it came from. The proposal must exist, be a contribution to
        `scope_id`, and come from another scope's session. Cannot be
        combined with `acted_on`.
    ends: Optional end condition for a directive proposal:
        `{"until": "YYYY-MM-DD"}` or `{"when": "<text>"}`.
        Meaningful only when `proposed_classification` is `directive`.
    fulfils: Optional id of a directive with a judged end condition that
        this contribution is evidence for.
    answers_pending: Optional id of an item in the `pending` list at the
        top of your perspective (a declined contribution, or an admit that
        stored nothing): this contribution answers it. The item is marked
        `resubmitted` when this contribution is recorded, judged or not;
        the new contribution has its own lifecycle. Only a session bound to
        the scope the item concerns can answer it. Old callers omit it and
        nothing changes.

a release-only contribution with supersedes is answered `retire`.
use `strata_retire` to retire your own directive.
`fulfils` is evidence, and only the owning scope's judge or a session
bound to the owner can confirm it.

Returns:
    `contribution_id` and `judgment` (decision, reasoning, summary_updated).

Raises:
    RuntimeError: If the scope is not found, is archived, or is outside
        this agent's entitled write surface; or if `acted_on` fails any
        of its own rules (see the `acted_on` argument above); or if
        `adopted_from` fails any of its own rules.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `scope_id` | `string` | yes | — | Target scope to contribute to (e.g. `g_arch`). Must be the bound scope or one of its inter-stratum ancestors. |
| `content` | `string` | yes | — | The memory content being proposed. |
| `proposed_classification` | `"directive" \| "context"` | yes | — | Hint to the scope-manager — `directive` for a binding decision, `context` for an observation or non-binding knowledge. |
| `subject` | `string \| null` | no | — | Optional short label for this contribution (e.g. `rpc-protocol`), used for supersession matching. |
| `supersedes` | `string \| null` | no | — | Optional ID of a prior directive this contribution replaces (one id, or several separated by commas). Name each rule replaced (supersession pattern). |
| `acted_on` | `string \| null` | no | — | Optional ID of a prior contribution this one reports the OUTCOME of acting on (ADR 0017 P1) — "I acted on that item, and here is what happened." It counts as an outcome only if the action could have failed and did not: confirming something you read but never acted on is not an outcome (the judge treats that as ordinary context at most, never as corroboration). Mutually exclusive with `supersedes` — a correction is the judge's call from what you report, not something you assert yourself. The referenced contribution must exist, be within your entitled read surface, and have actually been admitted into memory (declined, pending, or judge-failed contributions were never there to act on). If you acted on something from memory, say which item and how it went — the id comes from `strata_read_perspective`'s self layer, `context_items` (ADR 0017 P1b): each entry there is `{"id", "label"}` for one piece of context you were actually shown, and its `id` is what you pass here. |
| `adopted_from` | `string \| null` | no | — | Optional ID of a held proposal to ADOPT — a contribution a session bound to another scope made to `scope_id`, admitted only as an attributed proposal ("... proposes: ... — directive <id> stands" / "... not adopted"). Only a session bound to `scope_id` itself can adopt: contribute the decision as you would any other (with `supersedes` if it replaces a directive) and pass the proposal's id here; the directive it admits records where it came from. The proposal must exist, be a contribution to `scope_id`, and come from another scope's session. Cannot be combined with `acted_on`. |
| `ends` | `object \| null` | no | — | Optional end condition for a directive proposal: `{"until": "YYYY-MM-DD"}` or `{"when": "<text>"}`. Meaningful only when `proposed_classification` is `directive`. |
| `fulfils` | `string \| null` | no | — | Optional id of a directive with a judged end condition that this contribution is evidence for. |
| `answers_pending` | `string \| null` | no | — | Optional id of an item in the `pending` list at the top of your perspective (a declined contribution, or an admit that stored nothing): this contribution answers it. The item is marked `resubmitted` when this contribution is recorded, judged or not; the new contribution has its own lifecycle. Only a session bound to the scope the item concerns can answer it. Old callers omit it and nothing changes. |

## `strata_dismiss_pending`

Dismiss an item in the `pending` list at the top of your perspective.

Works on a `declined` or `not_stored` item (`pn_...`), on a
`suggested_wording` item (`dp_...`) and on a note of your scope that was never judged
(`c_...`), which then is not judged. A `retire_proposal` is handled
with `strata_dismiss_candidate` or `strata_retire`; a `held_review`
waits for the operator and is not yours to dismiss.

Args:
    item_id: The item's `id` from the `pending` list.
    reason: REQUIRED. Why you are dismissing it; kept with the item.

Only a session bound to the scope the item concerns can dismiss it.

Returns:
    `{item_id, state: "dismissed", kind}`.

Raises:
    RuntimeError: no reason, an unknown item, an item of another scope, an item
        that is already handled, or a kind this tool does not handle.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `item_id` | `string` | yes | — | The item's `id` from the `pending` list. |
| `reason` | `string` | yes | — | REQUIRED. Why you are dismissing it; kept with the item. |

## `strata_retire`

Retire one directive of this session's own scope, with a notice.

Use `strata_retire` to retire your own directive. A release (kind
`currency`) is labelled retired; a retraction (kind `correction`)
is labelled retracted. This tool takes no scope and no actor: both come
from the session binding. A refusal is returned as its own text, and
this tool does not retry with another scope.

Returns:
    The reader-facing retirement notice, plus `directive_id`.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `directive_id` | `string` | yes | — | — |
| `kind` | `"currency" \| "correction"` | yes | — | — |
| `notice` | `string` | yes | — | — |

## `strata_restore_directive`

Restore a directive of this session's own scope that was retired, under its ORIGINAL id
and bytes.

Only the scope that issued the directive may restore it (a session bound to it, or the
operator through the CLI). With a judge configured, the directive is checked for meaning
against what the scope inherits now: one that would set an inherited directive aside, or
that cannot be checked, is held for the operator at every level. With no judge (or
`[judge] restore_meaning_check = 0`) the wording check refuses a conflict, with the
reason, and nothing is written. A directive that was superseded is not restored (act on its
superseder). The readers the retirement told get a `directive_restored` notice. This tool
takes no scope and no actor: both come from the session binding.

Under `supervised` / `manual` automation (or `human_review`) the restore WAITS for the
operator: the answer is `restored: false`, `held: true` and a `request_id`, and the
directive stays retired until it is approved. A directive the operator retired, or whose
retire the operator approved, is refused: only the operator restores it.

Args:
    directive_id: The id of the retired directive.
    reason: Why it is restored.

Raises:
    RuntimeError: `RestoreNotAuthority` for a session of any other scope; a refusal
        (unknown, not retired, superseded, conflict) with its reason. Nothing is written.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `directive_id` | `string` | yes | — | The id of the retired directive. |
| `reason` | `string` | yes | — | Why it is restored. |

## `strata_retirement_candidates`

List this session's own open retirement candidates.

Age and disuse candidates carry "prompts the question only" on
`display`. That phrase is not written into `note`. Operator items
are not listed. This tool takes no scope and no actor.

### Parameters

No parameters.

## `strata_dismiss_candidate`

Snooze one of this session's own candidates. The directive stays.

`days` must be an integer from 1 to 365. A value outside that range,
including 366, is refused before the engine is called. This tool takes
no scope and no actor.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `candidate_id` | `string` | yes | — | — |
| `reason` | `string` | yes | — | — |
| `days` | `integer` | yes | — | — |

## `strata_rejudge`

Re-judge a contribution whose scope-manager judgment previously failed.

Idempotent: if the contribution already has a verdict, this is
a no-op that returns that verdict unchanged. Otherwise it re-reads the
scope's CURRENT summary, invokes the scope-manager, records the judgment,
and updates the summary — all under the scope's serialization lock, so a
re-judge never races a concurrent contribution.

Use this to recover a contribution left pending by a judge() failure (API
outage, malformed model output): the failing strata_contribute response
carries the contribution id and names this tool as the retry path. Calling
strata_contribute again instead would duplicate the contribution. A verdict
is an exercise of scope authority — re-judge invokes the scope-manager, it
never fabricates one, and a failed attempt is recorded as an event, never a
verdict.

Write surface: re-judging exercises the scope's authority just as
contributing does, so it is gated by the same entitled write surface
(ADR 0006 D1) — the contribution's scope must be your bound scope or one of
its inter-stratum ancestors.

Args:
    contribution_id: The id returned by the failed strata_contribute call.

Returns:
    `contribution_id` and `judgment` (decision, reasoning,
    summary_updated). `summary_updated` is False for the idempotent
    no-op (a verdict already existed).

Raises:
    RuntimeError: If the contribution is unknown, its scope is outside this
        agent's entitled write surface, or the scope-manager fails again
        (the contribution stays pending; a fresh judgment-attempt-failed
        event is recorded and you may re-judge again later).

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `contribution_id` | `string` | yes | — | The id returned by the failed strata_contribute call. |

## `strata_publish`

Propose publishing content from this agent's bound scope's own memory.

A publish call is a PROPOSAL, not a direct write — it mirrors
`strata_contribute`'s shape: the scope-manager judges it, distinctly
from ordinary contribution judging, because "true and useful for us" is
not "ready for others to act on" (CONTEXT.md § Publication; ADR 0007
D2). The judge enforces **published ⊆ believed**: content absent from or
contradicted by this scope's current summary is declined, including a
plausible-sounding extension of what the summary actually says — do not
round up.

There is no publishing upward or sideways. This tool always acts on your
bound scope (`STRATA_AGENT_SCOPE`) — publishing *for* another scope
would exercise authority you do not hold; upward influence remains
contribution + ratification, unaffected by this channel.

Every publish call must carry at least one ANCHOR. Three kinds are
checked before judging: the id of a directive that binds your scope (its
own or an ancestor's), and the id (`c_...`) or the subject of an
accepted note still in your scope's summary. Any other string is a free
label: it is not checked, and the judge is told so. Zero anchors, a
`directive:<id>` that does not bind your scope, or a `c_...` id that
names nothing, is refused outright with the usable anchors (an error, not
a scope-manager decline; nothing is recorded).

Args:
    content: The outward wording, published verbatim if accepted — never
        rewritten by the scope-manager (ADR 0007 D1).
    kind: `'directive'` or `'context'` as this content stands in your
        OWN scope's memory. Purely informative to readers — every
        published item is non-binding to them regardless (ADR 0007 D1).
    anchors: At least one anchor — a directive id, an accepted note's id or
        subject, or a free label.
    subject: Optional short label.
    relay_source_scope_id: ADR 0013 D4 (republication) — set this
        together with *relay_source_item_id* when *content* relays an
        item you received in another scope's publication, rather than
        something original to your own memory. Must be a scope whose
        publication your own perspective actually composes: your bound
        scope's chain parent, or a scope your bound scope itself
        references. The item's ultimate origin is derived from the
        source item itself — you cannot assert an origin, only point at
        what you received. The scope-manager is told the proposal is a
        relay and shown its origin (CONTEXT.md § Republication):
        relaying is a different judgment from publishing your own
        material, and an ancestor having said it is information, not
        permission to pass it on.
    relay_source_item_id: The id of the published item, in
        *relay_source_scope_id*'s CURRENT publication, being relayed.
        Must be given together with *relay_source_scope_id*, or not at
        all.

Returns:
    `act_id` and `judgment` (`decision`: `"accept"`/`"decline"`,
    `reasoning`, `artifact_updated`).

Raises:
    RuntimeError: The bound scope is unknown; the anchors fail
        structural validation; *relay_source_scope_id* is outside your
        entitled relay surface; exactly one of *relay_source_scope_id* /
        *relay_source_item_id* is given; or *relay_source_item_id* is
        not present in *relay_source_scope_id*'s current publication.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `content` | `string` | yes | — | The outward wording, published verbatim if accepted — never rewritten by the scope-manager (ADR 0007 D1). |
| `kind` | `"directive" \| "context"` | yes | — | `'directive'` or `'context'` as this content stands in your OWN scope's memory. Purely informative to readers — every published item is non-binding to them regardless (ADR 0007 D1). |
| `anchors` | `array[string]` | yes | — | At least one anchor — a directive id, an accepted note's id or subject, or a free label. |
| `subject` | `string \| null` | no | — | Optional short label. |
| `relay_source_scope_id` | `string \| null` | no | — | ADR 0013 D4 (republication) — set this together with *relay_source_item_id* when *content* relays an item you received in another scope's publication, rather than something original to your own memory. Must be a scope whose publication your own perspective actually composes: your bound scope's chain parent, or a scope your bound scope itself references. The item's ultimate origin is derived from the source item itself — you cannot assert an origin, only point at what you received. The scope-manager is told the proposal is a relay and shown its origin (CONTEXT.md § Republication): relaying is a different judgment from publishing your own material, and an ancestor having said it is information, not permission to pass it on. |
| `relay_source_item_id` | `string \| null` | no | — | The id of the published item, in *relay_source_scope_id*'s CURRENT publication, being relayed. Must be given together with *relay_source_scope_id*, or not at all. |

## `strata_withdraw`

Propose withdrawing a published item from this agent's bound scope's publication.

Same proposal-not-write shape as `strata_publish` — the scope-manager
judges the withdrawal (ADR 0007 D2). Withdrawal is effective immediately
for readers once accepted: composition is read-time (ADR 0004), so a
withdrawn item is gone from every subsequent reader's perspective, with
no cache to invalidate.

This tool always acts on your bound scope's own publication — there is
no withdrawing from another scope's outward face.

Args:
    item_id: The `pub_`-prefixed id of the published item to withdraw
        (from this scope's current publication).

Returns:
    `act_id` and `judgment` (`decision`: `"accept"`/`"decline"`,
    `reasoning`, `artifact_updated`).

Raises:
    RuntimeError: The bound scope is unknown, or *item_id* is not in this
        scope's current publication.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `item_id` | `string` | yes | — | The `pub_`-prefixed id of the published item to withdraw (from this scope's current publication). |

## `strata_restore`

Propose restoring a published item this scope's own correction sweep wrongly
withdrew — under its ORIGINAL id and bytes.

Only a withdrawal a correction sweep made — the verbatim sweep, or the
owner-judge's own paraphrase-carrier decision, at any hop of either
one's relay cascade — can be restored this way; a deliberate
`strata_withdraw` is re-published instead. Judged through the same
publication judge (ADR 0007 D2): the structural test only — still
believed by this scope's CURRENT memory, and does not re-assert the
refuted claim. A decline leaves the item withdrawn.

On accept: the item returns under its original id, with its original
bytes; every relay copy the withdrawal cascaded to comes back too,
unless the relaying scope's own judge has acted on the correction since
(then that scope gets the evidence instead, and decides for itself);
and exactly the readers who got the original false notice are told it
was wrong.

Args:
    item_id: The `pub_`-prefixed id of the withdrawn item to restore.
    reason: Optional free-text note for the record.

Returns:
    `act_id` and `judgment` (`decision`: `"accept"`/`"decline"`,
    `reasoning`, `artifact_updated`).

Raises:
    RuntimeError: The bound scope is unknown; *item_id* has no withdraw
        act on record in this scope; it was not withdrawn by a
        correction sweep (a deliberate withdrawal — re-publish it
        instead); or it was already restored.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `item_id` | `string` | yes | — | The `pub_`-prefixed id of the withdrawn item to restore. |
| `reason` | `string \| null` | no | — | Optional free-text note for the record. |

## `strata_read_scope_summary`

Return the scope summary for the given scope — or its directives, or its publication.

For your own bound scope, this returns the full scope summary: the
curated, condensed working view of a scope, maintained by its
scope-manager, with two sections — directives (binding decisions that
propagate to all descendant scopes) and context (non-binding
observations and knowledge).

For an inter-stratum ANCESTOR, this returns that scope's **directives
only** — a chain edge carries directives, full fidelity, never the
ancestor's context, so a direct read of an ancestor scope stays as
honest as the composed perspective already is: the ancestor's context is
its own working memory, not something a descendant is entitled to.

For a chain-REFERENCED scope, this returns that scope's **publication**
instead — its curated, judged outward face — never its internal
summary. The entitled content across a reference was always "its
outward face" (CONTEXT.md § Reference edge: "what a reference edge
delivers is the referenced scope's publication — never its full
internal summary"); the face is a real, judged artifact, never the
whole internal summary.

Args:
    scope_id: The scope whose summary/directives/publication to read
        (e.g. `g_arch`). Defaults to this agent's bound scope. An
        explicit scope_id must be within this agent's entitled *context*
        surface: the bound scope, one of its inter-stratum ancestors, or
        a scope referenced by a scope on that chain via a reference
        edge. Unreferenced scopes and descendants are not directly
        readable.

Returns:
    For your own scope: the parsed scope summary — `scope_id`,
    `directives`, `context`, `updated_at`, `version`, `exists`.
    If the scope has no summary on disk yet, a synthesized empty summary
    is returned with `version=0` and `exists=False` — distinguishable
    from a real first write (`version=1`, `exists=True`); see
    :class:`strata.summary_store.ScopeSummary`.

    For an inter-stratum ancestor: `{"scope_id": ..., "stratum_id":
    ..., "relation": "ancestor", "binding": True, "directives": [...]}`
    — no `"context"` or `"summary"` key at all.

    For a chain-referenced scope: `{"scope_id": ..., "relation":
    "peer_reference", "publication": {"items": [<item dicts: id, kind,
    content, subject, anchors, published_at>]}}`. A referenced scope
    that has published nothing returns `{"items": []}` — the honestly
    empty face.

Raises:
    RuntimeError: If the scope does not exist, or if scope_id is outside
        this agent's entitled context surface.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `scope_id` | `string \| null` | no | — | The scope whose summary/directives/publication to read (e.g. `g_arch`). Defaults to this agent's bound scope. An explicit scope_id must be within this agent's entitled *context* surface: the bound scope, one of its inter-stratum ancestors, or a scope referenced by a scope on that chain via a reference edge. Unreferenced scopes and descendants are not directly readable. |

## `strata_read_perspective`

Return this agent's perspective on the fleet's long-term memory.

A perspective is a composed, provenance-preserving view of: the scope's
own summary; the **directives** of every inter-stratum ancestor up to
the root, full walk, root-first — never an ancestor's context, which
stays inside that scope; and the **publication** of every scope exactly
one edge away — the immediate chain parent, and any scope this scope
itself references — never a grandparent's publication, and never one
reached only through an ancestor's own reference edge. Layers are
ordered root-first: ancestor directive layers, then the requested
scope's own layer, then the parent's publication layer (if any), then
referenced-scope publication layers (sorted by scope id for
deterministic ordering).

Every layer carries `relation` (`"self"`, `"ancestor"`,
`"parent_publication"`, or `"peer_reference"`) and `binding`
(`True` for self/ancestor layers, `False` for every publication
layer, wherever it came from). Publication layers are non-binding at any
stratum distance or edge type, each labelled with the source scope's own
stratum. Self layers carry that scope's full `summary`, plus
`context_items` (ADR 0017 P1b) — the accepted context still present in
that summary, each as `{"id", "label"}`: the ids you may pass to
`strata_contribute` as `acted_on`. Ancestor
layers carry `directives` only (a list, never a `summary` or
`context` key); publication layers carry the source scope's CURRENT
`publication` (`{"items": [...]}`, verbatim, never its internal
summary — a scope that has published nothing gets an empty `items`
list, the honestly empty face). References-of-references are not
traversed, and an ancestor's own reference edges are never this scope's
to compose — only this scope's own outgoing reference edges count, one
hop.

If a chain scope has no summary on disk yet, its layer is still included
with an honestly empty payload so the structure stays visible; a self
layer's synthesized summary reports `version=0`/`exists=False`
rather than looking like a real first write.

Args:
    scope_id: The scope for which to build the perspective. Defaults to
        this agent's bound scope. An explicit scope_id must be the bound
        scope or one of its inter-stratum ancestors — this is the
        perspective *target*, which stays chain-only: you compose a
        perspective for your own chain, not for a peer's.
    since_version: Optional (1.25). The scope's summary version you already hold. When
        given, the answer carries `delta: true`, `delta_layers: ["self"]`,
        `base_version` and `version`, and the SELF layer holds a `summary_delta`
        (directives added / changed / retired by id, a stored change only; context lines
        added / removed; `annotations`: the current conflict text of own directives, always
        in full) in
        place of `summary`. The ancestor and publication layers, `input_changes` and
        the other blocks come back in full, as today. When no delta can be answered (an
        unknown, future or too-old version, or this session has not yet read a full view)
        the full view comes back with `delta: false` and `delta_reason`. Omitted: the
        full view, exactly as before.

Before composing, this brings the scope up to date: any pending input
change — an upstream publication withdrawn, amended or added to, an
ancestor or operator directive changed — is judged by this scope's own
scope-manager first (ADR 0014 D6), so nobody reads a scope whose memory
has not been re-judged against its current inputs. The read never fails
on that account: if the refresh cannot run, including when `scope_lock`
is still held after :data:`READ_DRAIN_LOCK_TIMEOUT_S`, the perspective
comes back anyway carrying `refresh_pending`.

Returns:
    `{layers: [{scope_id, stratum_id, relation, binding, summary |
    directives | publication}], scope_id: <requested>, _layers_count:
    N}` ordered root-first, then self, then the parent's publication
    layer, then sorted referenced-scope publication layers.
    `refresh_pending` appears only when input changes are still
    unprocessed — the refresh could not run (no judge configured, or the
    scope-manager was unavailable) — so an absent key means nothing is
    owed. It counts pending refreshes, never judge outages.

Raises:
    RuntimeError: If the scope is unknown, or if scope_id is outside this
        agent's entitled (chain-only) surface.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `scope_id` | `string \| null` | no | — | The scope for which to build the perspective. Defaults to this agent's bound scope. An explicit scope_id must be the bound scope or one of its inter-stratum ancestors — this is the perspective *target*, which stays chain-only: you compose a perspective for your own chain, not for a peer's. |
| `since_version` | `integer \| null` | no | — | Optional (1.25). The scope's summary version you already hold. When given, the answer carries `delta: true`, `delta_layers: ["self"]`, `base_version` and `version`, and the SELF layer holds a `summary_delta` (directives added / changed / retired by id, a stored change only; context lines added / removed; `annotations`: the current conflict text of own directives, always in full) in place of `summary`. The ancestor and publication layers, `input_changes` and the other blocks come back in full, as today. When no delta can be answered (an unknown, future or too-old version, or this session has not yet read a full view) the full view comes back with `delta: false` and `delta_reason`. Omitted: the full view, exactly as before. |

## `strata_list_scopes`

Return the full fleet configuration: strata, scopes, and edges.

Checks fleet.yaml for changes on every call and reloads if needed
(ADR 0004 Decision 1; ADR 0002 addendum — lazy reload-on-read) so the
agent always sees the current fleet topology, without re-parsing the
file when nothing changed.

Use this to understand the fleet's structure — which scopes exist, how
they are arranged into strata, and which chain and reference edges
connect them.

Works even while this session is unbound (soft-start, Change 1): fleet
topology is not scoped memory, so an agent helping the user pick a
scope to bind to can still see what's available — unlike every other
tool here, this one does NOT call _require_bound_or_elicit. While
unbound, the response carries an additional `unbound_notice` so that
state stays visible (_attach_unbound_notice) rather than looking like
an ordinary, fully-bound call.

Returns:
    Fleet config: `strata` (list), `scopes` (list), `edges` (list).
    Each edge carries `kind` — `"chain"` (binding; `from_scope_id`
    is always the child) or `"reference"` (non-binding; `from_scope_id`
    references `to_scope_id`). `unbound_notice` is present only while
    this session has not yet been bound.

### Parameters

No parameters.

## `strata_read_scope_record`

Return one page of a scope's immutable contribution record (forensic view).

The record is the append-only log of every write ever accepted into the
scope, including the scope-manager's judgment on each contribution.  Use
this for debugging, accountability investigation, or understanding the
history behind the current scope summary.

BOUNDED BY DEFAULT: an unadorned call returns the NEWEST page,
not the whole record. The record only ever grows, so a whole-scope read of
a long-lived scope runs to megabytes and overflows the tool-result limit of
the very agents this view exists for. Nothing is hidden — walk back through
older pages with before_id until `page.next_before_id` is null.

Two cheaper reads to prefer over walking this one:
  - To check ONE contribution — "did the contribution I submitted get
    judged, and what did the scope-manager say?" — call
    strata_read_contribution. It answers in a few hundred bytes and is the
    right tool after a strata_contribute call whose outcome you never saw.
  - To CONSUME memory rather than audit it, call strata_read_perspective.
    The record is forensic; the perspective is the working view.

Migration note (entitlement supersedes the earlier HTTP-parity note): this
tool used to skip fleet loading entirely and return an empty record for
any unknown scope, mirroring the old HTTP `GET /scopes/{id}/record`
contract. Entitlement now takes precedence over that parity concern — the
fleet is loaded on every call so the entitled-surface check can run.
Reading the bound scope's own record while it has no rows yet still
returns the empty record shape; a scope_id outside the entitled surface
raises instead of silently returning an empty record.

Stays chain-only even after ADR 0006 D3 widened scope summary reads to
chain-referenced peers (D4): the record audits the authority that binds
you, and a peer scope — however freely its summary composes into your
perspective as context — only ever informs you, never binds you. Its own
record is its own accountability surface, not yours.

Args:
    scope_id: The scope whose record to read (e.g. `g_backend`).
        Defaults to this agent's bound scope. An explicit scope_id must
        be the bound scope or one of its inter-stratum ancestors
        — a peer scope is not readable here even when it is
        referenced by your chain and its summary is otherwise readable
        (ADR 0006 D4).
    limit: Page size. Defaults to the configured record page size.
    before_id: Cursor for older pages — pass the previous response's
        `page.next_before_id`, and stop when that is null. Paging is
        stable under concurrent contributions: the cursor anchors on a
        contribution, so a contribution appended mid-walk lands above the
        walk and can neither shift nor repeat a row already returned.
    admitted_not_in_summary: When true, page only the admitted
        contributions that are no longer in the scope's current summary
        (their `in_summary` is false in strata_read_contribution), with
        the same keys and cursor; `page.total` then counts them. A
        context note whose membership the engine cannot say (no lineage
        stored for the current context text) is not listed. Default false:
        the whole record, as before.

Returns:
    `contributions`, `judgments`, `judgment_attempts`, and
    `contribution_states` (lists) covering this page's contributions
    only, newest first; `condensation_drops` (ADR 0017 P6 part 1)
    covering the WHOLE scope, never paginated — each row says a
    contribution's text is no longer verbatim in the summary at a later
    version ("condensed away or reworded"), never that it was condensed
    away specifically: a live judge commonly rewords a still-standing
    claim rather than deleting it, and a verbatim-substring test cannot
    tell the two apart; `claim_carrier_checks` covering the WHOLE scope
    the same way — one row per published item the owner-judge was asked
    to classify against a corrected claim, outcome `carries`/
    `does_not_carry`/`unresolved_overflow`/`unresolved_unreadable`/
    `kept_by_guard` (the judge said carries, but the mechanical
    observed-value veto overrode it); plus a `page` block carrying
    `limit`, `total` (the whole record's size), and
    `next_before_id` (null on the last page).

Raises:
    RuntimeError: If scope_id is outside this agent's entitled
        (chain-only) surface, or the paging arguments are out of range —
        including a before_id that is not a contribution in this scope.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `scope_id` | `string \| null` | no | — | The scope whose record to read (e.g. `g_backend`). Defaults to this agent's bound scope. An explicit scope_id must be the bound scope or one of its inter-stratum ancestors — a peer scope is not readable here even when it is referenced by your chain and its summary is otherwise readable (ADR 0006 D4). |
| `limit` | `integer \| null` | no | — | Page size. Defaults to the configured record page size. |
| `before_id` | `string \| null` | no | — | Cursor for older pages — pass the previous response's `page.next_before_id`, and stop when that is null. Paging is stable under concurrent contributions: the cursor anchors on a contribution, so a contribution appended mid-walk lands above the walk and can neither shift nor repeat a row already returned. |
| `admitted_not_in_summary` | `boolean` | no | `False` | When true, page only the admitted contributions that are no longer in the scope's current summary (their `in_summary` is false in strata_read_contribution), with the same keys and cursor; `page.total` then counts them. A context note whose membership the engine cannot say (no lineage stored for the current context text) is not listed. Default false: the whole record, as before. |

## `strata_read_contribution`

Return one contribution with its state, verdict, and judgment attempts.

The cheap answer to "what happened to the contribution I submitted?" — the
read to make when a strata_contribute call never returned its outcome (the
client timed out, the session was interrupted): the contribution may well
have landed and been judged, and calling strata_contribute again would
duplicate it. This costs a few hundred bytes where the same question asked
through strata_read_scope_record costs the scope's whole record.

The states are the ones the record distinguishes (issues #57, #118, #196):
`judged` (a verdict exists — `judgment` carries the decision and the
scope-manager's notes), `judge_failed` (the judge was attempted and
errored; nothing more happens without strata_rejudge), `pending`
(judgment is in flight or was never attempted), and `note` (an engine
note, not a judgment — `strata_rejudge` refuses it).

Read surface: the contribution's own scope must be within this agent's
entitled (chain-only) surface, exactly as strata_read_scope_record requires
— a by-id lookup never reaches a record the scope read cannot.

Args:
    contribution_id: The id returned by strata_contribute (`c_`-prefixed).

Returns:
    `contribution`, `state` (the derived state block), `judgment`
    (null unless the state is `judged`), `judgment_attempts`, and
    `raised_to` (ADR 0017 P5) — non-null only when this contribution's own
    outcome was raised: `{"scope_id": ..., "contribution_id": ...}` for a
    scope issuer, or `{"operator": True, "evidence_id": ...}` for an
    operator directive. `null` for every contribution that raised nothing
    (the overwhelming majority) — derived at read time from `raised_from`,
    never a stored field on this contribution itself.

    For an ADMITTED contribution only (`state.accepted`), four more keys
    (1.25): `admitted_at` (the judgment's `created_at`); `in_summary`
    (does the CURRENT summary rest on it: a context note from the lineage
    the engine stored for exactly the current context text, a directive
    from its id among the summary's directives; `null` when no lineage
    is stored for that text, never guessed from the words); and
    `dropped_at` / `dropped_by` (when it left and the id of the row
    that records it: a `condensation_drops` row for a context note, a
    retirement row for a directive; `null` while it is in the summary,
    while `in_summary` is `null`, and when no row records it). A
    declined, pending, held or rejected contribution gets none of them.

Raises:
    RuntimeError: If the contribution is unknown, or its scope is outside
        this agent's entitled (chain-only) surface.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `contribution_id` | `string` | yes | — | The id returned by strata_contribute (`c_`-prefixed). |

## `strata_session_stats`

Return this session's mechanical read/contribute asymmetry counters.

A cheap, mechanical self-query: the MCP server tracks, per
session, how many perspective/summary reads, accepted contribution acts, and
explicit declines this session has performed. These counters never judge what
is memory-worthy — the model always makes that call. They exist so a later
nudge (#111) has something specific to say ("this session has read N
perspectives and contributed nothing yet") and so a turn-boundary hook (#112)
can read the same state cheaply.

`declines` stays `0` until WP2 adds the `strata_session_closeout` tool;
the field is present now so the shape is stable across work packages.

Returns:
    `session_id`, `reads`, `contributions`, `declines`, and
    `reads_by_scope` (scope_id → `{count, last_read_at}`). A session that
    has done nothing yet returns zeroed counters, never an error.

### Parameters

No parameters.

## `strata_session_closeout`

Record that this session has nothing to contribute — a MECHANICAL act.

Call this before finishing when the session read from the fleet's memory but
genuinely has no outcome to record. It is recorded exactly like a read
receipt: NO scope-manager, NO judge call, NO admission decision, zero
judge-token cost, and nothing enters any scope's memory. It only
increments this session's mechanical `declines` counter — the asymmetry's
release valve — which resets the read/contribute gap and silences the
read-time nudge for the rest of the session.

This exists so *forgot* and *nothing happened* stay distinguishable, and so
being honest about an empty session is free: a real contribution pays for
judgment, an honest "nothing to record" does not. Prefer `strata_contribute`
whenever the session produced anything worth remembering; reach for this only
when it truly did not.

Per-session and repeatable: each call records one decline (that is fine).

Args:
    reason: A short, required statement of why there is nothing to record
        (e.g. "read-only investigation, no decisions made"). Requiring it
        keeps the decline a deliberate act rather than a reflex; it is not
        written into any scope's memory.

Returns:
    This session's now-reset counters — `session_id`, `reads`,
    `contributions`, `declines` (now incremented), `reads_by_scope`,
    and `updated_at` — the same shape as `strata_session_stats`.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `reason` | `string` | yes | — | A short, required statement of why there is nothing to record (e.g. "read-only investigation, no decisions made"). Requiring it keeps the decline a deliberate act rather than a reflex; it is not written into any scope's memory. |

## `strata_fleet_propose`

Propose a fleet structure change as this session's bound scope.

The acting scope is the session binding. It is not an argument, and a
field in `payload_json` that names a proposer or approver is refused.
The change is validated the same way `fleet.yaml` is validated on
load. It applies immediately when this scope owns it or sits above the
owner; otherwise it is stored pending.

Args:
    change_type: `add_scope`, `remove_scope`, `reparent`,
        `add_edge`, `remove_edge`, or `describe`.
    payload_json: JSON object of the change itself. `add_edge` and
        `remove_edge` are reference edges (`from` reads `to`).

Returns:
    `status` `applied` or `pending`, the ids, both flags, and any
    stated-limit notices.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `change_type` | `string` | yes | — | `add_scope`, `remove_scope`, `reparent`, `add_edge`, `remove_edge`, or `describe`. |
| `payload_json` | `string` | yes | — | JSON object of the change itself. `add_edge` and `remove_edge` are reference edges (`from` reads `to`). |

## `strata_fleet_pending`

List pending fleet changes this session's bound scope may approve.

The operator's own pending list is the `strata fleet pending` command
and the Console. This tool shows only the rows this binding may act on.

### Parameters

No parameters.

## `strata_fleet_approve`

Approve a pending fleet change as this session's bound scope.

Refused unless this scope is the owner or an ancestor of the owner.
The approver is the binding, never an argument.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `proposal_id` | `string` | yes | — | — |

## `strata_fleet_reject`

Reject a pending fleet change as this session's bound scope.

The same authority rule as `strata_fleet_approve`. Rejecting writes
no structure-act record and does not change `fleet.yaml`.

### Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `proposal_id` | `string` | yes | — | — |
