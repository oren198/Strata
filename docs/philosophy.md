# Shared Memory for Agent Fleets — Theoretical Foundations

This document lays out the theory behind a shared memory system for a fleet of agents: the problem it solves, why that problem is hard, and the conceptual solution. It is deliberately implementation-agnostic. It describes ideas and concepts, not a particular system; the same foundations could be built many different ways.

---

## The problem

A fleet of agents working in isolation is wasteful. Each agent rediscovers what another already learned, repeats mistakes others already made, and acts without knowledge of decisions made elsewhere in the system. Nothing compounds.

The goal is the opposite: agents that share memory. When one agent learns something useful, others should be able to benefit from it. When a decision is made somewhere in the fleet, the agents it affects should act on it. The performance of the whole system should grow as a function of every agent's contribution, not just its own.

Two distinct capabilities sit inside that goal:

- **Shared reading** — an agent can draw on memory produced by others.
- **Shared contribution** — an agent can add to the memory others read, so its learning influences the fleet.

Shared contribution is the harder and more valuable half. It is what turns a fleet from a set of independent workers into a system that improves itself.

---

## Why it is hard

If sharing memory were free, the design would be trivial: one pool, everyone reads and writes. It is not free, because naive sharing degrades the system in predictable ways.

- **Contamination.** A single wrong contribution does not stay local — it spreads to everyone who reads it. The blast radius of an error scales with how widely memory is shared.
- **Echo chambers.** Agents read shared memory, converge toward it, and write back conclusions that merely restate what they read. The fleet loses diversity and reinforces its own errors.
- **Authority confusion.** Not every agent should be able to assert anything to everyone. A directive from a position of authority and an offhand observation from a single worker cannot carry equal weight, or the system has no stable notion of what it "knows."
- **Relevance collapse.** What is signal to one agent is noise to another. A single undifferentiated pool drowns each reader in things that do not concern it.
- **Unbounded growth.** Memory that only accumulates becomes slower to search, harder to trust, and full of claims that were true once and no longer are.

So the real problem is not *how to share memory* — it is **how to let every agent influence shared memory without letting any agent corrupt it.** Every concept that follows exists to resolve that tension.

---

## The solution, in one idea

Shared memory should be **scoped**, **contributed under controlled authority**, and **interpreted by precedence rather than merged**.

- *Scoped* means memory has reach: some memory is meant for the whole fleet, some only for a part of it. Reach is not global by default.
- *Contributed under controlled authority* means agents can add to shared memory, but the breadth of what they can assert is bounded — influence is real but not unchecked.
- *Interpreted by precedence* means that when memory from different sources or different reaches meets, conflicts resolve by rule, not by overwriting.

The rest of this document develops the concepts that make this work.

---

## Core concept 1: Scope

