// ─────────────────────────────────────────────────────────────────────
// Strata · what happened to one thing: the panel that the History page (history.jsx) opens beside
// its lists. A directive or a note is shown with its whole chain, from the first text through every
// replacement; a line of context with the notes it rested on.
//
// Where the record does not say why something left, this says exactly that and names no cause.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { useRead, useEscape, Part, plural, nameOf, EntryId, Pairs, Stamp, leftText, whoIs, replacedBy } = window.SCOPE_PARTS;

  const NOT_KNOWN = "The record can't say whether this is still in memory";
  const inFleet = (state, id) => state.scopes.some((scope) => scope.id === id);

  function Day({ at }) {
    if (!at) return <span className="ds-muted">No date on record</span>;
    return <time dateTime={at} title={exactTime(at)}>{dayOf(at)}</time>;
  }

  // ── Words for a row of GET /left-memory ────────────────────────────
  // The raw name of the error stays in the row's history.
  const TOO_LATE = "The judge didn't answer in time, so there is no decision.";

  const NOT_ADDED = "Accepted; nothing was added to memory."; // where there is room for it
  const BECAME = {
    removed: { label: "Removed", tone: "info" },
    declined: { label: "Declined", tone: "warn", why: "Declined by the scope's judge" },
    rejected: { label: "Rejected by you", tone: "warn", why: "Rejected in your review" },
    lapsed: { label: "Lapsed", tone: "info", why: "Lapsed while it was held for your review" },
    judge_failed: { label: "Judge failed", tone: "bad", why: "The judge failed on it, so there is no verdict" },
    dismissed: { label: "Closed unjudged", tone: "info", why: "Closed before the judge looked at it" },
    not_added: { label: "Nothing added", tone: "info", why: NOT_ADDED },
  };
  const KIND = { directive: "Directive", context: "Context", context_line: "Context line" };

  function unexplained(row) {
    return row.state === "removed" && [null, "rewrite", "unexplained"].includes(row.removed_by);
  }

  // { why, more }: the cause in plain words, and what the record adds to it.
  function causeOf(state, row) {
    const kept = row.kind === "context_line" && row.reason === "replaced"; // the engine's word for it
    const by = row.state === "dismissed" && row.by ? whoIs(state, row.by) : null;
    return {
      why: row.replaced_by ? replacedBy(state, row.replaced_by_scope)
        : row.state === "not_added" ? `${NOT_ADDED} ${row.state_note}`.trim()
        : row.state === "removed" ? leftText(row.removed_by, row.kind) : BECAME[row.state].why + (by ? `, by ${by}` : ""),
      more: kept ? "The line itself stayed, but no longer rests on all of its notes." 
        : row.state === "judge_failed" && /Timeout/.test(row.reason || "") ? TOO_LATE : row.reason,
    };
  }

  // ── The steps of a history ─────────────────────────────────────────
  const VERDICT = {
    accept_as_directive: "Accepted as a directive",
    accept_as_context: "Accepted as context",
    decline: "Declined",
  };
  const REVIEW = {
    held: ", and held for your review", approved: ", and approved by you after it was held",
    rejected: ", then rejected by you while it was held", lapsed: ", then lapsed while it was held",
    kept_context: ", then kept as context by you while it was held",
  };
  const ACTS = {
    held_approve: "You approved it", held_reject: "You rejected it", held_keep_context: "You kept it as context", rejudge: "You had it judged again",
    settle: "You marked it as handled", retire_directive: "You retired it", replace_directive: "You replaced it",
    use_sent_text: "You put the text back as it was sent", publish_back: "You published it again",
  };

  // One step of GET /history/{id} as { type, title, facts, text }; `facts` are said after its time.
  function sayStep(state, step, nth) {
    const by = step.by && whoIs(state, step.by);
    switch (step.step) {
      case "sent":
        return { title: nth ? `Replacement ${nth} sent` : "Sent", facts: [by], text: step.text };
      case "judged":
        return { title: (VERDICT[step.decision] || step.decision) + (REVIEW[step.disposition] || ""), facts: [by, step.reason] };
      case "stored":
        return { title: "Stored in other words than it was sent", facts: [], text: step.text };
      case "superseded":
        return { title: replacedBy(state, step.by), facts: [<code key="ref">{step.ref}</code>] };
      case "retired":
      case "lapsed":
        return { title: step.step === "lapsed" ? "Lapsed on its end date" : "Retired", facts: [by, step.reason] };
      case "restored":
        return { title: "Restored", facts: [by] };
      case "dropped":
        return { title: "Left memory", facts: [leftText(step.by), step.reason === "replaced" ? null : step.reason] };
      case "not_added":
        return { title: NOT_ADDED, facts: [step.note] };
      case "gap":
        return { type: "gap", title: leftText("unexplained"), facts: [] };
      case "operator_action":
        return { title: ACTS[step.action] || `You acted on it: ${step.action.replace(/_/g, " ")}`, facts: [step.reason] };
      case "outcome":
        return { title: "Outcome reported", facts: [by], text: step.text };
      default:
        return { title: step.step.replace(/_/g, " "), facts: [by, step.reason], text: step.text };
    }
  }

  // A removal that names an act which is already a step of the same moment says nothing new.
  function told(steps) {
    const acts = new Set(steps.filter((s) => s.step !== "dropped" && s.ref).map((s) => `${s.ref} ${s.at}`));
    return steps.filter((s) => s.step !== "dropped" || !acts.has(`${s.ref} ${s.at}`));
  }

  // What the history has no step for: the judge's failures, and how a note ended that never got a
  // verdict or was held. The second is on the row that was opened, with its date.
  function moreSteps(state, member, row) {
    const failed = ((member.entry && member.entry.judgment_attempts) || []).map((a) => ({
      at: a.attempted_at, type: "fault", title: "The judge failed on it", facts: [a.error_class, a.message],
    }));
    const ended = row && row.id === member.id && ["rejected", "lapsed", "dismissed"].includes(row.state);
    const standing = member.entry && member.entry.state;
    if (ended) {
      failed.push({ at: row.at, title: BECAME[row.state].label, facts: [row.by && whoIs(state, row.by), row.reason] });
    } else if (standing && standing.state === "dismissed") {
      failed.push({ at: null, title: BECAME.dismissed.label, facts: [standing.dismissed_reason] });
    }
    return failed;
  }

  function stepsOf(state, members, row) {
    const all = members.flatMap((member, nth) => [
      ...told(member.history.steps).map((step) => ({ at: step.at, sender: step.step === "sent" && member, ...sayStep(state, step, nth) })),
      ...moreSteps(state, member, row),
    ]);
    // oldest first; what has no date comes last, as in the engine's own history
    const time = (step) => (step.at ? parseTime(step.at).getTime() : Infinity);
    return all.map((step, i) => ({ step, i }))
      .sort((a, b) => (time(a.step) === time(b.step) ? a.i - b.i : time(a.step) - time(b.step)))
      .map(({ step }) => step);
  }

  // Who sent it, from the record entry: the skill, the session, and the mark of what came over HTTP.
  function Sender({ member, onEntry }) {
    const sent = member.entry && member.entry.contribution;
    return (
      <React.Fragment>
        {sent && sent.contributor.skill && ` · ${sent.contributor.skill}`}
        {sent && ` · session ${sent.contributor.session_id}`}
        {" · "}<EntryId id={member.id} onEntry={onEntry && ((id) => onEntry(member.history.scope_id, id))} />
        {sent && sent.received_via && <span className="history-mark" data-testid="received-via">{receivedViaMark(sent.received_via)}</span>}
      </React.Fragment>
    );
  }

  // { sentence, tone }: whether the last text of a chain is in memory now, when that can be said.
  function nowOf({ history, entry }) {
    const judged = history.steps.find((step) => step.step === "judged");
    const admitted = judged && judged.decision !== "decline" && [null, undefined, "approved", "kept_context"].includes(judged.disposition);
    if (admitted) {
      if (history.in_summary === null) return { sentence: `${NOT_KNOWN}.`, tone: "warn" };
      return history.in_summary ? { sentence: "It is in memory now.", tone: "ok" } : null;
    }
    const waits = entry && ["pending", "held"].includes(entry.state.state);
    if (waits) return { sentence: "It is not in memory: it still waits for a decision.", tone: "info" };
    if (entry && entry.state.state === "judge_failed") return { sentence: "It is not in memory: it has no verdict yet.", tone: "info" };
    return { sentence: "It never got into memory.", tone: "info" };
  }

  // ── The chain ──────────────────────────────────────────────────────
  // The most notes of one chain that are read, so that a very long one can't hold the page up.
  const MOST = 40;

  async function readNote(id) {
    const history = await STRATA_STORE.fetchItemHistory(id);
    // The entry names what this one replaced. It can't be read for a scope that left the fleet.
    const entry = await STRATA_STORE.fetchRecordEntry(history.scope_id, id).catch(() => null);
    return { id, history, entry };
  }
  const replacements = (note) => note.history.steps.filter((s) => s.step === "superseded").map((s) => s.ref);
  function replaced(note) {
    const ids = (note.entry && note.entry.contribution.supersedes) || "";
    return ids.split(",").map((id) => id.trim()).filter(Boolean);
  }

  // Every note that replaced another, from any one of them: { members, oldest first; unread }. What a
  // note names as replaced counts only when the other's own history says that it was: a note that was
  // turned down replaced nothing.
  async function chainOf(id) {
    const known = new Map([[id, { ...(await readNote(id)), rank: 0 }]]);
    const unread = [];
    let next = [id];
    while (next.length) {
      const asked = new Map();
      for (const from of next) {
        const note = known.get(from);
        replacements(note).forEach((ref) => asked.set(ref, note.rank + 1));
        replaced(note).forEach((ref) => asked.set(ref, note.rank - 1));
      }
      const fresh = [...asked].filter(([ref]) => !known.has(ref) && !unread.includes(ref));
      const room = fresh.slice(0, MOST - known.size);
      unread.push(...fresh.slice(room.length).map(([ref]) => ref));
      const read = await Promise.all(room.map(([ref, rank]) => readNote(ref).then((note) => ({ ...note, rank }), () => ref)));
      next = [];
      for (const note of read) {
        if (typeof note === "string") unread.push(note);
        else if ([...known.values()].some((one) => replacements(one).includes(note.id) || replacements(note).includes(one.id))) {
          known.set(note.id, note);
          next.push(note.id);
        }
      }
    }
    const sent = (note) => note.history.steps.find((s) => s.step === "sent").at;
    const members = [...known.values()].sort((a, b) => (sent(a) === sent(b) ? a.rank - b.rank : sent(a) < sent(b) ? -1 : 1));
    return { members, unread };
  }

  // row: the row that was opened, for what only it knows. alone: without what the note replaced and
  // what replaced it.
  function FullHistory({ state, id, row, alone, onEntry }) {
    const read = useRead(async () => {
      try {
        return alone ? { members: [await readNote(id)], unread: [] } : await chainOf(id);
      } catch (err) {
        if (err.status === 404) return { members: [], unread: [] };
        throw err;
      }
    }, [id, alone]);
    return (
      <Part read={read} what="its history">
        {({ members, unread }) => {
          if (members.length === 0) return <p>There is no item with this id.</p>;
          const now = nowOf(members[members.length - 1]);
          const steps = stepsOf(state, members, row).map((step, i) => {
            const facts = step.facts.filter(Boolean);
            return {
              id: i, type: step.type, title: step.title, text: step.text,
              meta: (
                <React.Fragment>
                  {step.at ? <Stamp at={step.at} /> : "The record has no date for it"}
                  {facts.map((fact, n) => <React.Fragment key={n}> · {fact}</React.Fragment>)}
                  {step.sender && <Sender member={step.sender} onEntry={inFleet(state, step.sender.history.scope_id) ? onEntry : undefined} />}
                </React.Fragment>
              ),
            };
          });
          return (
            <div data-history={id}>
              {members.length > 1 && <p className="ds-muted">{plural(members.length, "text")} in all, each of which replaced one before it.</p>}
              <DS.Timeline steps={steps} />
              {unread.length > 0 && (
                <p className="ds-tone-warn">Part of this chain is not shown: {unread.join(", ")}.</p>
              )}
              {now && <p className={`ds-tone-${now.tone}`}>{now.sentence}</p>}
            </div>
          );
        }}
      </Part>
    );
  }

  // ── The panel ──────────────────────────────────────────────────────
  function ScopeName({ state, id, onScope }) {
    if (!inFleet(state, id)) return <span>{id} (no longer in the fleet)</span>;
    return <button type="button" className="ds-link" onClick={() => onScope(id)}>{nameOf(state, id)}</button>;
  }

  // What left, as its row says it.
  function Row({ state, row, onScope }) {
    const { why, more } = causeOf(state, row);
    const became = BECAME[row.state];
    return (
      <React.Fragment>
        <p>
          <DS.StateLabel state={became.tone}>{became.label}</DS.StateLabel>{" "}
          <span className="ds-muted">{KIND[row.kind] || row.kind} of <ScopeName state={state} id={row.scope_id} onScope={onScope} /> · <Day at={row.at} /></span>
        </p>
        {row.text ? <p className="scope-full">{row.text}</p> : (
          <p>
            <span className="ds-muted">What left was not recorded before version 1.25.</span>
            {row.note_text && <React.Fragment> The note as sent: <span className="scope-full">{row.note_text}</span></React.Fragment>}
          </p>
        )}
        <p className={unexplained(row) ? "ds-tone-warn" : undefined}><b>{why}.</b></p>
        {more && <p>{more}</p>}
        {row.stands && <p className="ds-tone-ok">It is back since, and binds again.</p>}
        <Pairs sentences={row.sentences} />
      </React.Fragment>
    );
  }

  // item: { row }, a row of the list, or { id }, a directive or note that a link named.
  function HistoryPanel({ state, item, onClose, onScope, onEntry }) {
    useEscape(onClose);
    const { row } = item;
    const line = row && row.kind === "context_line";
    const notes = line ? row.rests_on.filter((id) => id.startsWith("c_")) : [];
    const title = (row && row.subject) || (row ? KIND[row.kind] || row.kind : "Full history");
    return (
      <DS.Panel title={title} onClose={onClose}>
        <div className="scope-panel history-item">
          {row && <Row state={state} row={row} onScope={onScope} />}
          {!line && <DS.Section title="Full history"><FullHistory state={state} id={row ? row.id : item.id} row={row} onEntry={onEntry} /></DS.Section>}
          {line && notes.length === 0 && <p className="ds-muted">Which note this line came from was not recorded.</p>}
          {notes.map((id) => (
            <DS.Section key={id} title="The note it rested on"><FullHistory state={state} id={id} alone onEntry={onEntry} /></DS.Section>
          ))}
        </div>
      </DS.Panel>
    );
  }

  window.HISTORY_PARTS = { BECAME, KIND, Day, causeOf, unexplained, inFleet, HistoryPanel };
})();
