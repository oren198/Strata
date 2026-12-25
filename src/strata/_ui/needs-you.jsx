// ─────────────────────────────────────────────────────────────────────
// Strata · Needs you: every fault and every decision that waits (GET /attention), with the
// actions POST /attention/act runs. Each one is confirmed first.
// ─────────────────────────────────────────────────────────────────────

const SNOOZE_DAYS = 90;

// What the dialog says will happen, per action.
const AFTER_ACTION = {
  held_approve: "It takes effect.",
  held_reject: "Nothing enters. Your reason is recorded.",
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

async function fetchAttention() {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/attention`);
  if (!res.ok) throw new Error((await window.strataRefusalText(res)) || `HTTP ${res.status}`);
  return res.json();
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
  if (res.ok) return;
  const answer = await res.json().catch(() => ({}));
  const detail = answer.detail;
  throw new Error((detail && detail.detail) || detail || `HTTP ${res.status}`);
}

// Scope ids read as their names, as on the graph. Text in quotes is someone's words: it stays.
function named(text, scopes) {
  const names = Object.fromEntries((scopes || []).map((s) => [s.id, s.name]));
  return text.split(/("[^"]*")/).map((part, i) => (
    i % 2 ? part : part.replace(/[A-Za-z0-9_-]+/g, (word) => (
      Object.prototype.hasOwnProperty.call(names, word) ? names[word] : word
    ))
  )).join("");
}

function NeedsYouEntry({ item, scopes, hasKey, onPick, onOpenRecord }) {
  const readOnly = item.actions.filter((a) => !a.run);
  return (
    <div className="ds-needs-entry" data-item={item.kind}>
      <p><b>{named(item.what, scopes)}</b></p>
      <p className="ds-muted">{named(item.why, scopes)}</p>
      {item.sent_text !== undefined && <DS.TextDiff sent={item.sent_text} stored={item.stored_text} />}
      <div className="ds-actions">
        {item.actions.filter((a) => a.run).map((action) => (
          <button
            key={action.run}
            type="button"
            className="ds-btn"
            data-run={action.run}
            disabled={action.spends && hasKey === false}
            onClick={() => onPick(item, action)}
          >
            {action.label}
          </button>
        ))}
        {item.scope_id && (
          <button type="button" className="ds-link" onClick={() => onOpenRecord(item.scope_id)}>
            Open the record
          </button>
        )}
      </div>
      {hasKey === false && item.actions.some((a) => a.spends) && (
        <p className="ds-muted">The server has no judge API key, so it cannot judge from here.</p>
      )}
      {readOnly.length > 0 && (
        <p className="ds-muted">
          On the command line: {readOnly.map((a) => <code key={a.cli}>{a.cli}</code>)}
        </p>
      )}
    </div>
  );
}

function NeedsYouScreen({ attention, scopes, onFlash, onOpenRecord }) {
  const { items, error, reload } = attention;
  const [picked, setPicked] = React.useState(null);
  const [days, setDays] = React.useState(SNOOZE_DAYS);
  const hasKey = useJudgeKey();

  function pick(item, action) {
    setDays(SNOOZE_DAYS);
    setPicked({ item, action });
  }

  async function confirm(reason) {
    const { item, action } = picked;
    const body = { fingerprint: item.fingerprint, action: action.run };
    if (action.needs.includes("reason")) body.reason = reason;
    if (action.needs.includes("days")) body.days = days;
    try {
      await runAction(body);
    } finally {
      await reload();
    }
    setPicked(null);
    if (onFlash) onFlash("Done.");
  }

  const groups = [["Faults", "fault"], ["Waiting for you", "waiting"]];
  return (
    <div className="ds-needs-page">
      <DS.PageHeader title="Needs you" />
      {error && <DS.MessageBar title="The list could not be read.">{error}</DS.MessageBar>}
      {!items && !error && <DS.Loading />}
      {items && items.length === 0 && <DS.EmptyState title="Nothing needs you" />}
      {items && groups.map(([title, group]) => {
        const inGroup = items.filter((i) => i.group === group);
        return inGroup.length > 0 && (
          <DS.Section key={group} title={title} count={inGroup.length}>
            {inGroup.map((item) => (
              <NeedsYouEntry
                key={item.fingerprint} item={item} scopes={scopes} hasKey={hasKey}
                onPick={pick} onOpenRecord={onOpenRecord}
              />
            ))}
          </DS.Section>
        );
      })}
      {picked && (
        <DS.ConfirmDialog
          title={picked.action.label}
          before={named(picked.item.what, scopes)}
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
