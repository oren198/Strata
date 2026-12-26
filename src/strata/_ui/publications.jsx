
function scopeName(state, scopeId) {
  const s = (state.scopes || []).find((g) => g.id === scopeId);
  return s ? s.name : scopeId;
}

// Republication attribution line — "according to X, via Y" — or null for an
// item that originated in the scope it is being read from.
function relayAttribution(state, item) {
  if (!item || !item.origin_scope_id) return null;
  const origin = scopeName(state, item.origin_scope_id);
  const relay = item.relay_scope_id ? scopeName(state, item.relay_scope_id) : null;
  return relay && relay !== origin
    ? `According to ${origin}, via ${relay}.`
    : `According to ${origin}.`;
}

// ─────────────────────────────────────────────────────────────────────
// View 2 — Act history: publishes and withdrawals, honestly distinguishing
// a judged verdict, a mechanically-cascaded withdrawal, a judge failure, and
// an act still awaiting judgment.
// ─────────────────────────────────────────────────────────────────────

function pubStateWords(act, stateEntry) {
  const isWithdraw = act.act === "withdraw";
  if (!stateEntry) {
    return { label: "Awaiting judgment", chipClass: "at-pill", icon: "clock" };
  }
  if (stateEntry.state === "judged") {
    if (stateEntry.decision === "accept") {
      return isWithdraw
        ? { label: "Withdrawn", chipClass: "at-pill at-pill-ok", icon: "check-circle" }
        : { label: "Published", chipClass: "at-pill at-pill-ok", icon: "check-circle" };
    }
    return isWithdraw
      ? { label: "Withdrawal declined — still published", chipClass: "at-pill", icon: "x-circle" }
      : { label: "Declined", chipClass: "at-pill at-pill-bear", icon: "x-circle" };
  }
  if (stateEntry.state === "mechanical") {
    // A relay-cascade trigger names an upstream published item (pub_...);
    // a directive-removal trigger names a contribution or operator
    // retirement — everything else (ADR 0013 D4b vs. ADR 0007 D3).
    const isRelayCascade = (act.trigger || "").startsWith("pub_");
    return {
      label: isRelayCascade ? "Withdrawn automatically — its source withdrew it" : "Withdrawn automatically",
      chipClass: "at-pill",
      icon: "git-merge",
    };
  }
  if (stateEntry.state === "judge_failed") {
    return { label: "Judgment failed", chipClass: "at-pill at-pill-warn", icon: "alert-triangle" };
  }
  return { label: "Awaiting judgment", chipClass: "at-pill", icon: "clock" };
}

function pubJudgeFailedSentence(attempts) {
  const list = attempts || [];
  const n = list.length;
  const newest = list.reduce((best, a) => {
    if (!best) return a;
    return (a.attempted_at || "") > (best.attempted_at || "") ? a : best;
  }, null);
  const errorClass = (newest && newest.error_class) || "unknown error";
  return `The judge errored, so no verdict was reached — ${errorClass} after ${n} attempt${n === 1 ? "" : "s"}. The act stays in the record, unjudged.`;
}

function pubMechanicalSentence(act) {
  const isRelayCascade = (act.trigger || "").startsWith("pub_");
  if (isRelayCascade) {
    return "Removed mechanically because the item it relayed was withdrawn at its origin — no judge was involved.";
  }
  return "Removed mechanically because the directive it was anchored to left this scope's summary — no judge was involved.";
}

window.pubStateWords = pubStateWords;
window.relayAttribution = relayAttribution;
