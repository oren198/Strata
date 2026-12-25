// ─────────────────────────────────────────────────────────────────────
// Strata · Scope detail view.
// Two columns: Backend summary (directives + context) · Scope settings.
// Opened by double-clicking a scope bubble in the graph.
//
// Judgment stays automatic — ordinary memory writes flow through
// `strata.contribute`. The operator steps in only when something needs
// correcting: Replace and Retire actions on a directive, an in-person
// correction to the scope's own summary, behind a confirm dialog (no
// standing operator-mode toggle).
// ─────────────────────────────────────────────────────────────────────

// The scope's own description, else a report-only suggestion from its memory, else "no description".
function scopeDescriptionText(scope) {
  if (scope.description) return scope.description;
  if (scope.description_suggestion) {
    return `no description; your scope's memory suggests: ${scope.description_suggestion}`;
  }
  return "no description";
}

function retirementLabel(kind) {
  return kind === "correction" ? "retracted" : "retired";
}

const PROMPT_ONLY = "prompts the question only";

function candidateDisplay(candidate) {
  const stored = ((candidate && candidate.note) || "").trim();
  if (candidate && (candidate.ground === "age" || candidate.ground === "disuse")) {
    return `${stored} ${PROMPT_ONLY}`.trim();
  }
  return (candidate && candidate.display) || stored;
}

function Panel({ title, action, children }) {
  return (
    <section style={{
      background: "var(--at-surface)",
      border: "1px solid var(--at-rule)",
      borderRadius: 12,
      display: "flex", flexDirection: "column",
      minHeight: 0, overflow: "hidden",
    }}>
      <div style={{
        padding: "10px 14px",
        borderBottom: "1px solid var(--at-rule)",
        display: "flex", alignItems: "center", justifyContent: "space-between",
        background: "var(--at-bg)",
      }}>
        <div style={{ fontSize: 11, fontWeight: 600, color: "var(--at-muted)", textTransform: "uppercase", letterSpacing: "0.1em" }}>
          {title}
        </div>
        {action}
      </div>
      <div style={{ padding: 14, overflowY: "auto", flex: 1, minHeight: 0 }}>{children}</div>
    </section>
  );
}

Object.assign(window, { Panel: window.Panel });

// ─────────────────────────────────────────────────────────────────────
// ScopesRail — left sidebar listing every scope, grouped by stratum.
// Used in List view for navigation.
// ─────────────────────────────────────────────────────────────────────
function ScopesRail({ state, selectedId, onSelect }) {
  return (
    <aside style={{
      background: "var(--at-surface)",
      border: "1px solid var(--at-rule)",
      borderRadius: 12,
      display: "flex", flexDirection: "column",
      minHeight: 0, overflow: "hidden",
    }}>
      <div style={{
        padding: "10px 14px",
        borderBottom: "1px solid var(--at-rule)",
        display: "flex", alignItems: "center", justifyContent: "space-between",
        background: "var(--at-bg)",
      }}>
        <div style={{ fontSize: 11, fontWeight: 600, color: "var(--at-muted)", textTransform: "uppercase", letterSpacing: "0.1em" }}>
          Scopes
        </div>
      </div>
      <div style={{ flex: 1, overflowY: "auto", padding: 8 }}>
        {state.strata.length === 0 && (
          <div style={{ padding: "16px 10px", fontSize: 13, color: "var(--at-muted)", fontStyle: "italic" }}>
            No scopes. Run the backend bootstrap to add some.
          </div>
        )}
        {state.strata.map((s, i) => {
          const scopesHere = state.scopes.filter((g) => g.stratum_id === s.id);
          return (
            <div key={s.id} style={{ marginBottom: 12 }}>
              <div style={{
                padding: "6px 8px 4px",
                fontSize: 10, fontWeight: 600,
                color: "var(--at-muted)", textTransform: "uppercase",
                letterSpacing: "0.08em",
                display: "flex", justifyContent: "space-between",
              }}>
                <span>L{i + 1} · {s.name}</span>
                <span style={{ fontFamily: "var(--font-mono)", letterSpacing: 0 }}>{scopesHere.length}</span>
              </div>
              {scopesHere.length === 0 ? (
                <div style={{ padding: "8px 10px", fontSize: 12, color: "var(--at-muted)", fontStyle: "italic" }}>
                  No scopes
                </div>
              ) : (
                <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: 2 }}>
                  {scopesHere.map((g) => {
                    const active = selectedId === g.id;
                    return (
                      <li key={g.id}>
                        <button
                          onClick={() => onSelect(g.id)}
                          style={{
                            width: "100%", textAlign: "left",
                            background: active ? "var(--at-highlight)" : "transparent",
                            border: "1px solid " + (active ? g.color + "55" : "transparent"),
                            borderRadius: 8,
                            padding: "8px 10px",
                            display: "flex", alignItems: "center", gap: 10,
                            cursor: "pointer",
                          }}
                        >
                          <span style={{ width: 10, height: 10, borderRadius: 5, background: g.color, flexShrink: 0 }} />
                          <span style={{
                            flex: 1, minWidth: 0,
                            fontSize: 13, fontWeight: active ? 600 : 500,
                            color: "var(--at-ink)",
                            overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                          }}>
                            {g.name}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </aside>
  );
}

Object.assign(window, { ScopesRail });
