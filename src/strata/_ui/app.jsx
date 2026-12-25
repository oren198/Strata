// ─────────────────────────────────────────────────────────────────────
// Strata · root app. Reducer + routing + backend polling.
// The graph page and the top bar are the new Console; the pages it has not replaced yet are in the
// top bar's "Earlier pages" menu, and each works as before.
//
// Judgment stays automatic; the operator steps in only when something needs
// correcting, via the supersede/retire actions in the scope-detail screen (P5).
// ─────────────────────────────────────────────────────────────────────

function reducer(state, action) {
  const next = { ...state };
  switch (action.type) {
    case "set_option":
      // UI display options are still allowed (dark mode, graph physics).
      next.options = { ...state.options, [action.key]: action.value };
      // Persist display preferences locally.
      STRATA_STORE.savePrefs({ ...(state.options || {}), [action.key]: action.value });
      return next;

    // Backend-hydration action: replace fleet state from API response.
    case "hydrate":
      return {
        ...state,
        strata: action.data.strata,
        scopes: action.data.scopes,
        memories: action.data.memories || [],
        edges: action.data.edges,
        loaded: true,
        error: null,
        refused: false,
      };

    case "set_error":
      return { ...state, error: action.message, refused: !!action.refused };

    default:
      return state;
  }
}

function makeInitialState() {
  const prefs = STRATA_STORE.loadPrefs();
  return {
    strata: [],
    scopes: [],
    memories: [],
    edges: [],
    options: {
      dark_mode: prefs.dark_mode || false,
      graph_charge: prefs.graph_charge || 800,
      graph_link_distance: prefs.graph_link_distance || 120,
    },
    loaded: false, // true from the first answer on; what was read stays when a later read fails
    error: null,
    refused: false,
  };
}

