// ─────────────────────────────────────────────────────────────────────
// Strata · where the graph's lanes, circles and labels go. Numbers in, numbers out: no DOM, no React,
// no network, so a test can run it. graph.jsx draws what this file decides.
//
//   plan     = makePlan({ strata, scopes, edges, width, minHeight, holds, measure })
//   places   = arrange(plan, places or null, { charge, length, forces })   → { id: { x, y } }
//   places   = dragTo(plan, places, id, point)
//
// The promise the graph makes: at rest, no circle or label touches another or leaves the drawing.
// Every label is cut to a fixed width (cutNames), so each scope has a box of known size; arrange()
// pushes boxes apart, and where they can't be pushed apart it puts that lane on a grid that fits.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const COMPACT_ABOVE = 14; // more scopes than this: small circles, every name under its circle
  const NARROW_BELOW = 560; // a phone
  const GUTTER = 104; // for the lanes' names; a name too long for it gets a strip above its lane instead
  const STRIP = 30;
  const EDGE = 4; // the least space between a box and the side of the drawing
  const GAP = 14; // the least space between two boxes
  const SUB_LINES = 2;

  // ── Words into lines ───────────────────────────────────────────────
  // `fits(text)` says whether a text fits on one line.

  // The lines of `text`, or null when it needs more than `most`. A word too long for a line is split.
  function wrap(text, fits, most) {
    const lines = [];
    let line = "";
    for (let word of text.split(/\s+/).filter(Boolean)) {
      if (line && fits(`${line} ${word}`)) { line += ` ${word}`; continue; }
      if (line) lines.push(line);
      while (!fits(word)) {
        let n = word.length - 1;
        while (n > 1 && !fits(word.slice(0, n))) n -= 1;
        lines.push(word.slice(0, n));
        word = word.slice(n);
        if (lines.length > most || !word) return null;
      }
      line = word;
    }
    if (line) lines.push(line);
    return lines.length <= most ? lines : null;
  }

  // Every way to shorten a name to "start…end", the ones that hide least first: whole words, then,
  // where no such cut will do, letters.
  function* cuts(name) {
    const at = [0];
    for (const space of name.matchAll(/\s+/g)) at.push(space.index + space[0].length);
    const byWord = [];
    at.forEach((i) => at.forEach((j) => { if (j > i) byWord.push([name.slice(0, i).trimEnd(), name.slice(j)]); }));
    yield* byWord.sort((a, b) => (b[0] + b[1]).length - (a[0] + a[1]).length || b[0].length - a[0].length);
    for (let keep = name.length - 1; keep > 1; keep -= 1) {
      const middle = Math.ceil(keep / 2);
      for (let off = 0; off <= middle; off += 1) {
        for (const head of off ? [middle - off, middle + off] : [middle]) {
          if (head >= 0 && head <= keep) yield [name.slice(0, head), name.slice(name.length - keep + head)];
        }
      }
    }
  }

  // The lines to show for each name. A name that fits is shown whole. A longer one loses its middle:
  // the least that makes it fit and still leaves only one name it could stand for. Where there is no
  // room for that, it is at least not cut to the same text as another.
  function cutNames(names, fits, most) {
    const couldBe = (name, [head, tail]) =>
      name.length >= head.length + tail.length && name.startsWith(head) && name.endsWith(tail);
    const taken = new Map(); // text → the name that has it
    return names.map((name) => {
      const whole = wrap(name, fits, most);
      if (whole) return whole;
      const others = [...new Set(names)].filter((other) => other !== name);
      let second = null, last = null;
      for (const cut of cuts(name)) {
        const lines = wrap(`${cut[0]}…${cut[0] && /\s/.test(name[cut[0].length]) ? " " : ""}${cut[1]}`, fits, most);
        if (!lines) continue;
        if (!others.some((other) => couldBe(other, cut))) return lines;
        last = last || lines;
        if (!second && (taken.get(lines.join(" ")) || name) === name) second = lines;
      }
      const lines = second || last || ["…"];
      taken.set(lines.join(" "), name);
      return lines;
    });
  }

  // ── The plan: sizes that don't depend on where a scope sits ────────

  // Scopes in reading order with their depth: each parent, then what is under it.
  function tree(scopes, edges) {
    const parent = new Map();
    for (const e of edges) if (e.kind !== "reference" && !parent.has(e.from)) parent.set(e.from, e.to);
    const known = new Set(scopes.map((s) => s.id));
    const below = new Map(), done = new Set(), out = [];
    for (const s of scopes) {
      const up = known.has(parent.get(s.id)) ? parent.get(s.id) : null;
      if (!below.has(up)) below.set(up, []);
      below.get(up).push(s);
    }
    function walk(s, depth) {
      if (done.has(s.id)) return;
      done.add(s.id);
      out.push({ scope: s, depth });
      for (const child of below.get(s.id) || []) walk(child, depth + 1);
    }
    for (const s of below.get(null) || []) walk(s, 0);
    for (const s of scopes) walk(s, 0); // a loop has no top; show its scopes all the same
    return out;
  }

  // holds: { id: how many directives and notes the scope holds }. measure(text, size, weight) → px.
  function makePlan({ strata, scopes, edges, width, minHeight = 0, holds = {}, measure }) {
    const compact = scopes.length > COMPACT_ABOVE;
    const narrow = width < NARROW_BELOW;
    const W = Math.max(300, Math.floor(width));
    const laneSize = 13;
    const laneWidth = (s) => measure(s.name, laneSize, 600);
    const strip = narrow || strata.some((s) => laneWidth(s) > GUTTER - 22);
    const left = strip ? EDGE : GUTTER;
    const small = compact || narrow;
    const labelWidth = small ? 104 : 150;
    const nameSize = small ? 12 : 13.5, nameStep = small ? 15 : 17;
    const subSize = small ? 11 : 12.5, subStep = small ? 13 : 16;
    const fitsName = (t) => measure(t, nameSize, 600) <= labelWidth;
    const fitsSub = (t) => measure(t, subSize, 400) <= labelWidth;

    const laneOf = new Map(strata.map((s, i) => [s.id, i]));
    const ordered = tree(scopes, edges).map((row) => row.scope);
    ordered.sort((a, b) => (laneOf.get(a.stratum_id) || 0) - (laneOf.get(b.stratum_id) || 0));
    const labels = cutNames(ordered.map((s) => s.name), fitsName, small ? 3 : 2);

    const nodes = ordered.map((s, i) => {
      const n = holds[s.id] || 0;
      const r = compact ? 15 + Math.min(9, n) : narrow ? 27 + Math.min(9, n * 0.6) : 36 + Math.min(16, n * 1.1);
      const inside = !compact && labels[i].length === 1 && labels[i][0] === s.name
        && measure(s.name, nameSize, 600) <= r * 1.75;
      const under = (inside ? 0 : labels[i].length * nameStep) + SUB_LINES * subStep;
      return {
        id: s.id, lane: laneOf.get(s.stratum_id) || 0, r, inside, lines: labels[i],
        half: Math.max(r + 3, labelWidth / 2), above: r + 3, below: r + 6 + under,
      };
    });

    const cellWidth = Math.max(labelWidth, ...nodes.map((n) => n.half * 2)) + GAP;
    const perRow = Math.max(1, Math.floor((W - left - EDGE) / cellWidth));
    const top = strip ? STRIP : 12;
    const laneNames = cutNames(strata.map((s) => s.name), (t) => measure(t, laneSize, 600) <= W - 2 * GAP, 1);
    const lanes = strata.map((s, i) => {
      const here = nodes.filter((n) => n.lane === i);
      const rows = Math.max(1, Math.ceil(here.length / perRow));
      const above = Math.max(0, ...here.map((n) => n.above)), below = Math.max(0, ...here.map((n) => n.below));
      const height = Math.max(small ? 90 : 120, top + rows * (above + below + GAP) + EDGE);
      return { id: s.id, name: s.name, label: laneNames[i][0], y: 0, height, top, rows, above };
    });
    // Height that is left over is shared out, so the drawing fills its frame.
    const spare = Math.max(0, minHeight - lanes.reduce((sum, lane) => sum + lane.height, 0)) / lanes.length;
    let y = 0;
    for (const lane of lanes) {
      lane.height += spare;
      lane.y = y;
      y += lane.height;
    }
    return {
      width: W, height: y, left, compact, narrow, perRow, lanes, nodes, edges,
      nameSize, nameStep, subSize, subStep, laneSize,
      // The small text under a circle: its parts on one line, or one under the other.
      under: (parts) => {
        if (fitsSub(parts.join(" · "))) return [parts.join(" · ")];
        return parts.length === 1
          ? cutNames(parts, fitsSub, SUB_LINES)[0]
          : parts.slice(0, SUB_LINES).map((t) => cutNames([t], fitsSub, 1)[0][0]);
      },
    };
  }

  // ── Placing ────────────────────────────────────────────────────────

  function keepInside(plan, n, p) {
    const lane = plan.lanes[n.lane];
    p.x = Math.min(plan.width - EDGE - n.half, Math.max(plan.left + n.half, p.x));
    p.y = Math.min(lane.y + lane.height - EDGE - n.below, Math.max(lane.y + lane.top + n.above, p.y));
    return p;
  }

  // How far two boxes reach into each other, sideways and up or down; null when they don't touch.
  function overlap(a, p, b, q) {
    const x = a.half + b.half - Math.abs(p.x - q.x);
    const y = p.y <= q.y ? p.y + a.below - (q.y - b.above) : q.y + b.below - (p.y - a.above);
    return x > 0.01 && y > 0.01 ? { x, y } : null;
  }

  function inLane(plan, i) {
    return plan.nodes.filter((n) => n.lane === i);
  }

  function anyOverlap(nodes, places) {
    return nodes.some((a, i) => nodes.slice(i + 1).some((b) => overlap(a, places[a.id], b, places[b.id])));
  }

  // Every scope of a lane in its own cell, in the order given. The lane's height was made for this.
  function onGrid(plan, nodes, places) {
    nodes.forEach((n, i) => {
      const lane = plan.lanes[n.lane];
      const row = Math.floor(i / plan.perRow);
      const inRow = Math.min(plan.perRow, nodes.length - row * plan.perRow);
      const rowHeight = (lane.height - lane.top - EDGE) / lane.rows;
      const spare = rowHeight - (lane.above + Math.max(...nodes.map((m) => m.below)));
      places[n.id] = keepInside(plan, n, {
        x: plan.left + ((plan.width - EDGE - plan.left) * ((i % plan.perRow) + 0.5)) / inRow,
        y: lane.y + lane.top + row * rowHeight + spare / 2 + lane.above,
      });
    });
  }

  // Pushes the boxes of a lane apart, the held one excepted. True when none touch any more.
  function pushApart(plan, nodes, places, held, rounds) {
    for (let k = 0; k < rounds; k += 1) {
      let touched = false;
      for (let i = 0; i < nodes.length; i += 1) {
        for (let j = i + 1; j < nodes.length; j += 1) {
          const a = nodes[i], b = nodes[j], p = places[a.id], q = places[b.id];
          const o = overlap(a, p, b, q);
          if (!o) continue;
          touched = true;
          const axis = o.x <= o.y ? "x" : "y";
          const way = p[axis] < q[axis] || (p[axis] === q[axis] && i < j) ? 1 : -1;
          const push = o[axis] + 0.5;
          if (a.id !== held) p[axis] -= way * push * (b.id === held ? 1 : 0.5);
          if (b.id !== held) q[axis] += way * push * (a.id === held ? 1 : 0.5);
          keepInside(plan, a, p);
          keepInside(plan, b, q);
        }
      }
      if (!touched) return true;
    }
    return !anyOverlap(nodes, places);
  }

  // The two forces a person can set. Repulsion: how far apart the scopes of a lane want to be. Edge
  // length: how far a connected pair may be before it is pulled together.
  function applyForces(plan, places, { charge, length }) {
    const byId = new Map(plan.nodes.map((n) => [n.id, n]));
    const pairs = plan.edges.filter((e) => byId.has(e.from) && byId.has(e.to));
    const steps = 120;
    for (let k = 0; k < steps; k += 1) {
      const heat = 1 - k / steps;
      const move = new Map(plan.nodes.map((n) => [n.id, 0]));
      plan.nodes.forEach((a, i) => plan.nodes.slice(i + 1).forEach((b) => {
        if (a.lane !== b.lane) return;
        const p = places[a.id], q = places[b.id];
        const reach = (a.half + b.half) * (0.9 + charge / 1500);
        const d = Math.hypot(p.x - q.x, p.y - q.y);
        if (d >= reach) return;
        const push = (reach - d) * 0.12 * (p.x <= q.x ? -1 : 1);
        move.set(a.id, move.get(a.id) + push);
        move.set(b.id, move.get(b.id) - push);
      }));
      for (const e of pairs) {
        const p = places[e.from], q = places[e.to];
        const far = Math.abs(p.x - q.x) - length;
        if (far <= 0) continue;
        const pull = far * (e.kind === "reference" ? 0.02 : 0.05) * (p.x <= q.x ? 1 : -1);
        move.set(e.from, move.get(e.from) + pull);
        move.set(e.to, move.get(e.to) - pull * 0.5);
      }
      for (const n of plan.nodes) {
        places[n.id].x += move.get(n.id) * heat;
        keepInside(plan, n, places[n.id]);
      }
    }
  }

  // Places at rest. Scopes that already have a place keep it as far as they can; a new one starts under
  // or over a scope it is connected to. With no places yet, every lane starts on its grid.
  function arrange(plan, before, { charge = 800, length = 120, forces = true } = {}) {
    const places = {};
    for (const n of plan.nodes) if (before && before[n.id]) places[n.id] = { ...before[n.id] };
    const fresh = Object.keys(places).length === 0;
    plan.lanes.forEach((lane, i) => {
      const nodes = inLane(plan, i);
      if (fresh) { onGrid(plan, nodes, places); return; }
      for (const n of nodes) {
        if (places[n.id]) continue;
        const near = plan.edges.find((e) => (e.from === n.id && places[e.to]) || (e.to === n.id && places[e.from]));
        const at = near && places[near.from === n.id ? near.to : near.from];
        places[n.id] = { x: at ? at.x : (plan.left + plan.width) / 2, y: lane.y + lane.height / 2 };
      }
      for (const n of nodes) keepInside(plan, n, places[n.id]);
    });
    if (forces) applyForces(plan, places, { charge, length });
    plan.lanes.forEach((_, i) => {
      const nodes = inLane(plan, i);
      if (pushApart(plan, nodes, places, null, 200)) return;
      const rowOf = (n) => Math.round((places[n.id].y - plan.lanes[i].y) / (n.above + n.below));
      onGrid(plan, nodes.slice().sort((a, b) => rowOf(a) - rowOf(b) || places[a.id].x - places[b.id].x), places);
    });
    return places;
  }

  // While a scope is held: it follows the pointer inside its own lane, and the others make room.
  function dragTo(plan, places, id, point) {
    const node = plan.nodes.find((n) => n.id === id);
    if (!node) return places;
    const next = Object.fromEntries(Object.entries(places).map(([k, p]) => [k, { ...p }]));
    next[id] = keepInside(plan, node, { x: point.x, y: point.y });
    pushApart(plan, inLane(plan, node.lane), next, id, 12);
    return next;
  }

  // The same places in a drawing of another size. A scope that changed lane has no place any more.
  function carry(from, places, to) {
    const lane = new Map(from.nodes.map((n) => [n.id, from.lanes[n.lane]]));
    const out = {};
    for (const n of to.nodes) {
      const was = lane.get(n.id), now = to.lanes[n.lane], p = places[n.id];
      if (!was || !p || was.id !== now.id) continue;
      out[n.id] = {
        x: to.left + ((p.x - from.left) / (from.width - from.left)) * (to.width - to.left),
        y: now.y + ((p.y - was.y) / was.height) * now.height,
      };
    }
    return out;
  }

  window.STRATA_GRAPH = { cutNames, tree, makePlan, arrange, dragTo, carry };
})();
