// ─────────────────────────────────────────────────────────────────────
// Strata · what the tabs of the scope panel share: reading from the server, long lists, and the words
// for people, times and ids. On window.SCOPE_PARTS; the panel's other files take it from there.
//
// The panel is five files: this one, scope-holds.jsx (Holds, and the details of a directive),
// scope-reads.jsx (Agents see, Publishes), scope-record.jsx (Record) and scope-panel.jsx (the frame,
// About, and the search results). The look is in atlas.css (.scope-* classes, tokens only).
//
// Wrapped in a function because the pages' scripts share one global scope.
// ─────────────────────────────────────────────────────────────────────

(function () {
  // Reads when shown, and again when something in `keys` changes or when `again` is called. What was
  // read stays on screen meanwhile, and stays when the next read fails.
  function useRead(ask, keys) {
    const [answer, setAnswer] = React.useState({ body: null, error: null });
    const [turn, again] = React.useReducer((n) => n + 1, 0);
    React.useEffect(() => {
      let over = false;
      ask().then(
        (body) => { if (!over) setAnswer({ body, error: null }); },
        (err) => { if (!over) setAnswer((was) => ({ ...was, error: err.message || String(err) })); },
      );
      return () => { over = true; };
    }, [...keys, turn]);
    return { ...answer, again };
  }

  // Counts the versions seen after the first one, so that a part is read again when its scope learned
  // something, and not when the version itself only becomes known.
  function useNews(version) {
    const seen = React.useRef({ version, news: 0 });
    if (version !== undefined && version !== seen.current.version) {
      if (seen.current.version !== undefined) seen.current.news += 1;
      seen.current.version = version;
    }
    return seen.current.news;
  }

  // What cannot be drawn fails by itself: the rest of the panel, and the page around it, stay. It is
  // tried again when what it shows changes. row: it stands in a list.
  class Safe extends React.Component {
    constructor(props) {
      super(props);
      this.state = { failed: false };
    }
    static getDerivedStateFromError() {
      return { failed: true };
    }
    componentDidCatch(error) {
      console.error("Strata: a part of the scope panel could not be drawn:", error);
    }
    componentDidUpdate(was) {
      if (this.state.failed && was.children !== this.props.children) this.setState({ failed: false });
    }
    render() {
      if (!this.state.failed) return this.props.children;
      return this.props.row ? <li><Undrawn /></li> : <Undrawn />;
    }
  }
  function Undrawn() {
    return <p className="ds-tone-bad" role="alert">This could not be shown. The rest of the page still works.</p>;
  }
  // Calls `draw` as a component of its own, so that an error in the call is also the Safe's to catch.
  function Drawn({ draw, of }) {
    return draw(of);
  }

  // One row of a list, which keeps the key it was drawn with.
  function safeRow(draw, i) {
    try {
      const row = draw();
      return <Safe key={row.key} row>{row}</Safe>;
    } catch (err) {
      console.error("Strata: a row of the scope panel could not be drawn:", err);
      return <li key={i}><Undrawn /></li>;
    }
  }

  // One read's place in a tab: loading, or the server's own words about what went wrong, or the body.
  // what: "the record", as in "Could not read the record."
  function Part({ read, what, children }) {
    return (
      <React.Fragment>
        {read.error && <DS.MessageBar title={`Could not read ${what}.`}>{read.error}</DS.MessageBar>}
        {!read.error && read.body === null && <DS.Loading />}
        {read.body !== null && <Safe><Drawn draw={children} of={read.body} /></Safe>}
      </React.Fragment>
    );
  }

  // Every item, or the first of them and a button that says how many there are.
  const FIRST = 50;
  function Long({ items, children }) {
    const [all, setAll] = React.useState(false);
    const shown = all ? items : items.slice(0, FIRST);
    return (
      <React.Fragment>
        <ul className="scope-rows">{shown.map((item, i) => safeRow(() => children(item, i), i))}</ul>
        {shown.length < items.length && (
          <button type="button" className="ds-btn" onClick={() => setAll(true)}>
            Show all {formatNumber(items.length)}
          </button>
        )}
      </React.Fragment>
    );
  }

  function plural(n, word, many) {
    return `${formatNumber(n)} ${n === 1 ? word : many || `${word}s`}`;
  }

  function When({ at }) {
    if (!at) return null;
    return <time dateTime={at} title={absoluteTime(at)}>{humanAgo(at)}</time>;
  }

  function nameOf(state, id) {
    const scope = state.scopes.find((s) => s.id === id);
    return scope ? scope.name : id;
  }

  // Where a directive ends, from either shape the engine sends: { until } or { condition }.
  function endsText(end) {
    if (!end) return null;
    if (end.until) return `Ends on ${end.until}`;
    return end.condition ? `Ends when: ${end.condition}` : null;
  }

  // A directive as a row: a button when it can be opened. Its text is shown whole.
  function DirectiveRow({ subject, text, onOpen, children }) {
    const words = (
      <React.Fragment>
        {subject && <React.Fragment><b className="scope-subject">{subject}</b>{" "}</React.Fragment>}
        <span className="scope-text">{text}</span>
      </React.Fragment>
    );
    return (
      <li>
        {onOpen ? <button type="button" className="scope-open" onClick={onOpen}>{words}</button> : words}
        {children}
      </li>
    );
  }

  // An id of the record, which opens the entry; any other id is only shown.
  function EntryId({ id, onEntry }) {
    if (!onEntry || !String(id).startsWith("c_")) return <code>{id}</code>;
    return <button type="button" className="ds-link" onClick={() => onEntry(id)}><code>{id}</code></button>;
  }

  // The way a directive left memory: retire | supersede | fulfils | lapse | operator | unexplained.
  // The way context did: judge | condense | refresh | rewrite | operator | unexplained.
  const LEFT = {
    retire: "Retired",
    supersede: "Replaced",
    fulfils: "Fulfilled",
    lapse: "Lapsed on its end date",
    operator: "Removed by you, the operator",
    judge: "Dropped by the judge",
    condense: "Shortened to fit the word budget",
    refresh: "Changed when an input changed",
    rewrite: "Rewritten by the judge",
    unexplained: "Left memory, and nothing records why",
  };
  function leftText(by, kind) {
    if (by === "operator" && kind === "context_line") return "Rewritten by an entry you approved";
    return LEFT[by] || String(by || LEFT.unexplained).replace(/_/g, " ");
  }

  const WHO = {
    "scope-session": "an agent of this scope",
    "scope-manager": "this scope's judge",
    operator: "you, the operator",
    "operator-approved": "an agent, approved by you",
    "engine:date-lapse": "the engine, on its end date",
  };
  function whoText(by) {
    return WHO[by] || by;
  }

  window.SCOPE_PARTS = {
    useRead, useNews, Safe, safeRow, Part, Long, plural, When, nameOf, endsText, DirectiveRow, EntryId, leftText, whoText,
  };
})();
