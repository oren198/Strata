// ─────────────────────────────────────────────────────────────────────
// Strata · Health. Read-only operational health from GET /health?since=&until=&scope=.
// Freshness ranking, sessions and judge usage over 7 / 30 / 90 days, and a daily
// breakdown by day, scope and kind. No version comparison and no memory-over-time.
// ─────────────────────────────────────────────────────────────────────

const HEALTH_WINDOWS = [
  { id: 7, label: "7 days" },
  { id: 30, label: "30 days" },
  { id: 90, label: "90 days" },
];
const HEALTH_PAGE_SIZE = 25;

function utcToday() {
  return new Date().toISOString().slice(0, 10);
}

function addDaysUtc(isoDay, deltaDays) {
  const ms = Date.parse(`${isoDay}T00:00:00Z`) + deltaDays * 86400000;
  return new Date(ms).toISOString().slice(0, 10);
}

function fmtInt(n) {
  return Number(n).toLocaleString("en-US");
}

function fmtShare(part, total) {
  if (!total) return "0%";
  return `${Math.round((part / total) * 100)}%`;
}

function fmtUsd(amount) {
  if (amount > 0 && amount < 0.01) return `$${amount.toFixed(4)}`;
  return `$${amount.toFixed(2)}`;
}

function formatErrorDetail(answer, status) {
  const detail = answer && answer.detail;
  if (typeof detail === "string" && detail) return detail;
  if (detail && typeof detail === "object") {
    if (typeof detail.detail === "string" && detail.detail) return detail.detail;
    if (Array.isArray(detail)) {
      const msgs = detail.map((item) => (item && item.msg) || String(item)).filter(Boolean);
      if (msgs.length) return msgs.join("; ");
    }
  }
  return `HTTP ${status}`;
}

async function fetchHealth({ since, until, scope }) {
  const params = new URLSearchParams();
  if (since) params.set("since", since);
  if (until) params.set("until", until);
  if (scope) params.set("scope", scope);
  const qs = params.toString();
  const url = `${STRATA_STORE.getApiBase()}/health${qs ? `?${qs}` : ""}`;
  const res = await window.strataFetch(url);
  const answer = await res.json().catch(() => ({}));
  if (res.ok) return answer;
  throw new Error(formatErrorDetail(answer, res.status));
}

function isSourceNotKept(dayEntry, coverage, source, field) {
  const notKept = Array.isArray(dayEntry.not_kept) ? dayEntry.not_kept : [];
  if (notKept.includes(source)) return true;
  if (field && dayEntry[field] === undefined) return true;
  if (coverage && coverage[source] && dayEntry.day < coverage[source]) return true;
  return false;
}

function isEmptyHealthStore(data) {
  if (!data) return false;
  const cov = data.coverage || {};
  const hasCoverage = ["record", "judge_usage", "sessions", "removals"].some(
    (key) => cov[key] !== null && cov[key] !== undefined,
  );
  const days = Array.isArray(data.days) ? data.days : [];
  const hasDayData = days.some((d) => (
    (d.notes && d.notes.length > 0)
    || (d.judge && d.judge.length > 0)
    || (d.sessions && d.sessions.length > 0)
  ));
  const freshness = Array.isArray(data.freshness) ? data.freshness : [];
  const hasFreshnessActivity = freshness.some(
    (f) => f.last_learned_at !== null || (f.sessions_read_since || 0) > 0,
  );
  return !hasCoverage && !hasDayData && !hasFreshnessActivity;
}

