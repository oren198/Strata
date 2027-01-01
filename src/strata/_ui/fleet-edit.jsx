// ─────────────────────────────────────────────────────────────────────
// Strata · Fleet editor (D1: text-first, not forms).
//
// Opens the raw fleet.yaml text (comments and all — nothing here ever
// round-trips through YAML), validates it against the engine's own load
// path, and saves it: validate -> etag conflict guard -> backup -> atomic
// write -> hot swap. This backend picks the new fleet up immediately;
// embedded agent sessions keep the fleet they started with until restarted
// (ADR 0002) — the save banner says so every time.
// ─────────────────────────────────────────────────────────────────────

function FleetEditView({ onFleetSaved, onDirtyChange, onFlash, embedded, version }) {
  const apiBase = STRATA_STORE.getApiBase();

  const [yaml, setYaml] = React.useState("");
  const [etag, setEtag] = React.useState(null);
  const [path, setPath] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [loadError, setLoadError] = React.useState(null);
  const [dirty, setDirty] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [validation, setValidation] = React.useState(null); // { ok, scopes, edges } | { ok: false, detail }
  const [saveResult, setSaveResult] = React.useState(null); // { note, scopes, edges }
  const [conflict, setConflict] = React.useState(null); // { detail }

  const load = React.useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const resp = await window.strataFetch(`${apiBase}/fleet`);
      if (!resp.ok) throw new Error(`GET /fleet returned ${resp.status}`);
      const data = await resp.json();
      setYaml(data.yaml);
      setEtag(data.etag);
      setPath(data.path);
      setDirty(false);
      setValidation(null);
      setConflict(null);
      setUnderneath(false);
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setLoading(false);
    }
  }, [apiBase]);

  React.useEffect(() => {
    load();
  }, [load]);

  // The fleet changed elsewhere on this page: show the file as it is now, but never over an edit.
  const [underneath, setUnderneath] = React.useState(false);
  const latest = React.useRef({});
  latest.current = { dirty, etag };
  React.useEffect(() => {
    if (!version) return;
    window.strataFetch(`${apiBase}/fleet`)
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data) => {
        if (!data || data.etag === latest.current.etag) return;
        if (latest.current.dirty) return setUnderneath(true);
        setYaml(data.yaml);
        setEtag(data.etag);
        setPath(data.path);
      }, () => {});
  }, [version, apiBase]);

  React.useEffect(() => {
    if (onDirtyChange) onDirtyChange(dirty);
    return () => {
      if (onDirtyChange) onDirtyChange(false);
    };
  }, [dirty, onDirtyChange]);

  function handleChange(e) {
    setYaml(e.target.value);
    setDirty(true);
    setValidation(null);
    setSaveResult(null);
    setConflict(null);
  }

  function _errorDetail(data, fallback) {
    return (data && data.detail && data.detail.detail) || fallback;
  }

  async function handleValidate() {
    setBusy(true);
    setValidation(null);
    setSaveResult(null);
    setConflict(null);
    try {
      const resp = await window.strataFetch(`${apiBase}/fleet/validate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ yaml }),
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok) {
        setValidation({ ok: false, detail: _errorDetail(data, "This fleet did not validate.") });
      } else {
        setValidation({ ok: true, scopes: data.scopes, edges: data.edges });
      }
    } catch (err) {
      setValidation({ ok: false, detail: err.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleSave() {
    if (onFlash) onFlash(null);
    setBusy(true);
    setValidation(null);
    setSaveResult(null);
    setConflict(null);
    try {
      const resp = await window.strataFetch(`${apiBase}/fleet`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ yaml, etag }),
      });
      const data = await resp.json().catch(() => null);
      if (resp.status === 409) {
        setConflict({
          detail: _errorDetail(data, "The fleet file changed since you loaded it — reload and reapply your edit."),
        });
        return;
      }
      if (!resp.ok) {
        setValidation({ ok: false, detail: _errorDetail(data, "This fleet did not validate.") });
        return;
      }
      setDirty(false);
      setSaveResult({ note: data.note, scopes: data.scopes, edges: data.edges });
      if (onFlash) onFlash("Fleet saved.");
      if (onFleetSaved) onFleetSaved();
      // Pick up the fresh etag/text this save just wrote, so a second save
      // in the same visit doesn't spuriously 409 against its own write.
      const refreshed = await window.strataFetch(`${apiBase}/fleet`);
      if (refreshed.ok) {
        const refreshedData = await refreshed.json();
        setYaml(refreshedData.yaml);
        setEtag(refreshedData.etag);
        setPath(refreshedData.path);
      }
    } catch (err) {
      setValidation({ ok: false, detail: err.message });
    } finally {
      setBusy(false);
    }
  }

  function handleReload() {
    if (dirty) {
      const proceed = window.confirm("Discard your unsaved edit and reload the fleet file from disk?");
      if (!proceed) return;
    }
    load();
  }

  const counts = (n) => (
    `${n.scopes} scope${n.scopes === 1 ? "" : "s"}, ${n.edges} edge${n.edges === 1 ? "" : "s"}`
  );

  return (
    <div className="fleet-edit">
      {!embedded && <DS.PageHeader title="Edit fleet" />}
      <div className="fleet-edit-bar">
        <div className="fleet-edit-path">{path || "fleet.yaml"}</div>
        <div className="ds-actions">
          <button type="button" className="ds-btn" onClick={handleReload} disabled={busy || loading}>
            <Icon name="refresh-cw" size={12} />
            Reload file
          </button>
          <button type="button" className="ds-btn" onClick={handleValidate} disabled={busy || loading}>
            <Icon name="check-circle" size={12} />
            Validate
          </button>
          <button type="button" className="ds-btn ds-btn-primary" onClick={handleSave} disabled={busy || loading || !dirty}>
            <Icon name="save" size={12} />
            Save
          </button>
        </div>
      </div>

      <div data-save="">
        {underneath && !conflict && (
          <p className="ds-tone-bad" role="alert">The fleet file has changed underneath. Your edit is kept; "Reload file" drops it.</p>
        )}
        {conflict && (
          <div className="ds-tone-bad">
            <DS.MessageBar>
              {conflict.detail}{" "}
              <button type="button" className="ds-btn" onClick={handleReload}>Reload file</button>
            </DS.MessageBar>
          </div>
        )}
        {validation && !validation.ok && (
          <div className="ds-tone-bad"><DS.MessageBar>{validation.detail}</DS.MessageBar></div>
        )}
        {validation && validation.ok && (
          <div className="fleet-edit-note">This fleet is valid — {counts(validation)}.</div>
        )}
      </div>

      {loading && <DS.Loading />}

      {loadError && <DS.MessageBar title="Could not load fleet.yaml:">{loadError}</DS.MessageBar>}

      {!loading && !loadError && (
        <textarea
          className="fleet-edit-textarea"
          value={yaml}
          onChange={handleChange}
          spellCheck={false}
        />
      )}

      {saveResult && (
        <div className="fleet-edit-note">
          Saved — {counts(saveResult)}.
          This Console updates now. {saveResult.note}
        </div>
      )}

      {dirty && !saveResult && <div className="ds-muted">Unsaved changes.</div>}
    </div>
  );
}

window.FleetEditView = FleetEditView;
