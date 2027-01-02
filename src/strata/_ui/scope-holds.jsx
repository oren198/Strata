// ─────────────────────────────────────────────────────────────────────
// Strata · the scope panel's Holds tab, and the details of one directive, where the operator can
// replace or retire it. Both acts go through ConfirmDialog and the routes the scope page used.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { useRead, Part, Long, plural, When, nameOf, endsText, DirectiveRow, EntryId, leftText, whoText, replacedBy, useRestores, BringBack } = window.SCOPE_PARTS;

  const items = (groups) => groups.flatMap((group) => group.items);

  // ── Holds ──────────────────────────────────────────────────────────
  // Context from the engine, by the subject of the note it rests on. The last group is the context
  // with no subject, and says which of three reasons applies.
  const NO_SUBJECT = {
    source_not_recorded: "Context written before 1.25 shows as “source not recorded” until it is rewritten.",
  };

  function Lines({ lines, onEntry }) {
    return (
      <Long items={lines}>
        {(line, i) => (
          <li key={line.line_id || i}>
            <span className="scope-text">{line.text}</span>
            {line.also_about.length > 0 && <p className="ds-muted">Also about: {line.also_about.join(", ")}</p>}
            {line.rests_on.some((id) => id.startsWith("c_")) && (
              <p className="ds-muted scope-ids">
                From {line.rests_on.filter((id) => id.startsWith("c_")).map((id) => <EntryId key={id} id={id} onEntry={onEntry} />)}
              </p>
            )}
          </li>
        )}
      </Long>
    );
  }

  function ContextGroup({ group, onEntry }) {
    if (group.group === "subject") {
      return <DS.Section title={group.subject} count={group.items.length}><Lines lines={group.items} onEntry={onEntry} /></DS.Section>;
    }
    const reasons = [...new Set(group.items.map((line) => line.reason))];
    return (
      <DS.Section title="No subject given" count={group.items.length}>
        {reasons.map((reason) => {
          const lines = group.items.filter((line) => line.reason === reason);
          return (
            <div key={reason} className="scope-reason">
              <p className="ds-muted"><b>{lines[0].reason_text}.</b> {NO_SUBJECT[reason]}</p>
              <Lines lines={lines} onEntry={onEntry} />
            </div>
          );
        })}
      </DS.Section>
    );
  }

  // Every directive that left this scope: the record of removals, and what each retirement said.
  // Removals are recorded since 1.25, so an older retirement is here only while it is among the
  // newest that the summary carries.
  function retiredRows(state, removals, retirements, standing) {
    const said = new Map(retirements.map((r) => [r.id, r]));
    const gone = removals.filter((row) => row.kind === "directive").reverse();
    // each removal names the retirement it was, if it was one
    const its = (row) => (row.retirement_id === undefined
      ? retirements.find((r) => r.directive_id === row.id) : said.get(row.retirement_id));
    const used = new Set(gone.map((row) => (its(row) || {}).id).filter(Boolean));
    return [
      ...gone.map((row) => ({ ...its(row), row })),
      ...retirements.filter((r) => !used.has(r.id)),
    ].map((r) => {
      const id = r.row ? r.row.id : r.directive_id;
      return {
        id,
        key: r.row ? `${id} ${r.row.version}` : r.id,
        text: r.row ? r.row.text : null,
        how: r.row && r.row.replaced_by ? replacedBy(state, r.row.replaced_by_scope)
          : r.kind ? cap(retirementLabel(r.kind)) : r.row ? leftText(r.row.removed_by) : "Retired",
        who: r.retired_by ? whoText(r.retired_by) : null,
        at: r.row ? r.row.created_at : r.created_at,
        why: r.notice || r.reason || (r.row && r.row.reason),
        changed: r.changed_circumstance,
        back: standing.has(id),
        byOperator: !!r.row && (r.row.removed_by === "operator" || r.row.replaced_by_scope === "operator"),
      };
    }).sort((a, b) => parseTime(b.at) - parseTime(a.at));
  }

  function cap(text) {
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  // What the review pass found, in plain words. A kind not listed here shows the pass's own reason.
  const FOUND = {
    lost_rule: "Accepted but in no summary and never retired",
    stuck_item: "Waiting with no decision",
    contradiction: "Two entries may contradict each other",
    sibling_clash: "Rules of two scopes under this one may clash",
    stale_attribution: "A statement about who said something may be out of date",
    expiry_passed: "Its end date appears to have passed",
    stale_directive: "A directive may be out of date",
  };

  // Each pass files what is still open again: each finding once, newest first.
  function onceEach(reports) {
    const seen = new Set();
    return [...reports].reverse().filter((r) => !seen.has(r.fingerprint) && seen.add(r.fingerprint));
  }

  function Found({ scope, news, show, onHistory }) {
    const reports = useRead(() => STRATA_STORE.fetchReviewReports(scope.id), [scope.id, news]);
    const rows = reports.body ? onceEach(reports.body.reports) : [];
    const at = React.useRef(null);
    React.useEffect(() => {
      if (show && rows.length && at.current && at.current.scrollIntoView) at.current.scrollIntoView();
    }, [show, rows.length > 0]);
    return (
      <React.Fragment>
        {reports.error && <p className="ds-tone-warn">What the review pass found could not be read.</p>}
        {rows.length > 0 && (
          <div ref={at} data-part="review-reports">
            <DS.Section title="The review pass found" count={rows.length}>
              <p className="ds-muted">This scope's agents handle these reports.</p>
              <Long items={rows} first={5}>
                {(r) => (
                  <li key={r.id}>
                    <p>{FOUND[r.kind] || r.reason}</p>
                    {r.items.map((item) => (
                      <p key={item.id}>{item.text && `“${item.text}” `}<EntryId id={item.id} onEntry={onHistory} /></p>
                    ))}
                    <p className="ds-muted"><When at={r.created_at} /></p>
                  </li>
                )}
              </Long>
            </DS.Section>
          </div>
        )}
      </React.Fragment>
    );
  }

  function Holds({ state, scope, summary, summaryFailed, news, onDirective, onEntry, onTab, onChanged, show, onHistory }) {
    const knowledge = useRead(() => STRATA_STORE.fetchScopeKnowledge(scope.id), [scope.id, news]);
    const removals = useRead(() => STRATA_STORE.fetchRemovals(scope.id), [scope.id, news]);
    const candidates = useRead(() => STRATA_STORE.fetchScopeCandidates(scope.id), [scope.id, news]);
    const restores = useRestores(scope.id, [news]);
    // What the operator set at this scope is its own, and comes with what its agents read.
    const here = scope.operator_directives_here || 0;
    const read = useRead(() => (here ? STRATA_STORE.fetchPerspective(scope.id) : Promise.resolve(null)), [scope.id, news, here]);
    const yours = ((read.body && read.body.layers) || [])
      .filter((layer) => layer.relation === "operator" && layer.scope_id === scope.id)
      .flatMap((layer) => layer.operator_memory.directives)
      .map((d) => ({ id: d.id, subject: d.subject, text: d.content, ends: d.ends, by_operator: true }));
    const directives = knowledge.body ? items(knowledge.body.directives) : [];
    const above = scope.counts && scope.counts.inherited_directives.total - here;
    const open = (d) => onDirective({ id: d.id, subject: d.subject, text: d.text, scopeId: scope.id });
    return (
      <React.Fragment>
        <Part read={knowledge} what="what this scope holds">
          {(body) => {
            const context = items(body.context);
            const held = directives.length + here;
            if (held + context.length === 0) {
              return <p>Holds nothing of its own yet. A scope learns only what its agents send it.</p>;
            }
            return (
              <React.Fragment>
                <DS.Section title="Directives" count={held}>
                  {read.error && <DS.MessageBar title="Could not read the directives you set here.">{read.error}</DS.MessageBar>}
                  {held === 0 ? null : (
                    <Long items={[...yours, ...body.directives.flatMap((group) => group.items.map((d) => ({ ...d, subject: group.subject })))]}>
                      {(d) => (
                        <DirectiveRow key={d.id} subject={d.subject} text={d.text} onOpen={() => open(d)}>
                          {(d.ends || d.by_operator) && (
                            <p className="ds-muted">{[endsText(d.ends), d.by_operator && "Written by you, the operator"].filter(Boolean).join(" · ")}</p>
                          )}
                        </DirectiveRow>
                      )}
                    </Long>
                  )}
                </DS.Section>
                <DS.Section title="Context" count={context.length}>
                  {context.length === 0 ? null : body.context.map((group) => (
                    <ContextGroup key={group.subject || group.group} group={group} onEntry={onEntry} />
                  ))}
                </DS.Section>
              </React.Fragment>
            );
          }}
        </Part>
        <Found scope={scope} news={news} show={show} onHistory={onHistory} />
        {above > 0 && (
          <p className="ds-muted">
            {plural(above, "directive")} from above {above === 1 ? "binds" : "bind"} it too.{" "}
            <button type="button" className="ds-link" onClick={() => onTab("sees")}>See what its agents read</button>
          </p>
        )}
        <Part read={candidates} what="what may no longer be needed">
          {(body) => {
            // A proposal can outlive its directive: only what this scope holds now is asked about.
            const rows = (body.candidates || []).filter((row) => directives.some((d) => d.id === row.directive_id));
            if (rows.length === 0) return null;
            return (
              <DS.Section title="May no longer be needed" count={rows.length}>
                <Long items={rows}>
                  {(row) => {
                    const d = directives.find((one) => one.id === row.directive_id);
                    const { subject } = knowledge.body.directives.find((group) => group.items.includes(d));
                    return (
                      <DirectiveRow
                        key={row.id} subject={subject} text={d.text}
                        onOpen={() => open({ ...d, subject })}
                      >
                        <p className="ds-muted">{candidateDisplay(row)}</p>
                      </DirectiveRow>
                    );
                  }}
                </Long>
              </DS.Section>
            );
          }}
        </Part>
        <Part read={removals} what="what left this scope">
          {(body) => {
            const rows = retiredRows(state, body.removals, (summary && summary.retirements) || [], new Set(directives.map((d) => d.id)));
            return (
              <React.Fragment>
                {summaryFailed && <p className="ds-tone-warn">Who retired each directive could not be read.</p>}
                {rows.length > 0 && (
                  <DS.Section title="Retired" count={rows.length} open={false}>
                    <Long items={rows}>
                      {(row) => (
                        <DirectiveRow key={row.key} text={row.text || row.id} onOpen={() => open({ id: row.id, text: row.text })}>
                          <p className="ds-muted">
                            {row.how}{row.who && ` by ${row.who}`} · <When at={row.at} />
                            {row.why && ` · ${row.why}`}
                            {row.changed && ` · What changed: ${row.changed}`}
                          </p>
                          {row.back
                            ? <p className="ds-muted">It is back since, and binds again.</p>
                            : row === rows.find((one) => one.id === row.id) && <p><BringBack entry={restores.of(scope.id, row.id)} byOperator={row.byOperator} onDone={onChanged} /></p>}
                        </DirectiveRow>
                      )}
                    </Long>
                    {restores.error && <p className="ds-tone-warn">Which of these can be brought back could not be read.</p>}
                    <DS.Explain>Removals are recorded since version 1.25. Of the older ones, only the newest retirements are listed.</DS.Explain>
                  </DS.Section>
                )}
              </React.Fragment>
            );
          }}
        </Part>
      </React.Fragment>
    );
  }

  // ── One directive ──────────────────────────────────────────────────
  // What the engine says beside a directive an agent reads: a conflict with one from above
  // (`annotation`), or a proposal that names it (`flagged`). It is written on the read of the scope
  // that holds the directive.
  function engineNotes(perspective, id) {
    const layers = perspective ? perspective.layers : [];
    const self = layers.find((layer) => layer.relation === "self");
    const d = self && (self.summary.directives || []).find((one) => one.id === id);
    if (!d) return [];
    return [d.annotation, d.flagged && `${d.flagged.reason} (since ${absoluteTime(d.flagged.since)})`].filter(Boolean);
  }

  function boundText(scopes, setIn) {
    const names = scopes.map((s) => s.name);
    if (names.length === 1) {
      return scopes[0].id === setIn ? `This directive binds ${names[0]} only: no scope is below it.` : `This directive binds ${names[0]} only.`;
    }
    return `This directive binds ${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}.`;
  }

  function ReplaceForm({ directive, onReady, onCancel }) {
    const [text, setText] = React.useState(directive.text);
    const [subject, setSubject] = React.useState(directive.subject || "");
    const changed = text !== directive.text || subject.trim() !== (directive.subject || "");
    return (
      <form
        className="scope-form" aria-label="Replace this directive"
        onSubmit={(ev) => { ev.preventDefault(); if (text.trim() && changed) onReady({ text, subject: subject.trim() }); }}
      >
        <label className="ds-field">
          New text
          <textarea rows="5" value={text} onChange={(ev) => setText(ev.target.value)} />
        </label>
        <label className="ds-field">
          Subject
          <input type="text" value={subject} onChange={(ev) => setSubject(ev.target.value)} />
        </label>
        <p className="ds-muted">Your words are written in exactly as typed. Nothing rewrites them.</p>
        <div className="ds-actions">
          <button type="submit" className="ds-btn ds-btn-primary" disabled={!text.trim() || !changed}>Review the change</button>
          <button type="button" className="ds-btn" onClick={onCancel}>Cancel</button>
        </div>
      </form>
    );
  }

  // directive: { id, subject, text, scopeId }, where scopeId is the scope it was opened from.
  // onBound gets the ids of the scopes it binds, for the graph, and null when the details close.
  function DirectiveDetails({ state, directive, onBack, onScope, onEntry, onBound, onFlash, onHistory, onChanged }) {
    const { id } = directive;
    const operators = id.startsWith("op_");
    const history = useRead(() => (operators ? Promise.resolve({ steps: [] }) : STRATA_STORE.fetchItemHistory(id)), [id]);
    const binds = useRead(() => STRATA_STORE.fetchDirectiveBinds(id), [id]);
    const setIn = binds.body && binds.body.set_in;
    const seen = useRead(() => (setIn && !operators ? STRATA_STORE.fetchPerspective(setIn) : Promise.resolve(null)), [setIn]);
    const [writing, setWriting] = React.useState(false);
    const [asking, setAsking] = React.useState(null); // { act: "replace", text, subject } | { act: "retire" }
    const back = React.useRef(null);
    React.useEffect(() => { if (back.current) back.current.focus(); }, []);

    const bound = binds.body ? binds.body.scopes.map((s) => s.id) : null;
    React.useEffect(() => { onBound(bound); }, [bound && bound.join(" ")]);
    React.useEffect(() => () => onBound(null), []);

    const steps = history.body ? history.body.steps : [];
    const sent = steps.find((step) => step.step === "sent");
    const stored = steps.filter((step) => step.step === "stored").pop();
    const text = directive.text || (stored && stored.text) || (sent && sent.text);
    const notes = engineNotes(seen.body, id);
    const standing = binds.body && binds.body.standing;

    function done(words) {
      onFlash(words);
      onChanged(setIn);
      onBack();
    }
    // A refusal is shown in the dialog. It can mean that the directive was replaced or retired somewhere
    // else, so what is behind the dialog is read again.
    function confirm(reason) {
      const sent = asking.act === "replace"
        ? STRATA_STORE.supersedeDirective(setIn, id, { content: asking.text, subject: asking.subject, reason })
          .then((body) => (body.reason_kept === false ? "Replaced. The reason could not be kept." : "Directive replaced."))
        : STRATA_STORE.retireDirective(setIn, id, { reason }).then(() => "Directive retired.");
      return sent.then(done, (err) => {
        binds.again();
        history.again();
        onChanged(setIn);
        throw err;
      });
    }

    return (
      <div className="scope-directive">
        <button type="button" className="ds-link" ref={back} onClick={onBack}>← Back</button>
        {directive.subject && <h3 className="scope-heading">{directive.subject}</h3>}
        <p className="scope-text scope-full">{text || (history.body ? "Its text is not on record." : "…")}</p>
        {sent && stored && <DS.TextDiff sent={sent.text} stored={stored.text} />}
        {history.error && <DS.MessageBar title="Could not read what was sent.">{history.error}</DS.MessageBar>}

        <Part read={binds} what="which scopes it binds">
          {(body) => (
            <React.Fragment>
              <p>{body.standing ? boundText(body.scopes, body.set_in) : "It does not stand now, so it binds no scope."}</p>
              <p className="ds-muted">
                Set in <button type="button" className="ds-link" onClick={() => onScope(body.set_in)}>{nameOf(state, body.set_in)}</button>
                {body.by_operator && " by you, the operator"}
                {!operators && <React.Fragment> · <EntryId id={id} onEntry={body.set_in === directive.scopeId ? onEntry : undefined} /></React.Fragment>}
              </p>
            </React.Fragment>
          )}
        </Part>

        {seen.error && <DS.MessageBar title="Could not read the engine's notes on it.">{seen.error}</DS.MessageBar>}
        {notes.map((note) => <p key={note} className="scope-note"><b>The engine's note:</b> {note}</p>)}
        {!operators && onHistory && (
          <p><button type="button" className="ds-link" onClick={() => onHistory(id)}>Full history</button></p>
        )}

        {standing && operators && (
          <DS.Explain>
            You set this directive as the operator. Change it with <code>strata operator supersede {setIn} {id}</code>, or
            end it with <code>strata operator retire {setIn} {id}</code>.
          </DS.Explain>
        )}
        {standing && !operators && text && !writing && (
          <div className="ds-actions">
            <button type="button" className="ds-btn" onClick={() => setWriting(true)}>Replace…</button>
            <button type="button" className="ds-btn" onClick={() => setAsking({ act: "retire" })}>Retire…</button>
          </div>
        )}
        {standing && writing && (
          <ReplaceForm
            directive={{ ...directive, text }}
            onReady={(next) => setAsking({ act: "replace", ...next })} onCancel={() => setWriting(false)}
          />
        )}
        {asking && (
          <DS.ConfirmDialog
            title={asking.act === "replace" ? "Replace this directive?" : "Retire this directive?"}
            before={asking.act === "replace" && directive.subject ? `${directive.subject}: ${text}` : text}
            after={asking.act === "replace"
              ? `${asking.subject ? `${asking.subject}: ` : ""}${asking.text}`
              : "It stops binding agents. It is not deleted: the record keeps it."}
            needsReason
            confirmLabel={asking.act === "replace" ? "Replace directive" : "Retire directive"}
            onConfirm={confirm} onCancel={() => setAsking(null)}
          />
        )}
      </div>
    );
  }

  Object.assign(window.SCOPE_PARTS, { Holds, DirectiveDetails });
})();
