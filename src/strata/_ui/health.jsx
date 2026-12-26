// ─────────────────────────────────────────────────────────────────────
// Strata · Health. Read-only operational health from GET /health?since=&until=&scope=.
// Matches the approved Console sketch: what sessions did, judge use today + window totals,
// freshness worst first (linking to each scope's panel), and two separate tables for judge
// use and notes. No version comparison, no memory-over-time, no inline styles or hex colours.
// ─────────────────────────────────────────────────────────────────────

const HEALTH_WINDOWS = [
  { id: 7, label: "7 days" },
  { id: 30, label: "30 days" },
  { id: 90, label: "90 days" },
];
const HEALTH_PAGE_SIZE = 25;
const FRESHNESS_STATES = {
  no_memory: ["No memory yet", "info"],
  no_summary: ["No summary yet", "warn"],
  stale: ["Stale", "warn"],
  fresh: ["Fresh", "ok"],
};

function utcToday() {
  return new Date().toISOString().slice(0, 10);
}

function addDaysUtc(isoDay, deltaDays) {
  const ms = Date.parse(`${isoDay}T00:00:00Z`) + deltaDays * 86400000;
  return new Date(ms).toISOString().slice(0, 10);
}

function fmtInt(n) {
  return formatNumber(n);
}

function fmtUsd(amount) {
  if (amount > 0 && amount < 0.01) return `$${amount.toFixed(4)}`;
  return `$${amount.toFixed(2)}`;
}

// Format a UTC YYYY-MM-DD day through format.jsx's dayOf(), anchored at 12:00Z so negative
// UTC offsets never shift the calendar day backward.
function formatHealthDay(isoDay) {
  if (!isoDay) return "";
  const iso = /^\d{4}-\d\d-\d\d$/.test(isoDay) ? `${isoDay}T12:00:00Z` : isoDay;
  return dayOf(iso);
}

