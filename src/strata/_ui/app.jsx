// ─────────────────────────────────────────────────────────────────────
// Strata · root app. Reducer + routing + backend polling.
//
// Judgment stays automatic; the operator steps in only when something needs
// correcting, via the replace and retire actions on a scope's directives (P5).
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
        automation: action.data.automation || null,
        automation_line: action.data.automation_line || null,
        read_only: Boolean(action.data.read_only),
        token_required: Boolean(action.data.token_required),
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
    automation: null,
    automation_line: null,
    read_only: false,
    token_required: false,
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

const CONSOLE_PAGES = ["graph", "history", "fleet", "settings", "health", "needs-you"];

function parseConsoleHash(raw) {
  const text = (raw || "").replace(/^#/, "");
  if (!text || text.startsWith("token=")) return { tab: "graph", scopeId: null, part: undefined };
  const segs = text.split("/").map((part) => {
    try { return decodeURIComponent(part); } catch (err) { return part; }
  });
  const tab = CONSOLE_PAGES.includes(segs[0]) ? segs[0] : "graph";
  if (tab === "graph" && segs[1]) {
    const part = segs[2] ? { tab: segs[2], ...(segs[3] ? { entry: segs[3] } : {}) } : undefined;
    return { tab, scopeId: segs[1], part };
  }
  if (tab === "history" && segs[1]) {
    return { tab, scopeId: null, part: { id: segs[1] } };
  }
  return { tab, scopeId: null, part: undefined };
}

function formatConsoleHash(tab, scopeId, part) {
  if (tab === "graph") {
    if (!scopeId) return "#graph";
    const base = `#graph/${encodeURIComponent(scopeId)}`;
    if (part && part.tab) {
      return `${base}/${encodeURIComponent(part.tab)}${part.entry ? `/${encodeURIComponent(part.entry)}` : ""}`;
    }
    return base;
  }
  if (tab === "history" && part && part.id) return `#history/${encodeURIComponent(part.id)}`;
  return `#${tab}`;
}

const COUNT_WAIT_MS = 2000; // the longest the graph's reads wait for the "Needs you" count

function App() {
  const initial = React.useMemo(() => parseConsoleHash(window.location.hash), []);
  const [state, dispatch] = React.useReducer(reducer, undefined, makeInitialState);
  const [tab, setTab] = React.useState(initial.tab); // graph | history | fleet | settings | health | needs-you
  const [visit, setVisit] = React.useState(0); // counts page openings, so that each starts fresh
  const [openScopeId, setOpenScopeId] = React.useState(initial.scopeId);
  const [openPart, setOpenPart] = React.useState(initial.part); // what of that scope the graph page opens first
  const [toast, setToast] = React.useState(null);
  const [fleetEditDirty, setFleetEditDirty] = React.useState(false);
  const [missingScope, setMissingScope] = React.useState(null);
  const [query, setQuery] = React.useState(""); // what the search box holds; its results are on the graph page
  const tabRef = React.useRef(tab);
  const dirtyRef = React.useRef(fleetEditDirty);
  const ownHashRef = React.useRef(null);
  const currentHashRef = React.useRef(window.location.hash || formatConsoleHash(initial.tab, initial.scopeId, initial.part));
  tabRef.current = tab;
  dirtyRef.current = fleetEditDirty;

  function pushHash(nextHash) {
    currentHashRef.current = nextHash;
    if ((window.location.hash || "") !== nextHash) {
      ownHashRef.current = nextHash;
      window.location.hash = nextHash;
    }
  }

  // Every way to another page comes through here, so nothing picked on one page is carried to the
  // next. In-app navigation guard for the fleet editor (D1): leaving "fleet"
  // with an unsaved textarea edit asks first. No beforeunload reliance —
  // this only guards navigation the app itself controls.
  function openPage(nextTab, scopeId = null, { part, query: nextQuery = "" } = {}) {
    if (tab === "fleet" && nextTab !== tab && fleetEditDirty) {
      const proceed = window.confirm("You have unsaved fleet edits. Leave without saving?");
      if (!proceed) return;
    }
    if (tab === "fleet" && nextTab !== "fleet") setFleetEditDirty(false);
    setMissingScope(null);
    setTab(nextTab);
    setOpenScopeId(scopeId);
    setOpenPart(part);
    setQuery(nextQuery);
    setVisit((n) => n + 1);
    pushHash(formatConsoleHash(nextTab, scopeId, part));
  }
  function syncGraphScope(scopeId, part) {
    setMissingScope(null);
    setOpenScopeId(scopeId);
    setOpenPart(part);
    pushHash(formatConsoleHash("graph", scopeId, part));
  }
  const openScope = (id) => openPage("graph", id); // beside the graph
  function search(text) {
    if (tab === "graph") setQuery(text);
    else openPage("graph", null, { query: text });
  }

  // Browser Back / Forward via hash-only addresses, closing an open dialog first and keeping the
  // unsaved fleet-edit guard.
  React.useEffect(() => {
    function onHashChange() {
      const raw = window.location.hash || "";
      if (ownHashRef.current !== null && raw === ownHashRef.current) {
        ownHashRef.current = null;
        return;
      }
      ownHashRef.current = null;
      const openDialog = [...document.querySelectorAll("dialog")].find((d) => d.open);
      if (openDialog) {
        if (openDialog.close) openDialog.close();
        const stay = currentHashRef.current || formatConsoleHash(tabRef.current, null);
        ownHashRef.current = stay;
        window.location.hash = stay;
        return;
      }
      const next = parseConsoleHash(raw);
      if (tabRef.current === "fleet" && next.tab !== "fleet" && dirtyRef.current) {
        const proceed = window.confirm("You have unsaved fleet edits. Leave without saving?");
        if (!proceed) {
          const stay = currentHashRef.current || "#fleet";
          ownHashRef.current = stay;
          window.location.hash = stay;
          return;
        }
        setFleetEditDirty(false);
      }
      currentHashRef.current = raw;
      setMissingScope(null);
      if (next.tab !== tabRef.current) {
        setTab(next.tab);
        setQuery("");
        setVisit((n) => n + 1);
      }
      setOpenScopeId(next.scopeId);
      setOpenPart(next.part);
    }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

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

  // If a link named a scope that is not in the fleet (or it was removed), close the panel and say so.
  React.useEffect(() => {
    if (state.loaded && openScopeId && !state.scopes.find((g) => g.id === openScopeId)) {
      setMissingScope(openScopeId);
      setOpenScopeId(null);
    }
  }, [state.loaded, state.scopes, openScopeId]);

  function flash(text) { setToast(text ? { text, id: Date.now() } : null); }
  async function refreshFleet() {
    try {
      const data = await STRATA_STORE.fetchFleet();
      dispatch({ type: "hydrate", data });
    } catch (err) {
      console.warn("Strata: could not refresh fleet state after save.", err);
    }
  }
  const attention = useAttention();
  const [countLate, setCountLate] = React.useState(false); // the count has taken too long to wait for
  React.useEffect(() => {
    const timer = setTimeout(() => setCountLate(true), COUNT_WAIT_MS);
    return () => clearTimeout(timer);
  }, []);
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
        {tab === "graph" && (missingScope || (openScopeId && !state.scopes.find((g) => g.id === openScopeId) && openScopeId)) && (
          <DS.MessageBar title="Scope not found">
            No scope named “{missingScope || openScopeId}” is in this fleet.
          </DS.MessageBar>
        )}
        {tab === "graph" && (
          <GraphPage
            key={visit}
            state={state}
            needs={needs}
            countRead={attention.items !== null || !!attention.error || countLate}
            onOption={(key, value) => dispatch({ type: "set_option", key, value })}
            start={openScopeId}
            startPart={openPart}
            query={query}
            onQuery={setQuery}
            onScopeChange={syncGraphScope}
            onAddScope={() => openPage("fleet", null, { part: { form: "add" } })}
            onEditFleet={() => openPage("fleet")}
            onFlash={flash}
            onRefreshFleet={refreshFleet}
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

        {tab === "needs-you" && (
          <NeedsYouScreen
            attention={attention}
            scopes={state.scopes}
            onFlash={flash}
            onOpenRecord={(id) => openPage("graph", id, { part: { tab: "record" } })}
            onOpenReports={(id) => openPage("graph", id, { part: { tab: "holds", entry: "review" } })}
          />
        )}

        {tab === "settings" && (
          <SettingsScreen state={state} dispatch={dispatch} onFlash={flash} />
        )}

        {tab === "health" && (
          <HealthScreen
            state={state}
            onScope={openScope}
            onOpenSettings={() => openPage("settings")}
            onFlash={flash}
            onAttentionChange={attention.reload}
          />
        )}

        {tab === "fleet" && (
          <FleetScreen
            key={visit}
            scopes={state.scopes}
            startForm={openPart && openPart.form}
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

    </div>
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

