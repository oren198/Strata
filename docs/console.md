# The Console

The Console is the local, browser-based operator view that ships with Strata
(`strata start`, then open `http://127.0.0.1:8000/`). It runs entirely
against your own machine — no external service, no account, nothing hosted.
It opens on the graph. The top bar links to the graph, to History, to Fleet, to Settings and to
Health, and counts what waits for you in "Needs you". A click on a scope opens its panel beside the
graph.
The pages are described below: what
each shows, where the number comes from, and what it proves.

The Console uses the local API of `strata start`. Every write it makes is an operator's act, and
nothing in the engine (the judge, the MCP server, the CLI) depends on it.

Each page and each open panel has its own address after `#`, such as `#graph/<scope>`,
`#history/<id>` or `#needs-you`, so you can reload it or bookmark it. Back and Forward move between
them.

`strata start` checks every request to that API: a request that another web page caused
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

**Add a scope**, above the graph, opens that form on the Fleet page. **List** also shows what waits
for you in each scope. When the graph is taller than the window, it says that there are more scopes
below.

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
  context shows as "source not recorded" until it is rewritten. **The review pass found**, with a
  count, lists what the review pass reported about the scope's own items: the first five, then
  **Show all**, each with a link to its history. It is read only: the scope's agents handle these.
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

## Needs you

Every fault and every decision that waits for you: **Faults** first, then **Waiting for you**, each
ten at a time with **Load more**. **Waiting for you N** at the top jumps past the faults. You can
filter by scope and by kind. Each button does what its command does, as you, after a confirmation.
The buttons that call the judge are off when the server has no judge key.

A scope with rules that are accepted, in no summary and never retired has one line in **Waiting
for you**, with the kind filter **Rules in no summary**. **See them** opens the scope's panel, and **Seen** takes the line off until the review
pass reports a rule that was not in it.

## History

What left memory, or never got in, and why. The only thing you can change here is to bring back a
retired directive. The scope filter at the top applies to everything on the page. With more than
eight scopes it is one button, **Filter by scope (N)**, with a search box. Needs you and Health
filter scopes the same way.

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

## Health

A day-by-day view of the last 7, 30 or 90 days: what sessions did (contributed, closed with nothing
to record, or read and gave nothing back), judge use, notes, and how fresh each scope is. It reads
when you open it or change the period.

**Freshness, worst first** ranks every active scope by how many sessions have read it since anything
new was accepted into it, and says when it last learned. Its state is "Fresh", "Stale" (read since
it last learned), "No summary yet" (it has learned, but has no summary) or "No memory yet" (it never
learned anything). A big number means agents keep leaning on memory
nobody has updated. These counts look back 30 days, whatever period is picked.

**Judge use** shows today's tokens against the daily limit, and calls, tokens and cost by day,
scope and call kind. Cost appears only when a price is set for the model. `strata stats judge`
prints the same numbers, and the days before the period on the page. Nothing on this page writes,
and nothing calls the judge.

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

**Replace directive** and **Retire directive** let the operator correct a
scope's own directive in person, going around the automatic scope-manager
judgment for that one directive. Both are in the details of a directive in the
scope's panel; there is no separate "operator mode" to switch on first,
because a local Console has exactly one user, and that user is the operator.

Each action opens a dialog before anything is written, and the dialog **is**
the confirmation: it shows the directive as it is now and what it becomes (a
retire says that it stops binding agents but is not deleted), asks for a
reason, and requires an explicit click on **Replace directive** or **Retire
directive**. Nothing fires from a single click on the row itself. Both actions call the same library functions the command line uses
(`strata operator supersede` / `strata operator retire`) under the same
cross-process per-scope lock, so a correction made from the Console and one
made from the CLI go through the identical path.

Because the Console can now write, the badge beside the name **Strata** reads
`operator`, not `read-only` — that badge is the standing signal that this is
a local, single-operator surface that can make changes, not a warning that
something is misconfigured.

Retired directives are listed in the scope's **Holds** tab. All those recorded since version 1.25
are there; of older ones, only the newest.

A retired directive has **Bring it back…** beside it, there and in History: it asks for a reason
and does what `strata operator restore-directive` does. Where the engine would refuse, the page says
why.

## Fleet

The Fleet page changes the fleet without editing YAML: **Scopes** (**Add a scope**, **Who decides**,
**Reload now**, and each scope's **Change** menu), **Skills** (read, edit and add skill files),
**Applied changes**, and **Fleet file**. A form shows what will change before you apply it.

Changes that sessions proposed wait in "Needs you". Apply and Reject act as the operator, and a
request cannot name a scope to apply as. A change a scope already owned was applied when it was
proposed and does not appear there.

"Applied changes" shows each applied act, read-only. Its events and conflict
lines are the ones `events_for_act` and `structure_conflict_lines` report. Nothing there is judged,
and nothing there emits a change event. The operator re-runs emission with `strata fleet reemit`.

**Agents see** shows the `annotation` the engine put on an own directive in the self layer. The
Console does not derive that line.

### Editing the fleet file

**Fleet file**, the last section of the Fleet page, is a text editor over the
raw `fleet.yaml`, comments and blank lines and all. The file stays the source
of truth, and what you type is exactly what gets written back, byte for byte.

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

## Settings

Every setting in effect, grouped, with **Find a setting** and a count of those changed from the
default. **Save** writes `.strata/config.toml` and keeps the old file as `config.toml.bak`. Some
settings take effect after a restart, and the page says which. Keys, addresses, commands and file
paths are read only here. **This browser** holds dark mode and the graph's spacing.
