// ─────────────────────────────────────────────────────────────────────
// Strata · Fleet forms: add, move, connect and remove scopes, and change what one is.
// A change is checked (POST /fleet/dry-run, which writes nothing) before it can be applied.
// ─────────────────────────────────────────────────────────────────────

const NEW_LAYER = "\u0000new"; // no layer id can be this
const ANY = "any";

async function fleetCall(path, body) {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}${path}`, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const answer = await res.json().catch(() => ({}));
  if (res.ok) return answer;
  const detail = answer.detail;
  throw new Error((detail && detail.detail) || detail || `HTTP ${res.status}`);
}

const chips = (rows) => rows.map((r) => ({ id: r.id, label: r.name }));
const value = (text) => text.trim() || null;

// What each level does, as REFERENCE.md says it.
const LEVELS = [
  ["auto", "Auto", "Nothing is held."],
  ["supervised", "Supervised", "A retire or a supersede is held for you; an addition still applies."],
  ["manual", "Manual", "Every directive change is held for you."],
];

const parentOf = (fleet, id) => {
  const edge = fleet.edges.find((e) => e.kind === "chain" && e.from_scope_id === id);
  return edge ? fleet.scopes.find((s) => s.id === edge.to_scope_id) : null;
};

// The fields of each form and the change they make. `scope` is null for the fleet-wide ones.
function formFor(kind, scope, fleet, skills) {
  const { scopes, strata, edges } = fleet;
  const others = scope ? scopes.filter((s) => s.id !== scope.id) : scopes;
  const reads = scope ? edges.filter((e) => e.kind === "reference" && e.from_scope_id === scope.id).map((e) => e.to_scope_id) : [];
  const id = scope && scope.id;
  switch (kind) {
    case "add":
      return {
        title: "Add a scope",
        start: { id: "", name: "", stratum_id: "", parent_id: "", description: "" },
        fields: [
          { key: "id", label: "ID" }, { key: "name", label: "Name" },
          { key: "stratum_id", label: "Layer", pick: chips(strata) },
          { key: "parent_id", label: "Sits below", pick: [{ id: "", label: "Nothing" }, ...chips(scopes)] },
          { key: "description", label: "What its memory is for" },
        ],
        build: (v) => ["add_scope", {
          id: v.id.trim(), name: v.name.trim(), stratum_id: v.stratum_id,
          ...(v.parent_id && { parent_id: v.parent_id }),
          ...(value(v.description) && { description: value(v.description) }),
        }],
      };
    case "rename":
      return {
        title: `Rename ${scope.name}`, start: { name: scope.name },
        fields: [{ key: "name", label: "Name" }],
        build: (v) => ["rename", { scope_id: id, name: v.name.trim() }],
      };
    case "describe":
      return {
        title: `What ${scope.name} is for`, start: { description: scope.description || "" },
        fields: [{ key: "description", label: "Description" }],
        build: (v) => ["describe", { scope_id: id, description: value(v.description) }],
      };
    case "move": {
      const ordinal = (x) => (strata.find((l) => l.id === x.stratum_id) || {}).ordinal;
      const parent = parentOf(fleet, id);
      const above = others.filter((s) => ordinal(scope) - ordinal(s) === 1);
      const offered = above.filter((s) => !parent || s.id !== parent.id);
      const why = above.length === 0 ? " It is in the top layer, or the layer above has no scope; change its layer first."
        : offered.length === 0 ? " No other scope is in the layer above." : "";
      return {
        title: `Move ${scope.name}`, start: { new_parent_id: "" },
        note: `${parent ? `Now below ${parent.name}.` : "Now below nothing."}${why}`,
        fields: offered.length ? [{ key: "new_parent_id", label: "Sits below", pick: chips(offered) }] : [],
        stuck: offered.length === 0,
        build: (v) => ["reparent", { scope_id: id, new_parent_id: v.new_parent_id }],
      };
    }
    case "connect":
      return {
        title: `${scope.name} reads another scope`, start: { to: "" },
        fields: [{ key: "to", label: "Reads what it publishes", pick: chips(others.filter((s) => !reads.includes(s.id))) }],
        build: (v) => ["add_edge", { from: id, to: v.to }],
      };
    case "disconnect":
      return {
        title: `${scope.name} stops reading a scope`, start: { to: "" },
        fields: [{ key: "to", label: "No longer reads", pick: chips(others.filter((s) => reads.includes(s.id))) }],
        build: (v) => ["remove_edge", { from: id, to: v.to }],
      };
    case "skills": {
      const names = skills.map((s) => s.name);
      return {
        title: `Skills of ${scope.name}`,
        start: {
          any: scope.permitted_skills ? "" : ANY,
          permitted_skills: scope.permitted_skills || [],
          default_skill: scope.default_skill || "",
          other: "",
        },
        fields: [
          { key: "any", label: "Allowed", pick: [{ id: ANY, label: "Any skill" }, { id: "", label: "Only these" }] },
          { key: "permitted_skills", label: "Skills", many: names.map((n) => ({ id: n, label: n })) },
          { key: "other", label: "Another name to allow" },
          { key: "default_skill", label: "Starts with" },
        ],
        // picking a skill means only the picked ones are allowed
        onChange: (v, key) => (key === "permitted_skills" ? { ...v, any: "" } : v),
        build: (v) => ["set_skills", {
          scope_id: id,
          permitted_skills: v.any === ANY ? null : [...v.permitted_skills, ...(value(v.other) ? [value(v.other)] : [])],
          default_skill: value(v.default_skill),
        }],
      };
    }
    case "layer":
      return {
        title: `Layer of ${scope.name}`,
        start: { stratum_id: "", new_id: "", stratum_name: "", stratum_ordinal: "" },
        fields: [
          { key: "stratum_id", label: "Layer", pick: [...chips(strata.filter((s) => s.id !== scope.stratum_id)), { id: NEW_LAYER, label: "A new layer" }] },
          { key: "new_id", label: "New layer's ID", when: (v) => v.stratum_id === NEW_LAYER },
          { key: "stratum_name", label: "Its name", when: (v) => v.stratum_id === NEW_LAYER },
          { key: "stratum_ordinal", label: "Its place (0 is the top)", type: "number", when: (v) => v.stratum_id === NEW_LAYER },
        ],
        build: (v) => ["set_layer", v.stratum_id === NEW_LAYER
          ? {
            scope_id: id, stratum_id: v.new_id.trim(), stratum_name: v.stratum_name.trim(),
            stratum_ordinal: v.stratum_ordinal === "" ? null : Number(v.stratum_ordinal),
          }
          : { scope_id: id, stratum_id: v.stratum_id }],
      };
    case "budget": {
      const now = scope.effective_settings.summary_max_words;
      return {
        title: `Word budget of ${scope.name}`,
        note: `Now ${now.value} words, from the ${now.source}. Left empty, the scope has no value of its own.`,
        start: { value: now.source === "scope" ? String(now.value) : "" },
        fields: [{ key: "value", label: "Words", type: "number" }],
        build: (v) => ["set_setting", {
          scope_id: id, key: "summary_max_words", value: v.value === "" ? null : Number(v.value),
        }],
      };
    }
    case "automation":
      return {
        title: "Who decides directive changes", start: { level: fleet.automation || "auto" },
        fields: [{ key: "level", label: "For the whole fleet", pick: LEVELS.map(([id, label]) => ({ id, label })) }],
        lines: LEVELS.map(([, label, says]) => `${label}: ${says}`),
        build: (v) => ["set_automation", { level: v.level }],
      };
    default:
      return {
        title: `Remove ${scope.name}`, start: {}, fields: [],
        note: "Checking says whether it can be removed, and why not.",
        build: () => ["remove_scope", { scope_id: id }],
      };
  }
}

function FleetField({ field, values, onSet }) {
  const current = values[field.key];
  const body = field.pick ? (
    <DS.FilterChips label={field.label} items={field.pick} active={current} onPick={(x) => onSet(field.key, x)} />
  ) : field.many ? (
    <div className="ds-chips" role="group" aria-label={field.label}>
      {field.many.map((c) => (
        <button
          key={c.id} type="button" aria-pressed={current.includes(c.id)}
          onClick={() => onSet(field.key, current.includes(c.id) ? current.filter((x) => x !== c.id) : [...current, c.id])}
        >
          {c.label}
        </button>
      ))}
    </div>
  ) : (
    <input type={field.type || "text"} value={current} aria-label={field.label} onChange={(ev) => onSet(field.key, ev.target.value)} />
  );
  return (
    <div className="ds-field" data-field={field.key}>
      <span>{field.label}</span>
      {body}
    </div>
  );
}

function FleetForm({ form, onDone, onClose }) {
  const ref = React.useRef(null);
  const [values, setValues] = React.useState(form.start);
  const [checked, setChecked] = React.useState(null); // the dry run's answer for these values
  const [busy, setBusy] = React.useState(false);
  const [failure, setFailure] = React.useState(null);
  React.useEffect(() => {
    if (ref.current && !ref.current.open && ref.current.showModal) ref.current.showModal();
  }, []);
  const ready = checked !== null && checked.refused === null;

  function set(key, next) {
    setValues((v) => {
      const changed = { ...v, [key]: next };
      return form.onChange ? form.onChange(changed, key) : changed;
    });
    setChecked(null);
    setFailure(null);
  }

  async function submit(ev) {
    ev.preventDefault();
    if (busy) return;
    setBusy(true);
    setFailure(null);
    const [change_type, payload] = form.build(values);
    try {
      if (!ready) setChecked(await fleetCall("/fleet/dry-run", { change_type, payload }));
      else onDone(await fleetCall("/fleet/apply", { change_type, payload }));
    } catch (err) {
      setFailure(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog ref={ref} className="ds-dialog" onClose={onClose}>
      <form onSubmit={submit}>
        <h2 className="ds-title">{form.title}</h2>
        {form.note && <p className="ds-muted">{form.note}</p>}
        {form.fields.filter((f) => !f.when || f.when(values)).map((f) => (
          <FleetField key={f.key} field={f} values={values} onSet={set} />
        ))}
        {(form.lines || []).map((line) => <p key={line} className="ds-muted">{line}</p>)}
        {checked && checked.refused && <p className="ds-tone-bad" role="alert"><b>Not possible.</b> {checked.refused}</p>}
        {ready && (checked.notices.length
          ? checked.notices.map((n) => <p key={n}>{n}</p>)
          : <p className="ds-muted">Checked: it can be applied.</p>)}
        {failure && <p className="ds-tone-bad" role="alert"><b>Not done.</b> {failure}</p>}
        <div className="ds-actions ds-dialog-actions">
          <button type="button" className="ds-btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="ds-btn ds-btn-primary" disabled={busy || form.stuck}>{ready ? "Apply" : "Check"}</button>
        </div>
      </form>
    </dialog>
  );
}

const SCOPE_FORMS = [
  ["rename", "Rename"], ["describe", "Purpose"], ["move", "Move"], ["connect", "Read another"],
  ["disconnect", "Stop reading"], ["skills", "Skills"], ["layer", "Layer"], ["budget", "Word budget"],
  ["remove", "Remove"],
];

// One scope: what it is, and its changes behind one button.
function ScopeRow({ scope, layer, parent, onPick }) {
  const [menu, setMenu] = React.useState(false);
  const button = React.useRef(null);
  function onKeyDown(ev) {
    if (ev.key === "Escape" && menu) {
      ev.preventDefault();
      setMenu(false);
      if (button.current) button.current.focus();
    }
  }
  return (
    <div className="ds-needs-entry" data-scope={scope.id} onKeyDown={onKeyDown}>
      <div className="ds-scope-row">
        <p><b>{scope.name}</b> <span className="ds-muted">{`${layer} · ${parent ? `below ${parent.name}` : "below nothing"}`}</span></p>
        <button ref={button} type="button" className="ds-btn" data-menu="" aria-expanded={menu} onClick={() => setMenu(!menu)}>Change ▾</button>
      </div>
      {menu && (
        <div className="ds-actions">
          {SCOPE_FORMS.map(([kind, label]) => (
            <button key={kind} type="button" className="ds-btn" data-form={kind} onClick={() => { setMenu(false); onPick(kind); }}>
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function FleetForms({ onChanged, onFlash, version }) {
  const [fleet, setFleet] = React.useState(null);
  const [skills, setSkills] = React.useState([]);
  const [open, setOpen] = React.useState(null); // { kind, scopeId }
  const [reload, setReload] = React.useState(null);
  const [error, setError] = React.useState(null);

  const read = React.useCallback(async () => {
    try {
      const [next, listed] = await Promise.all([fleetCall("/scopes"), fleetCall("/skills")]);
      setFleet(next);
      setSkills(listed.skills);
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);
  const [find, setFind] = React.useState("");
  React.useEffect(() => { read(); }, [read, version]);

  async function reloadNow() {
    setReload(null);
    try {
      const before = fleet.scopes.map((s) => s.id);
      const now = await fleetCall("/fleet/reload", {});
      const added = now.scope_ids.filter((x) => !before.includes(x));
      const gone = before.filter((x) => !now.scope_ids.includes(x));
      const said = [added.length && `Appeared: ${added.join(", ")}.`, gone.length && `Gone: ${gone.join(", ")}.`];
      setReload(now.warning || said.filter(Boolean).join(" ") || "Read again. The scopes are the same.");
      if (onChanged) await onChanged();
    } catch (err) {
      setReload(err.message);
    }
  }

  async function done(result) {
    setOpen(null);
    if (onFlash) onFlash((result.notices || [])[0] || "Applied.");
    if (onChanged) await onChanged();
  }

  if (error) return <DS.MessageBar title="The fleet could not be read.">{error}</DS.MessageBar>;
  if (!fleet) return <DS.Loading />;
  const scope = open && fleet.scopes.find((s) => s.id === open.scopeId);
  const layer = (s) => (fleet.strata.find((x) => x.id === s.stratum_id) || { name: s.stratum_id }).name;
  return (
    <DS.Section title="Scopes" count={fleet.scopes.length}>
      <div className="ds-actions">
        <button type="button" className="ds-btn" data-form="add" onClick={() => setOpen({ kind: "add" })}>Add a scope</button>
        <button type="button" className="ds-btn" data-form="automation" onClick={() => setOpen({ kind: "automation" })}>Who decides</button>
        <button type="button" className="ds-btn" onClick={reloadNow}>Reload now</button>
      </div>
      {reload && <p data-reload="">{reload}</p>}
      <label className="ds-field">
        Find a scope
        <input type="search" data-find="" value={find} onChange={(ev) => setFind(ev.target.value)} />
      </label>
      {fleet.scopes.filter((s) => `${s.name} ${s.id}`.toLowerCase().includes(find.trim().toLowerCase())).map((s) => (
        <ScopeRow
          key={s.id} scope={s} layer={layer(s)} parent={parentOf(fleet, s.id)}
          onPick={(kind) => setOpen({ kind, scopeId: s.id })}
        />
      ))}
      {open && (
        <FleetForm
          form={formFor(open.kind, scope, fleet, skills)} onDone={done} onClose={() => setOpen(null)}
        />
      )}
    </DS.Section>
  );
}

window.FleetForms = FleetForms;