function HealthScreen({ state }) {
  const [windowDays, setWindowDays] = React.useState(30);
  const [data, setData] = React.useState(null);
  const [error, setError] = React.useState(null);
  const [loading, setLoading] = React.useState(true);
  const [scopeFilter, setScopeFilter] = React.useState("");
  const [kindFilter, setKindFilter] = React.useState("all");
  const [visibleCount, setVisibleCount] = React.useState(HEALTH_PAGE_SIZE);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const until = utcToday();
    const since = addDaysUtc(until, -(windowDays - 1));
    fetchHealth({ since, until })
      .then((body) => {
        if (cancelled) return;
        setData(body);
        setError(null);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err.message || "Could not read health.");
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, [windowDays]);

  React.useEffect(() => {
    setVisibleCount(HEALTH_PAGE_SIZE);
  }, [windowDays, scopeFilter, kindFilter]);

  const scopeNames = React.useMemo(() => {
    const map = {};
    ((state && state.scopes) || []).forEach((s) => { map[s.id] = s.name; });
    ((data && data.freshness) || []).forEach((f) => {
      if (f.scope_id && f.name) map[f.scope_id] = f.name;
    });
    return map;
  }, [state, data]);

  const scopeLabel = (id) => {
    if (id === null || id === undefined) return "Fleet-wide";
    return scopeNames[id] || id;
  };

  // Anchor the selected window (7 / 30 / 90 days) to the series end date.
  const series = React.useMemo(() => {
    if (!data) return null;
    const allDays = (Array.isArray(data.days) ? data.days : [])
      .slice()
      .sort((a, b) => (a.day < b.day ? -1 : a.day > b.day ? 1 : 0));
    const endDay = data.until || (allDays.length ? allDays[allDays.length - 1].day : utcToday());
    const startDay = addDaysUtc(endDay, -(windowDays - 1));
    const inWindow = allDays.filter((d) => d.day >= startDay && d.day <= endDay);
    const cov = data.coverage || {};

    // Sessions summary over kept days only.
    let contributed = 0;
    let closedOut = 0;
    let silent = 0;
    let sessionKeptDays = 0;
    let sessionMissingDays = 0;
    inWindow.forEach((d) => {
      if (isSourceNotKept(d, cov, "sessions", "sessions")) {
        sessionMissingDays += 1;
        return;
      }
      sessionKeptDays += 1;
      (d.sessions || []).forEach((row) => {
        contributed += row.contributed || 0;
        closedOut += row.closed_out || 0;
        silent += row.silent || 0;
      });
    });
    const sessionsNotKeptBefore = (
      cov.sessions && (startDay < cov.sessions || sessionMissingDays > 0)
    ) ? cov.sessions : null;

    // Judge usage summary over kept days only.
    let calls = 0;
    let tokens = 0;
    let costSum = 0;
    let judgeRowCount = 0;
    let missingPrice = false;
    let judgeKeptDays = 0;
    let judgeMissingDays = 0;
    let todayTokens = 0;
    let todayJudgeNotKept = false;
    inWindow.forEach((d) => {
      const notKept = isSourceNotKept(d, cov, "judge_usage", "judge");
      if (d.day === endDay) todayJudgeNotKept = notKept;
      if (notKept) {
        judgeMissingDays += 1;
        return;
      }
      judgeKeptDays += 1;
      (d.judge || []).forEach((row) => {
        judgeRowCount += 1;
        calls += row.calls || 0;
        const rowTokens = (row.input_tokens || 0) + (row.output_tokens || 0);
        tokens += rowTokens;
        if (d.day === endDay) todayTokens += rowTokens;
        if (typeof row.cost_usd === "number") costSum += row.cost_usd;
        else missingPrice = true;
      });
    });
    const judgeNotKeptBefore = (
      cov.judge_usage && (startDay < cov.judge_usage || judgeMissingDays > 0)
    ) ? cov.judge_usage : null;

    // Build table rows: newest day first, one row per (day, scope, kind) from notes and judge.
    const tableRows = [];
    const newestFirst = inWindow.slice().reverse();
    newestFirst.forEach((d) => {
      const recMissing = isSourceNotKept(d, cov, "record", "notes");
      const remMissing = isSourceNotKept(d, cov, "removals", null);
      const judgeMissing = isSourceNotKept(d, cov, "judge_usage", "judge");

      (d.notes || []).forEach((n, idx) => {
        tableRows.push({
          id: `${d.day}:note:${n.scope_id || "_"}:${n.kind}:${idx}`,
          day: d.day,
          scope_id: n.scope_id,
          scope_name: scopeLabel(n.scope_id),
          kind: n.kind,
          sent: recMissing ? "not kept" : n.sent,
          accepted: recMissing ? "not kept" : n.accepted,
          declined: recMissing ? "not kept" : n.declined,
          removed: remMissing || n.removed === undefined ? "not kept" : n.removed,
          judge_calls: judgeMissing ? "not kept" : "—",
          tokens: judgeMissing ? "not kept" : "—",
          cost: judgeMissing ? "not kept" : "—",
        });
      });

      if (!judgeMissing) {
        (d.judge || []).forEach((j, idx) => {
          const rowTokens = (j.input_tokens || 0) + (j.output_tokens || 0);
          tableRows.push({
            id: `${d.day}:judge:${j.scope_id || "_"}:${j.call_kind}:${idx}`,
            day: d.day,
            scope_id: j.scope_id,
            scope_name: scopeLabel(j.scope_id),
            kind: j.call_kind,
            sent: recMissing ? "not kept" : "—",
            accepted: recMissing ? "not kept" : "—",
            declined: recMissing ? "not kept" : "—",
            removed: remMissing ? "not kept" : "—",
            judge_calls: j.calls,
            tokens: fmtInt(rowTokens),
            cost: typeof j.cost_usd === "number" ? fmtUsd(j.cost_usd) : "not known",
          });
        });
      }
    });

    return {
      startDay,
      endDay,
      sessions: {
        contributed,
        closedOut,
        silent,
        total: contributed + closedOut + silent,
        keptDays: sessionKeptDays,
        missingDays: sessionMissingDays,
        notKeptBefore: sessionsNotKeptBefore,
      },
      judge: {
        calls,
        tokens,
        costSum,
        rowCount: judgeRowCount,
        missingPrice,
        keptDays: judgeKeptDays,
        missingDays: judgeMissingDays,
        notKeptBefore: judgeNotKeptBefore,
        todayTokens,
        todayNotKept: todayJudgeNotKept,
      },
      tableRows,
    };
  }, [data, windowDays, scopeNames]);

  const freshnessRows = React.useMemo(() => (
    ((data && data.freshness) || []).map((row) => ({
      id: row.scope_id,
      name: row.name || scopeLabel(row.scope_id),
      reads: `read in ${row.sessions_read_since} sessions since it last learned`,
      learned: row.last_learned_at === null || row.days_since === null
        ? "never learned"
        : `last learned ${row.days_since} days ago`,
    }))
  ), [data, scopeNames]);

  const scopeChips = React.useMemo(() => {
    const seen = new Map();
    if (series) {
      series.tableRows.forEach((r) => {
        const key = r.scope_id === null || r.scope_id === undefined ? "__fleet__" : r.scope_id;
        if (!seen.has(key)) seen.set(key, { name: r.scope_name, count: 0 });
        seen.get(key).count += 1;
      });
    }
    ((data && data.freshness) || []).forEach((f) => {
      if (f.scope_id && !seen.has(f.scope_id)) {
        seen.set(f.scope_id, { name: f.name || f.scope_id, count: 0 });
      }
    });
    const total = series ? series.tableRows.length : 0;
    return [
      { id: "", label: "All scopes", count: total },
      ...[...seen.entries()]
        .sort((a, b) => a[1].name.localeCompare(b[1].name))
        .map(([id, info]) => ({ id, label: info.name, count: info.count })),
    ];
  }, [series, data]);

  const scopeFilteredRows = React.useMemo(() => {
    if (!series) return [];
    if (!scopeFilter) return series.tableRows;
    return series.tableRows.filter((r) => {
      const key = r.scope_id === null || r.scope_id === undefined ? "__fleet__" : r.scope_id;
      return key === scopeFilter;
    });
  }, [series, scopeFilter]);

  const kindChips = React.useMemo(() => {
    const counts = new Map();
    scopeFilteredRows.forEach((r) => counts.set(r.kind, (counts.get(r.kind) || 0) + 1));
    return [
      { id: "all", label: "All", count: scopeFilteredRows.length },
      ...[...counts.entries()]
        .sort((a, b) => a[0].localeCompare(b[0]))
        .map(([kind, count]) => ({ id: kind, label: kind.replace(/_/g, " "), count })),
    ];
  }, [scopeFilteredRows]);

  const filteredRows = React.useMemo(() => (
    kindFilter === "all"
      ? scopeFilteredRows
      : scopeFilteredRows.filter((r) => r.kind === kindFilter)
  ), [scopeFilteredRows, kindFilter]);

  const shownRows = filteredRows.slice(0, visibleCount);
  const emptyStore = data && isEmptyHealthStore(data);

  const freshnessColumns = [
    { key: "name", label: "Scope" },
    { key: "reads", label: "Reads since learning" },
    { key: "learned", label: "Last learned" },
  ];

  const detailColumns = [
    { key: "day", label: "Day" },
    { key: "scope_name", label: "Scope" },
    { key: "kind", label: "Kind" },
    { key: "sent", label: "Sent" },
    { key: "accepted", label: "Accepted" },
    { key: "declined", label: "Declined" },
    { key: "removed", label: "Removed" },
    { key: "judge_calls", label: "Judge calls" },
    { key: "tokens", label: "Tokens" },
    { key: "cost", label: "Cost" },
  ];

  return (
    <div className="ds-health">
      <DS.PageHeader
        title="Health"
        lede={series && !emptyStore
          ? `${series.startDay} to ${series.endDay} (${(data && data.timezone) || "UTC"})`
          : undefined}
      />

      {error && (
        <DS.MessageBar title="Health could not be read.">
          {error}
        </DS.MessageBar>
      )}

      {loading && !data && !error && <DS.Loading />}
      {emptyStore && (
        <DS.EmptyState
          title="Nothing recorded yet"
          text="Activity will appear here once sessions read or contribute to memory."
        />
      )}

      {data && !emptyStore && series && (
        <>
          <div className="ds-health-window" data-section="window">
            <DS.FilterChips
              label="Time window"
              items={HEALTH_WINDOWS}
              active={windowDays}
              onPick={setWindowDays}
            />
          </div>

          <div data-section="freshness">
            <DS.Section title="Freshness" count={freshnessRows.length}>
              <DS.Table
                columns={freshnessColumns}
                rows={freshnessRows}
                empty="No active scopes."
              />
            </DS.Section>
          </div>

          <div data-section="sessions">
            <DS.Section title={`Sessions (${windowDays} days)`}>
              {series.sessions.keptDays === 0 ? (
                <p className="ds-muted">not kept</p>
              ) : (
                <dl className="ds-health-stats">
                  <div>
                    <dt>Contributed</dt>
                    <dd data-stat="sessions-contributed">
                      {fmtInt(series.sessions.contributed)} ({fmtShare(series.sessions.contributed, series.sessions.total)})
                    </dd>
                  </div>
                  <div>
                    <dt>Closed out</dt>
                    <dd data-stat="sessions-closed-out">
                      {fmtInt(series.sessions.closedOut)} ({fmtShare(series.sessions.closedOut, series.sessions.total)})
                    </dd>
                  </div>
                  <div>
                    <dt>Silent</dt>
                    <dd data-stat="sessions-silent">
                      {fmtInt(series.sessions.silent)} ({fmtShare(series.sessions.silent, series.sessions.total)})
                    </dd>
                  </div>
                </dl>
              )}
              {series.sessions.notKeptBefore && (
                <p className="ds-muted" data-note="sessions-coverage">
                  Sessions not kept before {series.sessions.notKeptBefore}.
                </p>
              )}
              {!series.sessions.notKeptBefore && series.sessions.missingDays > 0 && (
                <p className="ds-muted" data-note="sessions-coverage">
                  Sessions not kept for some days in this window.
                </p>
              )}
            </DS.Section>
          </div>

          <div data-section="judge-usage">
            <DS.Section title={`Judge usage (${windowDays} days)`}>
              {series.judge.keptDays === 0 ? (
                <p className="ds-muted">not kept</p>
              ) : (
                <dl className="ds-health-stats">
                  <div>
                    <dt>Judge calls</dt>
                    <dd data-stat="judge-calls">{fmtInt(series.judge.calls)}</dd>
                  </div>
                  <div>
                    <dt>Tokens</dt>
                    <dd data-stat="judge-tokens">{fmtInt(series.judge.tokens)} tokens</dd>
                  </div>
                  {data.token_limit !== null && data.token_limit !== undefined && (
                    <div>
                      <dt>Today ({series.endDay})</dt>
                      <dd data-stat="judge-today-limit">
                        {series.judge.todayNotKept
                          ? "not kept"
                          : `${fmtInt(series.judge.todayTokens)} of ${fmtInt(data.token_limit)} tokens`}
                      </dd>
                    </div>
                  )}
                  <div>
                    <dt>Cost</dt>
                    <dd data-stat="judge-cost">
                      {series.judge.rowCount === 0
                        ? "—"
                        : series.judge.missingPrice
                          ? "cost not known for some calls"
                          : fmtUsd(series.judge.costSum)}
                    </dd>
                  </div>
                </dl>
              )}
              {series.judge.keptDays > 0 && series.judge.missingPrice && data.price_note && (
                <p className="ds-muted" data-note="price-note">{data.price_note}</p>
              )}
              {series.judge.notKeptBefore && (
                <p className="ds-muted" data-note="judge-coverage">
                  Judge usage not kept before {series.judge.notKeptBefore}.
                </p>
              )}
            </DS.Section>
          </div>

          <div data-section="daily-table">
            <DS.Section title="By day, scope and kind" count={filteredRows.length}>
              <div className="ds-health-filters">
                <div data-filter="scope">
                  <DS.FilterChips
                    label="Filter by scope"
                    items={scopeChips}
                    active={scopeFilter}
                    onPick={setScopeFilter}
                  />
                </div>
                <div data-filter="kind">
                  <DS.FilterChips
                    label="Filter by kind"
                    items={kindChips}
                    active={kindFilter}
                    onPick={setKindFilter}
                  />
                </div>
              </div>
              <p className="ds-muted" data-stat="table-total">
                Showing {shownRows.length} of {filteredRows.length} {filteredRows.length === 1 ? "row" : "rows"}
              </p>
              <DS.Table
                columns={detailColumns}
                rows={shownRows}
                empty="No activity in this window."
              />
              {shownRows.length < filteredRows.length && (
                <div className="ds-actions ds-health-more">
                  <button
                    type="button"
                    className="ds-btn"
                    onClick={() => setVisibleCount((n) => n + HEALTH_PAGE_SIZE)}
                  >
                    Load more
                  </button>
                </div>
              )}
            </DS.Section>
          </div>
        </>
      )}
    </div>
  );
}

Object.assign(window, { HealthScreen });
