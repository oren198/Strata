// ─────────────────────────────────────────────────────────────────────
// Strata · the scope panel's Agents see and Publishes tabs.
//
// Agents see is GET /scopes/{id}/perspective, which is what the MCP server gives an agent of the scope:
// the layers in the engine's order, every text whole. A test compares the two, so nothing here may
// shorten, reorder or leave out a layer's text; `data-layer` and the scope-subject and scope-text
// classes mark them.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { useRead, Safe, Part, Long, plural, When, Stamp, nameOf, endsText, DirectiveRow, EntryId } = window.SCOPE_PARTS;

  // ── Agents see ─────────────────────────────────────────────────────
  function layerName(state, layer, scope) {
    const name = nameOf(state, layer.scope_id);
    if (layer.relation === "operator") return layer.scope_id === scope.id ? "You, the operator" : `You, the operator, at ${name}`;
    if (layer.relation === "self") return `${name}, this scope`;
    return layer.binding ? name : `Published by ${name}`;
  }

  function layerEmpty(layer) {
    if (layer.relation === "operator") return !(layer.operator_memory && (layer.operator_memory.directives || []).length);
    if (layer.relation === "self") {
      const s = layer.summary || {};
      return !(s.directives && s.directives.length) && !(s.context && s.context.trim());
    }
    if (layer.binding) return !(layer.directives || (layer.summary && layer.summary.directives) || []).length;
    return !(layer.publication && (layer.publication.items || []).length);
  }

  function emptyWeight(layer) {
    if (layer.relation === "self") return "no memory yet";
    return layer.binding ? "no directives" : "publishes nothing";
  }

  // How much of what an agent reads each layer is, drawn in the colours of the scopes. A publication
  // is lighter than a layer that binds; what the operator set has the text's own colour.
  function ShareBar({ state, layers, total, name }) {
    const shown = layers.filter((layer) => !layerEmpty(layer));
    const sum = shown.reduce((n, layer) => n + layer.token_estimate, 0);
    if (!total || !sum) return null;
    let x = 0;
    return (
      <svg className="scope-share" viewBox="0 0 100 4" preserveAspectRatio="none" role="img" aria-label="Share of each part">
        {shown.map((layer, i) => {
          const width = (layer.token_estimate / sum) * 100, at = x;
          x += width;
          const from = state.scopes.find((s) => s.id === layer.scope_id);
          return (
            <rect
              key={i} x={at} width={width} height="4"
              fill={layer.relation === "operator" || !from ? "var(--ink)" : from.color} fillOpacity={layer.binding ? 1 : 0.4}
            >
              <title>{`${name(layer)}: about ${plural(layer.token_estimate, "token")}`}</title>
            </rect>
          );
        })}
      </svg>
    );
  }

  const PARTS = [
    ["own_directives", "Own directives"], ["inherited", "Inherited directives"], ["operator", "Set by the operator"],
    ["context", "Context"], ["publications", "Published by other scopes"], ["notices", "Notices of changes"],
  ];
  function Sizes({ sizes }) {
    const row = (id, label, size) => ({ id, label, ...Object.fromEntries(["words", "bytes", "tokens"].map((k) => [k, formatNumber(size[k])])) });
    return (
      <DS.Section title="Size of each part" open={false}>
        <DS.Table
          columns={[
            { key: "label", label: "Part" }, { key: "words", label: "Words" }, { key: "bytes", label: "Bytes" }, { key: "tokens", label: "Tokens, about" },
          ]}
          rows={[...PARTS.filter(([id]) => sizes.parts[id]).map(([id, label]) => row(id, label, sizes.parts[id])), row("total", "Total", sizes.total)]}
        />
        <DS.Explain>
          This measures the memory alone: the same numbers as <code>strata perspective --sizes</code>. The estimate above also
          counts the form it is sent in.
        </DS.Explain>
      </DS.Section>
    );
  }

  const CHANGES = {
    published: "Published", amended: "Published text changed", withdrawn: "Withdrawn",
    directive_appended: "New directive", directive_superseded: "Directive replaced", directive_retired: "Directive retired",
    directive_restored: "Directive restored", operator_directive_changed: "Your directive changed",
    claim_corrected: "Found wrong, and corrected", claim_restored: "Restored after a correction",
    channel_removed: "Connection removed", chain_changed: "The scopes above it changed",
  };

  // A change of the fleet's structure is stored as JSON; its lines are what the scope is told.
  function afterText(change) {
    if (change.kind !== "chain_changed" && change.kind !== "channel_removed") return change.after;
    try {
      const said = JSON.parse(change.after);
      return (said.conflict_lines || said.notices || []).join("\n");
    } catch (err) {
      return change.after;
    }
  }

  function Waiting({ state, scope, changes }) {
    if (!changes.length) return null;
    const one = changes.length === 1;
    return (
      <DS.Section title="Changes its judge has not looked at yet" count={changes.length}>
        <p className="ds-muted">
          {plural(changes.length, "change")} {one ? "is" : "are"} waiting for {scope.name}'s judge. This is not a failure: it has not looked yet.
        </p>
        <Long items={changes}>
          {(change) => {
            const after = afterText(change);
            return (
              <li key={change.contribution_id || `${change.change_id} ${change.item_id}`}>
                <b>{CHANGES[change.kind] || change.kind}</b>{" "}
                <span className="ds-muted">
                  by {nameOf(state, change.source_scope_id)} · <When at={change.created_at} />
                  {change.item_id && !String(change.item_id).startsWith("op_") && <React.Fragment> · <code>{change.item_id}</code></React.Fragment>}
                </span>
                {change.before && <p className="scope-was"><span className="ds-muted">Before:</span> <span className="scope-before">{change.before}</span></p>}
                {after && <p className="scope-was"><span className="ds-muted">{change.before ? "After:" : "Now:"}</span> <span className="scope-after">{after}</span></p>}
                {!after && <p className="ds-muted">Nothing takes its place.</p>}
                {change.retirement && <p className="ds-muted">{[change.retirement.label, change.retirement.notice].filter(Boolean).join(": ")}</p>}
              </li>
            );
          }}
        </Long>
      </DS.Section>
    );
  }

  // Each kind of pending item, in the engine's order (pending.py), and what it is about: a note that was
  // sent, with its first words; the directive that a proposal names; and for the health of the memory
  // only numbers, which the reason already says in words.
  const ASKED = {
    memory_health: "Its memory has trouble taking notes in", declined: "The judge declined a note",
    not_stored: "Accepted, and not stored", retire_proposal: "A directive may no longer be needed",
    suggested_wording: "The judge suggests this wording", held_review: "Held for your review",
  };
  function aboutOf(about) {
    if (!about || typeof about !== "object") return { id: about };
    return { id: about.contribution_id || about.directive_id, text: about.text || about.content };
  }
  function Asked({ item }) {
    const { id, text } = aboutOf(item.about);
    return (
      <li>
        <b>{ASKED[item.kind] || String(item.kind).replace(/_/g, " ")}</b>
        {item.reason && <p className="scope-text">{item.reason}</p>}
        {text && <blockquote className="scope-quote">{text}</blockquote>}
        <p className="ds-muted">
          {id && !String(id).startsWith("op_") && <React.Fragment><code>{id}</code> · </React.Fragment>}<When at={item.since} />
          {item.escalated_at && <React.Fragment> · passed on to you <When at={item.escalated_at} /></React.Fragment>}
        </p>
        {item.how_to_handle && <p className="ds-muted">{item.how_to_handle}</p>}
      </li>
    );
  }

  // What a session of this scope is asked to settle before anything else.
  function Pending({ pending }) {
    if (!pending || !pending.items.length) return null;
    return (
      <DS.Section title="Asked of its next session" count={pending.count}>
        <Long items={pending.items}>
          {(item) => <Asked key={item.id} item={item} />}
        </Long>
        {pending.count > pending.items.length && (
          <p className="ds-muted">An agent is shown {pending.items.length} at a time; {formatNumber(pending.count)} are waiting.</p>
        )}
      </DS.Section>
    );
  }

  // Agents' reports about a directive the operator set. Reading them marks nothing.
  function Reports({ state, reports, onSeen }) {
    const [failed, setFailed] = React.useState(null);
    if (!reports.length) return null;
    const unread = reports.filter((r) => !r.seen_at).length;
    return (
      <DS.Section title={`Reports about it${unread ? `, ${formatNumber(unread)} unread` : ""}`} count={reports.length} open={unread > 0}>
        {failed && <DS.MessageBar title="Not marked.">{failed}</DS.MessageBar>}
        <Long items={reports}>
          {(r) => (
            <li key={r.id}>
              <span>{r.content}</span>
              <p className="ds-muted">
                {nameOf(state, r.reporter_scope_id)}{r.reporter_skill && `, ${r.reporter_skill}`} · session {r.reporter_session_id} · <When at={r.created_at} />
                {r.seen_at && " · seen"}
              </p>
              {!r.seen_at && (
                <button
                  type="button" className="ds-btn"
                  onClick={() => STRATA_STORE.markOperatorEvidenceSeen(r.id).then(() => { setFailed(null); onSeen(); }, (err) => setFailed(err.message))}
                >
                  Mark seen
                </button>
              )}
            </li>
          )}
        </Long>
      </DS.Section>
    );
  }

  function OperatorDirectives({ state, layer, onDirective }) {
    const evidence = useRead(() => STRATA_STORE.fetchOperatorEvidence(layer.scope_id, { all: true }), [layer.scope_id]);
    const reports = (evidence.body && evidence.body.evidence) || [];
    return (
      <React.Fragment>
        {evidence.error && <DS.MessageBar title="Could not read the reports about these.">{evidence.error}</DS.MessageBar>}
        <Directives layer={layer} directives={layer.operator_memory.directives || []} onDirective={onDirective}>
          {(d) => <Reports state={state} reports={reports.filter((r) => r.operator_item_id === d.id)} onSeen={evidence.again} />}
        </Directives>
      </React.Fragment>
    );
  }

  function Directives({ layer, directives, onDirective, children }) {
    if (!directives.length) return <p className="ds-muted">No directives.</p>;
    return (
      <Long items={directives}>
        {(d) => (
          <DirectiveRow
            key={d.id} subject={d.subject} text={d.content}
            onOpen={() => onDirective({ id: d.id, subject: d.subject, text: d.content, scopeId: layer.scope_id })}
          >
            {endsText(d.ends || d.end_condition) && <p className="ds-muted">{endsText(d.ends || d.end_condition)}</p>}
            {d.annotation && <p className="scope-note"><b>The engine's note:</b> {d.annotation}</p>}
            {d.flagged && <p className="scope-note"><b>Flagged:</b> {d.flagged.reason} · <When at={d.flagged.since} /></p>}
            {children && children(d)}
          </DirectiveRow>
        )}
      </Long>
    );
  }

  function OwnMemory({ layer, onDirective }) {
    const { summary, review = [], condensation: shortened } = layer;
    return (
      <React.Fragment>
        <Directives layer={layer} directives={summary.directives || []} onDirective={onDirective} />
        {summary.context
          ? <p className="scope-text scope-full">{summary.context}</p>
          : <p className="ds-muted">No context.</p>}
        {review.map((note) => <p key={`${note.id} ${note.status}`} className="ds-muted"><code>{note.id}</code> {note.text}</p>)}
        {shortened && shortened.context_contributions_absent > 0 && (
          <p className="ds-muted">
            {plural(shortened.context_contributions_absent, "accepted note")} {shortened.context_contributions_absent === 1 ? "is" : "are"} no
            longer here word for word: shortened or reworded.
          </p>
        )}
      </React.Fragment>
    );
  }

  function Received({ state, layer }) {
    const items = (layer.publication && layer.publication.items) || [];
    if (!items.length) return <p className="ds-muted">Publishes nothing.</p>;
    return (
      <Long items={items}>
        {(item) => (
          <li key={item.id}>
            <DS.KindTag kind={item.kind} />{" "}
            {item.subject && <React.Fragment><b className="scope-subject">{item.subject}</b>{" "}</React.Fragment>}
            <span className="scope-text">{item.content}</span>
            {relayAttribution(state, item) && <p className="ds-muted">{relayAttribution(state, item)}</p>}
          </li>
        )}
      </Long>
    );
  }

  function AgentsSee({ state, scope, news, onDirective }) {
    const read = useRead(() => STRATA_STORE.fetchPerspective(scope.id), [scope.id, news]);
    const name = (layer) => layerName(state, layer, scope);
    return (
      <Part read={read} what="what its agents see">
        {(body) => {
          const total = body.token_estimate_total;
          return (
            <React.Fragment>
              <p>Exactly what an agent bound to {scope.name} reads, in this order.</p>
              <ShareBar state={state} layers={body.layers} total={total} name={name} />
              <p className="ds-muted">About {plural(total, "token")} in total, a rough estimate.</p>
              <Safe><Pending pending={body.pending} /></Safe>
              <Safe><Waiting state={state} scope={scope} changes={body.input_changes || []} /></Safe>
              {body.layers.map((layer, i) => (
                <div key={`${layer.scope_id} ${layer.relation} ${i}`} data-layer={i}>
                  <DS.Section
                    open={layer.relation === "self"}
                    title={(
                      <React.Fragment>
                        {name(layer)}{" "}
                        <span className="scope-weight">
                          {layer.binding ? "binds" : "does not bind"} ·{" "}
                          {layerEmpty(layer) ? emptyWeight(layer) : (
                            <React.Fragment>
                              about {plural(layer.token_estimate, "token")}
                              {total > 0 && ` (${Math.round((layer.token_estimate / total) * 100)}%)`}
                            </React.Fragment>
                          )}
                        </span>
                      </React.Fragment>
                    )}
                  >
                    <Safe>{layer.relation === "operator" ? <OperatorDirectives state={state} layer={layer} onDirective={onDirective} />
                      : layer.relation === "self" ? <OwnMemory layer={layer} onDirective={onDirective} />
                        : layer.binding ? <Directives layer={layer} directives={layer.directives || (layer.summary && layer.summary.directives) || []} onDirective={onDirective} />
                          : <Received state={state} layer={layer} />}</Safe>
                  </DS.Section>
                </div>
              ))}
              {body.sizes && <Safe><Sizes sizes={body.sizes} /></Safe>}
            </React.Fragment>
          );
        }}
      </Part>
    );
  }

  // ── Publishes ──────────────────────────────────────────────────────
  // The scopes that read what this one publishes: its children, and the scopes that reference it.
  function readersOf(state, scope) {
    return [...new Set(state.edges.filter((e) => e.to === scope.id).map((e) => e.from))]
      .map((id) => state.scopes.find((s) => s.id === id)).filter(Boolean);
  }

  // An anchor is "directive:<id>" or "subject:<text>" (ADR 0007 D1). The directive can also be one of a
  // scope above, whose entry is not in this record, so only this scope's own opens.
  function Anchor({ anchor, summary, onEntry }) {
    const at = anchor.indexOf(":"), kind = anchor.slice(0, at), rest = anchor.slice(at + 1);
    if (kind === "subject") return <React.Fragment>What it knows about “{rest}”</React.Fragment>;
    if (kind !== "directive") return <code>{anchor}</code>;
    const d = summary && summary.directives.find((one) => one.id === rest);
    if (!d) return <React.Fragment>Directive <code>{rest}</code></React.Fragment>;
    return <React.Fragment>{d.subject && <b>{d.subject}: </b>}{d.content} · <EntryId id={rest} onEntry={onEntry} /></React.Fragment>;
  }

  function RestsOn({ anchors, summary, onEntry }) {
    if (!anchors || !anchors.length) return null;
    return (
      <div className="ds-muted">
        Rests on
        <ul className="scope-rests">
          {anchors.map((anchor) => <li key={anchor}><Anchor anchor={anchor} summary={summary} onEntry={onEntry} /></li>)}
        </ul>
      </div>
    );
  }

  // How a correction found the item it withdrew (CorrectionWithdrawalRow.method).
  const NOT_SAID = {
    unresolved_overflow: "more items than the judge reads at once, so it did not get to this one",
    unresolved_unreadable: "the judge gave no answer that could be read",
  };

  const FOUND_BY = {
    verbatim: "it says the same, word for word",
    "judge carries": "the judge found the same claim in it",
    "relay cascade": "it passed on an item that was withdrawn",
  };

  // published: every act of the scope, for the text of the item that a row withdrew.
  function Corrections({ scope, read, published, onFlash, onChanged }) {
    const [asking, setAsking] = React.useState(null); // { act: "restore" | "keep", row }
    const rows = read.body ? read.body.withdrawals || [] : [];
    const unresolved = read.body ? read.body.unresolved || [] : [];

    function itemText(row) {
      const was = published && published.acts.find((act) => act.id === row.act.withdraws);
      return (was && was.content) || row.act.withdraws;
    }
    function whyText(row) {
      return row.correction ? ` It rested on this, which was found wrong: “${row.correction.corrected_claim_content}”` : "";
    }
    function confirm(reason) {
      const id = asking.row.act.withdraws;
      const sent = asking.act === "keep"
        ? STRATA_STORE.acknowledgeCorrectionWithdrawal(scope.id, id).then(() => "Kept withdrawn.")
        : STRATA_STORE.restoreCorrectionWithdrawal(scope.id, id, { reason }).then((body) => (body.decision === "accept"
          ? "Restored: the item is back under its original id."
          : "The scope's judge declined, so the item stays withdrawn."));
      return sent.then((words) => {
        onFlash(words);
        setAsking(null);
        read.again();
        onChanged();
      });
    }

    return (
      <Part read={read} what="what corrections withdrew">
        {() => (
          <React.Fragment>
            {rows.length > 0 && (
              <DS.Section title="Withdrawn by a correction" count={rows.length}>
                <Long items={rows}>
                  {(row) => (
                    <li key={row.act.id}>
                      <p>{itemText(row)}</p>
                      {row.correction && (
                        <React.Fragment>
                          <p><span className="ds-muted">Refuted claim:</span> {row.correction.corrected_claim_content}</p>
                          <p><span className="ds-muted">Corrected by:</span> {row.correction.correcting_content}</p>
                        </React.Fragment>
                      )}
                      <p className="ds-muted">
                        Withdrawn <When at={row.act.created_at} /> · {FOUND_BY[row.method] || row.method} · {plural(row.reader_count, "reader")} told · <code>{row.act.withdraws}</code>
                        {row.correction && <React.Fragment> · change <code>{row.correction.change_id}</code></React.Fragment>}
                      </p>
                      <div className="ds-actions">
                        <button type="button" className="ds-btn" onClick={() => setAsking({ act: "restore", row })}>Restore…</button>
                        <button type="button" className="ds-btn" onClick={() => setAsking({ act: "keep", row })}>Keep withdrawn…</button>
                      </div>
                    </li>
                  )}
                </Long>
              </DS.Section>
            )}
            {unresolved.length > 0 && (
              <DS.Section title="Published, and the judge could not say whether a correction touches it" count={unresolved.length}>
                <Long items={unresolved}>
                  {(row) => <li key={row.id}><code>{row.item_id}</code> <span className="ds-muted">{NOT_SAID[row.outcome] || row.outcome}</span></li>}
                </Long>
              </DS.Section>
            )}
            {asking && (
              <DS.ConfirmDialog
                title={asking.act === "keep" ? "Keep this item withdrawn?" : "Restore this item?"}
                before={`Withdrawn: “${itemText(asking.row)}”${whyText(asking.row)}`}
                after={asking.act === "keep"
                  ? "It stays withdrawn and leaves this list, so it can't be restored from here any more."
                  : "Published again under its original id, and the readers who were told it is wrong are told it is back."}
                needsReason={asking.act === "restore"}
                confirmLabel={asking.act === "keep" ? "Keep withdrawn" : "Restore"} onConfirm={confirm} onCancel={() => setAsking(null)}
              />
            )}
          </React.Fragment>
        )}
      </Part>
    );
  }

  function by(rows, key) {
    const out = new Map();
    for (const row of rows || []) out.set(row[key], [...(out.get(row[key]) || []), row]);
    return out;
  }

  // Every publish and withdraw, newest first, each with what became of it.
  function Acts({ state, body, summary, onEntry }) {
    const acts = new Map(body.acts.map((act) => [act.id, act]));
    const states = by(body.act_states, "act_id"), judged = by(body.judgments, "act_id"), tries = by(body.judgment_attempts, "act_id");
    return (
      <Long items={[...body.acts].reverse()}>
        {(act) => {
          const [standing] = states.get(act.id) || [], [judgment] = judged.get(act.id) || [];
          const was = act.withdraws && acts.get(act.withdraws);
          const label = pubStateWords(act, standing).label;
          return (
            <li key={act.id}>
              <details className="scope-more">
                <summary>
                  <b>{label}</b>{" "}
                  <span>{act.act === "withdraw" ? (was ? was.content : act.withdraws) : act.content}</span>{" "}
                  <span className="ds-muted"><When at={act.created_at} /></span>
                </summary>
                {relayAttribution(state, act) && <p className="ds-muted">{relayAttribution(state, act)}</p>}
                {standing && standing.state === "mechanical" && <p className="ds-muted">{pubMechanicalSentence(act)}</p>}
                {standing && standing.state === "judge_failed" && <p className="ds-tone-bad">{pubJudgeFailedSentence(tries.get(act.id))}</p>}
                {judgment && judgment.reasoning && <p><b>What the judge said:</b> {judgment.reasoning}</p>}
                <RestsOn anchors={act.anchors} summary={summary} onEntry={onEntry} />
                <p className="ds-muted">
                  <code>{act.id}</code>{act.withdraws && <React.Fragment> · withdraws <code>{act.withdraws}</code></React.Fragment>}
                  {" "}· session {act.proposer.session_id} · <Stamp at={act.created_at} />
                </p>
              </details>
            </li>
          );
        }}
      </Long>
    );
  }

  function Publishes({ state, scope, summary, news, onScope, onEntry, onFlash }) {
    const now = useRead(() => STRATA_STORE.fetchScopePublication(scope.id), [scope.id, news]);
    const acts = useRead(() => STRATA_STORE.fetchScopePublicationRecord(scope.id), [scope.id, news]);
    const corrections = useRead(() => STRATA_STORE.fetchCorrectionWithdrawals(scope.id), [scope.id, news]);
    const readers = readersOf(state, scope);
    return (
      <React.Fragment>
        {readers.length === 0 ? <p>No scope reads what this one publishes.</p> : (
          <p>
            Read by {readers.map((s, i) => (
              <React.Fragment key={s.id}>
                {i > 0 && (i === readers.length - 1 ? " and " : ", ")}
                <button type="button" className="ds-link" onClick={() => onScope(s.id)}>{s.name}</button>
              </React.Fragment>
            ))}. It goes one step only, unless a reader publishes it again.
          </p>
        )}
        <Part read={now} what="what it publishes">
          {(body) => (
            <DS.Section title="Publishes now" count={body.items.length}>
              {body.items.length === 0 ? <p className="ds-muted">Nothing. Its readers see that it is empty.</p> : (
                <Long items={body.items}>
                  {(item) => (
                    <li key={item.id}>
                      <DS.KindTag kind={item.kind} />{" "}
                      {item.subject && <b>{item.subject} </b>}<span>{item.content}</span>
                      {relayAttribution(state, item) && <p className="ds-muted">{relayAttribution(state, item)}</p>}
                      <RestsOn anchors={item.anchors} summary={summary} onEntry={onEntry} />
                      <p className="ds-muted">Published <When at={item.published_at} /> · <code>{item.id}</code></p>
                    </li>
                  )}
                </Long>
              )}
            </DS.Section>
          )}
        </Part>
        <Corrections scope={scope} read={corrections} published={acts.body} onFlash={onFlash} onChanged={() => { now.again(); acts.again(); }} />
        <Part read={acts} what="what it published before">
          {(body) => (
            <DS.Section title="Earlier acts" count={body.acts.length} open={false}>
              {body.acts.length === 0
                ? <p className="ds-muted">Nothing has been published from this scope yet.</p>
                : <Acts state={state} body={body} summary={summary} onEntry={onEntry} />}
            </DS.Section>
          )}
        </Part>
      </React.Fragment>
    );
  }

  Object.assign(window.SCOPE_PARTS, { AgentsSee, Publishes });
})();
