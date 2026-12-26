// ─────────────────────────────────────────────────────────────────────
// Strata · Skill editor: write, preview (which changes nothing), then save with a reason.
// A skill is text agents follow. It is shown as text and never rendered.
// ─────────────────────────────────────────────────────────────────────

// The changed lines with those around them; `near` is their numbers, or null for the whole file.
function DiffSide({ title, lines, near }) {
  const shown = near && new Set(near);
  const rows = [];
  let skipped = 0;
  const gap = () => {
    if (skipped) rows.push(<div key={`gap-${rows.length}`} className="ds-muted">{`… ${skipped} unchanged ${skipped === 1 ? "line" : "lines"}`}</div>);
    skipped = 0;
  };
  lines.forEach(([text, changed], i) => {
    if (shown && !shown.has(i)) { skipped += 1; return; }
    gap();
    rows.push(<div key={i} className={changed ? "ds-line-changed" : undefined}>{text || "\u00a0"}</div>);
  });
  gap();
  // a narrow box is only a few lines tall: it opens at its first change
  const box = React.useRef(null);
  React.useEffect(() => {
    const changed = box.current && box.current.querySelector(".ds-line-changed");
    if (changed && changed.offsetTop !== undefined) box.current.scrollTop = changed.offsetTop - box.current.offsetTop - 24;
  }, [lines, near]);
  return (
    <section>
      <h3>{title}</h3>
      <div className="ds-pre" ref={box}>{rows}</div>
    </section>
  );
}

// `name` is null for a new skill.
function SkillEditor({ name, onDone, onClose }) {
  const ref = React.useRef(null);
  const [shown, setShown] = React.useState(name === null ? { editable: true, header: "none" } : null);
  const [values, setValues] = React.useState({ name: name || "", description: "", body: "", text: "" });
  const [seen, setSeen] = React.useState(null); // the preview of these values
  const [reason, setReason] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [failure, setFailure] = React.useState(null);
  const [whole, setWhole] = React.useState(false);
  const [touched, setTouched] = React.useState(false);
  // Escape and Cancel ask once when something was typed.
  function leave(ev) {
    ev.preventDefault();
    if (!touched || window.confirm("Discard your changes?")) onClose();
  }
  React.useEffect(() => {
    if (ref.current && !ref.current.open && ref.current.showModal) ref.current.showModal();
  }, [shown, seen]);
  React.useEffect(() => {
    if (name === null) return;
    fleetCall(`/skills/${encodeURIComponent(name)}`).then((found) => {
      setShown(found);
      if (found.editable) setValues({ name, description: found.description, body: found.body, text: found.text });
    }, (e) => setFailure(e.message));
  }, [name]);
  // a header that can't be read is edited as the whole file
  const raw = shown && shown.header === "broken";
  const is_new = name === null;
  const payload = raw
    ? { name: values.name, is_new, text: values.text }
    : { name: values.name.trim(), is_new, description: values.description, body: values.body };
  const set = (key, next) => {
    setValues((v) => ({ ...v, [key]: next }));
    setFailure(null);
    setTouched(true);
  };

  async function submit(ev) {
    ev.preventDefault();
    if (busy) return;
    setBusy(true);
    setFailure(null);
    try {
      if (!seen) setSeen(await fleetCall("/skills/diff", payload));
      else {
        const result = await fleetCall("/skills/save", { ...payload, reason, base_hash: seen.base_hash });
        onDone(result.recorded === false ? "Saved; it could not be added to the history." : "Saved.");
      }
    } catch (err) {
      setFailure(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog ref={ref} className="ds-dialog ds-skill-view" onCancel={leave} onClose={onClose}>
      <form onSubmit={submit}>
        <h2 className="ds-title">{name === null ? "New skill" : `Edit ${name}`}</h2>
        {!shown && !failure && <DS.Loading />}
        {shown && !shown.editable && <p className="ds-tone-bad" role="alert">{shown.why}</p>}
        {shown && shown.editable && !seen && (
          <React.Fragment>
            {name === null && (
              <label className="ds-field">
                Name (a-z, 0-9, -)
                <input type="text" data-name="" value={values.name} onChange={(e) => set("name", e.target.value)} />
              </label>
            )}
            {raw ? <p className="ds-tone-bad">The header can't be read, so this is the whole file.</p> : (
              <label className="ds-field">
                When to use it
                <input type="text" data-description="" value={values.description} onChange={(e) => set("description", e.target.value)} />
              </label>
            )}
            <label className="ds-field">
              {raw ? "The file" : "Instructions"}
              <textarea
                className="ds-skill-text" spellCheck={false} value={raw ? values.text : values.body}
                onChange={(e) => set(raw ? "text" : "body", e.target.value)}
              />
            </label>
          </React.Fragment>
        )}
        {seen && (
          <React.Fragment>
            <div className="ds-held-columns" data-diff="">
              <DiffSide title="Before" lines={seen.before} near={whole || seen.is_new ? null : seen.near.before} />
              <DiffSide title="After" lines={seen.after} near={whole || seen.is_new ? null : seen.near.after} />
            </div>
            {!seen.is_new && (
              <button type="button" className="ds-link" onClick={() => setWhole(!whole)}>
                {whole ? "Show only the changes" : "Show the whole file"}
              </button>
            )}
            <p>
              {seen.who.named.length ? `Named by: ${seen.who.named.join(", ")}. ` : "No scope names it. "}
              {seen.who.any_skill.length === 1 ? `${seen.who.any_skill[0]} allows any skill, so its agents get it.` : ""}
              {seen.who.any_skill.length > 1 ? `${andList(seen.who.any_skill)} allow any skill, so their agents get it.` : ""}
            </p>
            {Object.keys(seen.recent).length > 0 && (
              <p>{`Recent contributions under this name: ${Object.entries(seen.recent).map(([s, n]) => `${s} ${n}`).join(", ")}.`}</p>
            )}
            {seen.notes.map((n) => <p key={n} className="ds-muted">{n}</p>)}
            <label className="ds-field">
              Reason (required)
              <input type="text" data-reason="" value={reason} onChange={(e) => { setReason(e.target.value); setTouched(true); }} />
            </label>
          </React.Fragment>
        )}
        {failure && <p className="ds-tone-bad" role="alert"><b>Not done.</b> {failure}</p>}
        <div className="ds-actions ds-dialog-actions">
          <button type="button" className="ds-btn" onClick={leave}>Cancel</button>
          {seen && <button type="button" className="ds-btn" onClick={() => setSeen(null)}>Back</button>}
          <button
            type="submit" className="ds-btn ds-btn-primary"
            disabled={busy || !shown || !shown.editable || (!!seen && !reason.trim())}
          >
            {seen ? "Save and back up" : "Preview"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

window.SkillEditor = SkillEditor;
