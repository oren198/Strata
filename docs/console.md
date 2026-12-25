# The Console

The Console is the local, browser-based operator view that ships with Strata
(`strata start`, then open `http://127.0.0.1:8000/`). It runs entirely
against your own machine — no external service, no account, nothing hosted.
It opens on the graph. The top bar links to the graph, to History, to Fleet
and to Settings, and its **Earlier pages** menu holds the pages that 1.26 has not
rebuilt yet: **Freshness**, **Fleet changes**, **Judge usage**, **Held** and
**Edit fleet**. A click on a scope opens its panel beside the graph.
**Operator corrections** (the "Replace" / "Retire" actions) are in the
details of a directive there. The pages are described below: what each
shows, where the number comes from, and what it proves.

The Console's endpoints (`GET /scopes/{id}/declines`, `GET /staleness`,
`GET /scopes/{id}/knowledge`, `GET /directives/{id}/binds`,
`GET /removals`, `GET /left-memory`, `GET /history/{id}`,
`GET /scope-starts`, `GET /search`,
`GET /scopes/{id}/record`, `GET /scopes/{id}/record/{contribution_id}`,
`GET /scopes/{id}/perspective`, `POST /scopes/{id}/directives/{id}/supersede`,
`POST /scopes/{id}/directives/{id}/retire`, `GET /fleet`,
`POST /fleet/validate`, `PUT /fleet`) exist to serve the Console.
Nothing in the engine — the contribute/judge path, the MCP server, the CLI —
depends on any of them. They are additive reads (and, for the last four, an
explicit in-person write) layered on top of the same stores the engine
already uses.

