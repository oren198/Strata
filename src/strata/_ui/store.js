// ─────────────────────────────────────────────────────────────────────
// Strata · store.
// Mostly read-only: judgment stays automatic. The one exception is the
// operator's own supersede/retire actions (P5) — an in-person correction to
// a scope's own summary, on exception, never the ordinary contribute path.
//
// Data model mirrors the backend API shapes:
//   strata  — ordered horizontal lanes. {id, name}
//   scopes  — colored bubbles, each belongs to one stratum.
//             {id, stratum_id, name, color, summary}
//   memories — items inside a scope. {id, scope_id, title, content, type, created}
//             type ∈ "directive" | "context"
//   edges   — between scopes. {from, to}.
//
// API base URL is read from <meta name="strata-api-base" content="..."> in
// index.html. When the tag is absent or its content is empty it defaults to
// window.location.origin — the host and port the Console was served from — so
// `strata start --port 8123` yields a Console that reaches its own backend.
// ─────────────────────────────────────────────────────────────────────

(function () {
  // ── Console token (strata start --require-token) ─────────────────
  // `strata start --require-token` prints a link ending in #token=...; browsers never send a
  // fragment to a server. The token is kept in this tab's session storage (never localStorage, never
  // a cookie), the fragment is removed from the address bar, and every API call below carries it as
  // `Authorization: Bearer`. With no token, strataFetch is plain fetch: the page behaves as before.
  const TOKEN_KEY = "strata.console.token";
  function consoleToken() {
    try {
      const m = /^#token=([A-Za-z0-9_-]+)$/.exec(window.location.hash || "");
      if (m) {
        window.sessionStorage.setItem(TOKEN_KEY, m[1]);
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      }
      return window.sessionStorage.getItem(TOKEN_KEY);
    } catch (e) {
      return null;
    }
  }
  // Inside this file `fetch` is this function, so every call below carries the token; the page's
  // other scripts call window.strataFetch. Without a token it is the plain fetch.
  const nativeFetch = window.fetch ? window.fetch.bind(window) : undefined;
  function fetch(url, options) {
    const token = consoleToken();
    if (!token) return nativeFetch(url, options);
    const opts = Object.assign({}, options);
    const headers = new Headers(opts.headers || {});
    headers.set("Authorization", "Bearer " + token);
    opts.headers = headers;
    return nativeFetch(url, opts);
  }
  const strataFetch = fetch;
  window.strataFetch = strataFetch;

  // The server's own words for a 401 or 403 ("Console token missing or wrong ... open the link strata
  // start printed"), which already say what to do. null for any other answer.
  async function refusalText(resp) {
    if (!resp || (resp.status !== 401 && resp.status !== 403)) return null;
    try {
      const body = await resp.json();
      const detail = body && body.detail;
      const text = detail && typeof detail === "object" ? detail.detail : detail;
      return typeof text === "string" && text ? text : null;
    } catch (e) {
      return null;
    }
  }
  window.strataRefusalText = refusalText;
  consoleToken();

  // Resolve the API base URL from a <meta> tag, falling back to the origin the
  // Console is served from. The meta override only matters when the UI is
  // hosted separately from the API.
  function getApiBase() {
    const meta = document.querySelector('meta[name="strata-api-base"]');
    const content = meta && meta.getAttribute("content");
    return (content && content.trim()) || window.location.origin;
  }

  // How often to refresh state from the backend (milliseconds).
  const REFRESH_INTERVAL_MS = 5000;

  // Per-user UI preferences stored locally (theme, graph options).
  // These are NOT modelling state — they stay in localStorage.
  const PREFS_KEY = "strata.ui.prefs";

  function loadPrefs() {
    try {
      const raw = localStorage.getItem(PREFS_KEY);
      return raw ? JSON.parse(raw) : {};
    } catch (e) {
      return {};
    }
  }

  function savePrefs(prefs) {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch (e) {
      console.warn("Strata: failed to save UI prefs.", e);
    }
  }

  // Assign a deterministic colour to a scope based on index.
  const PALETTE = ["#c026d3", "#16a34a", "#ca8a04", "#7c3aed", "#2563eb", "#dc2626", "#0891b2", "#65a30d", "#db2777"];
  function pickColor(i) { return PALETTE[i % PALETTE.length]; }

  // Build an empty/loading state while we wait for the backend.
  function makeEmpty() {
    return {
      strata: [],
      scopes: [],
      memories: [],
      edges: [],
      automation: null,
      automation_line: null,
      read_only: false,
      token_required: false,
    };
  }

  // Fetch the fleet config from GET /scopes and return a normalised state.
  async function fetchFleet() {
    const base = getApiBase();
    const resp = await fetch(`${base}/scopes`);
    if (!resp.ok) {
      const refusal = await refusalText(resp);
      if (refusal) throw Object.assign(new Error(refusal), { refused: true });
      throw new Error(`GET /scopes returned ${resp.status}`);
    }
    const data = await resp.json();

    // Backend returns: { strata, scopes, edges }
    // Scopes use stratum_id (snake_case) — keep as-is.
    // We don't fetch memories upfront; the scope-detail panel fetches the
    // summary on demand via GET /scopes/{id}/summary.
    return {
      strata: data.strata || [],
      scopes: (data.scopes || []).map((s, i) => ({
        ...s,
        // Assign a stable colour if the backend doesn't provide one.
        color: s.color || pickColor(i),
      })),
      memories: [], // V1: memory items are not stored in UI state; summaries are fetched per-scope.
      // Backend edges are {from_scope_id, to_scope_id}; the rest of the UI
      // (graph links, scope-detail relations) reads {from, to}. Normalise here
      // so there is a single edge-field contract inside the app — otherwise the
      // lookups silently miss and drill-in shows "No relations" (#65).
      edges: (data.edges || []).map((e) => ({
        from: e.from_scope_id,
        to: e.to_scope_id,
        kind: e.kind, // "chain" (child to parent) or "reference" (reader to publisher)
      })),
      automation: data.automation || null,
      automation_line: data.automation_line || null,
      read_only: Boolean(data.read_only),
      token_required: Boolean(data.token_required),
    };
  }

  // Fetch the summary for a single scope.
  async function fetchScopeSummary(scope_id) {
    const base = getApiBase();
    const resp = await fetch(`${base}/scopes/${encodeURIComponent(scope_id)}/summary`);
    if (!resp.ok) {
      if (resp.status === 404) return null;
      throw new Error(`GET /scopes/${scope_id}/summary returned ${resp.status}`);
    }
    return resp.json(); // { scope_id, directives, context, updated_at, retirements }
  }

  // The server's own words about why it did not do something: `detail`, one level deeper when a
  // request was refused (401, 403).
  function reasonOf(data) {
    const detail = data && data.detail;
    const said = detail && typeof detail === "object" ? detail.detail : detail;
    return typeof said === "string" && said ? said : null;
  }

  // What the scope panel and the search read from 1.26 on.
  async function _read(path) {
    const resp = await fetch(`${getApiBase()}${path}`);
    const data = await resp.json().catch(() => null);
    if (!resp.ok) throw Object.assign(new Error(reasonOf(data) || `GET ${path} returned ${resp.status}`), { status: resp.status });
    return data;
  }
  const fetchScopeKnowledge = (scope_id) => _read(`/scopes/${encodeURIComponent(scope_id)}/knowledge`);
  const fetchRemovals = (scope_id) => _read(`/removals?scope=${encodeURIComponent(scope_id)}`);
  const fetchDirectiveBinds = (directive_id) => _read(`/directives/${encodeURIComponent(directive_id)}/binds`);
  const fetchItemHistory = (item_id) => _read(`/history/${encodeURIComponent(item_id)}`);
  // asked: { scope, since, until, states, limit, before }; what is empty is not asked for.
  function fetchLeftMemory(asked = {}) {
    const qs = new URLSearchParams(Object.entries(asked).filter(([, value]) => value));
    return _read(`/left-memory${qs.toString() && `?${qs}`}`);
  }
  const fetchScopeStarts = () => _read("/scope-starts");
  const searchMemory = (query) => _read(`/search?q=${encodeURIComponent(query)}`);

  // Fetch one page of a scope's declined contributions (UI-only endpoint).
  async function fetchScopeDeclines(scope_id, { limit, before_id } = {}) {
    const base = getApiBase();
    const qs = new URLSearchParams();
    if (limit) qs.set("limit", String(limit));
    if (before_id) qs.set("before_id", before_id);
    const suffix = qs.toString() ? `?${qs}` : "";
    const url = `${base}/scopes/${encodeURIComponent(scope_id)}/declines${suffix}`;
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`GET /scopes/${scope_id}/declines returned ${resp.status}`);
    return resp.json();
  }

  // Fetch the fleet-wide staleness metric (UI-only endpoint).
  async function fetchStaleness({ window_days } = {}) {
    const base = getApiBase();
    const qs = window_days ? `?window_days=${window_days}` : "";
    const resp = await fetch(`${base}/staleness${qs}`);
    if (!resp.ok) throw new Error(`GET /staleness returned ${resp.status}`);
    return resp.json();
  }

  // Fetch one page of a scope's record (newest first). Walk back with before_id.
  async function fetchScopeRecord(scope_id, { limit, before_id } = {}) {
    const base = getApiBase();
    const qs = new URLSearchParams();
    if (limit) qs.set("limit", String(limit));
    if (before_id) qs.set("before_id", before_id);
    const suffix = qs.toString() ? `?${qs}` : "";
    const resp = await fetch(`${base}/scopes/${encodeURIComponent(scope_id)}/record${suffix}`);
    if (!resp.ok) throw new Error(`GET /scopes/${scope_id}/record returned ${resp.status}`);
    return resp.json();
  }

  // Fetch one record entry with its verdict and failed attempts.
  async function fetchRecordEntry(scope_id, contribution_id) {
    const base = getApiBase();
    const resp = await fetch(
      `${base}/scopes/${encodeURIComponent(scope_id)}/record/${encodeURIComponent(contribution_id)}`
    );
    if (!resp.ok) throw new Error(`GET record entry returned ${resp.status}`);
    return resp.json();
  }

  // Compose a scope's perspective as an agent bound to it would receive it.
  async function fetchPerspective(scope_id) {
    const base = getApiBase();
    const resp = await fetch(`${base}/scopes/${encodeURIComponent(scope_id)}/perspective`);
    if (!resp.ok) throw new Error(`GET /scopes/${scope_id}/perspective returned ${resp.status}`);
    return resp.json();
  }

  // Fetch a scope's current publication — its curated outward face.
  async function fetchScopePublication(scope_id) {
    const base = getApiBase();
    const resp = await fetch(`${base}/scopes/${encodeURIComponent(scope_id)}/publication`);
    if (!resp.ok) throw new Error(`GET /scopes/${scope_id}/publication returned ${resp.status}`);
    return resp.json();
  }

  // Fetch a scope's publish/withdraw act history.
  async function fetchScopePublicationRecord(scope_id) {
    const base = getApiBase();
    const resp = await fetch(`${base}/scopes/${encodeURIComponent(scope_id)}/publication/record`);
    if (!resp.ok) {
      throw new Error(`GET /scopes/${scope_id}/publication/record returned ${resp.status}`);
    }
    return resp.json();
  }

  async function _post(url, payload) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => null);
    if (!resp.ok) {
      const err = new Error(reasonOf(data) || `Request failed (${resp.status})`);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  // Operator correction, in person: replace a directive in a scope's summary.
  async function supersedeDirective(scope_id, directive_id, { content, subject, reason }) {
    const base = getApiBase();
    return _post(
      `${base}/scopes/${encodeURIComponent(scope_id)}/directives/${encodeURIComponent(directive_id)}/supersede`,
      { content, subject: subject || null, reason: reason || undefined },
    );
  }

  // Operator retirement, in person: withdraw a directive, no replacement.
  async function retireDirective(scope_id, directive_id, { reason }) {
    const base = getApiBase();
    return _post(
      `${base}/scopes/${encodeURIComponent(scope_id)}/directives/${encodeURIComponent(directive_id)}/retire`,
      { reason: reason || null },
    );
  }

  // Which retired or removed directives the engine would bring back now; scope_id null reads all.
  async function fetchRestorable(scope_id) {
    const base = getApiBase();
    const qs = scope_id ? `?scope_id=${encodeURIComponent(scope_id)}` : "";
    const resp = await fetch(`${base}/operator/restorable${qs}`);
    if (!resp.ok) throw new Error(`GET /operator/restorable returned ${resp.status}`);
    return resp.json(); // { directives: [...] }
  }

  // A restore the meaning check stops answers 409 with needs_confirmation: that answer is
  // returned, not thrown, and the operator's yes is sent as despite_conflict.
  async function restoreDirective(scope_id, directive_id, { reason, despiteConflict }) {
    const base = getApiBase();
    const url = `${base}/operator/scopes/${encodeURIComponent(scope_id)}/directives/${encodeURIComponent(directive_id)}/restore`;
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(despiteConflict ? { reason, despite_conflict: true } : { reason }),
    });
    const data = await resp.json().catch(() => null);
    if (resp.status === 409 && data && data.needs_confirmation) return data;
    if (!resp.ok) throw new Error(reasonOf(data) || `Request failed (${resp.status})`);
    return data;
  }

  // ADR 0017 P5: operator_evidence rows attached at a scope's own operator
  // directives — unseen only by default, `all` includes already-seen rows.
  async function fetchOperatorEvidence(scope_id, { all } = {}) {
    const base = getApiBase();
    const qs = all ? "?all=true" : "";
    const resp = await fetch(
      `${base}/scopes/${encodeURIComponent(scope_id)}/operator-evidence${qs}`,
    );
    if (!resp.ok) {
      throw new Error(`GET /scopes/${scope_id}/operator-evidence returned ${resp.status}`);
    }
    return resp.json(); // { evidence: [...] }
  }

  // Mark one evidence row seen — an explicit operator act, never a bare read.
  async function markOperatorEvidenceSeen(evidence_id) {
    const base = getApiBase();
    return _post(`${base}/operator-evidence/${encodeURIComponent(evidence_id)}/seen`, {});
  }

  // The restore act's detection surface: every withdrawal a correction sweep
  // made in a scope, plus #219 C's own unresolved/overflow rows.
  async function fetchCorrectionWithdrawals(scope_id, { all } = {}) {
    const base = getApiBase();
    const qs = all ? "?all=true" : "";
    const resp = await fetch(
      `${base}/scopes/${encodeURIComponent(scope_id)}/correction-withdrawals${qs}`,
    );
    if (!resp.ok) {
      throw new Error(`GET /scopes/${scope_id}/correction-withdrawals returned ${resp.status}`);
    }
    return resp.json();
  }

  // Operator restore, in person: bring a correction-withdrawn item back
  // under its original id and bytes.
  async function restoreCorrectionWithdrawal(scope_id, item_id, { reason } = {}) {
    const base = getApiBase();
    return _post(
      `${base}/scopes/${encodeURIComponent(scope_id)}/correction-withdrawals/${encodeURIComponent(item_id)}/restore`,
      { reason: reason || null },
    );
  }

  // Open scope candidates (non-operator items). Read-only in the Console.
  async function fetchScopeCandidates(scope_id) {
    const base = getApiBase();
    const resp = await fetch(
      `${base}/scopes/${encodeURIComponent(scope_id)}/retirement-candidates`,
    );
    if (!resp.ok) {
      throw new Error(`GET /scopes/${scope_id}/retirement-candidates returned ${resp.status}`);
    }
    return resp.json();
  }

  async function fetchReviewReports(scope_id) {
    const base = getApiBase();
    const resp = await fetch(`${base}/scopes/${encodeURIComponent(scope_id)}/review-reports`);
    if (!resp.ok) {
      throw new Error(`GET /scopes/${scope_id}/review-reports returned ${resp.status}`);
    }
    return resp.json();
  }

  // Open candidates on operator items.
  async function fetchOperatorCandidates(scope_id) {
    const base = getApiBase();
    const qs = scope_id ? `?scope_id=${encodeURIComponent(scope_id)}` : "";
    const resp = await fetch(`${base}/operator/retirement-candidates${qs}`);
    if (!resp.ok) {
      throw new Error(`GET /operator/retirement-candidates returned ${resp.status}`);
    }
    return resp.json();
  }

  // Snooze one operator-item candidate. The caller rejects days outside 1..365 first.
  async function dismissOperatorCandidate(candidate_id, { reason, days }) {
    const base = getApiBase();
    return _post(
      `${base}/operator/retirement-candidates/${encodeURIComponent(candidate_id)}/dismiss`,
      { reason, days },
    );
  }

  // Scope forgetting counts. Operator items are not in the totals.
  async function fetchForgettingMetrics(scope_id) {
    const base = getApiBase();
    const qs = scope_id ? `?scope_id=${encodeURIComponent(scope_id)}` : "";
    const resp = await fetch(`${base}/forgetting-metrics${qs}`);
    if (!resp.ok) throw new Error(`GET /forgetting-metrics returned ${resp.status}`);
    return resp.json();
  }

  // Held items (ADR 0018). Read-only: approve and reject are the CLI's, never the Console's.
  async function fetchReviewHeld() {
    const base = getApiBase();
    const resp = await fetch(`${base}/review/held`);
    if (!resp.ok) throw new Error(`GET /review/held returned ${resp.status}`);
    return resp.json();
  }

  // Pending fleet structure changes. Apply and reject are operator-only;
  // the request body does not name a scope.

  async function fetchFleetChanges() {
    const base = getApiBase();
    const resp = await fetch(`${base}/fleet/changes`);
    if (!resp.ok) throw new Error(`GET /fleet/changes returned ${resp.status}`);
    return resp.json();
  }

  // Applied structure acts. Read-only: events and conflict lines already recorded.
  async function fetchFleetActs() {
    const base = getApiBase();
    const resp = await fetch(`${base}/fleet/acts`);
    if (!resp.ok) throw new Error(`GET /fleet/acts returned ${resp.status}`);
    return resp.json();
  }

  async function applyFleetChange(change_id) {
    const base = getApiBase();
    return _post(`${base}/fleet/changes/${encodeURIComponent(change_id)}/apply`, {});
  }

  async function rejectFleetChange(change_id) {
    const base = getApiBase();
    return _post(`${base}/fleet/changes/${encodeURIComponent(change_id)}/reject`, {});
  }

  async function applyFleetSetting(scope_id, key, value) {
    const base = getApiBase();
    return _post(`${base}/fleet/apply`, {
      change_type: "set_setting",
      payload: { scope_id, key, value },
    });
  }

  async function previewFleetSetting(scope_id, key, value) {
    const base = getApiBase();
    return _post(`${base}/fleet/dry-run`, {
      change_type: "set_setting",
      payload: { scope_id, key, value },
    });
  }

  function hasToken() {
    return Boolean(consoleToken());
  }

  // "Keep withdrawn": acknowledge the withdrawal without restoring it.
  async function acknowledgeCorrectionWithdrawal(scope_id, item_id) {
    const base = getApiBase();
    return _post(
      `${base}/scopes/${encodeURIComponent(scope_id)}/correction-withdrawals/${encodeURIComponent(item_id)}/acknowledge`,
      {},
    );
  }

  // Helpers used in graph layout.
  function stratumIndex(state, stratum_id) {
    return state.strata.findIndex((s) => s.id === stratum_id);
  }
  function edgeAllowed(state, fromScopeId, toScopeId) {
    if (fromScopeId === toScopeId) return false;
    const a = state.scopes.find((g) => g.id === fromScopeId);
    const b = state.scopes.find((g) => g.id === toScopeId);
    if (!a || !b) return false;
    const ai = stratumIndex(state, a.stratum_id);
    const bi = stratumIndex(state, b.stratum_id);
    if (ai < 0 || bi < 0) return false;
    return Math.abs(ai - bi) <= 1;
  }

  window.STRATA_STORE = {
    makeEmpty,
    fetchFleet,
    fetchScopeSummary,
    fetchScopeKnowledge,
    fetchRemovals,
    fetchDirectiveBinds,
    fetchItemHistory,
    fetchLeftMemory,
    fetchScopeStarts,
    searchMemory,
    fetchScopeDeclines,
    fetchStaleness,
    fetchScopeRecord,
    fetchRecordEntry,
    fetchPerspective,
    fetchScopePublication,
    fetchScopePublicationRecord,
    supersedeDirective,
    retireDirective,
    fetchRestorable,
    restoreDirective,
    fetchOperatorEvidence,
    markOperatorEvidenceSeen,
    fetchCorrectionWithdrawals,
    restoreCorrectionWithdrawal,
    acknowledgeCorrectionWithdrawal,
    fetchScopeCandidates,
    fetchReviewReports,
    fetchOperatorCandidates,
    dismissOperatorCandidate,
    fetchForgettingMetrics,
    fetchReviewHeld,
    fetchFleetChanges,
    fetchFleetActs,
    applyFleetChange,
    rejectFleetChange,
    applyFleetSetting,
    previewFleetSetting,
    hasToken,
    stratumIndex,
    edgeAllowed,
    loadPrefs,
    savePrefs,
    getApiBase,
    REFRESH_INTERVAL_MS,
  };
})();

