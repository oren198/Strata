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
