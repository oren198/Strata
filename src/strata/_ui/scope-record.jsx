// ─────────────────────────────────────────────────────────────────────
// Strata · the scope panel's Record tab: everything the scope was ever sent, newest first, with what
// became of each entry, and what left its memory. The record is read a page at a time, so a filter
// works on the entries read so far and says so.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const { useRead, safeRow, Part, Long, plural, When, nameOf, endsText, EntryId, leftText } = window.SCOPE_PARTS;
  const PAGE = 50;

  // A verdict that a person had to look at says more than the verdict does (ADR 0018).
  const REVIEW = { held: "Held for your review", rejected: "Turned down in review", lapsed: "Lapsed while it was held" };

  // ── The engine's own entries ───────────────────────────────────────
  // The engine writes to the record too: a notice when something that the scope reads has changed, and a
  // note about its own work. Their text is for the judge, in fixed forms (change_events._render_notice,
  // and the writers of ENGINE_NOTE_SUBJECT). Here they are said in plain words; what has another form is
  // shown as it is.
  const CHANGED = new RegExp(
    "^\\[Input change [^\\n]*\\]\\n- change: (\\w+)\\n- item: ([^\\n]*)\\n- source scope: ([^\\n]*)"
    + "\\n- before: ([\\s\\S]*?)\\n- after: ([\\s\\S]*?)((?:\\n- (?:corrected claim|notice|note): [^\\n]*)*)$",
  );
  const RESTORED = /^\[Restore [^\n]*\]\n[\s\S]*?\n- restored content:\n {4}([\s\S]*)$/;
  const NOT_TOLD = /^\[Change \S+ could not be delivered to scope (.+?): \w+ of (\S+)\. /;
  const NO_END = /^\[Operator cleared the end condition of \S+ \((.*), set by [^,]*\)\.\]$/;
  const SHORTENED = /^\[Condensed the context from (\d+) to (\d+) words before judging .*\. Notes dropped: (.*)\. Call .*\.\]$/;
  const COPIES = /^\[Manager refresh [\s\S]*parent splice were removed; /;
  const UNFINISHED = /^\[Amendment intent \S+ was not replayed: /;

  // The kind of a change: what happened, and which of the two texts it is about. `who` is the scope it
  // happened in, and `whose` is that with an s.
  const HAPPENED = {
    published: ({ who }) => `${who} published something`,
    amended: ({ who }) => `${who} changed what it publishes`,
    withdrawn: ({ who }) => `${who} withdrew what it had published`,
    directive_appended: ({ whose }) => `${whose} directive was added`,
    directive_superseded: ({ whose }) => `${whose} directive was replaced`,
    directive_retired: ({ whose }) => `${whose} directive was retired`,
    directive_restored: ({ whose }) => `${whose} directive was restored`,
    operator_directive_changed: ({ at, before, after }) => (
      `Your directive for ${at} was ${!after ? "retired" : before ? "replaced" : "added"}`
    ),
    claim_corrected: ({ who, before }) => `${who} found this wrong${before ? "" : ", and corrected it"}`,
    channel_removed: ({ at }) => `This scope no longer reads what ${at} publishes`,
    chain_changed: ({ at }) => `The scopes above ${at} changed`,
  };
  const ABOUT_BEFORE = ["withdrawn", "directive_retired", "claim_corrected"];
  const OF_STRUCTURE = ["channel_removed", "chain_changed"]; // whose two texts are not for people

  // The judge's own changes name only ids, and an operator's replacement puts the new id first.
  function textOf(written) {
    if (written.startsWith("(nothing — ") || /^c_\w+(, c_\w+)*$/.test(written)) return null;
    return written.replace(/^c_\w+: /, "");
  }

  // { text, before, corrected, lines, item }: what happened in one sentence, and what more there is to say.
  function changeInWords(state, scope, content) {
    const [, kind, item, source, was, now, rest] = CHANGED.exec(content) || [];
    const say = HAPPENED[kind];
    if (!say) return null;
    const own = source === scope.id, name = nameOf(state, source);
    const structure = OF_STRUCTURE.includes(kind);
    const before = structure ? null : textOf(was), after = structure ? null : textOf(now);
    const what = say({
      who: own ? "This scope" : name, whose: own ? "This scope's" : `${name}'s`, at: own ? "this scope" : name, before, after,
    });
    const text = ABOUT_BEFORE.includes(kind) || !after ? before : after;
    return {
      text: text ? `${what}: ${text}` : `${what}.`,
      before: text === before ? null : before,
      corrected: kind === "claim_corrected" ? after : null,
      lines: [...rest.matchAll(/\n- notice: ([^\n]*)/g)].map((line) => line[1]),
      item: text || !item.startsWith("c_") ? null : item,
    };
  }

  function noteInWords(state, content) {
    const [, scopeId, item] = NOT_TOLD.exec(content) || [];
    if (scopeId) return `${nameOf(state, scopeId)} was not told that ${item} changed, so it still goes by what it knew.`;
    const [, end] = NO_END.exec(content) || [];
    if (end) return `You, the operator, removed when a directive ends, so it stands until it is retired. It was: ${end}.`;
    const [, from, to, dropped] = SHORTENED.exec(content) || [];
    if (from) {
      const lost = dropped === "none" ? "No note was dropped." : `${plural(dropped.split(", ").length, "note")} dropped: ${dropped}.`;
      return `The context was shortened from ${formatNumber(Number(from))} to ${formatNumber(Number(to))} words, to fit its budget. ${lost}`;
    }
    if (UNFINISHED.test(content)) return "A change that was interrupted could not be finished, so part of it may be missing. The command strata doctor says more.";
    return null;
  }

  // What the engine wrote, in plain words, or null for what someone sent.
  function engineSays(state, scope, { contribution, standing }) {
    const note = !!standing && standing.state === "note";
    if (!note && contribution.subject !== "manager-refresh") return null;
    const { content } = contribution;
    const [, restored] = RESTORED.exec(content) || [];
    const said = note ? noteInWords(state, content)
      : restored ? `Restored, because the correction of it was wrong: ${restored.trim()}`
        : COPIES.test(content) ? "Copies of directives from the scopes above were taken out of this scope's own memory. They still reach it from there."
          : null;
    const text = said || content.replace(/^\[([^\]]*)\]$/, "$1");
    return { lines: [], ...((!note && changeInWords(state, scope, content)) || { text }) };
  }

  // One place decides an entry's words, its tone and its filters. A notice stays "pending" in the record
  // when the judge has looked at it, so `waiting` has the ids of those it has not looked at yet.
  function wordsFor(entry, waiting) {
    const { contribution, standing, judgment, attempts } = entry;
    const review = judgment && REVIEW[judgment.disposition];
    const looked = entry.engine && standing && standing.state === "pending" && !waiting.has(contribution.id);
    const label = looked ? "Notice of a change" : stateWords(standing, attempts, contribution.subject).label;
    const kind = review ? (judgment.disposition === "held" ? "waiting" : "declined")
      : looked || (standing && standing.state === "note") ? "note"
        : standing && standing.state === "dismissed" ? "dismissed"
          : standing && standing.state === "judged" ? (standing.decision === "decline" ? "declined" : "accepted")
            : "waiting";
    const tone = standing && standing.state === "judge_failed" ? "bad" : { accepted: "ok", declined: "warn" }[kind] || "info";
    return { label: review || label, kind, tone };
  }

  const FILTERS = [
    { id: "all", label: "All", fits: () => true },
    { id: "accepted", label: "Accepted", fits: (e) => e.words.kind === "accepted" },
    { id: "declined", label: "Declined", fits: (e) => e.words.kind === "declined" },
    { id: "waiting", label: "Waiting", fits: (e) => e.words.kind === "waiting" },
    { id: "removed", label: "Removed" },
    { id: "replaces", label: "Replacements", fits: (e) => !!e.contribution.supersedes },
    { id: "refresh", label: "Refresh pending", fits: (e) => e.words.label === "Refresh pending" },
    { id: "notes", label: "Engine notes", fits: (e) => e.words.kind === "note" },
  ];

  function group(rows, key) {
    const out = new Map();
    for (const row of rows || []) {
      if (!out.has(row[key])) out.set(row[key], []);
      out.get(row[key]).push(row);
    }
    return out;
  }

  // The pages read so far as one list. An entry that arrives while the person reads moves the pages
  // along, so each is kept once.
  function entriesOf(pages, read) {
    const seen = new Map();
    for (const page of pages) {
      const states = group(page.contribution_states, "contribution_id"), judgments = group(page.judgments, "contribution_id");
      const attempts = group(page.judgment_attempts, "contribution_id");
      for (const contribution of page.contributions) {
        if (seen.has(contribution.id)) continue;
        const [standing] = states.get(contribution.id) || [], [judgment] = judgments.get(contribution.id) || [];
        seen.set(contribution.id, read({ contribution, standing, judgment, attempts: attempts.get(contribution.id) || [] }));
      }
    }
    return [...seen.values()];
  }

  // The record keeps an end condition as JSON.
  function endsOf(contribution) {
    if (!contribution.ends) return null;
    try {
      return endsText(typeof contribution.ends === "string" ? JSON.parse(contribution.ends) : contribution.ends);
    } catch (err) {
      return contribution.ends;
    }
  }

  // One entry can replace several: their ids, with commas between (supersedes.py).
  function replacedBy(contribution) {
    return (contribution.supersedes || "").split(",").map((id) => id.trim()).filter(Boolean);
  }

  // ── One entry ──────────────────────────────────────────────────────
  // What an outcome or a replacement is about: the text of the other entry, when this scope has it.
  function About({ label, id, scopeId, onEntry }) {
    const read = useRead(() => (id.startsWith("c_") ? STRATA_STORE.fetchRecordEntry(scopeId, id).catch(() => null) : Promise.resolve(null)), [id]);
    return (
      <div className="ds-muted">
        {label} <EntryId id={id} onEntry={onEntry} />
        {read.body && <blockquote className="scope-quote">{read.body.contribution.content}</blockquote>}
      </div>
    );
  }

  // What left with a write, beside the closest sentence of the text that replaced it. The engine finds
  // the pairs by likeness and does not say which is a rewording, so neither does this.
  function Pairs({ sentences }) {
    return (sentences || []).filter((pair) => pair.text).map((pair, i) => (
      <dl key={i} className="scope-pair">
        <dt>Before</dt><dd>{pair.text}</dd>
        <dt>Closest now</dt><dd>{pair.closest_new || "Nothing close to it."}</dd>
      </dl>
    ));
  }

  // What the engine wrote about a change. A change that names its directive only by id is read here.
  function EngineEntry({ entry }) {
    const { contribution: c, engine } = entry;
    const named = useRead(() => (engine.item ? STRATA_STORE.fetchItemHistory(engine.item).catch(() => null) : Promise.resolve(null)), [engine.item]);
    const steps = (named.body && named.body.steps) || [];
    const said = steps.filter((step) => step.text && (step.step === "sent" || step.step === "stored")).pop();
    return (
      <div className="scope-entry">
        <p className="scope-full">{engine.text}</p>
        {said && <blockquote className="scope-quote">{said.text}</blockquote>}
        {engine.before && <p><span className="ds-muted">Before:</span> <span className="scope-before">{engine.before}</span></p>}
        {engine.corrected && <p><span className="ds-muted">Corrected by:</span> {engine.corrected}</p>}
        {engine.lines.map((line) => <p key={line} className="scope-note">{line}</p>)}
        <DS.Section title="As the engine wrote it" open={false}><p className="scope-full">{c.content}</p></DS.Section>
        <p className="ds-muted">Written by the engine · {absoluteTime(c.created_at)} · <code>{c.id}</code></p>
      </div>
    );
  }

  function Entry({ state, scope, entry, drops, removed, onEntry }) {
    const { contribution: c, standing, judgment, attempts } = entry;
    // The older mark of a shortened note, for a write whose lines were not recorded.
    const versions = new Set(removed.map((row) => row.version));
    const older = drops.filter((d) => !versions.has(d.summary_version));
    return (
      <div className="scope-entry">
        <p className="scope-full">{c.content}</p>
        {standing && standing.state === "judge_failed" && <p className="ds-tone-bad">{judgeFailedSentence(standing, attempts)}</p>}
        {judgment && <p><b>What the judge said:</b> {judgment.notes || "No notes recorded."}</p>}
        {replacedBy(c).map((id) => <About key={id} label="Replaces" id={id} scopeId={scope.id} onEntry={onEntry} />)}
        {c.acted_on && <About label="Outcome for" id={c.acted_on} scopeId={scope.id} onEntry={onEntry} />}
        {c.acted_on_operator_item && <About label="Outcome for your directive" id={c.acted_on_operator_item} scopeId={scope.id} onEntry={onEntry} />}
        {c.fulfils && <About label="Fulfils" id={c.fulfils} scopeId={scope.id} onEntry={onEntry} />}
        {c.adopted_from && <About label="Adopts the proposal" id={c.adopted_from} scopeId={scope.id} onEntry={onEntry} />}
        {c.raised_from && <p className="ds-muted">Raised by the engine, from <code>{c.raised_from}</code> in another scope</p>}
        {endsOf(c) && <p className="ds-muted">{endsOf(c)}</p>}
        {removed.map((row) => (
          <div key={`${row.id} ${row.version}`}>
            <p className="ds-muted">{leftText(row.removed_by, row.kind)} at version {row.version}, <When at={row.created_at} />{row.reason && `: ${row.reason}`}</p>
            <Pairs sentences={row.sentences} />
          </div>
        ))}
        {older.map((d) => (
          <p key={d.id} className="ds-muted">
            Shortened or reworded at version {d.summary_version}: {d.state_at_drop}, {formatNumber(d.words_before)} words
            became {formatNumber(d.words_after)}, with a budget of {formatNumber(d.budget)}.
          </p>
        ))}
        {attempts.length > 0 && (
          <div className="ds-muted">
            Failed attempts
            <ul className="scope-rests">
              {attempts.map((a) => <li key={a.id}>{absoluteTime(a.attempted_at)}: {a.error_class}{a.message && `: ${a.message}`}</li>)}
            </ul>
          </div>
        )}
        <p className="ds-muted">
          Sent by {nameOf(state, c.contributor.scope_id)}{c.contributor.skill && `, ${c.contributor.skill}`} · session {c.contributor.session_id}
          {" "}· {absoluteTime(c.created_at)} · <code>{c.id}</code>
        </p>
        {c.received_via && <p className="ds-muted" data-testid="received-via">{receivedViaMark(c.received_via)}</p>}
      </div>
    );
  }

  function EntryRow({ entry, open, onToggle, children }) {
    const { contribution: c, words, engine } = entry;
    return (
      <li>
        <button type="button" className="scope-open" aria-expanded={open} onClick={onToggle}>
          <DS.StateLabel state={words.tone}>{words.label}</DS.StateLabel>{" "}
          <span className="ds-muted">{c.subject && !engine && `${c.subject} · `}<When at={c.created_at} /></span>
          {!open && <span className="scope-brief">{engine ? engine.text : c.content}</span>}
        </button>
        {open && children}
      </li>
    );
  }

  function Removed({ rows, onEntry }) {
    if (!rows.length) return <p className="ds-muted">Nothing has left this scope's memory since version 1.25, when removals began to be recorded.</p>;
    return (
      <Long items={rows}>
        {(row) => (
          <li key={`${row.id} ${row.version}`}>
            <p>
              <b>{leftText(row.removed_by, row.kind)}</b>{" "}
              <span className="ds-muted">{row.kind === "directive" ? "Directive" : "Context"} · version {row.version} · <When at={row.created_at} /></span>
            </p>
            {row.text ? <p className="scope-full">{row.text}</p> : (
              <p>
                <span className="ds-muted">What left was not recorded before version 1.25.</span>
                {row.note_text && <React.Fragment> The note as sent: {row.note_text}</React.Fragment>}
              </p>
            )}
            {row.reason && <p className="ds-muted">{row.reason}</p>}
            <Pairs sentences={row.sentences} />
            {row.rests_on.some((id) => id.startsWith("c_")) && (
              <p className="ds-muted scope-ids">
                From {row.rests_on.filter((id) => id.startsWith("c_")).map((id) => <EntryId key={id} id={id} onEntry={onEntry} />)}
              </p>
            )}
          </li>
        )}
      </Long>
    );
  }

  const NONE_OLDER = { pages: [], busy: false, error: null };

  // ── The tab ────────────────────────────────────────────────────────
  // focus: the id of one entry to show by itself, when a link led to it.
  function Record({ state, scope, news, focus, onEntry }) {
    const [older, setOlder] = React.useState(NONE_OLDER);
    // Older pages continue from the first one, so it is not read again under them: the person is told
    // that there is something newer instead.
    const at = React.useRef(news);
    if (!older.pages.length) at.current = news;
    const first = useRead(() => STRATA_STORE.fetchScopeRecord(scope.id, { limit: PAGE }), [scope.id, at.current]);
    const [filter, setFilter] = React.useState("all");
    const [open, setOpen] = React.useState(null);
    const removals = useRead(() => STRATA_STORE.fetchRemovals(scope.id), [scope.id, news]);
    const quiet = useRead(() => STRATA_STORE.fetchScopeDeclines(scope.id, { limit: 1 }), [scope.id, news]);
    const one = useRead(() => (focus ? STRATA_STORE.fetchRecordEntry(scope.id, focus) : Promise.resolve(null)), [scope.id, focus, news]);

    // What agents of this scope read also lists the changes that its judge has not looked at yet.
    const sees = useRead(() => STRATA_STORE.fetchPerspective(scope.id), [scope.id, news]);
    const waiting = new Set(((sees.body && sees.body.input_changes) || []).map((change) => change.contribution_id));
    function read(entry) {
      const known = { ...entry, engine: engineSays(state, scope, entry) };
      return { ...known, words: wordsFor(known, waiting) };
    }

    const removedRows = removals.body ? [...removals.body.removals].reverse() : [];
    function details(entry) {
      if (entry.engine) return <EngineEntry entry={entry} />;
      const id = entry.contribution.id;
      const drops = ((first.body && first.body.condensation_drops) || []).filter((d) => d.contribution_id === id);
      const removed = removedRows.filter((row) => row.kind === "context_line" && row.rests_on.includes(id));
      return <Entry state={state} scope={scope} entry={entry} drops={drops} removed={removed} onEntry={onEntry} />;
    }

    if (focus) {
      return (
        <React.Fragment>
          <button type="button" className="ds-link" onClick={() => onEntry(null)}>← The whole record</button>
          <Part read={one} what="this entry">
            {(body) => {
              if (!body) return null;
              const entry = read({ contribution: body.contribution, standing: body.state, judgment: body.judgment, attempts: body.judgment_attempts || [] });
              const { words } = entry;
              return (
                <div data-entry={focus}>
                  <p>
                    <DS.StateLabel state={words.tone}>{words.label}</DS.StateLabel>{" "}
                    {!entry.engine && <span className="ds-muted">{body.contribution.subject}</span>}
                  </p>
                  {first.body || first.error ? details(entry) : <DS.Loading />}
                  {body.in_summary === false && body.dropped_at && (
                    <p className="ds-muted">It is no longer in memory. It left <When at={body.dropped_at} />.</p>
                  )}
                </div>
              );
            }}
          </Part>
        </React.Fragment>
      );
    }

    return (
      <Part read={first} what="the record">
        {(body) => {
          const pages = [body, ...older.pages];
          const last = older.pages.length ? pages[pages.length - 1] : body;
          const entries = entriesOf(pages, read);
          const total = body.page.total, more = last.page.next_before_id;
          const picked = FILTERS.find((f) => f.id === filter);
          const shown = picked.fits ? entries.filter(picked.fits) : [];
          const silent = quiet.body && quiet.body.mechanical_declines;
          function load() {
            setOlder((was) => ({ ...was, busy: true, error: null }));
            STRATA_STORE.fetchScopeRecord(scope.id, { limit: PAGE, before_id: more }).then(
              (page) => setOlder((was) => ({ pages: [...was.pages, page], busy: false, error: null })),
              (err) => setOlder((was) => ({ ...was, busy: false, error: err.message })),
            );
          }
          return (
            <React.Fragment>
              <p className="ds-muted">
                {plural(total, "entry", "entries")} in all, newest first. Nothing here is ever edited or deleted.
              </p>
              {at.current !== news && (
                <p>
                  This scope has learned something since.{" "}
                  <button type="button" className="ds-link" onClick={() => setOlder(NONE_OLDER)}>Read the newest entries</button>
                </p>
              )}
              <DS.FilterChips
                label="Show" active={filter} onPick={(id) => { setFilter(id); setOpen(null); }}
                items={FILTERS.map(({ id, label, fits }) => ({
                  id, label,
                  // A count is shown only when it is of the whole record.
                  count: fits ? (more ? undefined : entries.filter(fits).length) : removals.body ? removedRows.length : undefined,
                }))}
              />
              {filter === "removed" ? (
                <Part read={removals} what="what left this scope">{() => <Removed rows={removedRows} onEntry={onEntry} />}</Part>
              ) : (
                <React.Fragment>
                  {entries.length === 0 && <p>Nothing has been sent to this scope yet.</p>}
                  {entries.length > 0 && (filter !== "all" || more) && (
                    <p className="ds-muted">
                      {filter === "all"
                        ? `The newest ${formatNumber(entries.length)} are shown.`
                        : `${formatNumber(shown.length)} of ${more ? `the newest ${formatNumber(entries.length)}` : `all ${formatNumber(entries.length)}`} fit.`}
                    </p>
                  )}
                  <ul className="scope-rows">
                    {shown.map((entry, i) => safeRow(() => {
                      const id = entry.contribution.id;
                      return (
                        <EntryRow key={id} entry={entry} open={open === id} onToggle={() => setOpen(open === id ? null : id)}>
                          {details(entry)}
                        </EntryRow>
                      );
                    }, i))}
                  </ul>
                  {older.error && <DS.MessageBar title="Could not read older entries.">{older.error}</DS.MessageBar>}
                  {more && <button type="button" className="ds-btn" disabled={older.busy} onClick={load}>Load older entries</button>}
                </React.Fragment>
              )}
              {sees.error && <DS.MessageBar title="Could not read which changes its judge has not looked at yet.">{sees.error}</DS.MessageBar>}
              {(filter === "all" || filter === "declined") && silent && (
                <p className="ds-muted">
                  Separately: {plural(silent.sessions_that_read_and_recorded_nothing, "session")} read this scope in the
                  last {silent.window_days} days and recorded nothing.
                </p>
              )}
              {(filter === "all" || filter === "declined") && quiet.error && (
                <DS.MessageBar title="Could not count the sessions that recorded nothing.">{quiet.error}</DS.MessageBar>
              )}
            </React.Fragment>
          );
        }}
      </Part>
    );
  }

  Object.assign(window.SCOPE_PARTS, { Record });
})();