`strata start` checks every request to these endpoints: a request that another web page caused
your browser to send is refused, and so is a `Host` that is not this machine's own network. With
`--require-token` every endpoint also needs a token, which the link `strata start` prints carries
after `#`; the page keeps it in the tab's session storage. [Who can reach the
Console](https://github.com/oren198/Strata/blob/main/REFERENCE.md#who-can-reach-the-console) has the
details and what stays open.

## The graph

One lane for each layer, top to bottom, with every scope in its layer's
lane. Arrows point the way knowledge flows: a solid arrow from a parent to
its child, a dotted arrow from the scope that publishes to the scope that
reads it. Drag a scope to move it in its lane, and use **Layout** to change
the spacing.

Two lenses show the same scopes differently:

- **Knowledge**: how many directives and context notes each scope holds. A
  scope whose count can't be read shows no number, never 0.
- **Activity**: when each scope last accepted something. The colour fades
  with the time since then, and a scope that never learned anything has a
  dashed outline.

**List** shows the same scopes as a table, each under its parent. Point at a
scope, move to it with Tab, or hold it on a touch screen to see its full
name, its purpose and its first directives. A click opens the scope's panel
beside the graph. A long name is cut in the middle, and two scopes never get
the same cut name.

When the backend refuses a request, the page shows the reason the backend
gave. "Can't reach the Strata backend" appears only when there is no usable
answer.

## A scope's panel

Five tabs hold everything about one scope. Each tab, section and row can be
reached with the keyboard, and Esc closes the panel. A long list shows its
first rows and a "Show all" button with the full count.

- **Holds**: what the scope knows now. Its directives, with an end date where
  one is set; its context by subject; what may no longer be needed, and why;
  and what was retired, by whom, when and why. Context with no subject is
  grouped by the reason it has none. On a fleet from before 1.25, older
  context shows as "source not recorded" until it is rewritten.
- **Agents see**: exactly what an agent of this scope reads, in the same order
  and words that the MCP server gives it. Each part says whether it binds and
  about how large it is. Changes the scope's judge has not looked at yet, and
  agents' reports about your own directives, are listed here in full.
- **Publishes**: what the scope publishes now and what each item rests on, who
  reads it, what a correction withdrew, and earlier acts. **Restore** needs a
  reason. **Keep withdrawn** is final, so it asks you to confirm.
- **Record**: the record, described below.
- **About**: the scope's name, id, layer, colour and description, the scopes
  it is connected to, when it last learned something, how many sessions read
  it, and its word budget with where that number is set. A scope without a
  description is marked, with the command that adds one.

A click on a directive opens its details: the full text, the sent text beside
the stored text when they differ, the engine's note, and the scopes it binds,
which are lit on the graph at the same time. If someone else has replaced or
retired it since the page was read, the dialog shows why your change was
refused, and the panel is read again.

The sizes are an **estimate**: characters divided by four. They compare the
parts with each other. They are not a tokenizer's count or a cost.

## Search

The box in the top bar searches every scope: directives, context, what is
published, and notes that are only in the record. Results are grouped, each
group with its count, and the scopes that hold a match are filled on the
graph. A query has 2 to 200 characters. A word that matches a great deal
shows the newest results of each kind, and says how many there are.

## History

What left memory, or never got in, and why. The page only reads. The chips at
the top pick one scope, for everything on the page.

- **Life of each scope**: a bar from the day a scope started until now. The
  whole time fits in the width, and the dates above it follow its length:
  days, months, quarters or years. With one scope picked, each of its
  directives has a bar of its own, with the cause at its end: the first 10,
  and the rest with **Show all**.
- **Left memory or never got in**: one list, newest first, of what was
  removed, what the judge declined, what you rejected, what lapsed while it
  was held for you, notes the judge failed on, and notes that were **closed
  unjudged**. Each kind is a filter with its count, and **From** and **Until**
  limit the days, in your own time zone. The page says how many rows there are and
  **Load more** brings the next 50. What it can't place it counts under the
  list: a note that left at a time nobody recorded, when days are chosen, and
  an accepted note of which the record can't say whether it is still in memory.
- **Month by month**, with one scope picked: what came into its memory, on
  the day it was sent, and what left, on the day it left.

A click on a row opens the item's full history: what was sent and by whom,
the verdict with its reason, and each later act. For a directive it is the
whole chain, from the first text through every replacement, whichever of them
you opened. **Full history** in a directive's details on the scope panel, and
the box at the top of the page, which takes the id of a directive or a note,
lead to the same place. Where nothing recorded why something left, it says
"Left memory; no act records why", and never guesses. For a context line, each
sentence that left stands beside the closest one that is there now. That is
for you to compare, and doesn't say that the content survived.

With one scope picked, the list also has a mechanical counter: the number of
sessions that read this scope inside the staleness window and closed out
having recorded nothing. This is **not** a count of declines of this scope.
The underlying data has no way to say that: a session's "nothing to record"
closeout is a fact about the session, not about which scope it was reading
when it decided that. So the page says exactly that, and never adds it to the
declines.

The same answers come from `strata left-memory`, `strata history <id>` and
`strata scope-starts`.

## Freshness

Every active scope, ranked worst-first by how many sessions have read it
since anything new was accepted into it. A scope with no summary yet is
marked "No memory yet"; a scope with zero reads since its last accepted
contribution is "Fresh"; anything else is "Stale". A big number here means
agents keep leaning on memory nobody has updated.

The view offers a 7 / 30 / 90 day window and accepts any window of 1 day or
more (there is no upper limit). **Session-state files here currently have no
retention policy** — they are never pruned — so a very large window reaches
back as far as those files go. This is flagged as a known future concern, not
a defect: nothing today deletes old session state, so nothing today bounds
how far back a large window can look.

Above the scope list, a three-way count — **contributions**, **closeouts**,
**silent readers** — summarizes what sessions did inside the window. All
three numbers count **sessions**, not events and not agents: a session that
contributed counts once in "contributions" even if it wrote several
contributions; a session that closed out having nothing to record counts
once in "closeouts"; a session that read the scope and did neither counts
once in "silent readers." The three buckets are disjoint and sum to the
total number of sessions active in the window. (There is no agent registry
in this engine, which is why this differs from a count of distinct agents.)

## Record

One scope's append-only contribution record, newest first, in the **Record**
tab of its panel. Each entry has its state in plain words: "Accepted as
directive," "Accepted as context," "Declined," "Judgment failed," "Held for
your review" and so on. A click opens the full text with the judge's words,
who sent it and in which session, failed attempts, and what became of a note
that was shortened or reworded: each sentence that left beside the closest
one that is there now, with no claim that they mean the same. Nothing here is
ever edited or deleted; this is a read over the same record the engine writes
to on every contribution.

What the engine writes itself, such as a notice that a directive above this
scope was replaced, is said in plain words. A click also shows its own text.

Filters show the accepted, declined and waiting entries, replacements,
pending refreshes and the engine's own notes. **Removed** lists what left the
scope's memory and why. The tab shows how many entries are loaded out of the
total, and **Load older entries** gets the rest.

## Operator corrections

Two actions — **Replace directive** and **Retire directive** — let the
operator correct a scope's own directive in person, going around the
automatic scope-manager judgment for that one directive. Both are always
available in the details of a directive in the scope's panel; there is no separate "operator
mode" to switch on first, because a local Console has exactly one user, and
that user is the operator.

Each action opens a dialog before anything is written, and the dialog **is**
the confirmation: it shows the directive as it is now and what it becomes (a
retire says that it stops binding agents but is not deleted), asks for a
reason, and requires an explicit click on **Replace directive** or **Retire
directive**. Nothing fires from a single click on the row itself. Both actions call the same library functions the command line uses
(`strata operator supersede` / `strata operator retire`) under the same
cross-process per-scope lock, so a correction made from the Console and one
made from the CLI go through the identical path.

Because the Console can now write, the badge in the top-right corner reads
`operator`, not `read-only` — that badge is the standing signal that this is
a local, single-operator surface that can make changes, not a warning that
something is misconfigured.

Retired directives stay visible in the scope's **Holds** tab, but that list
is capped at the 50 most recent retirements for the scope — older ones stay
in the record and are still retired, they just drop off this list.

## Fleet changes

The "Fleet changes" tab lists structure changes that are waiting for the
operator: a new scope, a re-parent, a reference edge, a removal, a
description. Apply and Reject act as the operator. A request cannot name a
scope to apply as. A change a scope already owned was applied when it was
proposed and does not appear here.

Below the pending list, each applied act is shown read-only. Its events
and conflict lines are the ones `events_for_act` and
`structure_conflict_lines` report. Nothing on this tab is judged, and
nothing here emits a change event. The operator re-runs emission with
`strata fleet reemit`.

**Agents see** shows the `annotation` the engine put on an own directive in
the self layer. The Console does not derive that line.

## Judge usage

The "Judge usage" tab shows judge calls, tokens, and cost grouped by day,
scope, and call kind — the same numbers as `strata stats judge`. It also
shows the daily token cap and today's usage. Cost appears only when a
price is configured for that model. Nothing on this tab writes, and
nothing here calls the judge.

## Editing the fleet

**Edit fleet**, in the "Earlier pages" menu, opens a text editor over the
raw `fleet.yaml` — comments, blank lines, and all. This is deliberately
not a form: the file stays the source of truth, and what you type is exactly
what gets written back, byte for byte. Structured add-a-scope forms may come
later, layered on the same endpoints; today, editing the fleet in the
Console and hand-editing `.strata/fleet.yaml` in a text editor produce the
identical file.

**Validate** is a free dry run: it sends the text to `POST
/fleet/validate`, which loads it through the exact same code path `strata
bootstrap` uses — never a separate reimplementation of the invariant checks
— and reports either the resulting scope/edge counts or the first invariant
it violated, in plain language. Nothing is written either way.

**Save** does four things in order, every time:

1. **Validate** the submitted text again (the same check Validate runs) — a
   fleet that fails to load is never written, full stop.
2. **Check the etag** — a hash of the fleet file's bytes taken when you last
   loaded or saved it — against the file's current bytes. A mismatch means
   someone or something else changed `fleet.yaml` since you started editing;
   the save is refused with a "reload and reapply your edit" message rather
   than silently overwriting that other change.
3. **Back up** the current file to `fleet.yaml.bak` before touching it.
4. **Write** the new text to a temp file and atomically replace the real
   `fleet.yaml` with it.

**This Console updates now** — every route that reads the fleet stats
`fleet.yaml` before serving (the same lazy reload this backend has always
used to pick up an out-of-band edit without a restart), so the graph, scope
counts, and everything else reflect the save on their very next read. What
does **not** update automatically is any agent session already running:
each one loaded the fleet at startup (ADR 0002) and keeps that copy until
you restart it — the Console repeats this after every save so it's never a
surprise.
