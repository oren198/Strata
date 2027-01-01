// ─────────────────────────────────────────────────────────────────────
// Strata · Needs you: every fault and every decision that waits (GET /attention), with the
// actions POST /attention/act runs. Each one is confirmed first.
// ─────────────────────────────────────────────────────────────────────


// What the dialog says will happen, per action.
const AFTER_ACTION = {
  held_approve: "It takes effect.",
  held_reject: "Nothing enters. Your reason is recorded.",
  held_keep_context: "It is stored as context, not as a rule. No rule changes.",
  publish_back: "It is in force again, as your directive.",
  use_sent_text: "The directive says what was sent, as your correction.",
  retire_directive: "It stops binding agents. The record keeps it.",
  dismiss_note: "It stays in the record, is not judged and no longer counts as waiting.",
  restore_publication: "The scope publishes it again.",
  dismiss_report: "The question is closed. Your reason is recorded.",
  retire_item: "It stops binding agents. The record keeps it.",
  snooze_candidate: "The directive stays. You are asked again after the days you set.",
  fleet_apply: "The fleet file changes.",
  fleet_reject: "The fleet stays as it is.",
  ack_alert: "The alert closes. It opens again if the condition holds.",
  mark_seen: "It leaves this list. The report stays in the record.",
  refresh: "The judge brings the scope up to date.",
  rejudge: "The judge decides the note again.",
  settle: "It leaves this list. Memory stays as it is.",
};

// Button labels on a held weaker-note card (#321).
const WEAKER_LABELS = {
  held_approve: "Store as a rule",
  held_keep_context: "Store as context",
  held_reject: "Decline",
};

async function fetchAttention() {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/attention`);
  if (!res.ok) throw new Error((await window.strataRefusalText(res)) || `HTTP ${res.status}`);
  return res.json();
}

async function fetchHeldWeaker() {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/review/held`);
  if (!res.ok) throw new Error((await window.strataRefusalText(res)) || `HTTP ${res.status}`);
  const data = await res.json();
  const byId = {};
  (data.items || []).forEach((h) => {
    if (h.weaker_than) byId[h.id] = h.weaker_than;
  });
  return byId;
}

