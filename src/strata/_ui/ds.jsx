// ─────────────────────────────────────────────────────────────────────
// Strata · design system. The shared components of every Console page, on window.DS.
//
// Rules: reference.html shows each component in every state, with its rule of use. The look is in
// atlas.css (the .ds-* classes, tokens only); the words for states and kinds are in ds-words.json.
// No colour and no inline style belongs in this file. A page loads store.js before it.
//
// Wrapped in a function because the pages' scripts share one global scope, where scope-detail.jsx
// already has a Panel.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const TONES = ["ok", "warn", "bad", "info"];
  const DAY_MS = 86400000;

  // ── Words ──────────────────────────────────────────────────────────
  // Fetched once, when the first label is shown. Until then, or if the file can't be read, a label
  // shows its own key ("declined" → "Declined").
  let words = null;
  let asked = false;
  const waiting = new Set();

  function askForWords(onChange) {
    waiting.add(onChange);
    if (!asked) {
      asked = true;
      window.strataFetch("ds-words.json")
        .then((resp) => {
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          return resp.json();
        })
        .then((body) => {
          words = body;
          waiting.forEach((tell) => tell());
        })
        .catch((err) => console.warn("Strata: could not load ds-words.json.", err));
    }
    return () => waiting.delete(onChange);
  }

  function useWord(group, key) {
    const loaded = React.useSyncExternalStore(askForWords, () => words);
    const known = loaded && loaded[group] && loaded[group][key];
    if (known) return known;
    const plain = String(key || "").replace(/_/g, " ");
    return { label: plain.charAt(0).toUpperCase() + plain.slice(1), explain: undefined };
  }

  // ── Small pieces used below, not exported ──────────────────────────
  function Dot({ color }) {
    return (
      <svg className="ds-dot" viewBox="0 0 12 12" aria-hidden="true">
        <circle cx="6" cy="6" r="6" fill={color} />
      </svg>
    );
  }

  function classes(...names) {
    return names.filter(Boolean).join(" ");
  }

  // ── Page and panel ─────────────────────────────────────────────────
  function PageHeader({ title, lede, children }) {
    return (
      <header className="ds-page-header">
        <div>
          <h1 className="ds-title">{title}</h1>
          {lede && <p className="ds-muted">{lede}</p>}
        </div>
        {children && <div className="ds-actions">{children}</div>}
      </header>
    );
  }

  // items: [{ id, label }]. Left, Right, Home and End move between tabs. `idBase` ties the tabs to
  // the element they control; Panel sets it.
  function Tabs({ items, active, onPick, label, idBase }) {
    const refs = React.useRef({});
    function onKeyDown(ev) {
      const at = items.findIndex((t) => t.id === active);
      const to = {
        ArrowRight: (at + 1) % items.length,
        ArrowLeft: (at - 1 + items.length) % items.length,
        Home: 0,
        End: items.length - 1,
      }[ev.key];
      if (to === undefined) return;
      ev.preventDefault();
      const next = items[to].id;
      if (refs.current[next]) refs.current[next].focus();
      if (onPick) onPick(next);
    }
    return (
      <div className="ds-tabs" role="tablist" aria-label={label} onKeyDown={onKeyDown}>
        {items.map((t) => (
          <button
            key={t.id}
            ref={(el) => { refs.current[t.id] = el; }}
            type="button"
            role="tab"
            id={idBase && `${idBase}-${t.id}`}
            aria-controls={idBase && `${idBase}-body`}
            aria-selected={t.id === active}
            tabIndex={t.id === active ? 0 : -1}
            onClick={() => onPick && onPick(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
    );
  }

  // tabs: the props of Tabs, { items, active, onPick }. With no items there is only the row's line.
  function Panel({ title, tabs, onClose, children }) {
    const base = React.useId();
    const tabbed = !!tabs && tabs.items.length > 0;
    return (
      <aside className="ds-panel" aria-labelledby={`${base}-title`}>
        <div className="ds-panel-head">
          <h2 className="ds-title" id={`${base}-title`}>{title}</h2>
          {onClose && (
            <button type="button" className="ds-btn" aria-label="Close" onClick={onClose}>✕</button>
          )}
        </div>
        {tabs && !tabbed && <div className="ds-tabs ds-tabs-empty" />}
        {tabbed && <Tabs label="Parts of this panel" {...tabs} idBase={base} />}
        {tabbed ? (
          <div role="tabpanel" id={`${base}-body`} aria-labelledby={`${base}-${tabs.active}`}>
            {children}
          </div>
        ) : children}
      </aside>
    );
  }

  // The heading carries the kind of its rows ("Directives"), so the rows carry no kind label.
  // `open` is how the section starts; the person opens and closes it from there.
  function Section({ title, count, open = true, children }) {
    const [shown, setShown] = React.useState(open);
    React.useEffect(() => setShown(open), [open]);
    const body = React.useId();
    return (
      <section className="ds-section">
        <h3>
          <button
            type="button"
            className="ds-section-head"
            aria-expanded={shown}
            aria-controls={body}
            onClick={() => setShown(!shown)}
          >
            <span>{title}</span>
            {typeof count === "number" && <span className="ds-count">{count}</span>}
            <span className="ds-section-mark" aria-hidden="true">{shown ? "–" : "+"}</span>
          </button>
        </h3>
        <div id={body} hidden={!shown}>
          {React.Children.count(children) ? children : <p className="ds-muted">None.</p>}
        </div>
      </section>
    );
  }

  // ── Lists ──────────────────────────────────────────────────────────
  // columns: [{ key, label, render(row)? }]. With onRow, the first column is a button, so a row can
  // be opened from the keyboard; a click elsewhere in the row does the same, except on a control.
  function Table({ columns, rows, onRow, empty = "None." }) {
    function onRowClick(ev, row) {
      const control = ev.target.closest("a, button, input, select, textarea, label");
      if (control && !control.classList.contains("ds-row-open")) return;
      onRow(row);
    }
    return (
      <div className="ds-table-wrap">
        <table className="ds-table">
          <thead>
            <tr>{columns.map((c) => <th key={c.key} scope="col">{c.label}</th>)}</tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr><td colSpan={columns.length} className="ds-muted">{empty}</td></tr>
            )}
            {rows.map((row, i) => (
              <tr
                key={row.id === undefined ? i : row.id}
                className={onRow && "ds-row"}
                onClick={onRow && ((ev) => onRowClick(ev, row))}
              >
                {columns.map((c, n) => {
                  const cell = c.render ? c.render(row) : row[c.key];
                  return (
                    <td key={c.key}>
                      {onRow && n === 0
                        ? <button type="button" className="ds-link ds-row-open">{cell}</button>
                        : cell}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  // items: [{ id, label, count?, color? }]. `color` is a scope's own colour.
  function FilterChips({ items, active, onPick, label = "Filter" }) {
    return (
      <div className="ds-chips" role="group" aria-label={label}>
        {items.map((c) => (
          <button
            key={c.id}
            type="button"
            aria-pressed={c.id === active}
            onClick={() => onPick && onPick(c.id)}
          >
            {c.color && <Dot color={c.color} />}
            {c.label}
            {typeof c.count === "number" && ` ${formatNumber(c.count)}`}
          </button>
        ))}
      </div>
    );
  }

  // Shared single- or multi-choice picker: chips for up to `limit` (8) options; above that, a
  // searchable list (behind a "Filter by scope (N)" button when `collapsible` is true, or inline
  // inside dialogs when `collapsible` is false).
  // options: [{ id, label, count?, color? }].
  // selected: one id (single choice) or array of ids (multi-choice).
  // onChange: receives next id (single) or next array of ids (multi).
  function SearchablePicker({
    options = [],
    selected,
    onChange,
    multiple,
    label = "Filter by scope",
    buttonLabel = "Filter by scope",
    placeholder = "Filter…",
    limit = 8,
    collapsible = true,
    count,
  }) {
    const isMulti = multiple !== undefined ? !!multiple : Array.isArray(selected);
    const picked = isMulti ? (Array.isArray(selected) ? selected : []) : selected;
    const isChosen = (id) => (isMulti ? picked.includes(id) : picked === id);
    const [open, setOpen] = React.useState(!collapsible);
    const [find, setFind] = React.useState("");
    const toggleRef = React.useRef(null);

    function pick(id) {
      if (!onChange) return;
      if (isMulti) {
        onChange(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);
      } else {
        onChange(id);
        if (collapsible) setOpen(false);
      }
    }

    if (options.length <= limit) {
      return (
        <div className="ds-chips" role="group" aria-label={label}>
          {options.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-pressed={isChosen(c.id)}
              onClick={() => pick(c.id)}
            >
              {c.color && <Dot color={c.color} />}
              {c.label}
              {typeof c.count === "number" && ` ${formatNumber(c.count)}`}
            </button>
          ))}
        </div>
      );
    }

    const needle = find.trim().toLowerCase();
    const shown = needle
      ? options.filter((c) => `${c.label} ${c.id}`.toLowerCase().includes(needle))
      : options;
    const chosenOption = !isMulti ? options.find((c) => c.id === picked) : null;

    function close() {
      setOpen(false);
      if (toggleRef.current && toggleRef.current.focus) toggleRef.current.focus();
    }
    function onKeyDown(ev) {
      if (collapsible && open && ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        close();
      }
    }

    const list = (
      <div className={collapsible ? "ds-pick ds-pick-panel" : "ds-pick"} onKeyDown={onKeyDown}>
        <input
          type="search"
          autoFocus={collapsible} // a list that was just opened takes what is typed
          aria-label={`Search ${label}`}
          placeholder={placeholder}
          value={find}
          onChange={(ev) => setFind(ev.target.value)}
        />
        <div className="ds-pick-list" role="group" aria-label={label}>
          {shown.length > 0 ? shown.map((c) => (
            <button key={c.id} type="button" aria-pressed={isChosen(c.id)} onClick={() => pick(c.id)}>
              <span className="ds-pick-label">
                {c.color && <Dot color={c.color} />}
                {c.label}
              </span>
              {typeof c.count === "number" && <span className="ds-pick-count">{formatNumber(c.count)}</span>}
            </button>
          )) : <p className="ds-muted">No match.</p>}
        </div>
        {collapsible && (
          <div className="ds-pick-foot">
            {isMulti && picked.length > 0 && (
              <button type="button" className="ds-link" onClick={() => onChange && onChange([])}>Clear ({formatNumber(picked.length)})</button>
            )}
            <button type="button" className="ds-btn" onClick={close}>Done</button>
          </div>
        )}
      </div>
    );

    if (!collapsible) return list;

    return (
      <div className="ds-pick-wrap">
        <div className="ds-pick-bar">
          <button
            ref={toggleRef}
            type="button"
            className="ds-btn ds-pick-toggle"
            aria-expanded={open}
            onClick={() => setOpen((was) => !was)}
          >
            {`${buttonLabel} (${formatNumber(count ?? options.length)})`}
          </button>
          {isMulti && picked.length > 0 && (
            <React.Fragment>
              <span className="ds-muted">{`${formatNumber(picked.length)} chosen`}</span>
              <button type="button" className="ds-link" onClick={() => onChange && onChange([])}>Clear</button>
            </React.Fragment>
          )}
          {!isMulti && chosenOption && chosenOption.id !== "" && (
            <span className="ds-muted">{chosenOption.label}</span>
          )}
        </div>
        {open && list}
      </div>
    );
  }

  // A screen's filter by scope. items[0] is "all"; an item that stands for no scope is not
  // counted. Up to 8 scopes are chips, more are the searchable list.
  function ScopeChips({ items, active, onPick, label }) {
    const scopes = items.slice(1).filter((c) => c.id !== "none" && c.id !== "__fleet__").length;
    if (scopes <= 8) return <FilterChips label={label} items={items} active={active} onPick={onPick} />;
    return (
      <SearchablePicker
        options={items} selected={active} onChange={onPick} label={label} limit={0} count={scopes}
      />
    );
  }

  // ── Labels ─────────────────────────────────────────────────────────
  // state: ok | warn | bad | info, with the words as children; or a state named in ds-words.json
  // ("declined"), which brings its own words and tone.
  function StateLabel({ state, children }) {
    const word = useWord("states", state);
    const tone = word.tone || (TONES.includes(state) ? state : "info");
    return (
      <span className={`ds-state ds-tone-${tone}`} title={children ? undefined : word.explain}>
        {children || word.label}
      </span>
    );
  }

  // kind: directive | inherited | operator | context | received. Only for lists that mix kinds.
  // Inherited and received always name their source scope, or say that it is missing.
  function KindTag({ kind, from }) {
    const word = useWord("kinds", kind);
    const sourced = kind === "inherited" || kind === "received";
    return (
      <span className="ds-kind" title={word.explain}>
        {word.label}
        {sourced && (from ? ` from ${from}` : <span className="ds-tone-bad"> from an unnamed scope</span>)}
      </span>
    );
  }

  function NeedsYouBadge({ count, onClick }) {
    const known = typeof count === "number";
    const some = known && count > 0;
    return (
      <button
        type="button"
        className={classes("ds-needs-you", !some && "ds-quiet")}
        onClick={onClick}
      >
        {!known ? "Needs you: not known" : some ? `${count} ${count === 1 ? "needs" : "need"} you` : "Nothing needs you"}
      </button>
    );
  }

  // ── Time ───────────────────────────────────────────────────────────
  const MOST_TICKS = 6;
  const FIRST_KIDS = 10;
  const MARK = 3; // px, the least that a bar can be seen by
  const CORNER = 1.5; // the bar's and the mark's: rounder on the bar, the mark showed as a notch

  // Times of the timeline are numbers; format.jsx takes them as the record writes them.
  const written = (ms) => new Date(ms).toISOString();

  // At most MOST_TICKS times between two others, as [{ at, label }]: days in a short time, else the
  // first day of months, quarters, halves of a year or years.
  function ticksBetween(from, to) {
    const d = new Date(from);
    const y = d.getFullYear(), m = d.getMonth(), day = d.getDate();
    const within = (at) => at >= from && at <= to;
    function every(step, time) {
      const found = [];
      for (let i = 0; time(i * step) <= to && found.length <= MOST_TICKS; i += 1) if (within(time(i * step))) found.push(time(i * step));
      return found;
    }
    if (to - from <= 62 * DAY_MS) {
      const days = [1, 2, 7, 14].map((step) => every(step, (n) => new Date(y, m, day + n).getTime())).find((t) => t.length <= MOST_TICKS);
      return days.map((at) => ({ at, label: inStyle(written(at), { day: "numeric", month: "short" }) }));
    }
    const years = [1, 2, 5, 10, 20, 50].map((n) => n * 12);
    for (const step of [1, 3, 6, ...years]) {
      const first = Math.floor((y * 12 + m) / step) * step;
      const found = every(step, (n) => new Date(0, 0).setFullYear(0, first + n, 1));
      if (found.length <= MOST_TICKS) {
        return found.map((at, i) => {
          const month = step < 12 ? "short" : undefined;
          const year = step >= 12 || i === 0 || new Date(at).getMonth() === 0 ? "numeric" : undefined;
          return { at, label: inStyle(written(at), { month, year }) };
        });
      }
    }
    return [];
  }

  function lifeNote(row, time = dayOf) {
    return row.end ? `${row.cause || "Ended"}, ${time(row.end)}` : `Since ${time(row.start)}`;
  }

  // Everything is placed in parts of the width, so the whole time always fits.
  function LifeTrack({ row, color, child, span }) {
    const { from, to, ticks } = span;
    const bar = child ? 8 : 12;
    const part = (ms) => Math.min(100, Math.max(0, ((ms - from) / (to - from)) * 100));
    const start = Date.parse(row.start);
    const end = row.end ? Date.parse(row.end) : to;
    const drawn = Number.isFinite(start) && start <= to && end >= from;
    const left = part(start);
    const middle = `translate(0 ${-bar / 2})`;
    return (
      <div className="ds-life-track">
        <svg width="100%" height="100%" role="img" aria-label={`${row.name}: ${lifeNote(row)}`}>
          <title>{`${row.name}: ${lifeNote(row, child ? exactTime : dayOf)}`}</title>
          {ticks.map((t) => <line key={t.at} className="ds-life-month" x1={`${part(t.at)}%`} x2={`${part(t.at)}%`} y1="0" y2="100%" />)}
          {drawn && (
            <g className={row.end ? "ds-life-gone" : undefined} fill={color || "var(--muted)"}>
              <rect x={`${left}%`} y="50%" width={`${part(end) - left}%`} height={bar} rx={CORNER} transform={middle} />
              <rect x={`${left}%`} y="50%" width={MARK} height={bar} rx={CORNER} transform={`translate(${(-MARK * left) / 100} ${-bar / 2})`} />
            </g>
          )}
        </svg>
      </div>
    );
  }

  function LifeRow({ row, span }) {
    const kids = row.children || [];
    const [open, setOpen] = React.useState(!!row.open);
    const [all, setAll] = React.useState(false);
    const shown = all ? kids : kids.slice(0, FIRST_KIDS);
    return (
      <React.Fragment>
        <div className="ds-life-row">
          {kids.length ? (
            <button type="button" className="ds-life-name" aria-expanded={open} title={row.name} onClick={() => setOpen(!open)}>
              <b>{row.name}</b> <span className="ds-muted" aria-hidden="true">{open ? "–" : "+"}</span>
            </button>
          ) : (
            <div className="ds-life-name" title={row.name}><b>{row.name}</b></div>
          )}
          <LifeTrack row={row} color={row.color} span={span} />
        </div>
        {open && shown.map((kid) => (
          <div className="ds-life-row" key={kid.id}>
            <div className="ds-life-name ds-life-child" title={kid.name}>
              {kid.name}
              <br />
              <span className={kid.fault ? "ds-tone-warn" : "ds-muted"}>{lifeNote(kid)}</span>
            </div>
            <LifeTrack row={kid} color={kid.color || row.color} child span={span} />
          </div>
        ))}
        {open && shown.length < kids.length && (
          <button type="button" className="ds-btn" onClick={() => setAll(true)}>Show all {kids.length}</button>
        )}
      </React.Fragment>
    );
  }

  // rows: [{ id, name, color, start, end?, cause?, open?, children? }], one per scope; children are
  // its directives in the same shape, plus `fault` for an end that nothing explains. No `end` means
  // still alive. Times are ISO dates. The whole time from `from` to `to` fits in the width.
  function LifeTimeline({ rows, from, to }) {
    const start = Date.parse(from), end = Date.parse(to);
    const span = { from: start, to: end, ticks: ticksBetween(start, end) };
    const part = (at) => ((at - start) / (end - start)) * 100;
    return (
      <div className="ds-life" role="group" aria-label="Timeline">
        <div className="ds-life-row">
          <div className="ds-life-name" />
          <div className="ds-life-track">
            <svg width="100%" height="100%" aria-hidden="true">
              {span.ticks.map((t) => (
                <text key={t.at} x={`${part(t.at)}%`} y="16" textAnchor={part(t.at) > 85 ? "end" : "start"}>{t.label}</text>
              ))}
            </svg>
          </div>
        </div>
        {rows.map((row) => <LifeRow key={row.id} row={row} span={span} />)}
      </div>
    );
  }

  // steps: [{ type: normal | fault | gap, title, meta?, text? }], oldest first. A gap is a change
  // that nothing in the record explains.
  function Timeline({ steps }) {
    const spoken = { fault: "Fault: ", gap: "Gap in the record: " };
    return (
      <ol className="ds-timeline">
        {steps.map((step, i) => (
          <li key={step.id === undefined ? i : step.id} className={`ds-step-${step.type || "normal"}`}>
            <b>
              {spoken[step.type] && <span className="ds-spoken">{spoken[step.type]}</span>}
              {step.title}
            </b>
            {step.meta && <span className="ds-muted">{step.meta}</span>}
            {step.text && <span>{step.text}</span>}
          </li>
        ))}
      </ol>
    );
  }

  // ── Text ───────────────────────────────────────────────────────────
  // The words two texts share at the start and at the end, and what differs between them.
  function splitDifference(a, b) {
    const x = a.split(/(\s+)/);
    const y = b.split(/(\s+)/);
    const most = Math.min(x.length, y.length);
    let head = 0;
    while (head < most && x[head] === y[head]) head += 1;
    let tail = 0;
    while (tail < most - head && x[x.length - 1 - tail] === y[y.length - 1 - tail]) tail += 1;
    const cut = (t) => [
      t.slice(0, head).join(""), t.slice(head, t.length - tail).join(""), t.slice(t.length - tail).join(""),
    ];
    return [cut(x), cut(y)];
  }

  // Renders nothing when the texts are the same, or when one of them is not known.
  function TextDiff({ sent, stored }) {
    if (typeof sent !== "string" || typeof stored !== "string" || sent === stored) return null;
    const [was, is] = splitDifference(sent, stored);
    return (
      <div className="ds-diff">
        <p className="ds-tone-bad">Stored text differs from what was sent</p>
        <dl>
          <dt>Sent</dt>
          <dd>{was[0]}{was[1] && <del>{was[1]}</del>}{was[2]}</dd>
          <dt>Stored</dt>
          <dd>{is[0]}{is[1] && <ins>{is[1]}</ins>}{is[2]}</dd>
        </dl>
      </div>
    );
  }

  function Explain({ children }) {
    return <p className="ds-muted ds-explain">{children}</p>;
  }

  // ── Empty, loading, broken ─────────────────────────────────────────
  function EmptyState({ title, text }) {
    return (
      <div className="ds-empty">
        <p className="ds-empty-title">{title}</p>
        {text && <p>{text}</p>}
      </div>
    );
  }

  function Loading() {
    return <p className="ds-muted" role="status">Loading…</p>;
  }

  // title: what went wrong. The children are the server's own words about it.
  function MessageBar({ title, children }) {
    return (
      <div className="ds-error-bar" role="alert">
        <span>{title && <><b>{title}</b>{" "}</>}{children}</span>
      </div>
    );
  }

  // what: the part of the page that may be out of date ("the record"), or null before anything is
  // shown. detail: the error itself. Needs store.js on the page.
  function ErrorBar({ what = "what you see", detail }) {
    const store = window.STRATA_STORE;
    return (
      <div className="ds-error-bar" role="alert">
        <span>
          Can't reach the Strata backend at {store.getApiBase()}. Check that <code>strata start</code> is running.
          Trying again every {store.REFRESH_INTERVAL_MS / 1000} seconds{what && `; ${what} may be out of date`}.
          {detail && <code className="ds-error-detail">{detail}</code>}
        </span>
        <button type="button" className="ds-btn" onClick={() => window.location.reload()}>Reload</button>
      </div>
    );
  }

  // ── Confirming ─────────────────────────────────────────────────────
  // Shown for as long as it is rendered. onConfirm gets the reason ("" when none is asked for); the
  // button stays off until it settles. When it throws or its promise fails, the dialog stays open with
  // the reason still typed and shows the error's message, so pass on the server's words. onCancel is
  // called on Cancel and on Escape.
  // `inPlace` draws it in the page instead of over it (reference.html).
  function ConfirmDialog({
    title, before, after, needsReason, onConfirm, onCancel, confirmLabel = "Confirm", inPlace,
    days, onDays,
  }) {
    const ref = React.useRef(null);
    const heading = React.useId();
    const [reason, setReason] = React.useState("");
    const [busy, setBusy] = React.useState(false);
    const [failure, setFailure] = React.useState(null);
    React.useEffect(() => {
      const dialog = ref.current;
      if (!inPlace && dialog && !dialog.open) dialog.showModal();
    }, [inPlace]);

    function cancel() {
      if (!inPlace) ref.current.close(); // which calls onCancel, as Escape does
      else if (onCancel) onCancel();
    }

    const ready = !busy && (!needsReason || reason.trim() !== "") && (days === undefined || days >= 1);
    function submit(ev) {
      ev.preventDefault();
      if (!ready) return;
      setBusy(true);
      setFailure(null);
      new Promise((done) => done(onConfirm && onConfirm(reason.trim())))
        .catch((err) => setFailure((err && err.message) || "The server gave no reason."))
        .finally(() => setBusy(false));
    }

    return (
      <dialog
        ref={ref}
        className={classes("ds-dialog", inPlace && "ds-in-place")}
        open={inPlace ? true : undefined}
        aria-labelledby={heading}
        onClose={onCancel}
      >
        <form onSubmit={submit}>
          <h2 className="ds-title" id={heading}>{title}</h2>
          <dl>
            {before && <React.Fragment><dt>Now</dt><dd>{before}</dd></React.Fragment>}
            {after && <React.Fragment><dt>After</dt><dd>{after}</dd></React.Fragment>}
          </dl>
          {needsReason && (
            <label className="ds-field">
              Reason (required)
              <input type="text" value={reason} onChange={(ev) => setReason(ev.target.value)} />
            </label>
          )}
          {days !== undefined && (
            <label className="ds-field">
              Days
              <input type="number" min="1" max="365" value={days} onChange={(ev) => onDays(parseInt(ev.target.value, 10) || 0)} />
            </label>
          )}
          {failure && <p className="ds-tone-bad ds-dialog-failure" role="alert"><b>Not done.</b> {failure}</p>}
          <div className="ds-actions ds-dialog-actions">
            <button type="button" className="ds-btn" onClick={cancel}>Cancel</button>
            <button type="submit" className="ds-btn ds-btn-primary" disabled={!ready}>{confirmLabel}</button>
          </div>
        </form>
      </dialog>
    );
  }

  window.DS = {
    PageHeader,
    Panel,
    Tabs,
    Section,
    Table,
    StateLabel,
    KindTag,
    FilterChips,
    ScopeChips,
    SearchablePicker,
    LifeTimeline,
    Timeline,
    TextDiff,
    Explain,
    EmptyState,
    Loading,
    MessageBar,
    ErrorBar,
    ConfirmDialog,
    NeedsYouBadge,
  };
})();