Memory belongs to a **scope** — a bounded region of the fleet for which a piece of memory is relevant and authoritative. Scopes nest: broader scopes contain narrower ones, forming a hierarchy from the widest reach (the whole fleet) down to the narrowest (a single agent's working context).

Scope is the answer to **reach**: how far does a given memory extend? A decision meant for everyone lives in a broad scope; a fact relevant only to one team lives in a narrow one. An agent belongs to a position in this hierarchy, and that position determines what is relevant to it.

The power of scope is that it makes reach explicit and structural instead of leaving it to convention. Sharing is no longer all-or-nothing.

---

## Core concept 2: Visibility through inheritance

An agent does not see the whole store. It sees memory from its own scope and from every scope that contains it — it **inherits** the broader memory above it while remaining blind to memory in scopes that do not contain it.

What it inherits from above is what *binds* it: the **directives** of every containing scope, in full, to any depth. It does not inherit those scopes' **context** — their working observations. A containing scope's observations are its own working memory, written for its own readers; what a descendant knows of an ancestor should be what that ancestor decided, plus whatever it deliberately chose to say. Inheritance carries authority downward, not the whole interior of every scope above. An ancestor that wants an observation read below it publishes it, like anyone else.

This is the mechanism of shared *reading*. A fleet-wide decision is visible to every agent because every agent sits within the broadest scope. A team-specific fact is visible only within that team. Visibility falls directly out of the scope hierarchy: an agent sees what reaches it.

Visibility is structural, and it stays structural. When a scope needs readers — or reading — beyond what its position provides, the answer is never to grant reach ad hoc: it is to add structure the whole fleet can see in its definition (an explicit reference, a published face). **Reach is never granted; structure is added.** The same rule governs delegation: an agent may spawn sub-agents bound only to its own scope or a narrower one — reach can only shrink through delegation, never widen.

Crucially, visibility is about *content and reach*, not about identity. An agent does not address another agent and ask for its memory. It draws on whatever memory reaches its position, and the original author is incidental to that — relevant for trust and accountability, but not for discovery. This decoupling is what lets agents come and go without the rest of the fleet having to know about them.

---

## Core concept 3: Authority and controlled contribution

Shared contribution is only safe if it is bounded. The concept that bounds it is **authority**: the right to assert memory at a given scope.

Authority is tied to position in the scope hierarchy, not granted ad hoc. An agent responsible for a broad scope may assert memory that reaches everyone within it; an agent responsible for a narrow scope may only assert within that narrow region. A worker with no scope of its own cannot unilaterally write into shared memory at all.

This does not silence the worker — it changes *how* its influence travels. An agent without authority over a scope influences that scope **indirectly**: by producing evidence. Repeated, corroborated contributions accumulate weight, and an agent that does hold authority can ratify them into broader reach. Influence flows upward through evidence and ratification, never through unilateral assertion.

The result is the resolution of the central tension. Every agent can influence shared memory — that is the whole point of the system — but the breadth of influence is governed by authority, so no single agent can corrupt what the fleet collectively holds to be true.

### Where authority grounds: the operator

One question remains: what gives the *broadest* scope its authority? Nothing inside the fleet can — every scope's authority is derived from the level above it. The chain grounds outside the system, in the **operator**: the human who defined the fleet in the first place. The operator is best understood as an implicit stratum above the broadest scope — not a special mechanism, but the top of the same structure. Like any stratum, what the operator's layer sends downward is **directives**, and the ordinary precedence rule is all that is needed: a fleet-wide native directive cannot contradict an operator directive for the same reason a team directive cannot contradict a fleet-wide one — nothing outranks the source of its own authority.

Three things distinguish the operator layer, and all three follow from its position rather than from special rules:

- **It is not judged.** Judgment is how *delegated* authority is exercised; the operator's authority is not delegated. Its acts are still recorded — accountability applies to everyone.
- **It is never rewritten.** Operator memory composes verbatim as its own labelled layer. A paraphrased ruling would make the human's authority probabilistic. It is, however, **judge-aware**: scope-managers see the operator memory that binds their scope when judging, and decline contributions that contradict it.
- **It is exempt from earned trust.** Outcomes cannot quietly erode a human ruling. Instead, outcomes that contradict operator memory are surfaced back to the operator, who can revise. The system may never outvote the operator — but it must be able to tell the operator it is wrong.

The operator also **reads everything** — every scope's working memory and record. Agents see only what reaches them; the operator sees the whole store, because verification and fast steering are the operator's job, and because the operator answers for the fleet as a whole. For the same reason, the operator may **correct any scope's memory directly** — superseding or retiring what is wrong — with every correction recorded under operator provenance. A scope's authority over its own memory is carried by the agents bound to it, and the operator may always exercise it in person. Its scope-manager — the judge, the operator's standing delegate — guards the scope's boundaries, refusing what contradicts what binds from above. The judge manages the scope's memory. It creates, rewords or retires a rule only on the explicit request of a session bound to that scope or of the operator, or when the rule's own end date has passed. Every change records who asked for it.

The bound: operator memory is constitutional, not operational. It should be small, rare, and mostly stable. An operator who steers the fleet day-to-day through the operator layer has replaced the self-correcting system this design exists to build; the health of a fleet can be read partly in how little constitutional memory it needs.

---

## Core concept 4: Composition over merging

Because memory is scoped and an agent inherits several scopes at once, a reader faces memory from multiple reaches simultaneously. The naive response is to merge it all into one flat pool. That is a mistake: merging destroys the information about where each piece came from and how far it reaches, which is exactly the information needed to resolve conflicts well.

Instead, an agent's memory is **composed**: presented as the layered set of scopes it inherits, each retaining its identity and reach, assembled into one coherent view at the moment of reading. Composition is a *mechanism* in service of sharing — it is how a scoped, hierarchical store presents itself to a single reader — not the purpose of the system.

A helpful analogy is variable scope in programming: a local context, an enclosing context, and a global context are all visible at once as a single namespace, each still identifiable as its own, yet no one "merges" them into a single undifferentiated bag. Shared fleet memory composes the same way — with one difference the analogy does not carry. An inner programming scope may shadow an outer one; an inner *fleet* scope may not. What reaches it from above is binding (Concept 5), so a narrower scope refines within an inherited directive rather than overriding it.

---

## Core concept 5: Precedence — directives versus context

Once composition keeps multiple reaches side by side, what a reader does when memory conflicts must be settled by rule. The key insight is that the right rule **depends on the kind of memory**, and the two kinds behave differently.

- **Directives** are binding decisions — what the fleet (or a part of it) has resolved to do or to treat as true. For directives, **broader authority wins.** A narrower scope inherits a directive and may refine within it, but may not contradict it. A worker's local belief cannot repeal a fleet-wide decision.
- **Context** is observation and working state — what is happening, what was just learned. Context does not cross scope boundaries by inheritance at all (Concept 2), so it never arrives from a competing scope to be ranked against. Its precedence rule operates *within* a scope: **the most recent observation wins**, and supersedes what it contradicts.

The asymmetry is the point. A directive reaches every descendant and outranks anything narrower; an observation stays home and is arbitrated only against the same scope's own earlier observations. What a reader receives from elsewhere that is neither of these — another scope's published knowledge — is non-binding by construction (Concept 8) and so enters no precedence contest: it is read as a report, attributed to its source, and weighed. The rule that must never bend is the one across kinds: **a piece of context never overrides a directive**, no matter how close or how recent. Distinguishing the two is what makes the composed view coherent rather than contradictory.

---

## Core concept 6: Provenance and earned trust

Because contributions vary in reliability, every piece of shared memory must carry its **provenance** — where it came from. Provenance is what makes accountability and recovery possible: if a source proves unreliable, its contributions can be identified and removed wholesale. It is also what lets retrieval weigh a claim from an authoritative source more heavily than the same claim from elsewhere.

Trust, unlike provenance, is **earned and revised.** Acting on a memory that leads to good outcomes should raise its standing; acting on one that leads to bad outcomes should lower it. Over time the store should self-correct, with reliable memory rising in influence and unreliable memory falling. This is a primary defense against contamination: a wrong contribution does not carry equal weight forever simply because it was written down. Trust attaches to memory items and bears on context only; a directive is never weighed down by outcomes — outcomes that contradict it are evidence to the authority that issued it, which may revise.

---

## Core concept 7: Forgetting

Memory that only grows eventually defeats the purpose of sharing it — it becomes slow, noisy, and full of claims that have expired. A shared memory system must forget on purpose.

There are several kinds of forgetting, and they are conceptually distinct:

- **Supersession** — newer memory replaces older memory on the same subject. The old version leaves active use but can be retained for accountability.
- **Decay** — memory that is rarely used or poorly trusted fades from relevance over time.
- **Retirement** — an authority deliberately withdraws a piece of shared memory.

These are not three flavours of the same act. Decay and supersession concern **relevance and currency**: the item was honestly held, and it stops being carried when it stops mattering or something newer covers it. Retirement, when it is a **correction**, concerns **truth**: the item should not have been held, and readers may have acted on it. That difference is not one of urgency — a fleet corrects what it notices, and no memory corrects what nobody notices — but of what is owed to whom. Decay owes nobody an announcement; a note that quietly stopped being interesting can quietly stop being carried. A correction owes notice to everyone the claim reached, for the reason Concept 8 gives: a reader who built on a claim cannot revise unless it is handed the retraction as evidence, and a claim that is merely absent looks the same as one that was never there. A system that treats correction as a species of decay will get the removal right and the notice wrong, which is the half that matters to everyone downstream.

A useful principle is to separate the **record** from the **working memory**: the raw history of what was contributed can be kept immutably for accountability and recovery, while the curated memory that agents actually read is allowed to forget. Forgetting then operates on the working view without destroying the system's ability to look back.

---

## Core concept 8: Publication — how memory crosses sideways

The concepts so far give memory two sanctioned directions of travel. Directives cross *downward*: an authority decides, descendants are bound. Evidence crosses *upward*: contributions are judged, and what proves out is ratified into broader reach. But fleets also need memory to travel *sideways* — between scopes where neither contains the other. One team needs another's interfaces, conventions, findings, status: knowledge that is wider than its home scope but narrower than the common ancestor, and informative rather than binding.

Neither existing direction serves this. Sharing a scope's entire working face is naive sharing wearing labels: internal memory is written for internal readers — half-formed hypotheses, dead ends, low-trust observations — and exporting it wholesale is exactly the contamination and relevance collapse this design exists to prevent. Ratifying into a common ancestor forces every sideways share to escalate into a claim it doesn't mean: binding force, and relevance to everyone under the ancestor.

The resolution is a third channel, **publication**: a scope exports a curated subset of its knowledge for outside readers, through a deliberate act of judgment by its own authority. Publication is the sideways twin of ratification — ratification widens *binding* reach upward through judgment; publication widens *read* reach sideways through judgment, adding no authority. Together the three channels close a single principle:

**Memory never crosses a scope boundary raw. It crosses downward through directives, upward through ratification, and sideways through publication — each a judged act by the responsible authority.**

Being judged into a scope's memory and being judged fit for outsiders are different judgments, because the audience differs: "true and useful for us" is not "ready for others to act on."

Publication carries obligations that follow from the concepts before it:

- **Non-binding, always.** A publication informs; it never binds a reader. The only path to binding beyond a scope's subtree remains ratification.
- **Published within believed.** A scope publishes from its own memory only; it cannot publish what it does not hold. When the source memory is superseded or retired, its publication follows.
- **Trust flows home.** Outcomes from readers acting on a publication feed back to the source memory — otherwise self-correction (Concept 6) is severed at exactly the boundary where errors travel farthest.
- **Attribution survives condensation.** Memory that entered a scope from another's publication stays attributed to its source — "according to X" — not only when views are composed (Concept 4) but through every rewrite of the reader's own memory. Provenance that dissolves in summarization is provenance lost.
- **Attribution is a live claim, not a historical note.** "According to X" asserts that X stands behind the claim *now*. When X withdraws it, the attribution is no longer true and must go — and the claim goes with it, unless the reader re-grounds it on evidence of its own. Re-grounding is ordinary supersession inside the reader's memory: the attributed item is replaced by one the reader holds on its own account. Dropping the label while keeping the claim on no ground of one's own is not re-grounding; it is laundering, and it is how a retracted claim comes back as an echo.
- **No echo.** A publication never counts as corroboration for its own source. Wherever ratification weighs corroboration, corroboration must be provenance-independent — or one scope's hypothesis, republished by another, returns dressed as consensus. Independence is a property of the *evidence*, not of who first said the words: a reader that has re-grounded a claim on its own outcomes corroborates it genuinely, even if the claim originated with the scope now reading it back.
- **Forgetting, with extra force.** A stale publication contaminates other teams, not just its own. Withdrawal must be possible and must actually stop readers from acting on it. Because a publication never binds, a withdrawal cannot reach into a reader's memory and delete; it reaches the reader as *evidence* — the fact and identity of what was withdrawn, a reason if the source chooses to give one — and the reader's own authority revises. The new face alone is not enough: a claim that is merely absent looks the same as one that was never there, and a reader cannot act on a retraction it was never handed.

Publication is demand-driven, not a duty. A scope nobody needs to read from is not failing by staying quiet; the system's job is to make publish-and-subscribe wiring legible enough that unmet demand is visible when it exists.

---

## The system as a living equilibrium

Putting the concepts together, shared fleet memory is not a static store that fills up. It is a **moving equilibrium.**

Knowledge flows **upward**: an observation made in a narrow scope, once corroborated and ratified, consolidates into broader reach — narrow becomes wide, transient becomes durable. Knowledge flows **sideways**: published by one scope, read by others — curated, attributed, never binding. Knowledge fades **downward and out**: stale or distrusted memory is superseded, decays, or is retired. At any moment, what an agent reads is the current balance of these flows, scoped to its position and resolved by precedence.

This is the deeper answer to the original goal. The fleet improves not because memory accumulates, but because useful contributions propagate to where they are relevant, gain trust as they prove out, and displace what they supersede — all while authority and scope keep any single contribution from corrupting the whole. Shared memory, contributed safely, is what lets a fleet's performance compound.

---

## Summary of the core ideas

| Concept | The question it answers |
| --- | --- |
| Scope | How far does a piece of memory reach? |
| Visibility through inheritance | What memory can a given agent see? |
| Authority and controlled contribution | What may an agent assert, and how far? |
| Composition over merging | How are multiple reaches presented to one reader? |
| Precedence (directives vs. context) | When memory conflicts, which wins? |
| Provenance and earned trust | How reliable is a piece of memory, and who is accountable? |
| Forgetting | How does memory stay relevant over time? |
| Publication | How does memory travel sideways, without authority? |

The throughline: **a fleet should share memory so its performance compounds, and the entire difficulty — and therefore the entire design — is letting every agent contribute to that shared memory without letting any agent corrupt it.**