// The list, read again on the refresh interval; `items` is null until it has been read.
function useAttention() {
  const [state, setState] = React.useState({ items: null, error: null });
  const reload = React.useCallback(
    () => fetchAttention().then(
      (d) => setState({ items: d.items || [], error: null }),
      (e) => setState((s) => ({ items: s.items, error: e.message })),
    ),
    [],
  );
  // one read per poll; the next is set only when this one has answered
  React.useEffect(() => {
    let timer = null;
    let cancelled = false;
    async function poll() {
      await reload();
      if (!cancelled) timer = setTimeout(poll, STRATA_STORE.REFRESH_INTERVAL_MS);
    }
    poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [reload]);
  return { ...state, reload };
}

const NO_JUDGE_KEY = "The server has no judge API key, so it cannot judge from here.";

// Whether the server holds a judge key; null when it cannot be told.
function useJudgeKey() {
  const [key, setKey] = React.useState(null);
  React.useEffect(() => {
    window.strataFetch(`${STRATA_STORE.getApiBase()}/settings`)
      .then((res) => res.json())
      .then((d) => setKey(d.settings.some(
        (r) => ["judge API key", "Anthropic API key"].includes(r.key) && r.value === "set",
      )))
      .catch(() => setKey(null));
  }, []);
  return key;
}

async function runAction(body) {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/attention/act`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.ok) return res.json().catch(() => ({}));
  const answer = await res.json().catch(() => ({}));
  const detail = answer.detail;
  throw new Error((detail && detail.detail) || detail || `HTTP ${res.status}`);
}

// Scope ids read as their names, as on the graph. Text in quotes is someone's words: it stays,
// except for fleet-change summaries whose quoted clause is the engine's own key/value payload.
function named(text, scopes, { includeQuotes = false } = {}) {
  const names = Object.fromEntries((scopes || []).map((s) => [s.id, s.name]));
  const swap = (part) => part.replace(/[A-Za-z0-9_-]+/g, (word) => (
    Object.prototype.hasOwnProperty.call(names, word) ? names[word] : word
  ));
  if (includeQuotes) return swap(text);
  return text.split(/("[^"]*")/).map((part, i) => (i % 2 ? part : swap(part))).join("");
}

// The engine's short form of a shrink, in plain words.
const NO_KEY_CONDENSE = "Approving this shorter version judges the waiting notes, and rejecting it condenses and judges them again, so both need a judge API key (set it in the environment or .env).";

function plain(text) {
  const held = /^(A shorter version of .+'s context is held for review): "a condensed context of (\d+) words \(from (\d+)\).*$/.exec(text);
  if (held) {
    return `${held[1]}: ${formatNumber(Number(held[2]))} words instead of ${formatNumber(Number(held[3]))}.`;
  }
  return text.replace(/(\d+) -> (\d+) words \(rule \w+\)/g, "The new version is much shorter: $2 words instead of $1.");
}

// What a held condensation would do to a scope's memory, with the two decisions on it.
function HeldView({ item, id, hasKey, onPick, onClose }) {
  const ref = React.useRef(null);
  const [state, setState] = React.useState({ held: null, error: null });
  React.useEffect(() => {
    if (ref.current && !ref.current.open && ref.current.showModal) ref.current.showModal();
    window.strataFetch(`${STRATA_STORE.getApiBase()}/held/${encodeURIComponent(id)}`)
      .then(async (res) => {
        if (!res.ok) throw new Error((await window.strataRefusalText(res)) || `HTTP ${res.status}`);
        return res.json();
      })
      .then((held) => setState({ held, error: null }), (e) => setState({ held: null, error: e.message }));
  }, [id]);
  const { held, error } = state;
  return (
    <dialog ref={ref} className="ds-dialog ds-held-view" onClose={onClose}>
      <h2 className="ds-title">Held for your review</h2>
      {error && <p className="ds-tone-bad">{error}</p>}
      {!held && !error && <DS.Loading />}
      {held && (
        <React.Fragment>
          <p><b>Held because</b> {plain(held.reason)}</p>
          <div className="ds-held-columns">
            <section>
              <h3>{`Now (${held.old_words} words)`}</h3>
              <div className="ds-pre">{held.current_context}</div>
            </section>
            <section>
              <h3>{`Proposed (${held.new_words} words)`}</h3>
              <div className="ds-pre">{held.proposed_context}</div>
            </section>
          </div>
          <div className="ds-held-notes">
            <h3>Notes it drops</h3>
            {(held.dropped_notes || []).map((n) => <p key={n.id}>{n.text} <small className="ds-muted">{n.id}</small></p>)}
            {!(held.dropped_notes || []).length && <p>None</p>}
          </div>
        </React.Fragment>
      )}
      {held && hasKey === false && item.actions.some((a) => a.spends) && (
        <p className="ds-muted">{NO_KEY_CONDENSE}</p>
      )}
      <div className="ds-actions">
        {held && item.actions.filter((a) => a.run).map((action) => (
          <button
            key={action.run} type="button" className="ds-btn" data-run={action.run}
            disabled={action.spends && hasKey === false} onClick={() => onPick(item, action)}
          >
            {action.label}
          </button>
        ))}
        <button type="button" className="ds-btn" onClick={onClose}>Close</button>
      </div>
    </dialog>
  );
}

function NeedsYouEntry({ item, weaker, scopes, hasKey, onPick, onRead, onOpenRecord, onOpenReports }) {
  const condense = item.kind === "held" && item.ids.find((id) => id.startsWith("hc_"));
  const includeQuotes = item.kind === "fleet_change";
  // "Read it" is a button here, so its command is not repeated below
  const readOnly = item.actions.filter((a) => !a.run && !(condense && a.label === "Read it"));
  const originParts = weaker
    ? [weaker.origin && named(weaker.origin, scopes), weaker.rule_id].filter(Boolean)
    : [];
  return (
    <div className="ds-needs-entry" data-item={item.kind}>
      <p><b>{named(plain(item.what), scopes, { includeQuotes })}</b></p>
      <p className="ds-muted">{named(item.why, scopes, { includeQuotes })}</p>
      {item.sent_text !== undefined && <DS.TextDiff sent={item.sent_text} stored={item.stored_text} />}
      {weaker && (
        <div className="ds-weaker-card" data-weaker="">
          <div className="ds-held-columns">
            <section data-weaker-rule="">
              <h3>
                Inherited rule
                {originParts.length > 0 && (
                  <small className="ds-muted"> ({originParts.join(" · ")})</small>
                )}
              </h3>
              <div className="ds-pre">{weaker.rule_text}</div>
            </section>
            <section data-weaker-note="">
              <h3>Proposed note</h3>
              <div className="ds-pre">{weaker.note_text}</div>
            </section>
          </div>
          {weaker.quote_verified && weaker.quote ? (
            <p className="ds-weaker-quote" data-weaker-quote="verified">
              <b>Weaker wording:</b> “{weaker.quote}”
            </p>
          ) : (
            <p className="ds-muted ds-weaker-quote" data-weaker-quote="unverified">
              The judge’s quote could not be verified in the note.
            </p>
          )}
        </div>
      )}
      <div className="ds-actions">
        {condense && (
          <button type="button" className="ds-btn" data-read={condense} onClick={() => onRead(item, condense)}>
            Read it
          </button>
        )}
        {item.actions.filter((a) => a.run).map((action) => {
          const label = weaker && WEAKER_LABELS[action.run] ? WEAKER_LABELS[action.run] : action.label;
          const pickedAction = label === action.label ? action : { ...action, label };
          return (
            <button
              key={action.run}
              type="button"
              className="ds-btn"
              data-run={action.run}
              disabled={action.spends && hasKey === false}
              onClick={() => onPick(item, pickedAction)}
            >
              {label}
            </button>
          );
        })}
        {item.kind === "lost_rule" ? (
          <button type="button" className="ds-link" onClick={() => onOpenReports(item.scope_id)}>
            See them
          </button>
        ) : item.scope_id && (
          <button type="button" className="ds-link" onClick={() => onOpenRecord(item.scope_id)}>
            Open the record
          </button>
        )}
      </div>
      {hasKey === false && item.actions.some((a) => a.spends) && (
        <p className="ds-muted">
          {condense
            ? NO_KEY_CONDENSE
            : NO_JUDGE_KEY}
        </p>
      )}
      {readOnly.length > 0 && (
        <p className="ds-muted">
          On the command line: {readOnly.map((a) => <code key={a.cli}>{a.cli}</code>)}
        </p>
      )}
    </div>
  );
}

// The kinds of GET /attention in plain words, for the filter.
const KIND_WORDS = {
  fleet_file: "Fleet file", directive_missing: "Missing directives", text_differs: "Reworded directives",
  not_stored: "Not stored", judge_failed: "Judge failed", alert: "Alerts", held: "Held for review",
  correction_withdrawal: "Withdrawn publications", review_report: "Review findings", lost_rule: "Rules in no summary",
  operator_report: "Reports about your directives", operator_candidate: "Retirement questions",
  fleet_change: "Fleet changes", undelivered_notice: "Undelivered notices", decline_run: "Declines in a row",
  unsourced_scope: "Scopes with no source",
};
const kindWords = (kind) => KIND_WORDS[kind] || kind.replace(/_/g, " ");
const SHOWN = 10;
const NO_SCOPE = "none";

// "All" and one chip for each value the items have, with its count.
function choices(items, of, label, all) {
  const counts = new Map();
  items.forEach((item) => counts.set(of(item), (counts.get(of(item)) || 0) + 1));
  return [{ id: "all", label: all }, ...[...counts].map(([id, count]) => ({ id, label: label(id), count }))];
}

function NeedsYouScreen({ attention, scopes, onFlash, onOpenRecord, onOpenReports }) {
  const { items, error, reload } = attention;
  const [picked, setPicked] = React.useState(null);
  const [days, setDays] = React.useState(0);
  const hasKey = useJudgeKey();
  const [reading, setReading] = React.useState(null);
  const [weakerById, setWeakerById] = React.useState({});
  const [scope, setScope] = React.useState("all");
  const [kind, setKind] = React.useState("all");
  const [more, setMore] = React.useState({ fault: SHOWN, waiting: SHOWN });
  const waiting = React.useRef(null);

  // another filter starts again at the first ones
  const narrow = (set) => (value) => { set(value); setMore({ fault: SHOWN, waiting: SHOWN }); };
  const scopeOf = (item) => item.scope_id || NO_SCOPE;
  const nameOfScope = (id) => (id === NO_SCOPE ? "No one scope" : named(id, scopes));
  const all = items || [];
  const weakerKey = all
    .filter((i) => i.kind === "held" && !i.weaker_than && (i.actions || []).some((a) => a.run === "held_keep_context"))
    .map((i) => (i.ids && i.ids[0]) || "")
    .filter(Boolean)
    .sort()
    .join(",");
  React.useEffect(() => {
    if (!weakerKey) return undefined;
    let cancelled = false;
    fetchHeldWeaker().then(
      (byId) => { if (!cancelled) setWeakerById(byId); },
      () => {},
    );
    return () => { cancelled = true; };
  }, [weakerKey]);
  const found = all.filter((i) => (scope === "all" || scopeOf(i) === scope) && (kind === "all" || i.kind === kind));
  const scopeChips = choices(all, scopeOf, nameOfScope, "All scopes");
  const kindChips = choices(all, (i) => i.kind, kindWords, "All kinds");
  const toCome = found.filter((i) => i.group === "waiting").length;

  function pick(item, action) {
    setReading(null);
    setDays(action.days || 0);
    setPicked({ item, action });
  }

  async function confirm(reason) {
    const { item, action } = picked;
    const body = { fingerprint: item.fingerprint, action: action.run };
    if (action.needs.includes("reason")) body.reason = reason;
    if (action.needs.includes("days")) body.days = days;
    let answered;
    try {
      answered = await runAction(body);
    } finally {
      await reload();
    }
    setPicked(null);
    if (onFlash) onFlash(answered.recorded === false ? "Done; it could not be added to the history." : "Done.");
  }

  const groups = [["Faults", "fault"], ["Waiting for you", "waiting"]];
  return (
    <div className="ds-needs-page">
      <DS.PageHeader title="Needs you" />
      {error && <DS.MessageBar title="The list could not be read.">{error}</DS.MessageBar>}
      {!items && !error && <DS.Loading />}
      {items && items.length === 0 && (
        <DS.EmptyState
          title="Nothing needs you"
          text="No faults, and nothing is waiting for your decision. This is the usual state; items appear here only when the judge fails or a change needs your review."
        />
      )}
      <div className="ds-needs-filters">
        {toCome > 0 && found.length > toCome && (
          <button type="button" className="ds-link ds-needs-jump" onClick={() => waiting.current.scrollIntoView({ block: "start" })}>
            Waiting for you {toCome}
          </button>
        )}
        {scopeChips.length > 2 && <DS.ScopeChips label="Scope" items={scopeChips} active={scope} onPick={narrow(setScope)} />}
        {kindChips.length > 2 && <DS.FilterChips label="Kind" items={kindChips} active={kind} onPick={narrow(setKind)} />}
      </div>
      {all.length > 0 && found.length === 0 && <p className="ds-muted">Nothing of this scope and kind needs you.</p>}
      {groups.map(([title, group]) => {
        const inGroup = found.filter((i) => i.group === group);
        return inGroup.length > 0 && (
          <div key={group} ref={group === "waiting" ? waiting : undefined}>
            <DS.Section title={title} count={inGroup.length}>
              {inGroup.slice(0, more[group]).map((item) => (
                <NeedsYouEntry
                  key={item.fingerprint}
                  item={item}
                  weaker={item.weaker_than || (item.ids && weakerById[item.ids[0]]) || null}
                  scopes={scopes}
                  hasKey={hasKey}
                  onPick={pick} onOpenRecord={onOpenRecord} onOpenReports={onOpenReports}
                  onRead={(entry, id) => setReading({ item: entry, id })}
                />
              ))}
              {inGroup.length > more[group] && (
                <button type="button" className="ds-btn" onClick={() => setMore((was) => ({ ...was, [group]: was[group] + SHOWN }))}>
                  Load more
                </button>
              )}
            </DS.Section>
          </div>
        );
      })}
      {reading && (
        <HeldView
          item={reading.item} id={reading.id} hasKey={hasKey} onPick={pick}
          onClose={() => setReading(null)}
        />
      )}
      {picked && (
        <DS.ConfirmDialog
          title={picked.action.label}
          before={named(plain(picked.item.what), scopes, { includeQuotes: picked.item.kind === "fleet_change" })}
          after={`${AFTER_ACTION[picked.action.run] || ""}${picked.action.spends ? " This calls the judge and spends tokens." : ""}`}
          needsReason={picked.action.needs.includes("reason")}
          days={picked.action.needs.includes("days") ? days : undefined}
          onDays={setDays}
          confirmLabel={picked.action.label}
          onConfirm={confirm}
          onCancel={() => setPicked(null)}
        />
      )}
    </div>
  );
}

Object.assign(window, { NeedsYouScreen, useAttention });
