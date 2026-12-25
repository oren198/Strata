// ─────────────────────────────────────────────────────────────────────
// Strata · Settings. Every engine setting from GET /settings, read on each
// visit; writes go to POST /settings. The last part is this browser's own.
// ─────────────────────────────────────────────────────────────────────

const SETTING_GROUPS = [
  "Judge", "Memory size", "Forgetting", "Waiting items", "Alerts", "Review pass",
  "Sessions and records", "Access and launch", "Files", "Other",
];

// "[memory] summary_max_words" -> "memory.summary_max_words"
const settingId = (key) => key.replace(/^\[(\w+)\] /, "$1.");
// What the input holds for a value `config show` words for reading.
// A list comes as page_value, "a, b".
const inputValue = (row) => {
  const value = row.page_value === undefined ? row.value : row.page_value;
  return value === "not set" ? "" : value.startsWith("none (") ? "none" : value;
};

async function settingsRequest(body) {
  const options = body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const res = await window.strataFetch(`${STRATA_STORE.getApiBase()}/settings`, options || {});
  const answer = await res.json().catch(() => ({}));
  if (res.ok) return answer;
  const detail = answer.detail;
  throw new Error((detail && detail.detail) || detail || `HTTP ${res.status}`);
}

function SettingsScreen({ state, dispatch, onFlash }) {
  const [data, setData] = React.useState(null);
  const [broken, setBroken] = React.useState(null);
  const [drafts, setDrafts] = React.useState({});
  const [refused, setRefused] = React.useState({});
  const [find, setFind] = React.useState("");

  const load = React.useCallback(
    () => settingsRequest().then(
      (d) => { setData(d); setBroken(null); },
      (e) => setBroken(e.message),
    ),
    [],
  );
  React.useEffect(() => { load(); }, [load]);

  const without = (map, key) => {
    const next = { ...map };
    delete next[key];
    return next;
  };

  // One request per setting; a refused one keeps what was typed and shows why.
  async function send(changes) {
    let restart = false;
    let done = 0;
    for (const change of changes) {
      try {
        const answer = await settingsRequest(change);
        restart = restart || answer.restart;
        done += 1;
        setDrafts((d) => without(d, change.key));
        setRefused((r) => without(r, change.key));
      } catch (e) {
        setRefused((r) => ({ ...r, [change.key]: e.message }));
      }
    }
    await load();
    if (done && onFlash) onFlash(restart ? "Saved. Takes effect after restart." : "Saved.");
  }

  const changed = (row) =>
    drafts[row.key] !== undefined && drafts[row.key] !== inputValue(row);

  function save(rows) {
    send(rows.filter(changed).map((row) => (
      drafts[row.key].trim() === ""
        ? { action: "unset", key: row.key }
        : { action: "set", key: row.key, value: drafts[row.key] }
    )));
  }

  function control(row) {
    const draft = drafts[row.key] === undefined ? inputValue(row) : drafts[row.key];
    const type = (value) => setDrafts((d) => ({ ...d, [row.key]: value }));
    if (!row.editable) return <span>{row.page_value === undefined ? row.value : row.page_value}</span>;
    if (row.default === "True" || row.default === "False") {
      const on = draft.toLowerCase() === "true";
      return (
        <label>
          <input type="checkbox" checked={on} onChange={() => type(on ? "False" : "True")} />{" "}
          {on ? "On" : "Off"}
        </label>
      );
    }
    return (
      <span className="ds-setting-input">
        <input
          type="text"
          aria-label={row.title}
          value={draft}
          placeholder="not set"
          onChange={(ev) => type(ev.target.value)}
        />
        {row.unit && <span className="ds-muted">{row.unit}</span>}
      </span>
    );
  }

  const columns = [
    {
      key: "title",
      label: "Setting",
      render: (row) => (
        <div>
          <b>{row.title}</b>
          <div className="ds-muted"><code>{row.key}</code></div>
          {row.restart && <div className="ds-muted">Takes effect after restart.</div>}
        </div>
      ),
    },
    {
      key: "value",
      label: "Value",
      render: (row) => (
        <div data-key={settingId(row.key)}>
          {control(row)}
          {row.changed && <div className="ds-muted"><b>Changed.</b> From {row.source}.</div>}
          {row.ignored && <div className="ds-muted">Not used: {row.ignored}</div>}
          {row.note && <div className="ds-muted">{row.note}</div>}
          {!row.editable && <div className="ds-muted">{row.how}</div>}
          {row.can_copy && (
            <button type="button" className="ds-link" onClick={() => send([{ action: "copy", key: row.key }])}>
              Copy into file
            </button>
          )}
          {row.editable && row.source === "file" && (
            <button type="button" className="ds-link" onClick={() => send([{ action: "unset", key: row.key }])}>
              Take out of file
            </button>
          )}
          {refused[row.key] && (
            <div className="ds-tone-bad" role="alert"><b>Not saved.</b> {refused[row.key]}</div>
          )}
        </div>
      ),
    },
    {
      key: "default",
      label: "Default",
      render: (row) => (row.page_default === undefined ? row.default : row.page_default),
    },
  ];

  const rows = (data ? data.settings : []).map((row) => ({ ...row, id: row.key }));
  const needle = find.trim().toLowerCase();
  const found = rows.filter((row) => `${row.title} ${row.key}`.toLowerCase().includes(needle));
  const groups = SETTING_GROUPS
    .map((name) => [name, found.filter((row) => row.group === name)])
    .filter(([, inGroup]) => inGroup.length > 0);

  return (
    <div className="ds-settings">
      <DS.PageHeader
        title="Settings"
        lede={data && (data.config_path
          ? `${data.config_path} · read again every time you open this page · ${rows.length} settings, ${rows.filter((r) => r.changed).length} changed from the default`
          : "No .strata/config.toml here, so nothing can be saved. Run strata register.")}
      />
      {broken && <DS.MessageBar title="The settings could not be read.">{broken}</DS.MessageBar>}
      <label className="ds-field">
        Find a setting
        <input type="search" value={find} onChange={(ev) => setFind(ev.target.value)} />
      </label>
      {!data && !broken && <DS.Loading />}
      {groups.map(([name, inGroup]) => (
        <div key={name} data-group={name.toLowerCase().replace(/ /g, "-")}>
          <DS.Section title={name} count={inGroup.length}>
            <DS.Table columns={columns} rows={inGroup} />
            {inGroup.some((row) => row.editable) && (
              <button
                type="button"
                className="ds-btn ds-btn-primary"
                disabled={!inGroup.some(changed)}
                onClick={() => save(inGroup)}
              >
                Save
              </button>
            )}
          </DS.Section>
        </div>
      ))}
      <BrowserSettings state={state} dispatch={dispatch} />
    </div>
  );
}

