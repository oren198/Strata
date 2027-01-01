// ─────────────────────────────────────────────────────────────────────
// Strata · Record trail view. The Console's "the record as a browsable
// trail" proof surface (Task 3 of the local-console plan): one scope's
// append-only record, newest first, every entry in plain words — including
// what was refused. UI-only — this view's fetch never runs on the
// contribute/judge path.
//
// Words only: scope-record.jsx draws the rows.
// ─────────────────────────────────────────────────────────────────────

const DECISION_META = {
  accept_as_directive: { label: "Accepted as directive" },
  accept_as_context: { label: "Accepted as context" },
  decline: { label: "Declined" },
};

const FALLBACK_META = { label: "Awaiting judgment" };

const JUDGE_FAILED_META = { label: "Judgment failed" };

// ADR 0014 pin 4: a manager-refresh contribution still awaiting its refresh's
// judgment is NOT a judge outage — it is an input change that has not been
// processed yet. Same "clock" family as FALLBACK_META (nothing has failed),
// distinct label so it never reads as an ordinary stuck judgment.
const REFRESH_PENDING_META = { label: "Refresh pending" };

// An engine note (state "note", from is_engine_note, issue 196) is the
// engine's own record that a change notice could not be delivered. It is
// not awaiting a judgment.
const ENGINE_NOTE_META = { label: "Engine note" };

// An unjudged note its scope or the operator closed. It is not waiting for anything.
const DISMISSED_META = { label: "Closed unjudged" };

// Pure — decides the plain-language label for one
// contribution's state. The single place these words are decided.
// `attempts` is accepted for signature parity with the judge_failed
// sentence builder below but does not affect the label itself. `subject` is
// the contribution's own `subject` field (ADR 0014 pin 4): a
// "manager-refresh" contribution still without a verdict is refresh-pending,
// never plain "Awaiting judgment" — an operator scanning this list for
// judge outages must not count it as one.
function stateWords(stateEntry, attempts, subject) {
  if (stateEntry && stateEntry.state === "note") return ENGINE_NOTE_META;
  if (stateEntry && stateEntry.state === "dismissed") return DISMISSED_META;
  if (!stateEntry || stateEntry.state === "pending") {
    return subject === "manager-refresh" ? REFRESH_PENDING_META : FALLBACK_META;
  }
  if (stateEntry.state === "judge_failed") return JUDGE_FAILED_META;
  if (stateEntry.state === "judged") {
    return DECISION_META[stateEntry.decision] ?? FALLBACK_META;
  }
  return FALLBACK_META;
}

// The extra sentence rendered under a judge_failed row.
function judgeFailedSentence(stateEntry, attempts) {
  const list = attempts || [];
  const n = list.length;
  const newest = list.reduce((best, a) => {
    if (!best) return a;
    return (a.attempted_at || "") > (best.attempted_at || "") ? a : best;
  }, null);
  const errorClass = (newest && newest.error_class) || (stateEntry && stateEntry.error_class) || "unknown error";
  return `The judge errored, so no verdict was reached — ${errorClass} after ${n} attempt${n === 1 ? "" : "s"}. The contribution stays in the record until it is judged again.`;
}

window.stateWords = stateWords;
