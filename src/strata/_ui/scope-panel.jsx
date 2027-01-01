// ─────────────────────────────────────────────────────────────────────
// Strata · the panel beside the graph: one scope in five tabs, or what a search found.
//
// The graph page (graph.jsx) decides which scope is open and gives each opening its own key, so a
// scope always opens at Holds unless a link named another part of it.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { useNews, useEscape, Safe, Long, plural, When, nameOf, Holds, DirectiveDetails, AgentsSee, Publishes, Record } = window.SCOPE_PARTS;

  const TABS = [
    { id: "holds", label: "Holds" }, { id: "sees", label: "Agents see" }, { id: "publishes", label: "Publishes" },
    { id: "record", label: "Record" }, { id: "about", label: "About" },
  ];

  function Dot({ color }) {
    return <svg className="ds-dot" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="6" fill={color} /></svg>;
  }

  // ── About ──────────────────────────────────────────────────────────
  const BUDGET_FROM = { scope: "set for this scope", fleet: "set for the whole fleet", default: "the default" };

  function Connected({ state, ids, onScope }) {
    if (!ids.length) return <span className="ds-muted">None</span>;
    return ids.map((id, i) => (
      <React.Fragment key={id}>
        {i > 0 && ", "}<button type="button" className="ds-link" onClick={() => onScope(id)}>{nameOf(state, id)}</button>
      </React.Fragment>
    ));
  }

  function About({ state, scope, lane, summary, onScope, onEditFleet, onRefreshFleet, onFlash }) {
    const showSettings = window.SCOPE_SETTINGS && window.SCOPE_SETTINGS.hasAutomationData(state);
    const [authRefused, setAuthRefused] = React.useState(false);
    const readOnly = authRefused || Boolean(window.SCOPE_SETTINGS && window.SCOPE_SETTINGS.isReadOnly());
    const { counts } = scope;
    const budget = scope.effective_settings && scope.effective_settings.summary_max_words;
    const to = (kind) => state.edges.filter((e) => e.from === scope.id && e.kind === kind).map((e) => e.to);
    const from = (kind) => state.edges.filter((e) => e.to === scope.id && e.kind === kind).map((e) => e.from);
    const row = (label, value) => <React.Fragment><dt>{label}</dt><dd>{value}</dd></React.Fragment>;
    return (
      <React.Fragment>
        <DS.Section title="Description">
          {scope.description ? <p>{scope.description}</p> : (
            <React.Fragment>
              <p>
                None. Without one the judge cannot tell what belongs here, so no note is declined as irrelevant.
                {scope.description_suggestion && <React.Fragment> Its memory suggests: “{scope.description_suggestion}”</React.Fragment>}
              </p>
              {!readOnly && (
                <div className="ds-actions">
                  <button type="button" className="ds-btn" onClick={onEditFleet}>Edit fleet</button>
                </div>
              )}
              <DS.Explain>
                Add it there, or run <code>strata fleet describe {scope.id} --description "…"</code>.
              </DS.Explain>
            </React.Fragment>
          )}
        </DS.Section>
        <DS.Section title="Connected to">
          <dl className="scope-facts">
            {row("Above", <Connected state={state} ids={to("chain")} onScope={onScope} />)}
            {row("Below", <Connected state={state} ids={from("chain")} onScope={onScope} />)}
            {row("Reads", <Connected state={state} ids={to("reference")} onScope={onScope} />)}
            {row("Read by", <Connected state={state} ids={from("reference")} onScope={onScope} />)}
          </dl>
          <DS.Explain>Directives come from the scopes above. A scope reads what the scopes under “Reads” publish, without being bound by it.</DS.Explain>
        </DS.Section>
        {showSettings && (
          <window.SCOPE_SETTINGS.ScopeSettings
            state={state}
            scope={scope}
            onScope={onScope}
            onRefreshFleet={onRefreshFleet}
            onFlash={onFlash}
            refused={authRefused}
            onRefusedAuth={() => setAuthRefused(true)}
          />
        )}
        <DS.Section title="Details">
          <dl className="scope-facts">
            {row("Name", scope.name)}
            {row("ID", <code>{scope.id}</code>)}
            {row("Layer", lane ? lane.name : scope.stratum_id)}
            {row("Colour", <React.Fragment><Dot color={scope.color} /> {scope.color}</React.Fragment>)}
            {counts && row("Last learned", counts.last_learned ? <When at={counts.last_learned} /> : "Never")}
            {counts && row("Read", `in ${plural(counts.read.sessions, "session")} of the last ${counts.read.window_days} days`)}
            {summary && row("Summary version", formatNumber(summary.version))}
            {!showSettings && budget && row("Word budget", (
              <React.Fragment>
                {plural(budget.value, "word")} of context, {BUDGET_FROM[budget.source] || budget.source}
                {counts && ` · ${formatNumber(counts.context_words)} used`}
              </React.Fragment>
            ))}
          </dl>
          {!showSettings && budget && (
            <DS.Explain>Change it for this scope with <code>strata fleet set {scope.id} summary_max_words</code> and a number.</DS.Explain>
          )}
        </DS.Section>
      </React.Fragment>
    );
  }

  // ── The frame ──────────────────────────────────────────────────────
  // held: what graph.jsx read of the scope's summary, { summary } or { failed }.
  // version: the newest summary version known, from GET /staleness.
  // start: { tab, entry, directive }, all optional: the part a link led to.
  function ScopePanel({ state, scope, held, version, start = {}, onScope, onClose, onBound, onEditFleet, onFlash, onRefreshFleet, onHistory, onChanged }) {
    const [tab, setTab] = React.useState(start.tab || "holds");
    const [entry, setEntry] = React.useState(start.entry || null); // the one entry Record shows
    const [directive, setDirective] = React.useState(start.directive || null);
    const [acts, setActs] = React.useState(0); // what the person changed here, which is read again at once
    const news = useNews(version) + acts;
    const lane = state.strata.find((s) => s.id === scope.stratum_id);
    const body = React.useRef(null);
    useEscape(onClose);

    function pick(id) {
      setTab(id);
      setEntry(null);
      setDirective(null);
    }
    function openEntry(id) {
      setTab("record");
      setEntry(id);
      setDirective(null);
    }
    // The button that was pressed is gone with the details, so the focus goes to the open tab.
    function closeDirective() {
      setDirective(null);
      const active = body.current && body.current.closest(".ds-panel").querySelector('[role="tab"][aria-selected="true"]');
      if (active) active.focus();
    }

    return (
      <DS.Panel title={scope.name} tabs={{ items: TABS, active: tab, onPick: pick }} onClose={onClose}>
        <div className="scope-panel" ref={body}>
          <p className="ds-muted scope-lede">
            {tab === "about" && scope.description ? (lane && lane.name) : (
              <React.Fragment>
                {lane && `${lane.name} · `}
                {scope.description || (
                  <React.Fragment>
                    <DS.StateLabel state="warn">No description</DS.StateLabel>{" "}
                    {tab !== "about" && <button type="button" className="ds-link" onClick={() => pick("about")}>Why it matters, and how to add one</button>}
                  </React.Fragment>
                )}
              </React.Fragment>
            )}
          </p>
          {directive ? (
            <Safe key={directive.id}><DirectiveDetails
              state={state} directive={directive}
              onBack={closeDirective} onScope={onScope} onEntry={openEntry} onBound={onBound} onFlash={onFlash} onHistory={onHistory}
              onChanged={(id) => { setActs(acts + 1); onChanged(id); }}
            /></Safe>
          ) : (
            <Safe key={tab}>
              {tab === "holds" && (
                <Holds
                  state={state} scope={scope} summary={held.summary} summaryFailed={held.failed} news={news}
                  onDirective={setDirective} onEntry={openEntry} onTab={pick}
                  show={start.entry === "review"} onHistory={onHistory}
                  onChanged={() => setActs((n) => n + 1)}
                />
              )}
              {tab === "sees" && <AgentsSee state={state} scope={scope} news={news} onDirective={setDirective} />}
              {tab === "publishes" && (
                <Publishes
                  state={state} scope={scope} summary={held.summary} news={news}
                  onScope={onScope} onEntry={openEntry} onFlash={onFlash}
                />
              )}
              {tab === "record" && <Record key={entry} state={state} scope={scope} news={news} focus={entry} onEntry={setEntry} />}
              {tab === "about" && (
                <About state={state} scope={scope} lane={lane} summary={held.summary} onScope={onScope} onEditFleet={onEditFleet} onRefreshFleet={onRefreshFleet} onFlash={onFlash} />
              )}
            </Safe>
          )}
        </div>
      </DS.Panel>
    );
  }

  // ── Search ─────────────────────────────────────────────────────────
  const SHORTEST = 2, PAUSE_MS = 250;

  // What GET /search finds, a moment after the person stops typing. The names of scopes are matched
  // here, since the page has them all. null when there is nothing to search for.
  function useSearch(state, query) {
    const asked = query.trim();
    const [answer, setAnswer] = React.useState({ query: "", body: null, error: null });
    React.useEffect(() => {
      if (asked.length < SHORTEST) return undefined;
      let over = false;
      const timer = setTimeout(() => {
        STRATA_STORE.searchMemory(asked).then(
          (body) => { if (!over) setAnswer({ query: asked, body, error: null }); },
          (err) => { if (!over) setAnswer({ query: asked, body: null, error: err.message }); },
        );
      }, PAUSE_MS);
      return () => { over = true; clearTimeout(timer); };
    }, [asked]);
    return React.useMemo(() => {
      if (asked.length < SHORTEST) return null;
      const small = asked.toLowerCase();
      const scopes = state.scopes.filter((s) => [s.name, s.id, s.description].some((text) => (text || "").toLowerCase().includes(small)));
      const ready = answer.query === asked;
      return { query: asked, scopes, body: ready ? answer.body : null, error: ready ? answer.error : null };
    }, [asked, answer, state.scopes]);
  }

  // The same directive or publication reaches several scopes, and is one result for each of them:
  // here it is one row, with the scopes it reaches.
  function together(results) {
    const rows = new Map();
    for (const one of results) {
      const row = rows.get(one.id) || { ...one, reaches: [] };
      row.reaches.push(one.scope_id);
      rows.set(one.id, row);
    }
    return [...rows.values()];
  }

  function sorted(found) {
    const { held, received, record } = found.body;
    const inherited = together(received.filter((r) => r.kind === "directive"));
    const own = held.filter((r) => r.kind === "directive");
    return {
      directives: [
        ...own.map((r) => ({ ...r, source_scope_id: r.scope_id, reaches: (inherited.find((i) => i.id === r.id) || { reaches: [] }).reaches })),
        ...inherited.filter((r) => !own.some((o) => o.id === r.id)),
        ...together(received.filter((r) => r.kind === "operator_directive")),
      ],
      context: held.filter((r) => r.kind === "context"),
      published: together(received.filter((r) => r.kind === "publication")),
      record,
    };
  }

  // The scopes to point out on the graph: `here` have something about it, `near` are bound by a
  // directive that matches.
  function searchLights(found) {
    if (!found || !found.body) return null;
    const { directives, context, published, record } = sorted(found);
    const here = new Set([
      ...found.scopes.map((s) => s.id), ...directives.filter((d) => d.kind === "directive").map((d) => d.source_scope_id),
      ...context.map((r) => r.scope_id), ...published.map((r) => r.source_scope_id), ...record.map((r) => r.scope_id),
    ]);
    return { here, near: new Set(directives.flatMap((d) => d.reaches).filter((id) => !here.has(id))) };
  }

  // Text with its matches marked. The server counts characters, and JavaScript counts an emoji as two.
  function Marked({ text, marks }) {
    const letters = Array.from(text);
    let at = 0;
    const out = [];
    for (const [start, end] of marks || []) {
      out.push(letters.slice(at, start).join(""), <mark key={start}>{letters.slice(start, end).join("")}</mark>);
      at = end;
    }
    return <React.Fragment>{out}{letters.slice(at).join("")}</React.Fragment>;
  }

  // The groups that /search cut to its newest results: how many are shown, of how many. One text that
  // reaches several scopes counts once for each of them.
  const IN_GROUP = {
    held: "matches in what scopes hold", received: "in what they read from others", record: "only in the record",
  };
  function cutGroups(body) {
    return Object.keys(IN_GROUP).filter((name) => body[name].length < body.counts[name]);
  }

  const STANDS = {
    waiting: "Waiting for the judge", judge_failed: "The judge failed on it", held: "Held for your review",
    rejected: "Turned down in review", lapsed: "Lapsed while it was held", declined: "Declined",
    dismissed: "Closed unjudged", not_added: "Accepted; nothing was added to memory.",
    no_longer_held: "Accepted, and no longer in memory", not_known: "Accepted, and the record can't say if it is still in memory",
  };

  // onOpen(scopeId, start) opens a scope at the part that was found.
  function SearchResults({ state, found, onOpen, onClose }) {
    useEscape(onClose);
    const row = (r, where, open) => (
      <li key={`${r.scope_id} ${r.id}`}>
        <button type="button" className="scope-open" onClick={open}>
          {r.subject && <React.Fragment><b className="scope-subject"><Marked text={r.subject} marks={r.subject_marks} /></b>{" "}</React.Fragment>}
          <span className="scope-text"><Marked text={r.snippet} marks={r.marks} /></span>
        </button>
        <p className="ds-muted">{where}</p>
      </li>
    );
    // from: the server's groups that the rows come from. With one of them cut, their number is not known.
    const cut = found.body ? cutGroups(found.body) : [];
    const group = (title, rows, draw, from = []) => rows.length > 0 && (
      <DS.Section title={title} count={from.some((name) => cut.includes(name)) ? undefined : rows.length}>
        <Long key={found.query} items={rows}>{draw}</Long>
      </DS.Section>
    );
    const all = found.body && sorted(found);
    const nothing = all && found.scopes.length + Object.values(all).reduce((n, rows) => n + rows.length, 0) === 0;
    return (
      <DS.Panel title={`“${found.query}”`} onClose={onClose}>
        <div className="scope-panel" aria-live="polite">
          {found.error && <DS.MessageBar title="Could not search.">{found.error}</DS.MessageBar>}
          {!found.error && !found.body && <DS.Loading />}
          {nothing && <p>No scope holds, publishes or has a record of anything about this.</p>}
          {cut.length > 0 && (
            <p>
              There are too many matches to show, so these are the newest:{" "}
              {cut.map((name) => `${formatNumber(found.body[name].length)} of ${formatNumber(found.body.counts[name])} ${IN_GROUP[name]}`).join(", ")}.
              {" "}Add a word to find fewer.
            </p>
          )}
          {all && (
            <React.Fragment>
              {group("Scopes", found.scopes, (s) => (
                <li key={s.id}>
                  <button type="button" className="scope-open" onClick={() => onOpen(s.id)}><Dot color={s.color} /> <b>{s.name}</b></button>
                  {s.description && <p className="ds-muted">{s.description}</p>}
                </li>
              ))}
              {group("Directives", all.directives, (r) => {
                const others = r.reaches.filter((id) => id !== r.source_scope_id).length;
                return row(
                  r,
                  [
                    r.kind === "operator_directive" ? `Set by you, the operator, at ${nameOf(state, r.source_scope_id)}` : `Set in ${nameOf(state, r.source_scope_id)}`,
                    others > 0 && `also binds ${cut.includes("received") ? "at least " : ""}${plural(others, "scope")}`,
                  ].filter(Boolean).join(" · "),
                  () => onOpen(r.source_scope_id, { directive: { id: r.id, subject: r.subject, scopeId: r.source_scope_id } }),
                );
              }, ["held", "received"])}
              {group("Context", all.context, (r) => row(r, `In ${r.scope}`, () => onOpen(r.scope_id)), ["held"])}
              {group("Published", all.published, (r) => (
                row(
                  r,
                  `Published by ${r.source_scope} · read by ${cut.includes("received") ? "at least " : ""}${plural(r.reaches.length, "scope")}`,
                  () => onOpen(r.source_scope_id, { tab: "publishes" }),
                )
              ), ["received"])}
              {group("Only in the record: agents do not see these", all.record, (r) => row(
                r,
                <React.Fragment>{[STANDS[r.state] || r.state, r.state_note].filter(Boolean).join(" ")} · {r.scope} · <When at={r.created_at} /></React.Fragment>,
                () => onOpen(r.scope_id, { tab: "record", entry: r.id }),
              ), ["record"])}
            </React.Fragment>
          )}
        </div>
      </DS.Panel>
    );
  }

  Object.assign(window.SCOPE_PARTS, { ScopePanel, SearchResults, useSearch, searchLights });
})();

