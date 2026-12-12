// ─────────────────────────────────────────────────────────────────────
// Strata · root app. Reducer + routing + backend polling.
// Screens: graph (default) · scope detail (drill-in) · settings.
//
// Judgment stays automatic; the operator steps in only when something needs
// correcting, via the supersede/retire actions in the scope-detail screen (P5).
// ─────────────────────────────────────────────────────────────────────

const PALETTE = ["#c026d3", "#16a34a", "#ca8a04", "#7c3aed", "#2563eb", "#dc2626", "#0891b2", "#65a30d", "#db2777"];
function pickColor(i) { return PALETTE[i % PALETTE.length]; }

const TWEAK_DEFAULTS = /*EDITMODE-BEGIN*/{
  "filter": "all",
  "nodeSize": 9
} /*EDITMODE-END*/;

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
        scopes: action.data.scopes.map((s, i) => ({
          ...s,
          color: s.color || pickColor(i),
        })),
        memories: action.data.memories || [],
        edges: action.data.edges,
        loading: false,
        error: null,
      };

    case "set_loading":
      return { ...state, loading: action.value };

    case "set_error":
      return { ...state, error: action.message, refused: !!action.refused, loading: false };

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
    loading: true,
    error: null,
  };
}

function App() {
  const [state, dispatch] = React.useReducer(reducer, undefined, makeInitialState);
  const [tab, setTab] = React.useState("graph"); // graph | settings | fleet-edit
  const [view, setView] = React.useState("graph"); // graph | list
  const [openScopeId, setOpenScopeId] = React.useState(null);
  const [expandSummaryId, setExpandSummaryId] = React.useState(null);
  const [toast, setToast] = React.useState(null);
  const [tweaks, setTweak] = useTweaks(TWEAK_DEFAULTS);
  const [fleetEditDirty, setFleetEditDirty] = React.useState(false);

  // In-app navigation guard for the fleet editor (D1): leaving "fleet-edit"
  // with an unsaved textarea edit asks first. No beforeunload reliance —
  // this only guards navigation the app itself controls.
  function goToTab(nextTab) {
    if (tab === "fleet-edit" && nextTab !== "fleet-edit" && fleetEditDirty) {
      const proceed = window.confirm("You have unsaved fleet edits. Leave without saving?");
      if (!proceed) return;
    }
    setTab(nextTab);
  }

  // Expose dispatch for graph.jsx interactions.
  React.useEffect(() => { window.__strataDispatch = dispatch; }, [dispatch]);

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

  function flash(text) { setToast({ text, id: Date.now() }); }

  // Loading / error state.
  if (state.loading) {
    return (
      <div className="at" style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center", flexDirection: "column", gap: 14, color: "var(--at-muted)" }}>
        <Icon name="loader" size={24} />
        <div style={{ fontSize: 14 }}>Connecting to Strata backend…</div>
        <div style={{ fontSize: 12, fontFamily: "var(--font-mono)" }}>{STRATA_STORE.getApiBase()}</div>
      </div>
    );
  }

  if (state.error && state.refused) {
    // The server refused the request and said why; its text already says what to do.
    return (
      <div className="at" style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center", flexDirection: "column", gap: 14, color: "var(--at-muted)" }}>
        <Icon name="wifi-off" size={24} style={{ color: "var(--at-bear)" }} />
        <div style={{ fontSize: 14, color: "var(--at-bear)" }}>The Strata backend refused this request</div>
        <div data-testid="backend-refusal" style={{ fontSize: 13, maxWidth: 640, textAlign: "center", color: "var(--at-muted)" }}>{state.error}</div>
      </div>
    );
  }

  if (state.error) {
    return (
      <div className="at" style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center", flexDirection: "column", gap: 14, color: "var(--at-muted)" }}>
        <Icon name="wifi-off" size={24} style={{ color: "var(--at-bear)" }} />
        <div style={{ fontSize: 14, color: "var(--at-bear)" }}>Could not reach Strata backend</div>
        <div style={{ fontSize: 12, fontFamily: "var(--font-mono)", color: "var(--at-muted)" }}>{state.error}</div>
        <div style={{ fontSize: 12, color: "var(--at-muted)" }}>
          Make sure <code style={{ fontFamily: "var(--font-mono)" }}>make run</code> is running at{" "}
          <code style={{ fontFamily: "var(--font-mono)" }}>{STRATA_STORE.getApiBase()}</code>.
          The page will retry automatically.
        </div>
      </div>
    );
  }

  return (
    <div className="at" style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopBar
        tab={tab}
        onTab={(t) => { goToTab(t); setOpenScopeId(null); }}
        dark={!!state.options.dark_mode}
        onToggleDark={() => dispatch({ type: "set_option", key: "dark_mode", value: !state.options.dark_mode })}
      />

      <main style={{
        flex: 1,
        maxWidth: 1500, width: "100%",
        margin: "0 auto",
        padding: "20px 24px 28px",
        display: "flex", flexDirection: "column",
        minHeight: 0,
      }}>
        {tab === "graph" && (
          <>
            <div style={{
              display: "flex", alignItems: "flex-end", justifyContent: "space-between",
              marginBottom: 14, gap: 16, flexWrap: "wrap",
            }}>
              <div>
                <h1 className="at-h1" style={{ marginBottom: 2 }}>Memory graph</h1>
                <div style={{ color: "var(--at-muted)", fontSize: 13 }}>
                  Each lane is a stratum. Scopes (coloured bubbles) hold memories. Double-click a scope to drill in.
                  {" "}<span style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>Read-only — writes flow through the backend.</span>
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                <div style={{ fontSize: 12, color: "var(--at-muted)", fontFamily: "var(--font-mono)", display: "flex", gap: 14 }}>
                  <span><b style={{ color: "var(--at-ink)" }}>{state.strata.length}</b> strata</span>
                  <span><b style={{ color: "var(--at-ink)" }}>{state.scopes.length}</b> scopes</span>
                  <span><b style={{ color: "var(--at-ink)" }}>{state.edges.length}</b> edges</span>
                </div>
                <ViewToggle view={view} onChange={setView} />
                <EditFleetButton onClick={() => goToTab("fleet-edit")} />
              </div>
            </div>

            {view === "graph" && (
              <MemoryGraph
                state={state}
                tweaks={tweaks}
                onOpenScope={(id) => { setOpenScopeId(id); setView("list"); }}
                onExpandSummary={(id) => setExpandSummaryId(id)}
              />
            )}
            {view === "list" && (
              <ListView
                state={state}
                dispatch={dispatch}
                selectedId={openScopeId || state.scopes[0]?.id}
                onSelect={(id) => setOpenScopeId(id)}
                onFlash={flash}
              />
            )}
          </>
        )}

        {tab === "declined" && (
          <DeclinesView state={state} scopeId={openScopeId || state.scopes[0]?.id} onSelectScope={setOpenScopeId} />
        )}

        {tab === "freshness" && (
          <FreshnessView state={state} onOpenScope={(id) => { setTab("graph"); setView("list"); setOpenScopeId(id); }} />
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

        {tab === "settings" && (
          <SettingsScreen state={state} dispatch={dispatch} onFlash={flash} />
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
      </main>

      {toast && <Toast text={toast.text} key={toast.id} onDone={() => setToast(null)} />}

      <SummaryExpandModal
        scopeId={expandSummaryId}
        state={state}
        dispatch={dispatch}
        onClose={() => setExpandSummaryId(null)}
        onOpenDetail={(id) => { setOpenScopeId(id); setView("list"); }}
        onFlash={flash}
      />

      <TweaksPanel title="Tweaks">
        <TweakSection label="Graph" />
        <TweakSlider
          label="Repulsion"
          value={state.options.graph_charge}
          min={300} max={1800} step={50}
          onChange={(v) => dispatch({ type: "set_option", key: "graph_charge", value: v })}
        />
        <TweakSlider
          label="Edge length"
          value={state.options.graph_link_distance}
          min={60} max={240} step={5} unit="px"
          onChange={(v) => dispatch({ type: "set_option", key: "graph_link_distance", value: v })}
        />
        <TweakToggle
          label="Dark mode"
          value={!!state.options.dark_mode}
          onChange={(v) => dispatch({ type: "set_option", key: "dark_mode", value: v })}
        />
      </TweaksPanel>
    </div>
  );
}

function TopBar({ tab, onTab, dark, onToggleDark }) {
  return (
    <header style={{
      background: "var(--at-surface)",
      borderBottom: "1px solid var(--at-rule)",
      padding: "12px 24px",
      display: "flex", alignItems: "center", gap: 24,
    }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <div style={{
          width: 24, height: 24, borderRadius: 6,
          background: "var(--at-primary)",
          display: "flex", alignItems: "center", justifyContent: "center",
        }}>
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <rect x="1" y="2" width="12" height="2" rx="1" fill="#fff" opacity="0.55" />
            <rect x="1" y="6" width="12" height="2" rx="1" fill="#fff" opacity="0.75" />
            <rect x="1" y="10" width="12" height="2" rx="1" fill="#fff" />
          </svg>
        </div>
        <span style={{ fontSize: 16, fontWeight: 600, letterSpacing: "-0.01em" }}>Strata</span>
      </div>

      <nav style={{ display: "flex", gap: 4, marginLeft: 8 }}>
        <button
          className={"at-tab" + (tab === "graph" ? " active" : "")}
          onClick={() => onTab("graph")}
        >
          <Icon name="git-fork" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Memory graph
        </button>
        <button
          className={"at-tab" + (tab === "declined" ? " active" : "")}
          onClick={() => onTab("declined")}
        >
          <Icon name="x-circle" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Turned down
        </button>
        <button
          className={"at-tab" + (tab === "freshness" ? " active" : "")}
          onClick={() => onTab("freshness")}
        >
          <Icon name="thermometer" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Freshness
        </button>
        <button
          className={"at-tab" + (tab === "record" ? " active" : "")}
          onClick={() => onTab("record")}
        >
          <Icon name="scroll-text" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Record
        </button>
        <button
          className={"at-tab" + (tab === "view-as" ? " active" : "")}
          onClick={() => onTab("view-as")}
        >
          <Icon name="eye" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          View as
        </button>
        <button
          className={"at-tab" + (tab === "publications" ? " active" : "")}
          onClick={() => onTab("publications")}
        >
          <Icon name="megaphone" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Publications
        </button>
        <button
          className={"at-tab" + (tab === "fleet-changes" ? " active" : "")}
          onClick={() => onTab("fleet-changes")}
        >
          <Icon name="git-pull-request" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Fleet changes
        </button>
        <button
          className={"at-tab" + (tab === "judge-usage" ? " active" : "")}
          onClick={() => onTab("judge-usage")}
        >
          <Icon name="bar-chart-3" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Judge usage
        </button>
        <button
          className={"at-tab" + (tab === "review" ? " active" : "")}
          onClick={() => onTab("review")}
        >
          <Icon name="hand" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Held
        </button>
        <button
          className={"at-tab" + (tab === "settings" ? " active" : "")}
          onClick={() => onTab("settings")}
        >
          <Icon name="settings" size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
          Settings
        </button>
      </nav>

      <div style={{ flex: 1 }} />

      {/* Console mode badge — the Console is no longer read-only: an
          operator can replace or retire a directive in person (P5).
          Judgment itself stays automatic; there is no standing
          "operator mode" toggle (ruling D16) — this pill just names who
          this Console speaks for. */}
      <span style={{
        fontSize: 10, fontFamily: "var(--font-mono)",
        color: "var(--at-muted)",
        padding: "3px 8px", borderRadius: 999,
        border: "1px solid var(--at-rule)",
        letterSpacing: "0.06em", textTransform: "uppercase",
      }}>
        {"operator"}
      </span>

      <button
        onClick={onToggleDark}
        title={dark ? "Switch to light mode" : "Switch to dark mode"}
        style={{
          width: 32, height: 32, borderRadius: 8,
          background: "transparent",
          border: "1px solid var(--at-rule)",
          cursor: "pointer",
          color: "var(--at-ink-soft)",
          display: "inline-flex", alignItems: "center", justifyContent: "center",
        }}
      >
        <Icon name={dark ? "sun" : "moon"} size={14} />
      </button>
    </header>
  );
}

// ─────────────────────────────────────────────────────────────────────
// ViewToggle — pill segmented control between Graph and List views.
// ─────────────────────────────────────────────────────────────────────
function ViewToggle({ view, onChange }) {
  const opts = [
    { id: "graph", label: "Graph", icon: "git-fork" },
    { id: "list",  label: "List",  icon: "list" },
  ];
  return (
    <div style={{
      display: "inline-flex",
      background: "var(--at-highlight)",
      border: "1px solid var(--at-rule-soft)",
      borderRadius: 8, padding: 2, gap: 2,
    }}>
      {opts.map((o) => {
        const active = view === o.id;
        return (
          <button
            key={o.id}
            onClick={() => onChange(o.id)}
            style={{
              display: "inline-flex", alignItems: "center", gap: 6,
              padding: "6px 12px", borderRadius: 6,
              background: active ? "var(--at-surface)" : "transparent",
              color: active ? "var(--at-ink)" : "var(--at-muted)",
              border: "none",
              fontSize: 12.5, fontWeight: active ? 600 : 500,
              cursor: "pointer",
              boxShadow: active ? "0 1px 2px rgba(0,0,0,0.06)" : "none",
              transition: "background 120ms, color 120ms",
            }}
          >
            <Icon name={o.icon} size={12} />
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
window.ViewToggle = ViewToggle;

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
      <div className="at" style={{
        minHeight: "100vh",
        display: "flex", alignItems: "center", justifyContent: "center",
        flexDirection: "column", gap: 14, padding: 24,
        color: "var(--at-muted)", textAlign: "center",
      }}>
        <div style={{ fontSize: 15, fontWeight: 600, color: "var(--at-bear)" }}>
          The Strata Console hit an unexpected error.
        </div>
        <div style={{ fontSize: 12, fontFamily: "var(--font-mono)", color: "var(--at-muted)", maxWidth: 560, wordBreak: "break-word" }}>
          {String(this.state.error && (this.state.error.message || this.state.error))}
        </div>
        <button
          className="at-btn at-btn-secondary at-btn-sm"
          onClick={() => window.location.reload()}
        >
          Reload
        </button>
      </div>
    );
  }
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <ErrorBoundary><App /></ErrorBoundary>
);