function HealthDay({ day }) {
  return <time className="ds-health-day" dateTime={day}>{formatHealthDay(day)}</time>;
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

function StackedBar({ parts, totalOverride, label }) {
  const sum = parts.reduce((acc, p) => acc + p.value, 0);
  const denom = totalOverride !== undefined ? totalOverride : sum;
  let offset = 0;
  const segments = denom > 0
    ? parts.map((p) => {
      const pct = Math.min(100 - offset, Math.max(0, (p.value / denom) * 100));
      const x = offset;
      offset += pct;
      return { key: p.key, x, pct, cls: p.cls };
    })
    : [];
  return (
    <div className="ds-health-bar" role="img" aria-label={label}>
      <svg width="100%" height="12" viewBox="0 0 100 12" preserveAspectRatio="none" aria-hidden="true">
        <rect className="ds-health-bar-track" x="0" y="0" width="100" height="12" />
        {segments.map((seg) => (
          seg.pct > 0 && (
            <rect
              key={seg.key}
              className={seg.cls}
              x={seg.x}
              y="0"
              width={seg.pct}
              height="12"
            />
          )
        ))}
      </svg>
    </div>
  );
}

function buildScopeChips(rows, freshness) {
  const seen = new Map();
  rows.forEach((r) => {
    const key = r.scope_id === null || r.scope_id === undefined ? "__fleet__" : r.scope_id;
    if (!seen.has(key)) seen.set(key, { name: r.scope_name, count: 0 });
    seen.get(key).count += 1;
  });
  (freshness || []).forEach((f) => {
    if (f.scope_id && !seen.has(f.scope_id)) {
      seen.set(f.scope_id, { name: f.name || f.scope_id, count: 0 });
    }
  });
  return [
    { id: "", label: "All scopes", count: rows.length },
    ...[...seen.entries()]
      .sort((a, b) => a[1].name.localeCompare(b[1].name))
      .map(([id, info]) => ({ id, label: info.name, count: info.count })),
  ];
}

function buildKindChips(rows) {
  const counts = new Map();
  rows.forEach((r) => counts.set(r.kind, (counts.get(r.kind) || 0) + 1));
  return [
    { id: "all", label: "All", count: rows.length },
    ...[...counts.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([kind, count]) => ({ id: kind, label: kind.replace(/_/g, " "), count })),
  ];
}

function HealthScreen({ state, onScope, onOpenSettings }) {
  const [windowDays, setWindowDays] = React.useState(30);
  const [data, setData] = React.useState(null);
  const [error, setError] = React.useState(null);
  const [loading, setLoading] = React.useState(true);

  const [judgeScopeFilter, setJudgeScopeFilter] = React.useState("");
  const [judgeKindFilter, setJudgeKindFilter] = React.useState("all");
  const [judgeVisible, setJudgeVisible] = React.useState(HEALTH_PAGE_SIZE);

  const [notesScopeFilter, setNotesScopeFilter] = React.useState("");
  const [notesKindFilter, setNotesKindFilter] = React.useState("all");
  const [notesVisible, setNotesVisible] = React.useState(HEALTH_PAGE_SIZE);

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
    setJudgeVisible(HEALTH_PAGE_SIZE);
  }, [windowDays, judgeScopeFilter, judgeKindFilter]);

  React.useEffect(() => {
    setNotesVisible(HEALTH_PAGE_SIZE);
  }, [windowDays, notesScopeFilter, notesKindFilter]);

  const fleetIds = React.useMemo(
    () => new Set(((state && state.scopes) || []).map((s) => s.id)),
    [state],
  );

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

    // Judge usage summary over kept days only (today + full window).
    let calls = 0;
    let inputTokens = 0;
    let outputTokens = 0;
    let costSum = 0;
    let judgeRowCount = 0;
    let pricedRowCount = 0;
    let unpricedRowCount = 0;
    let judgeKeptDays = 0;
    let judgeMissingDays = 0;
    let todayInput = 0;
    let todayOutput = 0;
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
        const inTok = row.input_tokens || 0;
        const outTok = row.output_tokens || 0;
        inputTokens += inTok;
        outputTokens += outTok;
        if (d.day === endDay) {
          todayInput += inTok;
          todayOutput += outTok;
        }
        if (typeof row.cost_usd === "number") {
          costSum += row.cost_usd;
          pricedRowCount += 1;
        } else {
          unpricedRowCount += 1;
        }
      });
    });
    const judgeNotKeptBefore = (
      cov.judge_usage && (startDay < cov.judge_usage || judgeMissingDays > 0)
    ) ? cov.judge_usage : null;

    // Two separate tables, both newest day first.
    const judgeRows = [];
    const noteRows = [];
    let notesKeptDays = 0;
    const newestFirst = inWindow.slice().reverse();
    newestFirst.forEach((d) => {
      const recMissing = isSourceNotKept(d, cov, "record", "notes");
      const remMissing = isSourceNotKept(d, cov, "removals", null);
      const judgeMissing = isSourceNotKept(d, cov, "judge_usage", "judge");
      if (!recMissing || !remMissing) notesKeptDays += 1;

      if (!judgeMissing) {
        (d.judge || []).forEach((j, idx) => {
          judgeRows.push({
            id: `${d.day}:judge:${j.scope_id || "_"}:${j.call_kind}:${idx}`,
            day: d.day,
            scope_id: j.scope_id,
            scope_name: scopeLabel(j.scope_id),
            kind: j.call_kind,
            calls: fmtInt(j.calls || 0),
            input: fmtInt(j.input_tokens || 0),
            output: fmtInt(j.output_tokens || 0),
            cost: typeof j.cost_usd === "number" ? fmtUsd(j.cost_usd) : "no price set",
          });
        });
      }

      (d.notes || []).forEach((n, idx) => {
        noteRows.push({
          id: `${d.day}:note:${n.scope_id || "_"}:${n.kind}:${idx}`,
          day: d.day,
          scope_id: n.scope_id,
          scope_name: scopeLabel(n.scope_id),
          kind: n.kind,
          sent: recMissing ? "not kept" : fmtInt(n.sent || 0),
          accepted: recMissing ? "not kept" : fmtInt(n.accepted || 0),
          declined: recMissing ? "not kept" : fmtInt(n.declined || 0),
          removed: remMissing || n.removed === undefined ? "not kept" : fmtInt(n.removed),
        });
      });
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
        inputTokens,
        outputTokens,
        tokens: inputTokens + outputTokens,
        costSum,
        rowCount: judgeRowCount,
        pricedRowCount,
        unpricedRowCount,
        keptDays: judgeKeptDays,
        missingDays: judgeMissingDays,
        notKeptBefore: judgeNotKeptBefore,
        todayInput,
        todayOutput,
        todayTokens: todayInput + todayOutput,
        todayNotKept: todayJudgeNotKept,
      },
      judgeRows,
      noteRows,
      notesKeptDays,
    };
  }, [data, windowDays, scopeNames]);

  const freshnessRows = React.useMemo(() => {
    const mapped = ((data && data.freshness) || []).map((row) => {
      const unlearned = row.last_learned_at === null || row.days_since === null;
      const never = unlearned && (!row.state || row.state === "no_memory");
      const reads = row.sessions_read_since || 0;
      return {
        id: row.scope_id,
        scope_id: row.scope_id,
        name: row.name || scopeLabel(row.scope_id),
        never,
        reads: never ? "—" : `${fmtInt(reads)} ${reads === 1 ? "session" : "sessions"}`,
        // the engine's "no memory" is "no summary"; a scope that has learned has lost its file
        state: row.state === "no_memory" && !unlearned ? "no_summary" : row.state,
        learned: never
          ? "No memory yet"
          : unlearned
          ? "—"
          : row.days_since === 0
            ? "today"
            : row.days_since === 1
              ? "1 day ago"
              : `${fmtInt(row.days_since)} days ago`,
      };
    });
    // Keep the engine's worst-first order for scopes that have memory; put "No memory yet" last.
    return [
      ...mapped.filter((r) => !r.never),
      ...mapped.filter((r) => r.never),
    ];
  }, [data, scopeNames]);

  const judgeScopeChips = React.useMemo(
    () => buildScopeChips(series ? series.judgeRows : [], data && data.freshness),
    [series, data],
  );
  const judgeScopeFiltered = React.useMemo(() => {
    if (!series) return [];
    if (!judgeScopeFilter) return series.judgeRows;
    return series.judgeRows.filter((r) => {
      const key = r.scope_id === null || r.scope_id === undefined ? "__fleet__" : r.scope_id;
      return key === judgeScopeFilter;
    });
  }, [series, judgeScopeFilter]);
  const judgeKindChips = React.useMemo(
    () => buildKindChips(judgeScopeFiltered),
    [judgeScopeFiltered],
  );
  const filteredJudgeRows = React.useMemo(() => (
    judgeKindFilter === "all"
      ? judgeScopeFiltered
      : judgeScopeFiltered.filter((r) => r.kind === judgeKindFilter)
  ), [judgeScopeFiltered, judgeKindFilter]);
  const shownJudgeRows = filteredJudgeRows.slice(0, judgeVisible);

  const notesScopeChips = React.useMemo(
    () => buildScopeChips(series ? series.noteRows : [], data && data.freshness),
    [series, data],
  );
  const notesScopeFiltered = React.useMemo(() => {
    if (!series) return [];
    if (!notesScopeFilter) return series.noteRows;
    return series.noteRows.filter((r) => {
      const key = r.scope_id === null || r.scope_id === undefined ? "__fleet__" : r.scope_id;
      return key === notesScopeFilter;
    });
  }, [series, notesScopeFilter]);
  const notesKindChips = React.useMemo(
    () => buildKindChips(notesScopeFiltered),
    [notesScopeFiltered],
  );
  const filteredNoteRows = React.useMemo(() => (
    notesKindFilter === "all"
      ? notesScopeFiltered
      : notesScopeFiltered.filter((r) => r.kind === notesKindFilter)
  ), [notesScopeFiltered, notesKindFilter]);
  const shownNoteRows = filteredNoteRows.slice(0, notesVisible);

  const emptyStore = data && isEmptyHealthStore(data);
  const hasLimit = data && data.token_limit !== null && data.token_limit !== undefined;

  const freshnessColumns = [
    {
      key: "name",
      label: "Scope",
      render: (row) => (
        onScope && fleetIds.has(row.scope_id)
          ? (
            <button type="button" className="ds-link" onClick={() => onScope(row.scope_id)}>
              {row.name}
            </button>
          )
          : row.name
      ),
    },
    { key: "reads", label: "Read since it last learned" },
    { key: "learned", label: "Last learned" },
    {
      key: "state",
      label: "State",
      render: (row) => FRESHNESS_STATES[row.state]
        ? <span className={`ds-tone-${FRESHNESS_STATES[row.state][1]}`}>{FRESHNESS_STATES[row.state][0]}</span>
        : "—",
    },
  ];

  const judgeColumns = [
    { key: "day", label: "Day", render: (row) => <HealthDay day={row.day} /> },
    { key: "scope_name", label: "Scope" },
    { key: "kind", label: "Call" },
    { key: "calls", label: "Calls" },
    { key: "input", label: "Input" },
    { key: "output", label: "Output" },
    {
      key: "cost",
      label: "Cost",
      render: (row) => <span className="ds-health-nowrap">{row.cost}</span>,
    },
  ];

  const notesColumns = [
    { key: "day", label: "Day", render: (row) => <HealthDay day={row.day} /> },
    { key: "scope_name", label: "Scope" },
    { key: "kind", label: "Kind" },
    { key: "sent", label: "Sent" },
    { key: "accepted", label: "Accepted" },
    { key: "declined", label: "Declined" },
    { key: "removed", label: "Removed" },
  ];

  const windowCostText = (j) => {
    if (j.rowCount === 0) return "—";
    if (j.pricedRowCount === 0) return "no price set";
    if (j.unpricedRowCount > 0) return "cost not known for some calls";
    return fmtUsd(j.costSum);
  };

  return (
    <div className="ds-health">
      <DS.PageHeader
        title="Health"
        lede={series && !emptyStore
          ? `${formatHealthDay(series.startDay)} to ${formatHealthDay(series.endDay)} (${(data && data.timezone) || "UTC"})`
          : undefined}
      >
        {data && !emptyStore && (
          <div data-section="window">
            <DS.FilterChips
              label="Time window"
              items={HEALTH_WINDOWS}
              active={windowDays}
              onPick={setWindowDays}
            />
          </div>
        )}
      </DS.PageHeader>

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
        <div className="ds-health-grid">
          <section className="ds-health-card" data-section="sessions">
            <h2>What sessions did</h2>
            {series.sessions.keptDays === 0 ? (
              <p className="ds-muted">not kept</p>
            ) : (
              <>
                <StackedBar
                  parts={[
                    { key: "contributed", value: series.sessions.contributed, cls: "ds-health-bar-ok" },
                    { key: "closed", value: series.sessions.closedOut, cls: "ds-health-bar-accent" },
                    { key: "read_only", value: series.sessions.silent, cls: "ds-health-bar-warn" },
                  ]}
                  label={
                    `${fmtInt(series.sessions.contributed)} contributed, `
                    + `${fmtInt(series.sessions.closedOut)} closed with nothing to record, `
                    + `${fmtInt(series.sessions.silent)} read and gave nothing back`
                  }
                />
                <p className="ds-health-breakdown" data-stat="sessions-breakdown">
                  <b className="ds-tone-ok" data-stat="sessions-contributed">
                    {fmtInt(series.sessions.contributed)}
                  </b>{" "}
                  contributed ·{" "}
                  <b className="ds-health-accent" data-stat="sessions-closed">
                    {fmtInt(series.sessions.closedOut)}
                  </b>{" "}
                  closed with nothing to record ·{" "}
                  <b className="ds-tone-warn" data-stat="sessions-read-only">
                    {fmtInt(series.sessions.silent)}
                  </b>{" "}
                  read and gave nothing back
                </p>
                <p className="ds-muted" data-stat="sessions-total">
                  {fmtInt(series.sessions.total)}{" "}
                  {series.sessions.total === 1 ? "session" : "sessions"}. Counts sessions, not agents.
                </p>
              </>
            )}
            {series.sessions.notKeptBefore && (
              <p className="ds-muted" data-note="sessions-coverage">
                Sessions not kept before <HealthDay day={series.sessions.notKeptBefore} />.
              </p>
            )}
            {!series.sessions.notKeptBefore && series.sessions.missingDays > 0 && (
              <p className="ds-muted" data-note="sessions-coverage">
                Sessions not kept for some days in this window.
              </p>
            )}
          </section>

          <section className="ds-health-card" data-section="judge-usage">
            <h2>Judge use today</h2>
            {series.judge.keptDays === 0 ? (
              <p className="ds-muted">not kept</p>
            ) : (
              <>
                {series.judge.todayNotKept ? (
                  <p className="ds-muted" data-stat="judge-today">not kept</p>
                ) : hasLimit ? (
                  <>
                    <p data-stat="judge-today-limit">
                      <span className="ds-health-big">{fmtInt(series.judge.todayTokens)}</span>
                      {" "}of {fmtInt(data.token_limit)} tokens
                    </p>
                    <StackedBar
                      parts={[
                        {
                          key: "used",
                          value: series.judge.todayTokens,
                          cls: series.judge.todayTokens >= data.token_limit
                            ? "ds-health-bar-bad"
                            : "ds-health-bar-accent",
                        },
                      ]}
                      totalOverride={data.token_limit}
                      label="Share of the daily limit used"
                    />
                    <p className="ds-muted" data-stat="judge-today-split">
                      {fmtInt(series.judge.todayInput)} in, {fmtInt(series.judge.todayOutput)} out.
                      {" "}At the limit, new notes wait unjudged until midnight UTC.
                    </p>
                  </>
                ) : (
                  <>
                    <p data-stat="judge-today">
                      <span className="ds-health-big">{fmtInt(series.judge.todayTokens)}</span>
                      {" "}tokens
                    </p>
                    <p className="ds-muted" data-stat="judge-today-split">
                      {fmtInt(series.judge.todayInput)} in, {fmtInt(series.judge.todayOutput)} out.
                      {" "}No daily limit is set.
                    </p>
                  </>
                )}

                <div className="ds-health-subtotals" data-section="judge-window-totals">
                  <span>Last {windowDays} days:</span>
                  <span>
                    <b data-stat="judge-calls">{fmtInt(series.judge.calls)}</b>{" "}
                    {series.judge.calls === 1 ? "call" : "calls"}
                  </span>
                  <span>
                    <b data-stat="judge-tokens">{fmtInt(series.judge.tokens)} tokens</b>{" "}
                    ({fmtInt(series.judge.inputTokens)} in, {fmtInt(series.judge.outputTokens)} out)
                  </span>
                  <span>
                    Cost: <b data-stat="judge-cost">{windowCostText(series.judge)}</b>
                  </span>
                </div>
              </>
            )}
            {series.judge.keptDays > 0
              && series.judge.pricedRowCount > 0
              && series.judge.unpricedRowCount > 0
              && data.price_note && (
                <p className="ds-muted" data-note="price-note">{data.price_note}</p>
            )}
            {series.judge.notKeptBefore && (
              <p className="ds-muted" data-note="judge-coverage">
                Judge usage not kept before <HealthDay day={series.judge.notKeptBefore} />.
              </p>
            )}
          </section>

          <section className="ds-health-card ds-health-wide" data-section="freshness">
            <h2>Freshness, worst first</h2>
            <DS.Table
              columns={freshnessColumns}
              rows={freshnessRows}
              empty="No active scopes."
            />
            <p className="ds-muted" data-note="freshness-window">
              State and counts look back 30 days.
            </p>
          </section>

          <section className="ds-health-card ds-health-wide" data-section="judge-table">
            <h2>Judge use by day, scope and kind</h2>
            {series.judge.keptDays === 0 ? (
              <p className="ds-muted">not kept</p>
            ) : (
              <>
                <div className="ds-health-filters">
                  <div data-filter="judge-scope">
                    <DS.FilterChips
                      label="Filter judge use by scope"
                      items={judgeScopeChips}
                      active={judgeScopeFilter}
                      onPick={setJudgeScopeFilter}
                    />
                  </div>
                  <div data-filter="judge-kind">
                    <DS.FilterChips
                      label="Filter judge use by call"
                      items={judgeKindChips}
                      active={judgeKindFilter}
                      onPick={setJudgeKindFilter}
                    />
                  </div>
                </div>
                <p className="ds-muted" data-stat="judge-table-total">
                  Showing {fmtInt(shownJudgeRows.length)} of {fmtInt(filteredJudgeRows.length)}{" "}
                  {filteredJudgeRows.length === 1 ? "row" : "rows"}
                </p>
                <DS.Table
                  columns={judgeColumns}
                  rows={shownJudgeRows}
                  empty="No judge calls in this window."
                />
                {shownJudgeRows.length < filteredJudgeRows.length && (
                  <div className="ds-actions ds-health-more">
                    <button
                      type="button"
                      className="ds-btn"
                      onClick={() => setJudgeVisible((n) => n + HEALTH_PAGE_SIZE)}
                    >
                      Load more
                    </button>
                  </div>
                )}
              </>
            )}
            <p className="ds-muted" data-note="older-days">
              For days before this window: <code>strata stats judge</code>.
            </p>
            <p className="ds-muted ds-health-note" data-note="price-help">
              Set per-model prices in{" "}
              {onOpenSettings ? (
                <button type="button" className="ds-link" onClick={onOpenSettings}>Settings</button>
              ) : (
                "Settings"
              )}
              {" "}under Judge (<code>[judge] price_table</code>) or with{" "}
              <code>STRATA_JUDGE_PRICE_TABLE</code>.
            </p>
          </section>

          <section className="ds-health-card ds-health-wide" data-section="notes-table">
            <h2>Notes by day and scope</h2>
            {series.notesKeptDays === 0 ? (
              <p className="ds-muted">not kept</p>
            ) : (
              <>
                <div className="ds-health-filters">
                  <div data-filter="notes-scope">
                    <DS.FilterChips
                      label="Filter notes by scope"
                      items={notesScopeChips}
                      active={notesScopeFilter}
                      onPick={setNotesScopeFilter}
                    />
                  </div>
                  <div data-filter="notes-kind">
                    <DS.FilterChips
                      label="Filter notes by kind"
                      items={notesKindChips}
                      active={notesKindFilter}
                      onPick={setNotesKindFilter}
                    />
                  </div>
                </div>
                <p className="ds-muted" data-stat="notes-table-total">
                  Showing {fmtInt(shownNoteRows.length)} of {fmtInt(filteredNoteRows.length)}{" "}
                  {filteredNoteRows.length === 1 ? "row" : "rows"}
                </p>
                <DS.Table
                  columns={notesColumns}
                  rows={shownNoteRows}
                  empty="No notes in this window."
                />
                {shownNoteRows.length < filteredNoteRows.length && (
                  <div className="ds-actions ds-health-more">
                    <button
                      type="button"
                      className="ds-btn"
                      onClick={() => setNotesVisible((n) => n + HEALTH_PAGE_SIZE)}
                    >
                      Load more
                    </button>
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

Object.assign(window, { HealthScreen });
