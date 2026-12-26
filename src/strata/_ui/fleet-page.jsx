// ─────────────────────────────────────────────────────────────────────
// Strata · Fleet: the skills there are, what was changed, and the fleet file.
// Agents' requests to change the fleet are on "Needs you", not here.
// ─────────────────────────────────────────────────────────────────────

async function fetchSkills() {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/skills`);
  if (!res.ok) throw new Error((await window.strataRefusalText(res)) || `HTTP ${res.status}`);
  return res.json();
}

function SkillList({ scopes, version, onChanged, onFlash }) {
  const [state, setState] = React.useState({ report: null, error: null });
  const [editing, setEditing] = React.useState(undefined); // a skill's name, null for a new one
  React.useEffect(() => {
    fetchSkills().then(
      (report) => setState({ report, error: null }),
      (e) => setState({ report: null, error: e.message }),
    );
  }, [version]);
  const name = (id) => (scopes.find((s) => s.id === id) || { name: id }).name;
  const { report, error } = state;
  if (error) return <DS.MessageBar title="The skills could not be read.">{error}</DS.MessageBar>;
  if (!report) return <DS.Loading />;
  return (
    <DS.Section title="Skills" count={report.skills.length}>
      <div className="ds-actions">
        <button type="button" className="ds-btn" data-new-skill="" onClick={() => setEditing(null)}>New skill</button>
      </div>
      {report.any_skill.length > 0 && (
        <p>{`${andList(report.any_skill.map(name))} ${report.any_skill.length === 1 ? "allows" : "allow"} any skill`}</p>
      )}
      {report.skills.map((skill) => {
        const extra = skill.scopes.filter((id) => !skill.default_in.includes(id));
        return (
          <div className="ds-needs-entry" key={skill.name} data-skill={skill.name}>
            <p><b>{skill.name}</b>{!skill.on_disk && <span className="ds-muted"> · not on disk</span>}</p>
            {skill.description && <p className="ds-muted">{skill.description}</p>}
            {skill.default_in.length > 0 && <p>{`default in ${skill.default_in.map(name).join(", ")}`}</p>}
            {extra.length > 0 && (
              <p className="ds-muted">{`${skill.default_in.length > 0 ? "also permitted in" : "permitted in"} ${extra.map(name).join(", ")}`}</p>
            )}
            {skill.on_disk && (
              <button type="button" className="ds-btn" data-edit={skill.name} onClick={() => setEditing(skill.name)}>Edit</button>
            )}
          </div>
        );
      })}
      {editing !== undefined && (
        <SkillEditor
          name={editing} onClose={() => setEditing(undefined)}
          onDone={(said) => {
            setEditing(undefined);
            if (onFlash) onFlash(said);
            if (onChanged) onChanged();
          }}
        />
      )}
    </DS.Section>
  );
}

function ChangeRow({ act, scopes }) {
  const labelOf = (pos) => {
    if (!pos || pos === "operator") return "operator";
    const found = (scopes || []).find((s) => s.id === pos);
    return found ? found.name : pos;
  };
  const who = act.approver_position && act.approver_position !== act.proposer_position
    ? `proposed by ${labelOf(act.proposer_position)}, applied by ${labelOf(act.approver_position)}`
    : `by ${labelOf(act.proposer_position)}`;
  return (
    <div className="ds-needs-entry" data-act={act.id} title={act.id}>
      <p><b>{act.summary || act.change_type}</b></p>
      <p className="ds-muted">
        {`${who} · ${act.created_at ? absoluteTime(act.created_at) : ""}`}
        {act.id && !String(act.id).startsWith("op_") && <React.Fragment> <small>{act.id}</small></React.Fragment>}
      </p>
      {(act.events || []).length > 0 && (
        <ul className="ds-muted">
          {act.events.map((e) => <li key={e.id}>{e.summary}</li>)}
        </ul>
      )}
      {(act.conflict_lines || []).map((line) => <p key={line}>{line}</p>)}
    </div>
  );
}

function AppliedChanges({ version, scopes }) {
  const [state, setState] = React.useState({ acts: null, error: null });
  React.useEffect(() => {
    STRATA_STORE.fetchFleetActs().then(
      (d) => setState({ acts: (d.acts || []).slice().reverse(), error: null }),
      (e) => setState({ acts: null, error: e.message }),
    );
  }, [version]);
  if (state.error) return <DS.MessageBar title="The changes could not be read.">{state.error}</DS.MessageBar>;
  if (!state.acts) return <DS.Loading />;
  return (
    <DS.Section title="Applied changes" count={state.acts.length}>
      {state.acts.map((act) => <ChangeRow key={act.id} act={act} scopes={scopes} />)}
    </DS.Section>
  );
}

const andList = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

function FleetScreen({ scopes, startForm, onFlash, onFleetSaved, onDirtyChange }) {
  // bumped after anything changes the fleet, so that every list here is read again
  const [version, setVersion] = React.useState(0);
  const changed = React.useCallback(async () => {
    setVersion((v) => v + 1);
    if (onFleetSaved) await onFleetSaved();
  }, [onFleetSaved]);
  return (
    <div className="ds-needs-page">
      <DS.PageHeader title="Fleet" />
      <FleetForms version={version} startForm={startForm} onChanged={changed} onFlash={onFlash} />
      <SkillList scopes={scopes} version={version} onChanged={changed} onFlash={onFlash} />
      <AppliedChanges version={version} scopes={scopes} />
      <DS.Section title="Fleet file">
        <FleetEditView embedded version={version} onFleetSaved={changed} onDirtyChange={onDirtyChange} onFlash={onFlash} />
      </DS.Section>
    </div>
  );
}

window.FleetScreen = FleetScreen;