function BrowserSettings({ state, dispatch }) {
  const set = (key, value) => dispatch({ type: "set_option", key, value });
  const slider = (key, label, min, max, step) => (
    <label className="ds-field">
      {label}: {state.options[key]}
      <input
        type="range" min={min} max={max} step={step}
        value={state.options[key]}
        onChange={(ev) => set(key, parseInt(ev.target.value, 10))}
      />
    </label>
  );
  return (
    <DS.Section title="This browser">
      <p className="ds-muted">Kept in this browser only.</p>
      <label>
        <input
          type="checkbox"
          checked={!!state.options.dark_mode}
          onChange={() => set("dark_mode", !state.options.dark_mode)}
        />{" "}
        Dark mode
      </label>
      {slider("graph_charge", "Graph: how far scopes push apart", 200, 1600, 50)}
      {slider("graph_link_distance", "Graph: length of a link", 30, 180, 5)}
      <p className="ds-muted">
        Backend URL: <code>{STRATA_STORE.getApiBase()}</code>. Set it with the{" "}
        <code>strata-api-base</code> meta tag in <code>index.html</code>. The pages ask it again every{" "}
        {STRATA_STORE.REFRESH_INTERVAL_MS / 1000} seconds.
      </p>
    </DS.Section>
  );
}

Object.assign(window, { SettingsScreen });
