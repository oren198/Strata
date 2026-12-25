// ─────────────────────────────────────────────────────────────────────
// Strata · Fleet: the skills there are, what was changed, and the fleet file.
// Agents' requests to change the fleet are on "Needs you", not here.
// ─────────────────────────────────────────────────────────────────────

async function fetchSkills() {
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/skills`);
  if (!res.ok) throw new Error((await window.strataRefusalText(res)) || `HTTP ${res.status}`);
  return res.json();
}

function SkillList({ scopes }) {
  const [state, setState] = React.useState({ report: null, error: null });
  React.useEffect(() => {
    fetchSkills().then(
      (report) => setState({ report, error: null }),
      (e) => setState({ report: null, error: e.message }),
    );
  }, []);
  const name = (id) => (scopes.find((s) => s.id === id) || { name: id }).name;
  const { report, error } = state;
  if (error) return <DS.MessageBar title="The skills could not be read.">{error}</DS.MessageBar>;
  if (!report) return <DS.Loading />;
  return (
    <DS.Section title="Skills" count={report.skills.length}>
      {report.skills.map((skill) => (
        <div className="ds-needs-entry" key={skill.name} data-skill={skill.name}>
          <p><b>{skill.name}</b>{!skill.on_disk && <span className="ds-muted"> · not on disk</span>}</p>
          {skill.description && <p className="ds-muted">{skill.description}</p>}
          {skill.default_in.length > 0 && <p>{`default in ${skill.default_in.map(name).join(", ")}`}</p>}
          {skill.scopes.length > 0 && <p className="ds-muted">{`permitted in ${skill.scopes.map(name).join(", ")}`}</p>}
        </div>
      ))}
    </DS.Section>
  );
}

function AppliedChanges() {
  const [state, setState] = React.useState({ acts: null, error: null });
  React.useEffect(() => {
    STRATA_STORE.fetchFleetActs().then(
      (d) => setState({ acts: d.acts || [], error: null }),
      (e) => setState({ acts: null, error: e.message }),
    );
  }, []);
  if (state.error) return <DS.MessageBar title="The changes could not be read.">{state.error}</DS.MessageBar>;
  return state.acts ? <AppliedActs acts={state.acts} /> : <DS.Loading />;
}

function FleetScreen({ scopes, onFlash, onFleetSaved, onDirtyChange }) {
  return (
    <div className="ds-needs-page">
      <DS.PageHeader title="Fleet" />
      <FleetForms onChanged={onFleetSaved} onFlash={onFlash} />
      <SkillList scopes={scopes} />
      <AppliedChanges />
      <FleetEditView onFleetSaved={onFleetSaved} onDirtyChange={onDirtyChange} onFlash={onFlash} />
    </div>
  );
}

window.FleetScreen = FleetScreen;