function App() {
  const [state, dispatch] = React.useReducer(reducer, undefined, makeInitialState);
  const [tab, setTab] = React.useState("graph"); // graph | history | scope | settings | an earlier page
  const [visit, setVisit] = React.useState(0); // counts page openings, so that each starts fresh
  const [openScopeId, setOpenScopeId] = React.useState(null);
  const [openPart, setOpenPart] = React.useState(undefined); // what of that scope the graph page opens first
  const [expandSummaryId, setExpandSummaryId] = React.useState(null);
  const [toast, setToast] = React.useState(null);
  const [fleetEditDirty, setFleetEditDirty] = React.useState(false);
  const [query, setQuery] = React.useState(""); // what the search box holds; its results are on the graph page

  // Every way to another page comes through here, so nothing picked on one page is carried to the
  // next. In-app navigation guard for the fleet editor (D1): leaving "fleet-edit"
  // with an unsaved textarea edit asks first. No beforeunload reliance —
  // this only guards navigation the app itself controls.
  function openPage(nextTab, scopeId = null, { part, query: nextQuery = "" } = {}) {
    if (["fleet", "fleet-edit"].includes(tab) && nextTab !== tab && fleetEditDirty) {
      const proceed = window.confirm("You have unsaved fleet edits. Leave without saving?");
      if (!proceed) return;
    }
    setTab(nextTab);
    setOpenScopeId(scopeId);
    setOpenPart(part);
    setQuery(nextQuery);
    setVisit((n) => n + 1);
  }
  const openScope = (id) => openPage("graph", id); // beside the graph
  function search(text) {
    if (tab === "graph") setQuery(text);
    else openPage("graph", null, { query: text });
  }

  // Dark mode.
  React.useEffect(() => {
    document.documentElement.classList.toggle("dark", !!state.options.dark_mode);
  }, [state.options.dark_mode]);

  // Backend polling: hydrate on mount, then one refresh every
  // REFRESH_INTERVAL_MS. Self-scheduling (setTimeout after each fetch settles)
  // rather than setInterval, so there is exactly one poll in flight at a time:
  // a slow /scopes can never stack a second overlapping request behind the
  // first the way a fixed-cadence interval would (#65).
  React.useEffect(() => {
    let cancelled = false;
    let timer = null;

    async function refresh() {
      try {
        const data = await STRATA_STORE.fetchFleet();
        if (!cancelled) dispatch({ type: "hydrate", data });
      } catch (err) {
        if (!cancelled) dispatch({ type: "set_error", message: err.message, refused: !!err.refused });
      } finally {
        if (!cancelled) timer = setTimeout(refresh, STRATA_STORE.REFRESH_INTERVAL_MS);
      }
    }

    refresh(); // immediate first load, then it re-schedules itself
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  // If we drilled in but the scope got removed by a backend refresh, bounce back.
  React.useEffect(() => {
    if (openScopeId && !state.scopes.find((g) => g.id === openScopeId)) {
      setOpenScopeId(null);
    }
  }, [state.scopes, openScopeId]);

  function flash(text) { setToast(text ? { text, id: Date.now() } : null); }
  const attention = useAttention();
  const needs = {};
  (attention.items || []).forEach((i) => {
    if (i.scope_id) needs[i.scope_id] = (needs[i.scope_id] || 0) + 1;
  });

  return (
    <div className={tab === "graph" ? "at shell shell-graph" : "at shell"}>
      <TopBar
        tab={tab}
        onTab={openPage}
        query={query}
        onQuery={search}
        needCount={attention.items ? attention.items.length : undefined}
        dark={!!state.options.dark_mode}
        onToggleDark={() => dispatch({ type: "set_option", key: "dark_mode", value: !state.options.dark_mode })}
      />

      {/* The server refused the request and said why; its text already says what to do. */}
      {state.error && state.refused && (
        <DS.MessageBar title="The Strata backend refused this request.">
          <span data-testid="backend-refusal">{state.error}</span>
        </DS.MessageBar>
      )}
      {state.error && !state.refused && (
        <DS.ErrorBar what={state.loaded ? undefined : null} detail={state.error} />
      )}

      {!state.loaded && !state.error && <main className="shell-main"><DS.Loading /></main>}
      {state.loaded && <main className="shell-main">
        {tab === "graph" && (
          <GraphPage
            key={visit}
            state={state}
            needs={needs}
            onOption={(key, value) => dispatch({ type: "set_option", key, value })}
            start={openScopeId}
            startPart={openPart}
            query={query}
            onQuery={setQuery}
            onEditFleet={() => openPage("fleet-edit")}
            onFlash={flash}
            onHistory={(id) => openPage("history", null, { part: { id } })}
          />
        )}

        {tab === "history" && (
          <HistoryPage
            key={visit}
            state={state}
            start={openPart}
            onScope={openScope}
            onEntry={(scopeId, entry) => openPage("graph", scopeId, { part: { tab: "record", entry } })}
          />
        )}

        {tab === "scope" && (
          <>
            <DS.PageHeader title="Scope page">
              <button type="button" className="ds-btn" onClick={() => openPage("graph")}>Back to graph</button>
            </DS.PageHeader>
            <ListView
              state={state}
              dispatch={dispatch}
              selectedId={openScopeId || state.scopes[0]?.id}
              onSelect={(id) => setOpenScopeId(id)}
              onFlash={flash}
            />
          </>
        )}

        {tab === "declined" && (
          <DeclinesView state={state} scopeId={openScopeId || state.scopes[0]?.id} onSelectScope={setOpenScopeId} />
        )}

        {tab === "freshness" && (
          <FreshnessView state={state} onOpenScope={openScope} />
        )}

        {tab === "record" && (
          <RecordTrailView state={state} scopeId={openScopeId || state.scopes[0]?.id} onSelectScope={setOpenScopeId} />
        )}

        {tab === "view-as" && (
          <ViewAsView state={state} scopeId={openScopeId || state.scopes[0]?.id} onSelectScope={setOpenScopeId} />
        )}

        {tab === "publications" && (
          <PublicationsView state={state} scopeId={openScopeId || state.scopes[0]?.id} onSelectScope={setOpenScopeId} />
        )}

        {tab === "needs-you" && (
          <NeedsYouScreen
            attention={attention}
            scopes={state.scopes}
            onFlash={flash}
            onOpenRecord={(id) => openPage("graph", id, { part: { tab: "record" } })}
          />
        )}

        {tab === "settings" && (
          <SettingsScreen state={state} dispatch={dispatch} onFlash={flash} />
        )}

        {tab === "health" && (
          <HealthScreen state={state} />
        )}

        {tab === "fleet-changes" && (
          <FleetChangesView onFlash={flash} />
        )}

        {tab === "judge-usage" && (
          <JudgeUsageView />
        )}

        {tab === "review" && (
          <ReviewView />
        )}

        {tab === "fleet" && (
          <FleetScreen
            scopes={state.scopes}
            onDirtyChange={setFleetEditDirty}
            onFleetSaved={async () => {
              // Best-effort refresh of the graph state a save just changed —
              // the existing 5s poll (see the effect above) will also pick
              // it up, so a failure here is never fatal to the app.
              try {
                const data = await STRATA_STORE.fetchFleet();
                dispatch({ type: "hydrate", data });
              } catch (err) {
                console.warn("Strata: could not refresh fleet state after save.", err);
              }
            }}
            onFlash={flash}
          />
        )}

        {tab === "fleet-edit" && (
          <FleetEditView
            onDirtyChange={setFleetEditDirty}
            onFleetSaved={async () => {
              // Best-effort refresh of the graph state a save just changed —
              // the existing 5s poll (see the effect above) will also pick
              // it up, so a failure here is never fatal to the app.
              try {
                const data = await STRATA_STORE.fetchFleet();
                dispatch({ type: "hydrate", data });
              } catch (err) {
                console.warn("Strata: could not refresh fleet state after save.", err);
              }
            }}
            onFlash={flash}
          />
        )}
      </main>}

      {toast && <Toast text={toast.text} key={toast.id} onDone={() => setToast(null)} />}

      <SummaryExpandModal
        scopeId={expandSummaryId}
        state={state}
        dispatch={dispatch}
        onClose={() => setExpandSummaryId(null)}
        onOpenDetail={openScope}
        onFlash={flash}
      />
    </div>
  );
}

// The pages the new Console has not replaced yet. Escape or a press elsewhere closes the menu.
function EarlierPages({ tab, onTab }) {
  const [open, setOpen] = React.useState(false);
  const ref = React.useRef(null);
  const button = React.useRef(null);
  React.useEffect(() => {
    if (!open) return undefined;
    const onPress = (ev) => { if (!ref.current.contains(ev.target)) setOpen(false); };
    document.addEventListener("pointerdown", onPress);
    return () => document.removeEventListener("pointerdown", onPress);
  }, [open]);

  function close() {
    setOpen(false);
    button.current.focus();
  }

  function onKeyDown(ev) {
    if (ev.key === "Escape" && open) close();
  }
  function onBlur(ev) {
    if (ev.relatedTarget && !ref.current.contains(ev.relatedTarget)) setOpen(false);
  }
  const page = (id, label, go) => (
    <button type="button" aria-current={tab === id ? "page" : undefined} onClick={() => { close(); go(); }}>
      {label}
    </button>
  );
  return (
    <span className="shell-menu" ref={ref} onKeyDown={onKeyDown} onBlur={onBlur}>
      <button
        type="button" ref={button} aria-expanded={open} aria-controls="earlier-pages"
        className={["graph", "history", "scope", "settings", "health", "needs-you", "fleet"].includes(tab) ? undefined : "shell-here"}
        onClick={() => setOpen(!open)}
      >
        Earlier pages <span aria-hidden="true">▾</span>
      </button>
      <span className="shell-menu-list" id="earlier-pages" hidden={!open}>
        {page("freshness", "Freshness", () => onTab("freshness"))}
        {page("fleet-changes", "Fleet changes", () => onTab("fleet-changes"))}
        {page("judge-usage", "Judge usage", () => onTab("judge-usage"))}
        {page("review", "Held", () => onTab("review"))}
        {page("fleet-edit", "Edit fleet", () => onTab("fleet-edit"))}
      </span>
    </span>
  );
}

function TopBar({ tab, onTab, query, onQuery, needCount, dark, onToggleDark }) {
  const mode = dark ? "Switch to light mode" : "Switch to dark mode";
  return (
    <header className="shell-top">
      <b className="shell-brand">Strata</b>
      {/* Names who this Console speaks for: an operator can replace or retire a directive in
          person (P5). Judgment itself stays automatic; there is no "operator mode" (D16). */}
      <span className="shell-operator">operator</span>
      <nav className="shell-nav" aria-label="Pages">
        <button type="button" aria-current={tab === "graph" ? "page" : undefined} onClick={() => onTab("graph")}>Graph</button>
        <button type="button" aria-current={tab === "history" ? "page" : undefined} onClick={() => onTab("history")}>History</button>
        <button type="button" aria-current={tab === "fleet" ? "page" : undefined} onClick={() => onTab("fleet")}>Fleet</button>
        <button type="button" aria-current={tab === "settings" ? "page" : undefined} onClick={() => onTab("settings")}>Settings</button>
        <button type="button" aria-current={tab === "health" ? "page" : undefined} onClick={() => onTab("health")}>Health</button>
        <EarlierPages tab={tab} onTab={onTab} />
      </nav>
      <DS.NeedsYouBadge count={needCount} onClick={() => onTab("needs-you")} />
      <input
        className="shell-search" type="search" aria-label="Search all scopes" placeholder="Search all scopes"
        value={query} onChange={(ev) => onQuery(ev.target.value)}
      />
      <button type="button" className="ds-btn" title={mode} aria-label={mode} onClick={onToggleDark}>
        <Icon name={dark ? "sun" : "moon"} size={14} />
      </button>
    </header>
  );
}

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidCatch(error, info) {
    console.error("Strata UI crashed:", error, info);
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="at shell">
        <div className="ds-empty" role="alert">
          <p className="ds-empty-title">The Strata Console hit an unexpected error.</p>
          <p><code>{String(this.state.error && (this.state.error.message || this.state.error))}</code></p>
          <p><button type="button" className="ds-btn" onClick={() => window.location.reload()}>Reload</button></p>
        </div>
      </div>
    );
  }
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <ErrorBoundary><App /></ErrorBoundary>
);
