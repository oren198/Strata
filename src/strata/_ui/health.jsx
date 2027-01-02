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
  yours: ["Your directives only", "info"],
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

function HealthScreen({ state, onScope, onOpenSettings, onFlash, onAttentionChange }) {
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

  const yoursAt = React.useMemo(
    () => new Set(((state && state.scopes) || []).filter((s) => s.operator_directives_here > 0).map((s) => s.id)),
    [state && state.scopes],
  );

  const freshnessRows = React.useMemo(() => {
    const mapped = ((data && data.freshness) || []).map((row) => {
      const unlearned = row.last_learned_at === null || row.days_since === null;
      // a scope with only the operator's directives has memory, though it has learned nothing
      const yours = unlearned && yoursAt.has(row.scope_id);
      const never = unlearned && !yours && (!row.state || row.state === "no_memory");
      const reads = row.sessions_read_since || 0;
      return {
        id: row.scope_id,
        scope_id: row.scope_id,
        name: row.name || scopeLabel(row.scope_id),
        never,
        reads: never ? "—" : `${fmtInt(reads)} ${reads === 1 ? "session" : "sessions"}`,
        // the engine's "no memory" is "no summary"; a scope that has learned has lost its file
        state: yours ? "yours" : row.state === "no_memory" && !unlearned ? "no_summary" : row.state,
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
  }, [data, scopeNames, yoursAt]);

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
        <>
          <DS.EmptyState
            title="Nothing recorded yet"
            text="Activity will appear here once sessions read or contribute to memory."
          />
          <ReviewPassSection
            state={state}
            scopeNames={scopeNames}
            fleetIds={fleetIds}
            onScope={onScope}
            onFlash={onFlash}
            onAttentionChange={onAttentionChange}
          />
        </>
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

          <ReviewPassSection
            state={state}
            scopeNames={scopeNames}
            fleetIds={fleetIds}
            onScope={onScope}
            onFlash={onFlash}
            onAttentionChange={onAttentionChange}
          />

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
                    <DS.ScopeChips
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
                    <DS.ScopeChips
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
                <p className="ds-muted">Sent includes the engine's refresh jobs.</p>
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

const RP_PASSES_PAGE = 5;
const RP_FINDINGS_PAGE = 10;

const RP_FIELDS = [
  {
    key: "enabled",
    label: "Review the memory regularly",
    toml: "[review_pass] enabled",
    kind: "bool",
  },
  {
    key: "every",
    label: "Review after this many judge decisions",
    toml: "[review_pass] every",
    kind: "int",
    min: 1,
  },
  {
    key: "max_judge_calls",
    label: "Most judge calls in one pass (0 is no limit)",
    toml: "[review_pass] max_judge_calls",
    kind: "int",
    min: 0,
  },
  {
    key: "alert_review_findings",
    label: "Alert me when a pass finds problems",
    toml: "[alerts] alert_review_findings",
    kind: "bool",
  },
];

const RP_STATES = {
  open: { label: "Open", tone: "warn" },
  acted: { label: "Acted on", tone: "ok" },
  dismissed: { label: "Dismissed", tone: "info" },
  suppressed: { label: "Not raised again", tone: "info" },
};

const RP_KINDS = [
  ["lost_rule", "Lost directive"],
  ["stuck_item", "Stuck item"],
  ["expiry_passed", "Past its end date"],
  ["contradiction", "Two directives clash"],
  ["stale_directive", "Newer notes contradict a directive"],
  ["stale_attribution", "Cites something changed or gone"],
  ["sibling_clash", "Sibling scopes clash"],
  ["list_hit", "Word-list match"],
];
const RP_KIND_LABELS = Object.fromEntries(RP_KINDS);

const RP_ACTED_LABELS = {
  retire: "Retired",
  restore: "Restored",
  replace: "Replaced",
  withdraw: "Withdrawn",
  settle: "Settled",
  rejudge: "Sent to be judged again",
  dismiss_note: "Waiting note dismissed",
  approve: "Approved",
  reject: "Rejected",
  dismiss: "Dismissed",
  suppress: "Not raised again",
};

function rpKindLabel(kind) {
  return RP_KIND_LABELS[kind] || String(kind || "").replace(/_/g, " ");
}

function rpActedLabel(kind) {
  if (!kind) return "Recorded act";
  if (RP_ACTED_LABELS[kind]) return RP_ACTED_LABELS[kind];
  if (kind.startsWith("pending_")) {
    return `Pending notice ${kind.slice("pending_".length).replace(/_/g, " ")}`;
  }
  const plain = kind.replace(/_/g, " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

function rpSettingWord(field, value) {
  if (field.kind === "bool") return value ? "On" : "Off";
  if (field.key === "max_judge_calls" && Number(value) === 0) return "0 (no limit)";
  return String(value);
}

function rpSkipReason(scope) {
  if (scope.skip_reason === "cap_reached") return "judge call cap reached";
  if (scope.skip_reason === "judge_failed") return "its judge call failed";
  if (scope.skip_reason) return String(scope.skip_reason).replace(/_/g, " ");
  return scope.skip_reason_note || "not recorded";
}

async function rpRequest(path, body) {
  const options = body !== undefined
    ? {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
    : undefined;
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}${path}`, options || {});
  const answer = await res.json().catch(() => ({}));
  if (res.ok) return answer;
  const err = new Error(formatErrorDetail(answer, res.status));
  err.status = res.status;
  throw err;
}

function RunPassDialog({ onStarted, onCancel }) {
  const ref = React.useRef(null);
  const heading = React.useId();
  const [preview, setPreview] = React.useState(null);
  const [previewErr, setPreviewErr] = React.useState(null);
  const [picked, setMode] = React.useState("judge");
  const noKey = useJudgeKey() === false;
  const mode = noKey ? "no" : picked;
  const [busy, setBusy] = React.useState(false);
  const [failure, setFailure] = React.useState(null);

  React.useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open && dialog.showModal) dialog.showModal();
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    rpRequest("/review-pass/run", { no_judge: false, confirm: false })
      .then((data) => {
        if (!cancelled) setPreview(data);
      })
      .catch((err) => {
        if (!cancelled) setPreviewErr(err.message || "Could not estimate judge calls.");
      });
    return () => { cancelled = true; };
  }, []);

  function close() {
    if (ref.current && ref.current.open && ref.current.close) ref.current.close();
    else if (onCancel) onCancel();
  }

  async function submit(ev) {
    ev.preventDefault();
    if (busy) return;
    setBusy(true);
    setFailure(null);
    try {
      const answered = await rpRequest("/review-pass/run", {
        no_judge: mode === "no",
        confirm: true,
      });
      if (ref.current && ref.current.open && ref.current.close) ref.current.close();
      if (onStarted) onStarted(answered);
    } catch (err) {
      setFailure((err && err.message) || "The server gave no reason.");
      setBusy(false);
    }
  }

  const cap = preview ? preview.max_judge_calls : null;
  return (
    <dialog ref={ref} className="ds-dialog" aria-labelledby={heading} onClose={onCancel}>
      <form onSubmit={submit}>
        <h2 className="ds-title" id={heading}>Run a review pass now</h2>
        {!preview && !previewErr && <DS.Loading />}
        {previewErr && (
          <p className="ds-tone-bad ds-dialog-failure" role="alert">
            <b>Could not estimate calls.</b> {previewErr}
          </p>
        )}
        {preview && (
          <>
            <label className="ds-rp-option">
              <input
                type="radio"
                name="rp-run-mode"
                value="judge"
                data-mode="judge"
                checked={mode === "judge"}
                disabled={noKey}
                onChange={() => setMode("judge")}
              />
              <span>
                <b>
                  Full pass: {fmtInt(preview.expected_calls)} judge{" "}
                  {preview.expected_calls === 1 ? "call" : "calls"} expected
                </b>
                <span>
                  {noKey && <span className="ds-tone-warn">{NO_JUDGE_KEY} </span>}
                  One for each scope. Cap:{" "}
                  {cap ? `${fmtInt(cap)} ${cap === 1 ? "call" : "calls"} per pass` : "none set"}.
                  {preview.scopes_skipped > 0 && (
                    <>
                      {" "}
                      <span className="ds-tone-warn">
                        {fmtInt(preview.scopes_skipped)}{" "}
                        {preview.scopes_skipped === 1 ? "scope" : "scopes"} of{" "}
                        {fmtInt(preview.scopes)} would be skipped.
                      </span>
                    </>
                  )}
                </span>
              </span>
            </label>
            <label className="ds-rp-option">
              <input
                type="radio"
                name="rp-run-mode"
                value="no"
                data-mode="no"
                checked={mode === "no"}
                onChange={() => setMode("no")}
              />
              <span>
                <b>Without the judge: 0 judge calls</b>
                <span>
                  Looks only for lost directives, stuck items and passed end dates. Same as{" "}
                  <code>--no-judge</code>.
                </span>
              </span>
            </label>
            <p className="ds-muted">Tokens are not known before the pass.</p>
          </>
        )}
        {failure && (
          <p className="ds-tone-bad ds-dialog-failure" role="alert">
            <b>Not started.</b> {failure}
          </p>
        )}
        <div className="ds-actions ds-dialog-actions">
          <button type="button" className="ds-btn" data-action="cancel" onClick={close}>
            Cancel
          </button>
          <button
            type="submit"
            className="ds-btn ds-btn-primary"
            disabled={busy || (!preview && !previewErr)}
          >
            Run now
          </button>
        </div>
      </form>
    </dialog>
  );
}

function ConfirmSettingsDialog({ status, draft, onSaved, onCancel }) {
  const ref = React.useRef(null);
  const heading = React.useId();
  const [busy, setBusy] = React.useState(false);
  const [failure, setFailure] = React.useState(null);

  React.useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open && dialog.showModal) dialog.showModal();
  }, []);

  const changed = RP_FIELDS.filter((f) => draft[f.key] !== status[f.key]);
  const rows = changed.map((f) => ({
    id: f.key,
    label: f.label,
    toml: f.toml,
    before: rpSettingWord(f, status[f.key]),
    after: rpSettingWord(f, draft[f.key]),
  }));
  const columns = [
    {
      key: "label",
      label: "Setting",
      render: (r) => (
        <div>
          <div>{r.label}</div>
          <code className="ds-muted">{r.toml}</code>
        </div>
      ),
    },
    { key: "before", label: "Before" },
    { key: "after", label: "After", render: (r) => <b>{r.after}</b> },
  ];

  function close() {
    if (ref.current && ref.current.open && ref.current.close) ref.current.close();
    else if (onCancel) onCancel();
  }

  async function submit(ev) {
    ev.preventDefault();
    if (busy || changed.length === 0) return;
    setBusy(true);
    setFailure(null);
    const payload = Object.fromEntries(changed.map((f) => [f.key, draft[f.key]]));
    try {
      const answered = await rpRequest("/review-pass/settings", payload);
      if (ref.current && ref.current.open && ref.current.close) ref.current.close();
      if (onSaved) onSaved(answered);
    } catch (err) {
      setFailure((err && err.message) || "The server gave no reason.");
      setBusy(false);
    }
  }

  return (
    <dialog ref={ref} className="ds-dialog" aria-labelledby={heading} onClose={onCancel}>
      <form onSubmit={submit}>
        <h2 className="ds-title" id={heading}>What will change</h2>
        <DS.Table columns={columns} rows={rows} />
        {draft.enabled && !status.enabled && (
          <p>
            Turning it on starts no catch-up pass. The first one starts at the next multiple of{" "}
            {fmtInt(draft.every)} decisions.
          </p>
        )}
        <p className="ds-muted">Nothing is saved until you confirm.</p>
        {failure && (
          <p className="ds-tone-bad ds-dialog-failure" role="alert">
            <b>Not saved.</b> {failure}
          </p>
        )}
        <div className="ds-actions ds-dialog-actions">
          <button type="button" className="ds-btn" data-action="cancel" onClick={close}>
            Cancel
          </button>
          <button type="submit" className="ds-btn ds-btn-primary" disabled={busy}>
            Confirm change
          </button>
        </div>
      </form>
    </dialog>
  );
}

function ReviewPassSection({ state, scopeNames, fleetIds, onScope, onFlash, onAttentionChange }) {
  const [status, setStatus] = React.useState(null);
  const [unavailable, setUnavailable] = React.useState(false);
  const [error, setError] = React.useState(null);

  const [passes, setPasses] = React.useState([]);
  const [passesNextBefore, setPassesNextBefore] = React.useState(null);
  const [loadingMorePasses, setLoadingMorePasses] = React.useState(false);

  const [selectedPassId, setSelectedPassId] = React.useState(null);
  const [findingState, setFindingState] = React.useState("open");
  const [findingKind, setFindingKind] = React.useState("all");
  const [findings, setFindings] = React.useState([]);
  const [findingsCounts, setFindingsCounts] = React.useState(null);
  const [findingsKindCounts, setFindingsKindCounts] = React.useState(null);
  const [findingsNextBefore, setFindingsNextBefore] = React.useState(null);
  const [loadingFindings, setLoadingFindings] = React.useState(false);
  const [loadingMoreFindings, setLoadingMoreFindings] = React.useState(false);
  const [openTotal, setOpenTotal] = React.useState(0);

  const [draft, setDraft] = React.useState(null);
  const [validationErr, setValidationErr] = React.useState(null);
  const [confirmingSettings, setConfirmingSettings] = React.useState(false);
  const [runOpen, setRunOpen] = React.useState(false);
  const [dismissing, setDismissing] = React.useState(null);

  const scopeLabel = React.useCallback((id) => {
    if (!id) return "Fleet-wide";
    return (scopeNames && scopeNames[id]) || id;
  }, [scopeNames]);

  const loadStatusAndPasses = React.useCallback(async () => {
    try {
      const [st, passPage] = await Promise.all([
        rpRequest("/review-pass"),
        rpRequest(`/review-pass/passes?limit=${RP_PASSES_PAGE}`),
      ]);
      setStatus(st);
      setPasses(passPage.passes || []);
      setPassesNextBefore(passPage.next_before || null);
      setUnavailable(false);
      setError(null);
    } catch (err) {
      if (err && err.status === 404) {
        setUnavailable(true);
        return;
      }
      setError((err && err.message) || "Could not read review pass.");
    }
  }, []);

  const loadFindings = React.useCallback(async (opts = {}) => {
    const stFilter = opts.state !== undefined ? opts.state : findingState;
    const kFilter = opts.kind !== undefined ? opts.kind : findingKind;
    const pFilter = opts.passId !== undefined ? opts.passId : selectedPassId;
    setLoadingFindings(true);
    try {
      const params = new URLSearchParams();
      params.set("state", stFilter);
      params.set("kind", kFilter);
      params.set("limit", String(RP_FINDINGS_PAGE));
      if (pFilter) params.set("pass", pFilter);
      const page = await rpRequest(`/review-pass/findings?${params}`);
      setFindings(page.findings || []);
      setFindingsCounts(page.counts || null);
      setFindingsKindCounts(page.kind_counts || null);
      setFindingsNextBefore(page.next_before || null);
      if (!pFilter && kFilter === "all" && page.counts) {
        setOpenTotal(page.counts.open || 0);
      }
    } catch (err) {
      if (err && err.status !== 404) {
        setError((err && err.message) || "Could not read review pass findings.");
      }
    } finally {
      setLoadingFindings(false);
    }
  }, [findingState, findingKind, selectedPassId]);

  React.useEffect(() => {
    loadStatusAndPasses();
  }, [loadStatusAndPasses]);

  React.useEffect(() => {
    if (unavailable) return;
    loadFindings();
  }, [unavailable, loadFindings]);

  // Refresh while a pass is running so the table updates as soon as it finishes.
  React.useEffect(() => {
    if (!status || !status.running) return undefined;
    const timer = setTimeout(() => {
      loadStatusAndPasses();
      loadFindings();
    }, 1500);
    return () => clearTimeout(timer);
  }, [status, loadStatusAndPasses, loadFindings]);

  if (unavailable) return null;

  const currentDraft = draft || (status ? {
    enabled: !!status.enabled,
    every: String(status.every),
    max_judge_calls: String(status.max_judge_calls),
    alert_review_findings: !!status.alert_review_findings,
  } : null);

  function parsedDraft() {
    if (!currentDraft) return null;
    const every = Number(currentDraft.every);
    const maxCalls = Number(currentDraft.max_judge_calls);
    return {
      enabled: !!currentDraft.enabled,
      every,
      max_judge_calls: maxCalls,
      alert_review_findings: !!currentDraft.alert_review_findings,
    };
  }

  const isDirty = !!(status && currentDraft && (
    currentDraft.enabled !== !!status.enabled
    || String(currentDraft.every) !== String(status.every)
    || String(currentDraft.max_judge_calls) !== String(status.max_judge_calls)
    || currentDraft.alert_review_findings !== !!status.alert_review_findings
  ));

  function updateField(key, value) {
    setValidationErr(null);
    setDraft((prev) => ({
      ...(prev || {
        enabled: !!status.enabled,
        every: String(status.every),
        max_judge_calls: String(status.max_judge_calls),
        alert_review_findings: !!status.alert_review_findings,
      }),
      [key]: value,
    }));
  }

  function requestSave() {
    const parsed = parsedDraft();
    if (
      !parsed
      || !Number.isInteger(parsed.every)
      || parsed.every < 1
      || !Number.isInteger(parsed.max_judge_calls)
      || parsed.max_judge_calls < 0
    ) {
      setValidationErr(
        "\"Review after\" needs a whole number of at least 1; the cap needs 0 or more.",
      );
      return;
    }
    setValidationErr(null);
    setConfirmingSettings(true);
  }

  async function loadMorePasses() {
    if (!passesNextBefore || loadingMorePasses) return;
    setLoadingMorePasses(true);
    try {
      const qs = new URLSearchParams({ limit: String(RP_PASSES_PAGE), before: passesNextBefore });
      const page = await rpRequest(`/review-pass/passes?${qs}`);
      setPasses((prev) => [...prev, ...(page.passes || [])]);
      setPassesNextBefore(page.next_before || null);
    } catch (err) {
      setError((err && err.message) || "Could not load more passes.");
    } finally {
      setLoadingMorePasses(false);
    }
  }

  async function loadMoreFindings() {
    if (!findingsNextBefore || loadingMoreFindings) return;
    setLoadingMoreFindings(true);
    try {
      const params = new URLSearchParams({
        state: findingState,
        kind: findingKind,
        limit: String(RP_FINDINGS_PAGE),
        before: findingsNextBefore,
      });
      if (selectedPassId) params.set("pass", selectedPassId);
      const page = await rpRequest(`/review-pass/findings?${params}`);
      setFindings((prev) => [...prev, ...(page.findings || [])]);
      setFindingsCounts(page.counts || findingsCounts);
      setFindingsKindCounts(page.kind_counts || findingsKindCounts);
      setFindingsNextBefore(page.next_before || null);
    } catch (err) {
      setError((err && err.message) || "Could not load more findings.");
    } finally {
      setLoadingMoreFindings(false);
    }
  }

  function pickPass(id) {
    setSelectedPassId((prev) => (prev === id ? null : id));
  }

  async function confirmDismiss(reason) {
    if (!dismissing) return;
    await rpRequest(`/review-pass/findings/${encodeURIComponent(dismissing.id)}/dismiss`, {
      reason,
    });
    setDismissing(null);
    await Promise.all([
      loadStatusAndPasses(),
      loadFindings(),
      onAttentionChange ? onAttentionChange() : Promise.resolve(),
    ]);
    if (onFlash) onFlash("Dismissed.");
  }

  const passColumns = [
    {
      key: "date",
      label: "Date",
      render: (p) => (
        <button
          type="button"
          className="ds-link ds-health-nowrap"
          aria-pressed={selectedPassId === p.id}
          onClick={() => pickPass(p.id)}
        >
          {absoluteTime(p.started_at)}
        </button>
      ),
    },
    {
      key: "started_by",
      label: "Started by",
      render: (p) => {
        if (p.trigger === "counter") {
          if (p.at_decision !== null && p.at_decision !== undefined) {
            return `Counter, at decision ${fmtInt(p.at_decision)}`;
          }
          return p.at_decision_note ? `Counter (${p.at_decision_note})` : "Counter";
        }
        return p.no_judge === true ? "By hand, without the judge" : "By hand";
      },
    },
    {
      key: "scopes",
      label: "Scopes",
      render: (p) => {
        if (p.running) return <span className="ds-muted">Running now</span>;
        if (p.scopes === null || p.coverage === null) {
          return (
            <span className="ds-muted">
              {p.stopped_early ? "Not recorded: the pass did not finish" : "Not recorded"}
            </span>
          );
        }
        const skipped = (p.scopes || []).filter((s) => s.skipped);
        return (
          <>
            <span>{fmtInt(p.coverage.covered)} of {fmtInt(p.coverage.total)} covered</span>
            {p.no_judge === true && <div className="ds-muted">Checks without the judge only</div>}
            {skipped.map((s) => (
              <div key={s.scope_id} className="ds-tone-warn">
                Skipped {scopeLabel(s.scope_id)}: {rpSkipReason(s)}
              </div>
            ))}
          </>
        );
      },
    },
    {
      key: "findings",
      label: "Findings",
      render: (p) => {
        if (p.findings === null || p.findings === undefined) return "—";
        if (!(p.not_raised_again > 0)) return fmtInt(p.findings);
        return (
          <>
            <span>{fmtInt(p.findings)}</span>
            <div className="ds-muted">
              {fmtInt(p.not_raised_again)} more not raised again: dismissed before
            </div>
          </>
        );
      },
    },
    {
      key: "judge_calls",
      label: "Judge calls",
      render: (p) => (p.judge_calls === null || p.judge_calls === undefined ? "—" : fmtInt(p.judge_calls)),
    },
    {
      key: "tokens",
      label: "Tokens in / out",
      render: (p) => (
        p.tokens !== null && p.tokens !== undefined
          ? (
            <span className="ds-health-nowrap">
              {fmtInt(p.tokens.input)} / {fmtInt(p.tokens.output)}
            </span>
          )
          : <span className="ds-muted">{p.tokens_note || "not recorded"}</span>
      ),
    },
    {
      key: "error",
      label: "Error",
      render: (p) => {
        if (p.error) {
          return (
            <span className="ds-tone-bad">
              {p.stopped_early && <><span>It stopped before it finished.</span><br /></>}
              <code>{p.error}</code>
            </span>
          );
        }
        if (p.stopped_early === true) {
          return <span className="ds-tone-bad">It stopped before it finished.</span>;
        }
        return "None";
      },
    },
  ];

  const counts = findingsCounts || { all: 0, open: 0, acted: 0, dismissed: 0, suppressed: 0 };
  const stateChips = [
    { id: "all", label: "All states", count: counts.all },
    { id: "open", label: "Open", count: counts.open },
    { id: "acted", label: "Acted on", count: counts.acted },
    { id: "dismissed", label: "Dismissed", count: counts.dismissed },
    ...(counts.suppressed > 0 || findingState === "suppressed"
      ? [{ id: "suppressed", label: "Not raised again", count: counts.suppressed }]
      : []),
  ];
  const kindCounts = findingsKindCounts || { all: 0 };
  const kindChips = [
    { id: "all", label: "All kinds", count: kindCounts.all || 0 },
    ...RP_KINDS
      .filter(([k]) => (kindCounts[k] || 0) > 0 || findingKind === k)
      .map(([k, label]) => ({ id: k, label, count: kindCounts[k] || 0 })),
  ];

  const selectedPass = selectedPassId ? passes.find((p) => p.id === selectedPassId) : null;
  const showFindings = passes.length > 0 || counts.all > 0 || counts.suppressed > 0;

  return (
    <section className="ds-health-card ds-health-wide" data-section="review-pass">
      <div className="ds-rp-head" data-part="head">
        <h2>Review pass</h2>
        {status && (
          <DS.StateLabel state={status.enabled ? "ok" : "info"}>
            {status.enabled ? "On" : "Off"}
          </DS.StateLabel>
        )}
        {openTotal > 0 && (
          <DS.StateLabel state="warn">
            {fmtInt(openTotal)} {openTotal === 1 ? "finding" : "findings"} open
          </DS.StateLabel>
        )}
        {status && status.running && <DS.StateLabel state="info">Running now</DS.StateLabel>}
        {status && (
          <div className="ds-rp-head-end">
            <button
              type="button"
              className="ds-btn ds-btn-primary"
              data-action="run-now"
              disabled={!!status.running}
              onClick={() => setRunOpen(true)}
            >
              Run now…
            </button>
          </div>
        )}
      </div>

      {error && (
        <DS.MessageBar title="Review pass could not be read.">{error}</DS.MessageBar>
      )}
      {!status && !error && <DS.Loading />}

      {status && (
        <>
          {status.enabled ? (
            <p className="ds-muted">
              Goes over memory now and then and reports what looks wrong. It only reports and never
              deletes.
            </p>
          ) : (
            <div className="ds-rp-note">
              <b>The review pass is off.</b> It would report lost directives, stuck notes,
              directives past their end date, and directives that newer notes contradict. It only
              reports and never deletes.
            </div>
          )}

          <div data-part="control">
            <DS.Section title="Control" open={false}>
              <div className="ds-rp-settings">
                {RP_FIELDS.map((field) => (
                  <div className="ds-rp-setting" key={field.key} data-rp-setting={field.key}>
                    <div className="ds-rp-setting-label">
                      <b>{field.label}</b>
                      <code className="ds-muted">{field.toml}</code>
                    </div>
                    <div>
                      {field.kind === "bool" ? (
                        <label className="ds-rp-setting-check">
                          <input
                            type="checkbox"
                            checked={!!currentDraft[field.key]}
                            onChange={() => updateField(field.key, !currentDraft[field.key])}
                          />
                          {currentDraft[field.key] ? "On" : "Off"}
                        </label>
                      ) : (
                        <input
                          type="number"
                          className="ds-rp-setting-input"
                          aria-label={field.label}
                          min={field.min}
                          value={currentDraft[field.key]}
                          onChange={(ev) => updateField(field.key, ev.target.value)}
                        />
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {validationErr && (
                <p className="ds-tone-warn" role="alert">{validationErr}</p>
              )}
              <div className="ds-actions">
                <button
                  type="button"
                  className="ds-btn ds-btn-primary"
                  data-action="save-settings"
                  disabled={!isDirty}
                  onClick={requestSave}
                >
                  Save…
                </button>
                <button
                  type="button"
                  className="ds-btn"
                  data-action="undo-settings"
                  disabled={!isDirty}
                  onClick={() => { setDraft(null); setValidationErr(null); }}
                >
                  Discard edits
                </button>
              </div>

              <p className="ds-muted">
                {status.enabled ? (
                  <>
                    It starts by itself after every {fmtInt(status.every)} judge decisions, not at a
                    set time. {fmtInt(status.judgments)}{" "}
                    {status.judgments === 1 ? "decision" : "decisions"} so far
                    {status.next_pass_at_decision !== null
                      && status.next_pass_at_decision !== undefined
                      ? `; the next pass starts at ${fmtInt(status.next_pass_at_decision)}.`
                      : "."}
                  </>
                ) : (
                  "It does not start by itself (every counts judge decisions, not time). \"Run now\" still works."
                )}
              </p>
            </DS.Section>
          </div>

          <div data-part="passes">
            {passes.length === 0 ? (
              <div className="ds-rp-note">
                <b>No pass has run yet.</b>
                {status.enabled
                  && status.next_pass_at_decision !== null
                  && status.next_pass_at_decision !== undefined
                  ? ` The first one starts at decision ${fmtInt(status.next_pass_at_decision)}, or when you run one now.`
                  : ""}
              </div>
            ) : (
              <>
                <h3 className="ds-rp-subhead">What it did</h3>
                <p className="ds-muted">Newest first. Pick a pass to see its findings below.</p>
                <DS.Table columns={passColumns} rows={passes} empty="No pass has run yet." />
                {passesNextBefore && (
                  <div className="ds-actions ds-health-more">
                    <button
                      type="button"
                      className="ds-btn"
                      data-action="passes-more"
                      disabled={loadingMorePasses}
                      onClick={loadMorePasses}
                    >
                      {loadingMorePasses ? "Loading…" : "Load more"}
                    </button>
                  </div>
                )}
                <p className="ds-muted">
                  Findings: new ones this pass raised. Tokens are summed from each pass’s own judge
                  calls.
                </p>
              </>
            )}
          </div>

          {showFindings && (
            <div data-part="findings">
              <h3 className="ds-rp-subhead">What came of it</h3>
              <p className="ds-muted">
                {selectedPassId ? (
                  <>
                    Findings of the pass of{" "}
                    {selectedPass ? absoluteTime(selectedPass.started_at) : selectedPassId}.{" "}
                    <button type="button" className="ds-link" onClick={() => setSelectedPassId(null)}>
                      Show all passes
                    </button>
                  </>
                ) : "Findings of all passes."}
              </p>

              <div className="ds-health-filters">
                <div data-filter="rp-state">
                  <DS.FilterChips
                    label="Filter findings by state"
                    items={stateChips}
                    active={findingState}
                    onPick={setFindingState}
                  />
                </div>
                <div data-filter="rp-kind">
                  <DS.FilterChips
                    label="Filter findings by kind"
                    items={kindChips}
                    active={findingKind}
                    onPick={setFindingKind}
                  />
                </div>
              </div>

              {loadingFindings && findings.length === 0 ? (
                <DS.Loading />
              ) : findings.length === 0 ? (
                <p className="ds-muted">
                  {counts.all > 0 || counts.suppressed > 0
                    ? "No finding matches these filters."
                    : selectedPassId
                      ? "This pass reported nothing."
                      : "No findings reported."}
                </p>
              ) : (
                <div className="ds-rp-findings">
                  {findings.map((f) => {
                    const stInfo = RP_STATES[f.state] || { label: f.state, tone: "info" };
                    return (
                      <div className="ds-rp-finding" key={f.id} data-finding={f.id}>
                        <p>
                          <DS.StateLabel state={stInfo.tone}>{stInfo.label}</DS.StateLabel>{" "}
                          <b>{rpKindLabel(f.kind)}</b>{" "}
                          <span className="ds-muted">
                            · {scopeLabel(f.scope_id)} · {absoluteTime(f.created_at)}
                          </span>
                        </p>
                        {(f.items || []).map((item) => (
                          <p className="ds-rp-item" key={item.id}>
                            {item.text ? <>“{item.text}” </> : null}
                            <code className="ds-muted">{item.id}</code>
                          </p>
                        ))}
                        <p className="ds-muted">Why it was reported: {f.reason}</p>
                        {f.state === "acted" && (
                          <p>
                            <b>What was done:</b>{" "}
                            {f.acted_on
                              ? `${rpActedLabel(f.acted_on.kind)} on ${dayOf(f.acted_on.at)}.`
                              : `${f.acted_on_note || "not recorded"}.`}
                          </p>
                        )}
                        {f.state === "dismissed" && (
                          <p>
                            <b>
                              Dismissed
                              {f.acted_on && f.acted_on.at ? ` ${dayOf(f.acted_on.at)}` : ""}:
                            </b>{" "}
                            {f.dismissed_reason || "reason not recorded"}
                          </p>
                        )}
                        {f.state === "suppressed" && (
                          <p className="ds-muted">Not raised again: dismissed before.</p>
                        )}
                        {f.state === "open" && (
                          <>
                            <p className="ds-muted">
                              Acted on: {f.acted_on_note || "not recorded"}.
                            </p>
                            <div className="ds-actions">
                              {onScope && f.scope_id && fleetIds.has(f.scope_id) && (
                                <button
                                  type="button"
                                  className="ds-btn"
                                  onClick={() => onScope(f.scope_id)}
                                >
                                  Open in {scopeLabel(f.scope_id)}
                                </button>
                              )}
                              <button
                                type="button"
                                className="ds-btn"
                                data-action="dismiss"
                                onClick={() => setDismissing(f)}
                              >
                                Dismiss…
                              </button>
                            </div>
                          </>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {findingsNextBefore && (
                <div className="ds-actions ds-health-more">
                  <button
                    type="button"
                    className="ds-btn"
                    data-action="findings-more"
                    disabled={loadingMoreFindings}
                    onClick={loadMoreFindings}
                  >
                    {loadingMoreFindings ? "Loading…" : "Load more"}
                  </button>
                </div>
              )}

              <p className="ds-muted">
                A pass only reports. It never deletes or changes a directive or a note.
              </p>
            </div>
          )}
        </>
      )}

      {runOpen && (
        <RunPassDialog
          onStarted={() => {
            setRunOpen(false);
            loadStatusAndPasses();
            loadFindings();
            if (onFlash) onFlash("Review pass started.");
          }}
          onCancel={() => setRunOpen(false)}
        />
      )}

      {confirmingSettings && status && (
        <ConfirmSettingsDialog
          status={status}
          draft={parsedDraft()}
          onSaved={(answered) => {
            setConfirmingSettings(false);
            setDraft(null);
            if (answered && answered.enabled !== undefined) setStatus(answered);
            else loadStatusAndPasses();
            if (onFlash) {
              onFlash(
                answered && answered.recorded === false
                  ? "Saved; turning the switch could not be added to the history."
                  : "Saved.",
              );
            }
          }}
          onCancel={() => setConfirmingSettings(false)}
        />
      )}

      {dismissing && (
        <DS.ConfirmDialog
          title="Dismiss this finding"
          before={dismissing.reason}
          after="It is not raised again while the texts it is about stay the same. Dismissing it here settles it in Needs you too. Nothing is deleted."
          needsReason={true}
          confirmLabel="Dismiss"
          onConfirm={confirmDismiss}
          onCancel={() => setDismissing(null)}
        />
      )}
    </section>
  );
}

Object.assign(window, { HealthScreen });
