// ─────────────────────────────────────────────────────────────────────
// Strata · the graph page: the memory graph, its lenses, the list, and the panel beside it.
//
// Where things go is decided in graph-layout.js; the look is in atlas.css (.graph-* classes, tokens
// only). This file reads GET /staleness and GET /scopes/{id}/summary; the scopes and connections
// come from app.jsx, which polls GET /scopes. What the panel shows is in the scope-*.jsx files.
//
// Wrapped in a function because the pages' scripts share one global scope.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { makePlan, arrange, dragTo, carry, tree } = window.STRATA_GRAPH;
  const { plural, ScopePanel, SearchResults, useSearch, searchLights } = window.SCOPE_PARTS;
  const DAY_MS = 86400000;
  const MOVE_MS = 350; // how long scopes take to slide to a new place
  const HOLD_MS = 500; // how long a finger rests on a scope before its preview opens
  const SCROLLBAR = 17; // the widest scrollbar a browser puts beside the drawing
  const PREVIEWED = 3; // directives shown in the preview

  const LENSES = [{ id: "knowledge", label: "Knowledge" }, { id: "activity", label: "Activity" }];

  // ── What each scope holds ──────────────────────────────────────────
  // GET /scopes has no counts, so each scope's summary is read once, a few at a time, and kept for as
  // long as the page is open. It is read again only when /staleness names a newer version. These
  // reads and /staleness wait for the "Needs you" count, so that they don't slow it down, but not for
  // long (app.jsx).
  const READS_AT_ONCE = 4;
  const summaries = new Map(); // id → { summary, version, failed, wanted }
  const queue = [];
  const listeners = new Set();
  let reading = 0;

  function readNext() {
    while (reading < READS_AT_ONCE && queue.length) {
      const id = queue.shift();
      reading += 1;
      STRATA_STORE.fetchScopeSummary(id)
        .then((summary) => {
          if (!summary) throw new Error("no such scope");
          summaries.set(id, { summary, version: summary.version });
        })
        .catch(() => summaries.set(id, { ...summaries.get(id), failed: true, wanted: false }))
        .then(() => {
          reading -= 1;
          listeners.forEach((tell) => tell());
          readNext();
        });
    }
  }

  // `version` is the newest one known for the scope, if any. `first` is for the scope the person is
  // looking at, and `again` for one that the person just changed.
  function read(id, { version, first, again } = {}) {
    const known = summaries.get(id) || {};
    if (known.wanted) {
      const at = queue.indexOf(id);
      if (first && at > 0) queue.unshift(...queue.splice(at, 1));
      return;
    }
    if (!again && known.summary && !known.failed && (version === undefined || version === known.version)) return;
    summaries.set(id, { ...known, wanted: true });
    queue[first ? "unshift" : "push"](id);
    readNext();
  }

  // The non-blank lines of the context, as the engine counts them.
  function noteCount(summary) {
    return (summary.context || "").split("\n").filter((line) => line.trim()).length;
  }

  function useHoldings(scopes, learned, countRead) {
    const [, redraw] = React.useReducer((n) => n + 1, 0);
    React.useEffect(() => {
      listeners.add(redraw);
      return () => listeners.delete(redraw);
    }, []);
    React.useEffect(() => {
      if (!countRead) return;
      for (const scope of scopes) {
        const row = learned && learned[scope.id];
        read(scope.id, { version: row ? row.summary_version : undefined });
      }
    }, [scopes, learned, countRead]);
    const out = {};
    for (const scope of scopes) {
      const { summary, failed } = summaries.get(scope.id) || {};
      out[scope.id] = summary
        // those the operator set at this scope are its own too, and are not in its summary
        ? { summary, directives: summary.directives.length + (scope.operator_directives_here || 0), notes: noteCount(summary) }
        : { failed };
    }
    return out;
  }

  // ── When each scope last learned ───────────────────────────────────
  function useLearned(countRead) {
    const [state, setState] = React.useState({ byId: null, error: null });
    React.useEffect(() => {
      if (!countRead) return;
      let cancelled = false, timer = null;
      async function refresh() {
        try {
          const body = await STRATA_STORE.fetchStaleness();
          const byId = Object.fromEntries(body.scopes.map((row) => [row.scope_id, row]));
          if (!cancelled) setState({ byId, error: null });
        } catch (err) {
          if (!cancelled) setState((was) => ({ ...was, error: err.message }));
        } finally {
          if (!cancelled) timer = setTimeout(refresh, STRATA_STORE.REFRESH_INTERVAL_MS);
        }
      }
      refresh();
      return () => { cancelled = true; clearTimeout(timer); };
    }, [countRead]);
    return state;
  }

  function learnedText(row, loading) {
    if (loading) return "Loading…";
    if (!row) return "not known yet";
    return row.last_accepted_contribution_at ? humanAgo(row.last_accepted_contribution_at) : "never";
  }

  // 1 for a scope that learned today, down to about 0.1 after three months; 0 when it never has.
  function warmth(row) {
    const at = row && row.last_accepted_contribution_at;
    if (!at) return 0;
    const days = Math.max(0, (Date.now() - parseTime(at).getTime()) / DAY_MS - 1);
    return Math.max(0.1, 1 - (0.9 * Math.log(1 + days)) / Math.log(90));
  }

  // The small text under a circle, in parts: they share a line where there is room.
  function underParts(lens, held, row) {
    if (lens === "activity") {
      if (!row) return ["…"];
      return row.last_accepted_contribution_at ? [`learned ${learnedText(row)}`] : ["never learned"];
    }
    if (held.failed) return ["could not be read"];
    if (!held.summary) return ["…"];
    if (held.directives + held.notes === 0) return ["nothing yet"];
    return [plural(held.directives, "directive"), plural(held.notes, "note")];
  }

  // ── Placing and moving ─────────────────────────────────────────────
  let canvas = null;
  const widths = new Map();
  function measure(text, size, weight) {
    const key = `${weight} ${size} ${text}`;
    if (!widths.has(key)) {
      canvas = canvas || document.createElement("canvas").getContext("2d");
      canvas.font = `${weight} ${size}px ${getComputedStyle(document.body).fontFamily}`;
      widths.set(key, canvas.measureText(text).width);
    }
    return widths.get(key);
  }

  function calmly() {
    return !!window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  // The places on screen now. A new plan or a moved slider slides the scopes to their new rest.
  function usePlaces(plan, charge, length) {
    const [places, setPlaces] = React.useState({});
    const now = React.useRef({ plan: null, places: {}, frame: 0 });

    function show(next) {
      now.current.places = next;
      setPlaces(next);
    }
    function slide(target) {
      const from = now.current.places, start = performance.now();
      cancelAnimationFrame(now.current.frame);
      if (calmly() || !Object.keys(from).length) { show(target); return; }
      function step(time) {
        const t = Math.min(1, Math.max(0, (time - start) / MOVE_MS)), eased = 1 - (1 - t) ** 3;
        show(Object.fromEntries(Object.entries(target).map(([id, p]) => {
          const was = from[id] || p;
          return [id, { x: was.x + (p.x - was.x) * eased, y: was.y + (p.y - was.y) * eased }];
        })));
        if (t < 1) now.current.frame = requestAnimationFrame(step);
      }
      now.current.frame = requestAnimationFrame(step);
    }

    React.useLayoutEffect(() => {
      const last = now.current;
      if (!plan) return;
      const same = last.plan && last.plan.shape === plan.shape && last.charge === charge && last.length === length;
      // Another width or a scope that holds more: keep the arrangement and only make room.
      const kept = last.plan ? carry(last.plan, last.places, plan) : null;
      const target = arrange(plan, kept, { charge, length, forces: !same });
      const resized = last.plan && last.plan.width !== plan.width;
      Object.assign(last, { plan, charge, length });
      if (resized) last.places = kept;
      slide(target);
    }, [plan, charge, length]);
    React.useEffect(() => () => cancelAnimationFrame(now.current.frame), []);

    return {
      places,
      drag(id, point) {
        cancelAnimationFrame(now.current.frame);
        show(dragTo(plan, now.current.places, id, point));
      },
      settle() { slide(arrange(plan, now.current.places, { charge, length, forces: false })); },
    };
  }

  // ── The drawing ────────────────────────────────────────────────────
  function Arrow({ edge, plan, places, lit }) {
    // An edge is stored from the child to its parent, or from the reader to the scope that publishes.
    // What they know flows the other way, and so do the arrows.
    const reference = edge.kind === "reference";
    const [tail, head] = [edge.to, edge.from].map((id) => plan.nodes.find((n) => n.id === id));
    if (!tail || !head || !places[tail.id] || !places[head.id]) return null;
    const p = places[tail.id], q = places[head.id];
    const d = Math.hypot(q.x - p.x, q.y - p.y) || 1, ux = (q.x - p.x) / d, uy = (q.y - p.y) / d;
    return (
      <line
        className={`graph-edge${reference ? " graph-edge-reference" : ""}${lit ? " graph-lit" : ""}`}
        data-from={tail.id} data-to={head.id}
        x1={p.x + ux * tail.r} y1={p.y + uy * tail.r}
        x2={q.x - ux * (head.r + 5)} y2={q.y - uy * (head.r + 5)}
        markerEnd="url(#graph-arrow)"
      />
    );
  }

  // light: "here" | "near" | "dim" while the graph points out some scopes, and nothing otherwise.
  function Scope({ state, node, plan, place, scope, lens, held, row, need, chosen, light, describedBy, handlers }) {
    const total = (held.directives || 0) + (held.notes || 0);
    const warm = warmth(row);
    const activity = lens === "activity";
    const parts = underParts(lens, held, row);
    const bare = activity ? !!row && !row.last_accepted_contribution_at : !!held.summary && total === 0;
    const SS = window.SCOPE_SETTINGS;
    const hasAuto = SS && SS.hasAutomationData(state);
    const fleetMode = hasAuto ? SS.fleetModeOf(state) : null;
    const modeInfo = hasAuto ? SS.scopeAutomationOf(scope, state) : null;
    const differs = hasAuto && modeInfo.value !== fleetMode;
    const cmp = hasAuto ? SS.modeCompareTag(modeInfo.value, modeInfo.source, fleetMode) : "";
    const modeText = hasAuto ? `automation mode ${modeInfo.value}${differs ? `, own mode, ${cmp}` : ""}` : "";
    const useModeOutline = hasAuto && !activity;
    let y = node.inside ? node.r + 6 : node.r + 5;
    const line = (step) => { y += step; return y - step * 0.25; };
    return (
      <g
        className={`graph-node${chosen ? " graph-chosen" : ""}${light ? ` graph-${light}` : ""}`}
        transform={`translate(${place.x},${place.y})`}
        data-scope={scope.id}
        data-mode={hasAuto ? modeInfo.value : undefined}
        role="button" tabIndex={0}
        aria-label={`${scope.name}, ${plan.lanes[node.lane].name}${hasAuto ? `, ${modeText}` : ""}: ${parts.join(", ")}${need ? `, ${need} ${need === 1 ? "needs" : "need"} you` : ""}`}
        aria-describedby={describedBy}
        {...handlers}
      >
        {hasAuto && <title>{`${scope.name}: ${modeText}`}</title>}
        <circle className="graph-focus" r={node.r + 5} />
        <circle className="graph-behind" r={node.r} />
        <circle
          className={`graph-circle${bare ? " graph-bare" : ""}${useModeOutline ? ` graph-mode-${modeInfo.value}` : ""}`}
          r={node.r} fill={scope.color} stroke={useModeOutline ? undefined : scope.color}
          fillOpacity={activity ? 0.55 * warm : bare ? 0.04 : 0.2}
          strokeOpacity={activity ? 0.3 + 0.7 * warm : 1}
        />
        {node.inside
          ? <text className="graph-name graph-inside" fontSize={plan.nameSize} y={plan.nameSize * 0.35}>{node.lines[0]}</text>
          : node.lines.map((text, i) => (
            <text key={i} className="graph-name" fontSize={plan.nameSize} y={line(plan.nameStep)}>{text}</text>
          ))}
        {plan.under(parts).map((text, i) => (
          <text key={`u${i}`} className="graph-under" fontSize={plan.subSize} y={line(plan.subStep)}>{text}</text>
        ))}
        {differs && (
          <text className="graph-own-mode" fontSize={plan.subSize} y={line(plan.subStep)}>{`own mode: ${modeInfo.value}`}</text>
        )}
        {need > 0 && (
          <g className="graph-needs" transform={`translate(${node.r * 0.72},${-node.r * 0.72})`} aria-hidden="true">
            <circle r="9" />
            <text y="3.5">{need}</text>
          </g>
        )}
      </g>
    );
  }

  function Dot({ color, opacity }) {
    return (
      <svg className="ds-dot" viewBox="0 0 12 12" aria-hidden="true">
        <circle cx="6" cy="6" r="5.5" fill={color} fillOpacity={opacity} stroke={color} strokeOpacity={opacity && 0.3 + opacity} />
      </svg>
    );
  }

  // Opens on hover, on keyboard focus and on a long press. It holds nothing to click.
  function Preview({ id, scope, held, node, place, width }) {
    const ref = React.useRef(null);
    React.useLayoutEffect(() => {
      const box = ref.current;
      const beside = place.x + node.r + 14;
      const fits = beside + box.offsetWidth <= width - 4;
      const left = fits ? beside : place.x - node.r - 14 - box.offsetWidth;
      const frame = box.parentNode;
      const lowest = frame.scrollTop + frame.clientHeight - box.offsetHeight - 6;
      box.style.left = `${Math.max(4, Math.min(left, width - box.offsetWidth - 4))}px`;
      box.style.top = `${Math.max(frame.scrollTop + 4, Math.min(place.y - 20, lowest))}px`;
    });
    const directives = held.summary ? held.summary.directives : [];
    return (
      <div className="graph-preview" role="tooltip" id={id} ref={ref}>
        <p className="graph-preview-name"><Dot color={scope.color} /> <b>{scope.name}</b></p>
        <p className="ds-muted graph-purpose">{scopeDescriptionText(scope)}</p>
        {held.failed && <p className="ds-tone-bad">What it holds could not be read.</p>}
        {!held.failed && !held.summary && <DS.Loading />}
        {held.summary && <p>{plural(held.directives, "directive")} · {plural(held.notes, "note")}</p>}
        {directives.length > 0 && (
          <ul>
            {directives.slice(0, PREVIEWED).map((d) => (
              <li key={d.id}>{d.subject && <b>{d.subject}: </b>}{d.content}</li>
            ))}
          </ul>
        )}
        {directives.length > PREVIEWED && <p className="ds-muted">and {directives.length - PREVIEWED} more</p>}
        {scope.operator_directives_here > 0 && (
          <p className="ds-muted">{scope.operator_directives_here} set here by you, the operator</p>
        )}
      </div>
    );
  }

  // lights: { here, near } are the scopes to point out (sets of ids), and with `chain` also the arrows
  // between them. null shows every scope alike.
  function Graph({ state, needs, lens, holdings, learned, selectedId, lights, onSelect }) {
    const frame = React.useRef(null);
    const svg = React.useRef(null);
    const press = React.useRef(null); // the scope being held: { id, x, y, moved, timer, previewed }
    const tip = React.useId();
    const [size, setSize] = React.useState(null);
    const [shown, setShown] = React.useState(null); // the scope whose preview is open
    const [dragging, setDragging] = React.useState(false);

    React.useLayoutEffect(() => {
      const el = frame.current;
      // The scopes keep clear of a scrollbar whether or not it is there, so that one coming or going
      // never moves them. The lanes behind them reach the edge (atlas.css).
      const read = () => setSize({ w: (el.offsetWidth || el.clientWidth) - SCROLLBAR, h: el.clientHeight });
      read();
      const watch = new ResizeObserver(read);
      watch.observe(el);
      return () => watch.disconnect();
    }, []);

    const holds = {};
    for (const s of state.scopes) holds[s.id] = (holdings[s.id].directives || 0) + (holdings[s.id].notes || 0);
    // The fleet is polled every few seconds; the plan is made again only when something it uses changed.
    const shape = JSON.stringify([
      state.strata.map((s) => [s.id, s.name]),
      state.scopes.map((s) => [s.id, s.name, s.stratum_id]),
      state.edges,
    ]);
    const plan = React.useMemo(() => size && Object.assign(makePlan({
      strata: state.strata, scopes: state.scopes, edges: state.edges,
      width: size.w, minHeight: size.h, holds, measure,
    }), { shape }), [shape, size && size.w, size && size.h, JSON.stringify(holds)]);
    const { places, drag, settle } = usePlaces(plan, state.options.graph_charge, state.options.graph_link_distance);
    const byId = Object.fromEntries(state.scopes.map((s) => [s.id, s]));

    function preview(id) {
      read(id, { first: true });
      setShown(id);
    }

    function onPointerDown(ev, id) {
      if (ev.button) return;
      const touch = ev.pointerType === "touch";
      const held = { id, x: ev.clientX, y: ev.clientY, touch, moved: false, previewed: false };
      press.current = held;
      if (touch) {
        setShown(null);
        held.timer = setTimeout(() => {
          if (press.current !== held || held.moved) return;
          held.previewed = true;
          preview(id);
        }, HOLD_MS);
      }
      function onMove(move) {
        if (!held.moved && Math.hypot(move.clientX - held.x, move.clientY - held.y) <= 5) return;
        if (held.previewed) return;
        if (!held.moved) { held.moved = true; clearTimeout(held.timer); setShown(null); setDragging(true); }
        const box = svg.current.getBoundingClientRect();
        drag(id, { x: move.clientX - box.left, y: move.clientY - box.top });
      }
      function onEnd() {
        clearTimeout(held.timer);
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onEnd);
        window.removeEventListener("pointercancel", onEnd);
        if (held.moved) { setDragging(false); settle(); }
      }
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onEnd);
      window.addEventListener("pointercancel", onEnd);
    }

    // A press anywhere else closes a preview that a finger opened.
    React.useEffect(() => {
      if (!shown) return undefined;
      const close = () => setShown(null);
      window.addEventListener("pointerdown", close);
      return () => window.removeEventListener("pointerdown", close);
    }, [shown]);

    const handlers = (id) => ({
      onPointerDown: (ev) => onPointerDown(ev, id),
      onPointerEnter: (ev) => { if (ev.pointerType !== "touch" && !dragging) preview(id); },
      onPointerLeave: (ev) => { if (ev.pointerType !== "touch") setShown(null); },
      onFocus: (ev) => { if (ev.currentTarget.matches(":focus-visible")) preview(id); },
      onBlur: () => setShown(null),
      onContextMenu: (ev) => { if (press.current && press.current.touch) ev.preventDefault(); },
      onClick: () => {
        const was = press.current;
        press.current = null;
        if (was && (was.moved || was.previewed)) return; // the end of a drag or a long press
        setShown(null);
        onSelect(id);
      },
      onKeyDown: (ev) => {
        if (ev.key === "Escape") setShown(null);
        if (ev.key !== "Enter" && ev.key !== " ") return;
        ev.preventDefault();
        setShown(null);
        onSelect(id);
      },
    });

    const lit = (edge) => (lights && lights.chain
      ? edge.kind !== "reference" && lights.here.has(edge.from) && lights.here.has(edge.to)
      : [edge.from, edge.to].some((id) => id === shown || id === selectedId));
    const light = (id) => (lights ? (lights.here.has(id) ? "here" : lights.near.has(id) ? "near" : "dim") : null);
    const node = shown && !dragging && plan && plan.nodes.find((n) => n.id === shown);
    const [moreBelow, setMoreBelow] = React.useState(false);
    const checkMore = React.useCallback(() => {
      const el = frame.current;
      if (!el || !plan) { setMoreBelow(false); return; }
      const total = Math.max(plan.height || 0, el.scrollHeight || 0);
      const visible = el.clientHeight || (size && size.h) || 0;
      const scrolled = el.scrollTop || 0;
      setMoreBelow(total - visible > 12 && scrolled < total - visible - 12);
    }, [plan, size]);
    React.useEffect(() => { checkMore(); }, [checkMore]);
    return (
      <div className="graph-frame" ref={frame} onScroll={checkMore}>
        {plan && (
          <svg
            ref={svg} className={plan.compact ? "graph graph-compact" : "graph"}
            width={plan.width} height={plan.height} role="group" aria-label="Memory graph"
          >
            <defs>
              <marker id="graph-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,1L9,5L0,9z" />
              </marker>
            </defs>
            {plan.lanes.map((lane) => (
              <g key={lane.id} className="graph-lane">
                <title>{lane.name}</title>
                <rect y={lane.y} width={plan.width} height={lane.height} />
                <text x="14" y={lane.y + 21} fontSize={plan.laneSize}>{lane.label}</text>
              </g>
            ))}
            {state.edges.map((edge) => (
              <Arrow
                key={`${edge.kind} ${edge.from} ${edge.to}`} edge={edge} plan={plan} places={places}
                lit={lit(edge)}
              />
            ))}
            {plan.nodes.map((n) => places[n.id] && byId[n.id] && (
              <Scope
                key={n.id} state={state} node={n} plan={plan} place={places[n.id]} scope={byId[n.id]} lens={lens}
                held={holdings[n.id]} row={learned && learned[n.id]} need={needs[n.id] || 0}
                chosen={selectedId === n.id} light={light(n.id)}
                describedBy={shown === n.id ? tip : undefined} handlers={handlers(n.id)}
              />
            ))}
          </svg>
        )}
        {node && places[shown] && byId[shown] && (
          <Preview
            id={tip} scope={byId[shown]} held={holdings[shown]} node={node} place={places[shown]} width={plan.width}
          />
        )}
        {moreBelow && (
          <div className="graph-more">
            <button
              type="button"
              className="ds-btn"
              onClick={() => {
                if (frame.current && frame.current.scrollBy) {
                  frame.current.scrollBy({ top: Math.max(240, frame.current.clientHeight * 0.7), behavior: "smooth" });
                }
              }}
            >
              More scopes below. Scroll to see all {plural(state.strata.length, "layer")}
            </button>
          </div>
        )}
      </div>
    );
  }

  // What the drawing means. Each lens has its own first sentence, and so has what is pointed out.
  function ModeSwatch({ mode }) {
    return (
      <svg className="graph-mode-swatch" viewBox="-13 -13 26 26" aria-hidden="true">
        <circle r="10" fill="none" className={`graph-mode-${mode}`} />
      </svg>
    );
  }

  function Key({ lens, bound, found, hasAuto }) {
    return (
      <div className="graph-key">
        {bound && <p>Lit: the scopes this directive binds.</p>}
        {!bound && found && (
          <p>Filled: something about “{found.query}” is in this scope. Outlined: bound by a directive that matches.</p>
        )}
        {lens === "activity" ? (
          <p>
            Stronger colour: learned more recently.{" "}
            {[[0, "today"], [7, "a week ago"], [30, "a month ago"]].map(([days, label]) => {
              const at = new Date(Date.now() - days * DAY_MS).toISOString();
              return (
                <span className="graph-key-item" key={label}>
                  <Dot color="currentColor" opacity={warmth({ last_accepted_contribution_at: at })} /> {label}
                </span>
              );
            })}
            Dashed: never learned.
          </p>
        ) : (
          <React.Fragment>
            {hasAuto && (
              <p className="graph-mode-legend">
                {window.SCOPE_SETTINGS.AUTOMATION_MODES.map((m) => (
                  <span className="graph-key-item" key={m.id}>
                    <ModeSwatch mode={m.id} /> {m.label}
                  </span>
                ))}
                <span>Outline: automation mode.</span>
              </p>
            )}
            <p>Bigger circle: holds more. Dashed: holds nothing yet.</p>
          </React.Fragment>
        )}
        <p>
          Arrow: directives flow down. Dotted arrow: a publication and who reads it. Drag to rearrange,
          click to open.
        </p>
      </div>
    );
  }

  // ── The list ───────────────────────────────────────────────────────
  function ScopeList({ state, needs = {}, holdings, learned, learnedLoading, onSelect }) {
    const lane = Object.fromEntries(state.strata.map((s) => [s.id, s.name]));
    const count = (id, what) => {
      const held = holdings[id];
      return held.summary ? held[what] : held.failed ? "could not be read" : "…";
    };
    const SS = window.SCOPE_SETTINGS;
    const hasAuto = SS && SS.hasAutomationData(state);
    const fleetMode = hasAuto ? SS.fleetModeOf(state) : null;
    const columns = [
      {
        key: "name", label: "Scope", render: (row) => (
          <span className={`graph-depth graph-depth-${Math.min(row.depth, 6)}`}><Dot color={row.color} /> {row.name}</span>
        ),
      },
      { key: "layer", label: "Layer" },
      ...(hasAuto ? [
        {
          key: "automation_mode", label: "Automation mode", render: (row) => (
            <React.Fragment>
              {row.automation_mode}
              {row.automation_compare && (
                <React.Fragment> <span className="scope-setting-tag">{row.automation_compare}</span></React.Fragment>
              )}
            </React.Fragment>
          ),
        },
        { key: "automation_from", label: "From" },
      ] : []),
      { key: "directives", label: "Directives" },
      { key: "notes", label: "Notes" },
      { key: "learned", label: "Last learned" },
      { key: "needs", label: "Needs you" },
    ];
    const rows = tree(state.scopes, state.edges).map(({ scope, depth }) => {
      const auto = hasAuto ? SS.scopeAutomationOf(scope, state) : null;
      const differs = hasAuto && auto.value !== fleetMode;
      return {
        id: scope.id, name: scope.name, color: scope.color, depth,
        layer: lane[scope.stratum_id],
        ...(hasAuto ? {
          automation_mode: auto.value,
          automation_compare: differs ? SS.modeCompareTag(auto.value, auto.source, fleetMode) : "",
          automation_from: SS.automationSourceLabel(auto.source),
        } : {}),
        directives: count(scope.id, "directives"),
        notes: count(scope.id, "notes"),
        learned: learnedText(learned && learned[scope.id], learnedLoading),
        needs: needs[scope.id] ? formatNumber(needs[scope.id]) : "",
      };
    });
    return <DS.Table columns={columns} rows={rows} onRow={(row) => onSelect(row.id)} />;
  }

  // ── The page ───────────────────────────────────────────────────────
  function Choice({ label, items, active, onPick }) {
    return (
      <span className="graph-choice" role="group" aria-label={label}>
        {items.map((item) => (
          <button key={item.id} type="button" aria-pressed={item.id === active} onClick={() => onPick(item.id)}>
            {item.label}
          </button>
        ))}
      </span>
    );
  }

  function Slider({ label, value, min, max, step, onChange }) {
    return (
      <label>
        {label}
        <input type="range" min={min} max={max} step={step} value={value} onChange={(ev) => onChange(Number(ev.target.value))} />
      </label>
    );
  }

  // Everything picked here (view, lens, open scope) lives as long as the page is shown, so a link that
  // leads here always starts from the plain graph, or from the scope the link names (`start`),
  // at the part it names (`startPart`, as `part` below).
  // query: what is typed in the top bar's search box. needs: how many entries wait for you, by scope.
  function GraphPage({ state, needs = {}, start, startPart, query, onQuery, onOption, onScopeChange, onAddScope, onEditFleet, onFlash, onRefreshFleet, onHistory, countRead = true }) {
    const [view, setView] = React.useState("graph");
    const [lens, setLens] = React.useState("knowledge");
    const [layout, setLayout] = React.useState(false);
    const [opened, setOpened] = React.useState(start ? { id: start, part: startPart, turn: 0 } : null); // { id, part, turn }
    const [bound, setBound] = React.useState(null); // the scopes the open directive binds
    const side = React.useRef(null);
    const card = React.useRef(null);
    const { byId: learned, error } = useLearned(countRead);
    const holdings = useHoldings(state.scopes, learned, countRead);
    const found = useSearch(state, query);
    const selectedId = opened && opened.id;
    const selected = state.scopes.find((s) => s.id === selectedId);

    // Keep open scope in sync when browser Back/Forward updates the hash while staying on Graph.
    const startPartKey = startPart ? `${startPart.tab || ""}|${startPart.entry || ""}` : "";
    React.useEffect(() => {
      setOpened((was) => {
        const wasId = was ? was.id : null;
        const wasKey = was && was.part ? `${was.part.tab || ""}|${was.part.entry || ""}` : "";
        if (wasId === (start || null) && wasKey === startPartKey) return was;
        return start ? { id: start, part: startPart, turn: was ? was.turn + 1 : 0 } : null;
      });
    }, [start, startPartKey]);

    // part: what of the scope to show first; ScopePanel says which there are. Each opening is a new
    // one, so nothing picked in the last one is carried to it.
    function openScope(id, part) {
      setOpened((was) => ({ id, part, turn: was ? was.turn + 1 : 0 }));
      if (onScopeChange) onScopeChange(id, part);
    }
    function choose(id) {
      if (id !== selectedId) openScope(id);
    }
    function closeScope() {
      const node = card.current && [...card.current.querySelectorAll("[data-scope]")].find((el) => el.getAttribute("data-scope") === selectedId);
      setOpened(null);
      if (onScopeChange) onScopeChange(null, undefined);
      if (node) node.focus({ preventScroll: true });
    }

    // Something new to look for replaces the open scope.
    const looked = React.useRef(query);
    React.useEffect(() => {
      if (looked.current !== query && query) setOpened(null);
      looked.current = query;
    }, [query]);

    // On a narrow window the panel opens under the graph, so bring it into view.
    React.useEffect(() => {
      if (selected && side.current) side.current.scrollIntoView({ block: "nearest" });
    }, [selected && selected.id]);

    if (state.scopes.length === 0) {
      return (
        <DS.EmptyState
          title="No scopes yet"
          text="Add scopes to fleet.yaml, by hand or with Edit fleet on the Fleet page. They appear here within a few seconds."
        />
      );
    }
    const allRead = state.scopes.every((s) => holdings[s.id] && holdings[s.id].summary);
    const emptyProject = allRead && state.scopes.every((s) => holdings[s.id].directives === 0 && holdings[s.id].notes === 0);
    const lights = bound ? { here: new Set(bound), near: new Set(), chain: true } : searchLights(found);
    const open = !!selected || !!found;
    const hasAuto = window.SCOPE_SETTINGS && window.SCOPE_SETTINGS.hasAutomationData(state);
    return (
      <React.Fragment>
        {error && !state.error && (
          <DS.MessageBar title="Could not read when each scope last learned.">{error}</DS.MessageBar>
        )}
        <div className={open ? "graph-page graph-page-open" : "graph-page"}>
          <section className="graph-card" aria-label="Memory graph" ref={card}>
            <div className="graph-bar">
              <Choice label="View" active={view} onPick={setView} items={[{ id: "graph", label: "Graph" }, { id: "list", label: "List" }]} />
              {view === "graph" && <Choice label="Lens" active={lens} onPick={setLens} items={LENSES} />}
              {view === "graph" && (
                <button type="button" className="ds-btn" aria-expanded={layout} onClick={() => setLayout(!layout)}>Layout</button>
              )}
              {onAddScope && (
                <button type="button" className="ds-btn" onClick={onAddScope}>Add a scope</button>
              )}
              {open && (
                <button type="button" className="ds-btn" onClick={() => { setOpened(null); onQuery(""); if (onScopeChange) onScopeChange(null, undefined); }}>Clear</button>
              )}
              <span className="graph-counts">
                {plural(state.strata.length, "layer")} · {plural(state.scopes.length, "scope")} · {plural(state.edges.length, "connection")}
              </span>
            </div>
            {hasAuto && (
              <div className="graph-automation-bar" data-testid="fleet-automation-bar">
                Fleet automation mode: <window.SCOPE_SETTINGS.FleetAutomationLine state={state} onScope={choose} />.
              </div>
            )}
            {view === "graph" && layout && (
              <div className="graph-layout">
                <Slider label="Repulsion" value={state.options.graph_charge} min={300} max={1800} step={50} onChange={(v) => onOption("graph_charge", v)} />
                <Slider label="Edge length" value={state.options.graph_link_distance} min={60} max={240} step={5} onChange={(v) => onOption("graph_link_distance", v)} />
              </div>
            )}
            {emptyProject && (
              <p className="graph-intro">
                This map shows each scope in your fleet and how memory flows between them. No scope holds any memory yet. Start an agent session in this project to read and write memory, or add more scopes on the Fleet page.
              </p>
            )}
            {view === "graph" ? (
              <React.Fragment>
                <Graph state={state} needs={needs} lens={lens} holdings={holdings} learned={learned} selectedId={selectedId} lights={lights} onSelect={choose} />
                <Key lens={lens} bound={bound} found={found} hasAuto={hasAuto} />
              </React.Fragment>
            ) : <ScopeList state={state} needs={needs} holdings={holdings} learned={learned} learnedLoading={learned === null && !error} onSelect={choose} />}
          </section>
          {selected ? (
            <div className="graph-side" ref={side}>
              <ScopePanel
                key={`${selected.id} ${opened.turn}`}
                state={state} scope={selected} held={holdings[selected.id]} start={opened.part}
                version={learned && learned[selected.id] ? learned[selected.id].summary_version : undefined}
                onScope={openScope} onClose={closeScope} onBound={setBound}
                onEditFleet={onEditFleet} onFlash={onFlash} onRefreshFleet={onRefreshFleet} onHistory={onHistory} onChanged={(id) => read(id, { first: true, again: true })}
              />
            </div>
          ) : found && (
            <div className="graph-side graph-side-found">
              <SearchResults state={state} found={found} onOpen={openScope} onClose={() => onQuery("")} />
            </div>
          )}
        </div>
      </React.Fragment>
    );
  }

  window.GraphPage = GraphPage;
})();

