// ─────────────────────────────────────────────────────────────────────
// Strata · a scope's settings in the About tab, and the fleet automation
// mode summary shared with the graph bar and list view (#318, C2 + C3).
//
// Reads effective_settings from GET /scopes; writes go through the existing
// POST /fleet/apply (change_type: "set_setting") as operator only.
// ─────────────────────────────────────────────────────────────────────

(function () {
  const AUTOMATION_RANK = { auto: 0, supervised: 1, manual: 2 };
  const AUTOMATION_MODES = [
    {
      id: "auto",
      label: "Auto",
      explain: "A new directive applies as soon as the judge accepts it, and so does one that replaces another.",
    },
    {
      id: "supervised",
      label: "Supervised",
      explain: "A new directive applies when the judge accepts it; one that replaces or retires another is held for you.",
    },
    {
      id: "manual",
      label: "Manual",
      explain: "A new directive the judge accepts is held for you and binds nothing until you approve it.",
    },
  ];
  const MODE_BY_ID = Object.fromEntries(AUTOMATION_MODES.map((m) => [m.id, m]));

  // C3 per-scope settings, grouped into two pairs with the labels settings_view.py uses.
  const C3_PAIRS = [
    {
      id: "directive-size",
      heading: "Directive size alerts",
      keys: [
        { key: "directive_warn_words", label: "Warn when directives pass", unit: "words", singular: "word" },
        { key: "directive_alert_words", label: "Alert when directives pass", unit: "words", singular: "word" },
      ],
    },
    {
      id: "directive-forgetting",
      heading: "Directive forgetting",
      keys: [
        { key: "candidate_age_days", label: "Ask about a directive older than", unit: "days", singular: "day" },
        { key: "candidate_disuse_days", label: "Ask about a directive not used for", unit: "days", singular: "day" },
      ],
    },
  ];

  function hasAutomationData(state) {
    if (!state) return false;
    if (state.automation) return true;
    return (state.scopes || []).some((s) => s.effective_settings && s.effective_settings.automation);
  }

  function fleetModeOf(state) {
    return (state && state.automation) || "auto";
  }

  function scopeAutomationOf(scope, state) {
    const entry = scope && scope.effective_settings && scope.effective_settings.automation;
    if (entry && entry.value) return entry;
    return { value: fleetModeOf(state), source: state && state.automation ? "fleet" : "default" };
  }

  function automationSourceLabel(source, { inPanel = false } = {}) {
    if (source === "scope") return "set by the operator";
    if (source === "human_review") return "set by human_review";
    if (source === "fleet") return "the fleet's";
    return inPanel ? "default (the fleet sets none)" : "default";
  }

  function settingSourceLabel(source) {
    if (source === "scope") return "set by the operator";
    if (source === "fleet") return "the fleet's";
    return "default";
  }

  function modeCompareTag(mode, source, fleetMode) {
    if (mode !== fleetMode) {
      const relation = AUTOMATION_RANK[mode] < AUTOMATION_RANK[fleetMode] ? "looser" : "stricter";
      return `${relation} than the fleet's ${fleetMode}`;
    }
    if (source === "scope" || source === "human_review") return "same as the fleet's";
    return "";
  }

  function readOnlyFromLocation() {
    try {
      const hash = (window.location && window.location.hash) || "";
      const search = (window.location && window.location.search) || "";
      if (/(?:^|[#,])readonly(?:$|[,/])/.test(hash)) return true;
      if (/[?&]readonly=(?:1|true)(?:&|$)/.test(search)) return true;
    } catch (e) {
      return false;
    }
    return false;
  }

  function isReadOnly(state) {
    if (readOnlyFromLocation()) return true;
    if (state && state.read_only) return true;
    if (state && state.token_required && !(window.STRATA_STORE && window.STRATA_STORE.hasToken())) return true;
    return false;
  }

  function unitWords(value, unit, singular) {
    const n = Number(value);
    const label = n === 1 ? singular : unit;
    return `${formatNumber(n)} ${label}`;
  }

  // The fleet's automation mode is never shown alone: it always names its exceptions, or says
  // "with no exceptions".
  function FleetAutomationLine({ state, onScope }) {
    const fleetMode = fleetModeOf(state);
    const exceptions = (state.scopes || []).filter((s) => scopeAutomationOf(s, state).value !== fleetMode);
    if (exceptions.length === 0) {
      return (
        <React.Fragment>
          <strong>{fleetMode}</strong>, with no exceptions
        </React.Fragment>
      );
    }
    const count = `${exceptions.length} ${exceptions.length === 1 ? "scope" : "scopes"}`;
    return (
      <React.Fragment>
        <strong>{fleetMode}</strong>, except {count}:{" "}
        {exceptions.map((s, i) => {
          const m = scopeAutomationOf(s, state).value;
          return (
            <React.Fragment key={s.id}>
              {i > 0 && ", "}
              {onScope ? (
                <button type="button" className="ds-link" onClick={() => onScope(s.id)}>{s.name}</button>
              ) : (
                <span>{s.name}</span>
              )}
              {" "}
              <span className="ds-muted">({m})</span>
            </React.Fragment>
          );
        })}
      </React.Fragment>
    );
  }

  function ScopeSettingDialog({
    state, scope, edit, onClose, onSaved, onRefusedAuth,
  }) {
    const ref = React.useRef(null);
    const heading = React.useId();
    const fleetMode = fleetModeOf(state);
    const es = scope.effective_settings || {};
    const curAuto = scopeAutomationOf(scope, state);
    const hasHumanReview = Number(scope.human_review || 0) >= 1;

    const [step, setStep] = React.useState(edit.unset ? "confirm" : "choose");
    const [modeChoice, setModeChoice] = React.useState(curAuto.value);
    const [numInput, setNumInput] = React.useState(
      edit.key !== "automation" && es[edit.key] ? String(es[edit.key].value) : "",
    );
    const [inputError, setInputError] = React.useState(null);
    const [busy, setBusy] = React.useState(false);
    const [serverError, setServerError] = React.useState(null);

    React.useEffect(() => {
      const dialog = ref.current;
      if (dialog && dialog.showModal && !dialog.open) dialog.showModal();
    }, []);

    function close() {
      const dialog = ref.current;
      if (dialog && dialog.close && dialog.open) dialog.close();
      else onClose();
    }

    function goConfirm(ev) {
      ev.preventDefault();
      setInputError(null);
      setServerError(null);
      if (edit.key !== "automation") {
        const parsed = Number(numInput);
        if (!numInput.trim() || !Number.isInteger(parsed) || parsed < 1) {
          setInputError("Enter a whole number of at least 1.");
          return;
        }
      }
      setStep("confirm");
    }

    // Compute before / after / warnings / client-side refusal for confirm step
    function confirmDetails() {
      if (edit.key === "automation") {
        const beforeVal = curAuto.source === "human_review"
          ? "manual (set by human_review)"
          : `${curAuto.value} (${automationSourceLabel(curAuto.source)})`;
        let afterMode;
        let afterSource;
        if (edit.unset) {
          if (hasHumanReview) {
            afterMode = "manual";
            afterSource = "human_review";
          } else {
            afterMode = fleetMode;
            afterSource = state.automation ? "fleet" : "default";
          }
        } else {
          afterMode = modeChoice;
          afterSource = "scope";
        }
        const afterVal = afterSource === "human_review"
          ? "manual (set by human_review)"
          : `${afterMode} (${automationSourceLabel(afterSource)})`;

        const notes = [];
        const isLooserThanFleet = AUTOMATION_RANK[afterMode] < AUTOMATION_RANK[fleetMode];
        if (isLooserThanFleet) {
          notes.push({
            strong: true,
            text: `${scope.name} will be looser than the fleet's ${fleetMode}.`,
          });
        }
        if (MODE_BY_ID[afterMode]) {
          notes.push({ text: MODE_BY_ID[afterMode].explain });
        }
        if (hasHumanReview) {
          if (edit.unset) {
            notes.push({
              text: "Removes this scope's automation setting. Because human_review: 1 stays in fleet.yaml, this scope goes back to manual (set by human_review).",
            });
          } else if (afterMode === "auto") {
            notes.push({
              strong: true,
              text: "Replaces its human_review: 1 (which stays in fleet.yaml); directive changes in this scope no longer wait for a person. Unset automation to go back.",
            });
          } else if (afterMode === "supervised") {
            notes.push({
              strong: true,
              text: "Replaces its human_review: 1 (which stays in fleet.yaml); new directives in this scope no longer wait for a person, only retires and replacements do. Unset automation to go back.",
            });
          } else {
            notes.push({
              text: "Replaces its human_review: 1 (which stays in fleet.yaml), which no longer decides what is held there. Unset automation to go back to it.",
            });
          }
        }
        if (AUTOMATION_RANK[afterMode] < AUTOMATION_RANK[curAuto.value]) {
          notes.push({ text: "Changes already held for you stay held until you approve or reject them." });
        }
        return {
          title: edit.unset ? `Use the fleet's automation mode for ${scope.name}` : `Change automation mode for ${scope.name}`,
          before: beforeVal,
          after: afterVal,
          notes,
          refusal: null,
          payloadValue: edit.unset ? null : afterMode,
        };
      }

      // Numeric setting (summary_max_words or C3 keys)
      const current = es[edit.key] || { value: 0, source: "default" };
      const parsed = edit.unset ? null : Number(numInput);
      const beforeVal = `${unitWords(current.value, edit.unit, edit.singular)} (${settingSourceLabel(current.source)})`;
      const afterVal = edit.unset
        ? "the fleet's value (unset on this scope)"
        : `${unitWords(parsed, edit.unit, edit.singular)} (set by the operator)`;

      const notes = [];
      let refusal = null;

      if (edit.key === "summary_max_words") {
        if (!edit.unset) {
          if (parsed < current.value) {
            notes.push({ text: "Less room may shorten context on the next rewrite." });
          }
          if (parsed > 5000) {
            notes.push({ text: "Over 5,000 words is accepted with a warning." });
          }
        }
      }

      // C3 pair check: directive_alert_words must be strictly above directive_warn_words
      if (!edit.unset && edit.key === "directive_alert_words" && es.directive_warn_words) {
        const warnVal = Number(es.directive_warn_words.value);
        if (parsed <= warnVal) {
          refusal = `Alert threshold (${formatNumber(parsed)} words) must be above the warn threshold (${formatNumber(warnVal)} words) this scope would then have.`;
        }
      }
      if (!edit.unset && edit.key === "directive_warn_words" && es.directive_alert_words) {
        const alertVal = Number(es.directive_alert_words.value);
        if (alertVal <= parsed) {
          refusal = `Warn threshold (${formatNumber(parsed)} words) must be below the alert threshold (${formatNumber(alertVal)} words) this scope would then have.`;
        }
      }

      return {
        title: edit.unset ? `Use the fleet's setting for ${scope.name}` : `Change ${edit.label} for ${scope.name}`,
        before: beforeVal,
        after: afterVal,
        notes,
        refusal,
        payloadValue: parsed,
      };
    }

    async function submitConfirm(ev) {
      ev.preventDefault();
      const info = confirmDetails();
      if (busy || info.refusal) return;
      setBusy(true);
      setServerError(null);
      try {
        await window.STRATA_STORE.applyFleetSetting(scope.id, edit.key, info.payloadValue);
        close();
        onSaved(edit.unset ? "Setting removed; now using the fleet's value." : "Setting saved.");
      } catch (err) {
        const msg = (err && err.message) || "The server refused this change.";
        setServerError(msg);
        if (err && (err.status === 401 || err.status === 403) && onRefusedAuth) {
          onRefusedAuth();
        }
      } finally {
        setBusy(false);
      }
    }

    const info = step === "confirm" ? confirmDetails() : null;

    return (
      <dialog
        ref={ref}
        className="ds-dialog scope-settings-dialog"
        aria-labelledby={heading}
        onClose={onClose}
      >
        {step === "choose" ? (
          <form onSubmit={goConfirm}>
            <h2 className="ds-title" id={heading}>
              {edit.key === "automation"
                ? `Automation mode for ${scope.name}`
                : `${edit.label} for ${scope.name}`}
            </h2>
            {edit.key === "automation" ? (
              <React.Fragment>
                <p className="ds-muted">
                  The fleet's: <FleetAutomationLine state={state} />.
                </p>
                <div className="scope-setting-opts" role="radiogroup" aria-label="Automation mode">
                  {AUTOMATION_MODES.map((m) => {
                    const rel = m.id === fleetMode
                      ? ""
                      : AUTOMATION_RANK[m.id] < AUTOMATION_RANK[fleetMode]
                        ? `looser than the fleet's ${fleetMode}`
                        : `stricter than the fleet's ${fleetMode}`;
                    return (
                      <label key={m.id} className="scope-setting-opt">
                        <input
                          type="radio"
                          name="scope-automation-mode"
                          value={m.id}
                          checked={modeChoice === m.id}
                          onChange={() => setModeChoice(m.id)}
                        />
                        <span>
                          <strong>{m.label}</strong>
                          {rel && <React.Fragment> <span className="scope-setting-tag">{rel}</span></React.Fragment>}
                          <br />
                          <span className="ds-muted">{m.explain}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </React.Fragment>
            ) : (
              <React.Fragment>
                <label className="ds-field">
                  {edit.unit === "days" ? "Days" : "Words"}
                  <input
                    type="number"
                    min="1"
                    step="1"
                    value={numInput}
                    onChange={(ev) => setNumInput(ev.target.value)}
                  />
                </label>
                <p className="ds-muted">A whole number of at least 1.</p>
                {inputError && <p className="ds-tone-bad" role="alert">{inputError}</p>}
              </React.Fragment>
            )}
            <div className="ds-actions scope-dialog-actions">
              <button type="button" className="ds-btn" onClick={close}>Cancel</button>
              <button type="submit" className="ds-btn ds-btn-primary">Show what will change</button>
            </div>
          </form>
        ) : (
          <form onSubmit={submitConfirm}>
            <h2 className="ds-title" id={heading}>{info.title}</h2>
            <dl className="scope-confirm-diff">
              <dt>Now</dt>
              <dd>{info.before}</dd>
              <dt>After</dt>
              <dd>{info.after}</dd>
            </dl>
            {info.notes.map((n, i) => (
              <p key={i} className={n.strong ? "scope-confirm-callout" : "ds-muted"}>
                {n.strong ? <strong>{n.text}</strong> : n.text}
              </p>
            ))}
            {info.refusal && <p className="ds-tone-bad" role="alert">{info.refusal}</p>}
            {serverError && <p className="ds-tone-bad" role="alert">{serverError}</p>}
            <div className="ds-actions scope-dialog-actions">
              <button type="button" className="ds-btn" onClick={close}>Cancel</button>
              <button
                type="submit"
                className="ds-btn ds-btn-primary"
                disabled={busy || Boolean(info.refusal)}
              >
                {busy ? "Saving…" : "Confirm change"}
              </button>
            </div>
          </form>
        )}
      </dialog>
    );
  }

  function ScopeSettings({ state, scope, onScope, onRefreshFleet, onFlash }) {
    const [edit, setEdit] = React.useState(null);
    const [authRefused, setAuthRefused] = React.useState(false);

    const es = scope.effective_settings || {};
    const auto = scopeAutomationOf(scope, state);
    const budget = es.summary_max_words;
    const fleetMode = fleetModeOf(state);
    const cmp = modeCompareTag(auto.value, auto.source, fleetMode);
    const readOnly = isReadOnly(state) || authRefused;
    const counts = scope.counts;

    const presentC3Pairs = C3_PAIRS
      .map((pair) => ({
        ...pair,
        keys: pair.keys.filter((item) => es[item.key] !== undefined),
      }))
      .filter((pair) => pair.keys.length > 0);

    async function handleSaved(message) {
      setEdit(null);
      if (onRefreshFleet) await onRefreshFleet();
      if (onFlash) onFlash(message);
    }

    function actionButtons(spec, hasOwn) {
      if (readOnly) return null;
      return (
        <div className="ds-actions">
          <button
            type="button"
            className="ds-btn"
            onClick={() => setEdit({ ...spec, unset: false })}
          >
            Change
          </button>
          <button
            type="button"
            className="ds-btn"
            disabled={!hasOwn}
            onClick={() => setEdit({ ...spec, unset: true })}
          >
            Use the fleet's
          </button>
        </div>
      );
    }

    const cliCommands = [
      `strata fleet set ${scope.id} automation <mode>`,
      `strata fleet set ${scope.id} summary_max_words <number>`,
      ...presentC3Pairs.flatMap((pair) =>
        pair.keys.map((item) => `strata fleet set ${scope.id} ${item.key} <number>`),
      ),
    ];

    return (
      <DS.Section title="Settings for this scope">
        {!readOnly && (
          <p className="ds-muted">Only you, the operator, can change these. A session of this scope cannot.</p>
        )}

        <div className="scope-settings">
          <div className="scope-setting" data-setting="automation">
            <h4 className="scope-setting-head">
              Automation mode <span className="ds-muted">· <code>automation</code></span>
            </h4>
            <p className="scope-setting-val">
              {auto.source === "human_review" ? "manual (set by human_review)" : auto.value}
            </p>
            <p className="ds-muted">From: {automationSourceLabel(auto.source, { inPanel: true })}</p>
            {cmp && (
              <p><span className="scope-setting-tag">{cmp}</span></p>
            )}
            {MODE_BY_ID[auto.value] && <p>{MODE_BY_ID[auto.value].explain}</p>}
            <p className="ds-muted">
              The fleet's: <FleetAutomationLine state={state} onScope={onScope} />.
            </p>
            {actionButtons(
              { key: "automation", label: "Automation mode" },
              auto.source === "scope",
            )}
          </div>

          {budget && (
            <div className="scope-setting" data-setting="summary_max_words">
              <h4 className="scope-setting-head">
                Word budget for context <span className="ds-muted">· <code>summary_max_words</code></span>
              </h4>
              <p className="scope-setting-val">
                {unitWords(budget.value, "words", "word")}
                {counts && <span className="ds-muted"> · {formatNumber(counts.context_words)} used</span>}
              </p>
              <p className="ds-muted">From: {settingSourceLabel(budget.source)}</p>
              {actionButtons(
                { key: "summary_max_words", label: "Word budget for context", unit: "words", singular: "word" },
                budget.source === "scope",
              )}
            </div>
          )}

          {presentC3Pairs.map((pair) => (
            <div key={pair.id} className="scope-setting-pair" data-setting-pair={pair.id}>
              <h4 className="scope-setting-pair-head">{pair.heading}</h4>
              {pair.keys.map((item) => {
                const entry = es[item.key];
                return (
                  <div key={item.key} className="scope-setting" data-setting={item.key}>
                    <h5 className="scope-setting-head">
                      {item.label} <span className="ds-muted">· <code>{item.key}</code></span>
                    </h5>
                    <p className="scope-setting-val">{unitWords(entry.value, item.unit, item.singular)}</p>
                    <p className="ds-muted">From: {settingSourceLabel(entry.source)}</p>
                    {actionButtons(item, entry.source === "scope")}
                  </div>
                );
              })}
            </div>
          ))}
        </div>

        {readOnly && (
          <div className="scope-settings-readonly" data-testid="scope-settings-readonly">
            <p>
              Read-only: this Console has no operator token. Change these on the command line:
            </p>
            <ul className="scope-settings-cli-list">
              {cliCommands.map((cmd) => (
                <li key={cmd}><code>{cmd}</code></li>
              ))}
            </ul>
          </div>
        )}

        {edit && (
          <ScopeSettingDialog
            state={state}
            scope={scope}
            edit={edit}
            onClose={() => setEdit(null)}
            onSaved={handleSaved}
            onRefusedAuth={() => setAuthRefused(true)}
          />
        )}
      </DS.Section>
    );
  }

  window.SCOPE_SETTINGS = {
    AUTOMATION_MODES,
    AUTOMATION_RANK,
    hasAutomationData,
    fleetModeOf,
    scopeAutomationOf,
    automationSourceLabel,
    settingSourceLabel,
    modeCompareTag,
    isReadOnly,
    FleetAutomationLine,
    ScopeSettings,
  };
})();
