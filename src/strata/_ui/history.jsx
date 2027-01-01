// ─────────────────────────────────────────────────────────────────────
// Strata · History: what left memory, or never got in, and why; and the life of each scope. It only
// reads. What happened to one directive, note or line of context is in history-item.jsx.
//
// A list here is never cut silently: it says how many rows there are and offers the next ones.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { useRead, Safe, safeRow, Part, plural, nameOf, QuietSessions, useRestores, BringBack } = window.SCOPE_PARTS;
  const { BECAME, KIND, Day, causeOf, unexplained, inFleet, HistoryPanel } = window.HISTORY_PARTS;
  const PAGE = 50; // rows of the list
  const LIFE_PAGE = 200; // rows of a scope's life, which has two lists behind it
  const DAY_MS = 86400000;

  // The pages of a list that is read a page at a time. ask(cursor) gives one page, and cursorOf(page)
  // the cursor of the next, or null. What was read stays on screen until the first page of something
  // else has come, and `fresh` says whether what is shown is what was asked for. An ask that gives
  // null has nothing to read.
  function usePages(ask, cursorOf, keys) {
    const key = keys.join("|");
    const first = useRead(() => ask(null).then((page) => ({ key, page })), keys);
    const [older, setOlder] = React.useState({ first: null, pages: [], busy: false, error: null });
    const mine = older.first === first.body ? older : { first: first.body, pages: [], busy: false, error: null };
    const pages = first.body && first.body.page ? [first.body.page, ...mine.pages] : [];
    const more = pages.length ? cursorOf(pages[pages.length - 1]) : null;
    function load() {
      const from = first.body;
      const settle = (change) => setOlder((was) => (was.first === from ? { ...was, busy: false, ...change(was) } : was));
      setOlder({ ...mine, busy: true, error: null });
      return ask(more).then(
        (page) => settle((was) => ({ pages: [...was.pages, page] })),
        (err) => settle(() => ({ error: err.message })),
      );
    }
    return {
      read: { ...first, body: pages.length ? pages : null },
      pages, more, load, busy: mine.busy, error: mine.error, fresh: !!first.body && first.body.key === key,
    };
  }

  // A day of the reader's own calendar, as the moment at which it starts or ends: the record is in UTC.
  // While a year is being typed the day is not complete, and asks for nothing.
  function instant(day, time) {
    const at = new Date(`${day}T${time}`);
    return day && at.getFullYear() > 1970 ? at.toISOString() : "";
  }

  function rowKey(row) {
    return `${row.scope_id} ${row.id} ${row.version}`;
  }

  // The first line of a text, which is all that a row of a list has room for.
  function Brief({ row }) {
    const text = row.text || row.note_text || "Its text is not on record.";
    const [line, ...rest] = text.split("\n");
    return (
      <span className="history-text">
        {row.subject && <b>{row.subject}: </b>}{line}{rest.length > 0 && " …"}
      </span>
    );
  }

  // ── What left memory, or never got in ──────────────────────────────
  function Left({ state, scopeId, onRow, onId, acts, onRestored }) {
    const restores = useRestores(scopeId, [acts]);
    const [became, setBecame] = React.useState("all");
    const [since, setSince] = React.useState("");
    const [until, setUntil] = React.useState("");
    const list = usePages(
      (before) => STRATA_STORE.fetchLeftMemory({
        scope: scopeId, since: instant(since, "00:00:00"), until: instant(until, "23:59:59"), states: became === "all" ? "" : became, limit: PAGE, before,
      }),
      (page) => page.next_before,
      [scopeId, since, until, became, acts],
    );
    const quiet = useRead(() => (scopeId ? STRATA_STORE.fetchScopeDeclines(scopeId, { limit: 1 }) : Promise.resolve(null)), [scopeId]);
    const counted = scopeId && quiet.body && quiet.body.mechanical_declines;
    const silent = counted && counted.sessions_that_read_and_recorded_nothing > 0 ? counted : null;
    const counts = list.fresh ? list.pages[0].counts : {};
    const sum = list.fresh ? Object.values(counts).reduce((a, b) => a + b, 0) : undefined;
    return (
      <section className="history-box" aria-labelledby="history-left">
        <h2 className="ds-title" id="history-left">Left memory or never got in</h2>
        <DS.FilterChips
          label="Show" active={became} onPick={setBecame}
          items={[
            { id: "all", label: "All", count: sum },
            // the last kind is offered only when there is one
            ...Object.entries(BECAME).filter(([id]) => id !== "not_added" || counts[id] || became === id)
              .map(([id, { label }]) => ({ id, label, count: counts[id] })),
          ]}
        />
        <div className="history-dates">
          <label className="ds-field">From <input type="date" value={since} onChange={(ev) => setSince(ev.target.value)} /></label>
          <label className="ds-field">Until <input type="date" value={until} onChange={(ev) => setUntil(ev.target.value)} /></label>
          {(since || until) && (
            <button type="button" className="ds-btn" onClick={() => { setSince(""); setUntil(""); }}>Any date</button>
          )}
        </div>
        {!list.fresh && list.pages.length > 0 && !list.read.error && <DS.Loading />}
        <Part read={list.read} what="what left memory">
          {(pages) => {
            const rows = pages.flatMap((page) => page.rows);
            const [report] = pages;
            const total = report.states.reduce((n, name) => n + (report.counts[name] || 0), 0);
            return (
              <React.Fragment>
                <DS.Table
                  rows={rows.map((row) => ({ id: rowKey(row), row }))}
                  onRow={({ row }) => onRow(row)}
                  empty={report.since || report.until ? "Nothing in these days." : "Nothing here yet."}
                  columns={[
                    { key: "when", label: "When", render: ({ row }) => (
                      <React.Fragment><Day at={row.at} /><span className="ds-spoken">, open its history</span></React.Fragment>
                    ) },
                    { key: "scope", label: "Scope", render: ({ row }) => <span className="history-scope">{row.scope}</span> },
                    { key: "what", label: "What", render: ({ row }) => (
                      <React.Fragment>
                        <DS.StateLabel state={BECAME[row.state].tone}>{BECAME[row.state].label}</DS.StateLabel>{" "}
                        <span className="ds-muted">{KIND[row.kind] || row.kind}</span>
                      </React.Fragment>
                    ) },
                    { key: "text", label: "Text", render: ({ row }) => <Brief row={row} /> },
                    { key: "why", label: "Why", render: ({ row }) => <Why state={state} row={row} onId={onId} offered={row === rows.find((one) => one.id === row.id && gone(one))} restores={restores} onRestored={onRestored} /> },
                  ]}
                />
                {rows.length < total && <p className="ds-muted">The newest {formatNumber(rows.length)} of {formatNumber(total)} are shown.</p>}
                {rows.length > 0 && rows.length >= total && <p className="ds-muted">{total === 1 ? "This is the only one." : `All ${formatNumber(total)} are shown.`}</p>}
                {list.error && <DS.MessageBar title="Could not read the next ones.">{list.error}</DS.MessageBar>}
                {list.more && <button type="button" className="ds-btn" disabled={list.busy || !list.fresh} onClick={list.load}>Load more</button>}
                {report.undated > 0 && (report.since || report.until) && (
                  <p className="ds-muted">
                    Not in this list: {plural(report.undated, "note")} that left at a time nobody recorded. Choose any date to see {report.undated === 1 ? "it" : "them"}.
                  </p>
                )}
                {report.not_known > 0 && (
                  <p className="ds-muted">
                    Not in this list: {plural(report.not_known, "accepted note")} of which the record can't say whether {report.not_known === 1 ? "it is" : "they are"} still in memory.
                  </p>
                )}
              </React.Fragment>
            );
          }}
        </Part>
        {silent && ["all", "declined"].includes(became) && <QuietSessions silent={silent} />}
        {scopeId && quiet.error && <DS.MessageBar title="Could not count the sessions that recorded nothing.">{quiet.error}</DS.MessageBar>}
        <DS.Explain>Removals are recorded since version 1.25, so for an older one the cause can be missing.</DS.Explain>
      </section>
    );
  }

  // A directive that left and has not come back, which "Bring it back…" is about.
  const gone = (row) => row.kind === "directive" && row.state === "removed" && !row.stands;

  function Why({ state, row, onId, offered, restores, onRestored }) {
    const { why, more } = causeOf(state, row);
    return (
      <React.Fragment>
        {row.replaced_by ? (
          <React.Fragment>
            <span>{why}</span>
            <span className="history-more">
              <button type="button" className="ds-link" onClick={() => onId(row.replaced_by)}><code>{row.replaced_by}</code></button>
            </span>
          </React.Fragment>
        ) : <span className={unexplained(row) ? "ds-tone-warn" : undefined}>{why}</span>}
        {more && <span className="history-more">{more}</span>}
        {row.stands && <span className="history-more">It is back since, and binds again.</span>}
        {offered && gone(row) && (
          <span className="history-more"><BringBack entry={restores.of(row.scope_id, row.id)} byOperator={row.removed_by === "operator" || row.replaced_by_scope === "operator"} onDone={onRestored} /></span>
        )}
      </React.Fragment>
    );
  }

  // ── The life of a scope ────────────────────────────────────────────
  const STARTED = { "fleet change": "when a change of the fleet added it", "first note": "with its first note" };

  // What came into a scope's memory, from its record: every note that was accepted. It stands at the
  // time it was sent, which is what the record's pages go by.
  function cameIn(pages) {
    const seen = new Map();
    for (const page of pages) {
      const states = new Map(page.contribution_states.map((s) => [s.contribution_id, s]));
      for (const note of page.contributions) {
        const standing = states.get(note.id);
        if (!standing || !standing.accepted || note.subject === "manager-refresh") continue;
        seen.set(note.id, {
          at: note.created_at, id: note.id, key: `in ${note.id}`, label: "Added", tone: "ok", scope_id: note.scope_id,
          kind: standing.decision === "accept_as_directive" && standing.disposition !== "kept_context" ? "directive" : "context",
          subject: note.subject, text: note.content, replaces: note.supersedes,
        });
      }
    }
    return [...seen.values()];
  }

  // The moments of a scope, newest first, back to the day until which both lists were read: before it
  // one of them has more, so a month there would look complete and not be.
  function momentsOf(record, left) {
    const noted = record.pages.flatMap((page) => page.contributions), rows = left.pages.flatMap((page) => page.rows);
    const byTime = (a, b) => parseTime(a) - parseTime(b);
    const oldest = (list, at) => list.map(at).filter(Boolean).sort(byTime)[0];
    const ends = [record.more && oldest(noted, (c) => c.created_at), left.more && oldest(rows, (row) => row.at)];
    const back = ends.filter(Boolean).sort(byTime).pop() || null;
    const gone = rows.map((row) => ({ at: row.at, key: `out ${rowKey(row)}`, label: goneLabel(row), tone: unexplained(row) ? "warn" : "info", row }));
    const all = [...cameIn(record.pages), ...gone].filter((m) => !back || (m.at && byTime(m.at, back) >= 0));
    const time = (m) => (m.at ? parseTime(m.at).getTime() : 0); // what has no date comes last
    return { back, moments: all.sort((a, b) => time(b) - time(a)) };
  }
  function goneLabel(row) {
    if (row.replaced_by) return "Replaced";
    return { supersede: "Replaced", retire: "Retired", lapse: "Lapsed" }[row.removed_by] || "Removed";
  }

  function monthOf(at) {
    return at ? monthOfYear(at) : "No date on record";
  }

  function Moment({ state, moment, onRow, onId }) {
    const { row } = moment;
    const cause = row && causeOf(state, row);
    return (
      <li>
        <button type="button" className="scope-open" onClick={() => (row ? onRow(row) : onId(moment.id))}>
          <DS.StateLabel state={moment.tone}>{moment.label}</DS.StateLabel>{" "}
          <span className="ds-muted">{KIND[(row || moment).kind]} · <Day at={moment.at} /></span>
          <Brief row={row || moment} />
        </button>
        {moment.replaces && (
          <p className="ds-muted">
            In place of{" "}
            {moment.replaces.split(",").map((id) => id.trim()).filter(Boolean).map((id, i) => (
              <React.Fragment key={id}>
                {i > 0 && ", "}
                <button type="button" className="ds-link" onClick={() => onId(id)}><code>{id}</code></button>
              </React.Fragment>
            ))}
          </p>
        )}
        {cause && <p className="ds-muted">{cause.why}{cause.more && ` · ${cause.more}`}{row.stands && " · It is back since, and binds again."}</p>}
      </li>
    );
  }

  function Months({ state, scope, record, left, onRow, onId }) {
    const { back, moments } = momentsOf(record, left);
    const months = [];
    for (const moment of moments) {
      const name = monthOf(moment.at);
      if (!months.length || months[months.length - 1].name !== name) months.push({ name, moments: [] });
      months[months.length - 1].moments.push(moment);
    }
    const busy = record.busy || left.busy, more = record.more || left.more;
    return (
      <section className="history-box" aria-labelledby="history-months">
        <h2 className="ds-title" id="history-months">{scope.name}, month by month</h2>
        <p className="ds-muted">What was added stands at the day it was sent, and what left at the day it left.</p>
        {moments.length === 0 && <p>Nothing has come into its memory yet.</p>}
        {months.map((month) => (
          <DS.Section key={month.name} title={month.name} count={month.moments.length}>
            <ul className="scope-rows">
              {month.moments.map((m, i) => safeRow(() => <Moment key={m.key} state={state} moment={m} onRow={onRow} onId={onId} />, i))}
            </ul>
          </DS.Section>
        ))}
        {more && <p className="ds-muted">{back ? <React.Fragment>Shown back to <Day at={back} />. There is more before it.</React.Fragment> : "There is more."}</p>}
        {[record.error, left.error].filter(Boolean).map((err, i) => <DS.MessageBar key={i} title="Could not read the earlier ones.">{err}</DS.MessageBar>)}
        {more && (
          <button
            type="button" className="ds-btn" disabled={busy}
            onClick={() => { if (record.more) record.load(); if (left.more) left.load(); }}
          >
            Load earlier
          </button>
        )}
      </section>
    );
  }

  // The directives of the picked scope as rows of the timeline: those it holds, and those that left.
  function directiveLives(state, knowledge, pages) {
    const held = knowledge ? knowledge.directives.flatMap((group) => group.items.map((d) => ({ ...d, subject: group.subject }))) : [];
    const gone = pages.flatMap((page) => page.rows).filter((row) => row.kind === "directive" && !row.stands);
    const lives = [
      ...held.filter((d) => d.created_at).map((d) => ({ id: d.id, name: d.subject || d.text, text: d.text, start: d.created_at })),
      ...gone.filter((row) => row.at && row.sent_at).map((row) => ({
        id: rowKey(row), name: row.subject || row.text || row.id, text: row.text, start: row.sent_at, end: row.at,
        cause: causeOf(state, row).why, fault: unexplained(row),
      })),
    ].map((life) => ({ ...life, start: iso(life.start), end: life.end && iso(life.end) }));
    // Two of one subject are told apart by how their texts begin.
    const names = lives.map((life) => life.name);
    for (const life of lives) {
      if (life.text && life.text !== life.name && names.indexOf(life.name) !== names.lastIndexOf(life.name)) {
        life.name = `${life.name} · ${life.text.length > 40 ? `${life.text.slice(0, 40)}…` : life.text}`;
      }
    }
    return { lives: lives.sort((a, b) => (a.start < b.start ? -1 : 1)), undated: gone.filter((row) => !row.at).length };
  }
  const iso = (at) => parseTime(at).toISOString();

  function Life({ state, scope, left, knowledge }) {
    const starts = useRead(() => STRATA_STORE.fetchScopeStarts(), []);
    return (
      <section className="history-box history-life" aria-labelledby="history-life">
        <h2 className="ds-title" id="history-life">{scope ? `Life of ${scope.name}` : "Life of each scope"}</h2>
        {!scope && <p className="ds-muted">From the day each scope started until now. Pick a scope above to see how long each of its directives lived, and its life month by month.</p>}
        <Part read={starts} what="when each scope started">
          {({ scopes }) => {
            const shown = scopes.filter((s) => inFleet(state, s.scope_id) && (!scope || s.scope_id === scope.id));
            const unknown = shown.filter((s) => !s.started_at);
            const { lives, undated } = scope ? directiveLives(state, knowledge.body, left.fresh ? left.pages : []) : { lives: [], undated: 0 };
            const rows = shown.filter((s) => s.started_at).map((s) => ({
              // another key for a picked scope, so that it opens with its directives
              id: scope ? `${s.scope_id} open` : s.scope_id, open: !!scope, children: lives, start: iso(s.started_at),
              name: nameOf(state, s.scope_id), color: state.scopes.find((one) => one.id === s.scope_id).color,
            }));
            const from = [...rows, ...lives].map((r) => r.start).sort()[0];
            const allEmpty = !scope && rows.length === 0 && unknown.length === shown.length && shown.length > 0;
            return (
              <React.Fragment>
                {scope && shown.map((s) => (
                  <p key={s.scope_id}>
                    {s.started_at
                      ? <React.Fragment>It started on <Day at={s.started_at} />, {STARTED[s.source] || s.source}.</React.Fragment>
                      : "This scope has no recorded memory yet. Once sessions contribute notes or you change the fleet, its timeline will appear here."}
                  </p>
                ))}
                {allEmpty && (
                  <p className="ds-muted">
                    This project has no recorded memory yet. Once agent sessions contribute notes or you change the fleet, each scope's timeline and any removed or declined items will appear here.
                  </p>
                )}
                {!scope && !allEmpty && unknown.length > 0 && (
                  <p className="ds-muted">Not on record is when {unknown.map((s) => nameOf(state, s.scope_id)).join(", ")} started: no change of the fleet added {unknown.length === 1 ? "it, and it has no note" : "them, and they have no notes"} yet.</p>
                )}
                {rows.length > 0 && (
                  <DS.LifeTimeline rows={rows} from={new Date(Date.parse(from) - 2 * DAY_MS).toISOString()} to={new Date().toISOString()} />
                )}
                {undated > 0 && <p className="ds-muted">Not drawn: {plural(undated, "directive")} that left at a time nobody recorded.</p>}
                {scope && left.fresh && left.more && <p className="ds-muted">Directives that left earlier are not drawn yet. “Load earlier” under the months reads them.</p>}
              </React.Fragment>
            );
          }}
        </Part>
        {scope && knowledge.error && <DS.MessageBar title="Could not read the directives it holds.">{knowledge.error}</DS.MessageBar>}
      </section>
    );
  }

  // What the two parts about the picked scope read, once for both. Without a scope they read nothing.
  function useLife(id, acts) {
    const page = (ask) => (cursor) => (id ? ask(cursor) : Promise.resolve(null));
    const record = usePages(
      page((before_id) => STRATA_STORE.fetchScopeRecord(id, { limit: LIFE_PAGE, before_id })), (body) => body.page.next_before_id, [id, acts],
    );
    const left = usePages(
      page((before) => STRATA_STORE.fetchLeftMemory({ scope: id, states: "removed", limit: LIFE_PAGE, before })), (body) => body.next_before, [id, acts],
    );
    const holds = useRead(() => (id ? STRATA_STORE.fetchScopeKnowledge(id).then((body) => ({ id, ...body })) : Promise.resolve(null)), [id, acts]);
    return { record, left, knowledge: { error: holds.error, body: holds.body && holds.body.id === id ? holds.body : null } };
  }

  // ── The page ───────────────────────────────────────────────────────
  // start: { id }, a directive or a note to open first, when a link led here.
  function HistoryPage({ state, start, onScope, onEntry }) {
    const [scopeId, setScopeId] = React.useState(null);
    const [opened, setOpened] = React.useState(start && start.id ? { id: start.id } : null); // { row } | { id }
    const [asked, setAsked] = React.useState("");
    const from = React.useRef(null); // the row, or the field, that the details were opened from
    const side = React.useRef(null);
    const scope = state.scopes.find((s) => s.id === scopeId);
    const [acts, setActs] = React.useState(0); // a restore here, after which the lists are read again
    const restored = () => setActs((n) => n + 1);
    const { record, left, knowledge } = useLife(scope ? scope.id : null, acts);
    const key = opened && (opened.row ? rowKey(opened.row) : opened.id);

    // A click does not give a button the focus in every browser, so the row is taken from the click.
    function pressed(ev) {
      const row = ev.target.closest("tr, li");
      if (row) from.current = row.querySelector("button");
    }
    // On a narrow window the details open under the lists: bring them into view, and once they are
    // closed go back to where they were opened.
    React.useEffect(() => {
      if (!key) {
        if (!from.current || !document.contains(from.current)) return;
        from.current.focus({ preventScroll: true });
        from.current.scrollIntoView({ block: "nearest" });
        return;
      }
      const button = side.current.querySelector("button");
      if (button) button.focus({ preventScroll: true });
      side.current.scrollIntoView({ block: "nearest" });
    }, [key]);

    const close = () => setOpened(null), onRow = (row) => setOpened({ row }), onId = (id) => setOpened({ id });
    function find(ev) {
      ev.preventDefault();
      if (!asked.trim()) return;
      from.current = ev.currentTarget.querySelector("input");
      onId(asked.trim());
    }
    return (
      <React.Fragment>
        <DS.PageHeader title="History" lede="What left memory, or never got in, and why. A retired directive can be brought back.">
          <form className="history-find" onSubmit={find}>
            <input type="text" aria-label="Id of a directive or a note" placeholder="Id, such as c_1a2b3c" value={asked} onChange={(ev) => setAsked(ev.target.value)} />
            <button type="submit" className="ds-btn">Full history</button>
          </form>
        </DS.PageHeader>
        <DS.ScopeChips
          label="Scope" active={scope ? scope.id : "all"} onPick={(id) => setScopeId(id === "all" ? null : id)}
          items={[{ id: "all", label: "All scopes" }, ...state.scopes.map((s) => ({ id: s.id, label: s.name, color: s.color }))]}
        />
        <div className={opened ? "history-page graph-page graph-page-open" : "history-page graph-page"}>
          <div className="history-lists" onClickCapture={pressed}>
            <Life state={state} scope={scope} left={left} knowledge={knowledge} />
            <Left state={state} scopeId={scope ? scope.id : null} onRow={onRow} onId={onId} acts={acts} onRestored={restored} />
            {scope && !(record.fresh && left.fresh) && !record.read.error && !left.read.error && <DS.Loading />}
            {scope && record.read.error && <DS.MessageBar title="Could not read the scope's record.">{record.read.error}</DS.MessageBar>}
            {scope && left.read.error && <DS.MessageBar title="Could not read what left the scope.">{left.read.error}</DS.MessageBar>}
            {scope && record.fresh && left.fresh && (
              <Safe key={scope.id}><Months state={state} scope={scope} record={record} left={left} onRow={onRow} onId={onId} /></Safe>
            )}
          </div>
          {opened && (
            <div className="graph-side" ref={side}>
              <HistoryPanel key={key} state={state} item={opened} onClose={close} onScope={onScope} onEntry={onEntry} />
            </div>
          )}
        </div>
      </React.Fragment>
    );
  }

  window.HistoryPage = HistoryPage;
})();
