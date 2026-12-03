/**
 * GhostBridge Operator-First Mode & 60-Second Guided Investigation.
 *
 * Keeps building managers and security operators focused on three plain-language questions:
 *   1. What is happening?
 *   2. What should I do?
 *   3. How do I know it is true?
 *
 * One click switches to Investigation Mode with 100% of existing forensic tools intact.
 * Uses only document.createElement + textContent (zero innerHTML, zero storage, zero network).
 */
import {explainPair, validCases, clockOf, nodeName, WINDOW_SECONDS, DOOR_HELD_THRESHOLD} from './control_room.mjs';

export const OPERATOR_VIEWS = Object.freeze(['home', 'incidents', 'evidence', 'help']);

export const WALKTHROUGH_STEPS = Object.freeze([
  {
    id: 'denied',
    step: 1,
    node: 'reader',
    durationMs: 9000,
    badge: 'Step 1 of 6 · Signal 1',
    title: 'A badge is rejected at the archive reader',
    detail: 'At 22:00:30 UTC, an access card attempt is denied at the Archive reader. On its own, this looks like a minor reader alert.',
    view: 'home',
  },
  {
    id: 'door',
    step: 2,
    node: 'door',
    durationMs: 9000,
    badge: 'Step 2 of 6 · Signal 2',
    title: 'Minutes later, the North entrance stays open',
    detail: 'At 22:05:00 UTC (4 min 30 s later), the North entrance door stays open for 130 seconds — longer than the 2-minute limit.',
    view: 'home',
  },
  {
    id: 'correlate',
    step: 3,
    node: 'door',
    durationMs: 9500,
    badge: 'Step 3 of 6 · Deterministic check',
    title: 'GhostBridge connects the two separate alarms',
    detail: 'Using clear timing limits (door held at least 120 s within 300 s of a denied badge), GhostBridge recognizes both signals belong to the same incident.',
    view: 'home',
  },
  {
    id: 'incident',
    step: 4,
    node: null,
    durationMs: 10500,
    badge: 'Step 4 of 6 · Explained alert',
    title: 'One clear incident replaces scattered alarms',
    detail: 'Instead of reading five raw logs, the operator sees one plain-language alert: "Access denied. The door stayed open. These events may be related."',
    view: 'incidents',
  },
  {
    id: 'recommend',
    step: 5,
    node: null,
    durationMs: 10500,
    badge: 'Step 5 of 6 · Operator guidance',
    title: 'Clear advisory steps — humans always decide',
    detail: 'GhostBridge recommends practical checks (verify the entrance, confirm the access log, save the incident packet) without ever locking doors automatically.',
    view: 'incidents',
  },
  {
    id: 'verified',
    step: 6,
    node: null,
    durationMs: 11500,
    badge: 'Step 6 of 6 · Proof verified',
    title: 'Evidence is verified and ready to audit',
    detail: 'Every recorded event is checked against its integrity chain. If even one character changes later, verification flags it immediately.',
    view: 'evidence',
  },
]);

const EVENT_PLAIN = {
  'access.denied': 'Badge rejected at access reader',
  'door.open': 'Entrance door stayed open',
  'door.held_open': 'Entrance door stayed open too long',
  'door.closed': 'Entrance door returned to closed',
  'camera.offline': 'Camera signal reported offline',
};

function h(doc, tag, attrs = {}, ...kids) {
  const n = doc.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v === null || v === undefined) continue;
    if (k === 'text') n.textContent = v;
    else n.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of kids) if (c) n.append(c);
  return n;
}

function fmtMinutes(sec) {
  if (sec === null || sec === undefined) return '';
  if (sec < 60) return `${sec} s`;
  const m = Math.floor(sec / 60), s = sec % 60;
  return s ? `${m} min ${s} s` : `${m} min`;
}

function plainEventLabel(ev) {
  const base = EVENT_PLAIN[ev.type] || ev.type;
  const dur = ev.data?.duration_seconds;
  return dur ? `${base} (${fmtMinutes(dur)})` : base;
}

function locationFromDevice(deviceId) {
  if (!deviceId) return 'North entrance';
  if (/reader|access/i.test(deviceId)) return 'Archive reader (North entrance)';
  if (/door|relay/i.test(deviceId)) return 'North entrance';
  if (/cam/i.test(deviceId)) return 'Loading bay';
  return nodeName(deviceId);
}

/** Pure model translating real GhostBridge ledger rows into plain-language operator state. */
export function buildOperatorSummary(rows = [], rawCases = [], integrity = {valid: true}) {
  const cases = validCases(rows, rawCases);
  const pair = explainPair(rows);
  const c = cases[0] || null;
  const verified = Boolean(integrity && integrity.valid !== false);
  const count = cases.length;

  let statusKind = 'calm';
  let statusText = 'Building quiet';
  let countText = '0 incidents need attention';
  let headline = 'No active security alerts right now.';
  let summary = 'Run the 60-second investigation to see how GhostBridge turns disconnected door and badge alarms into one clear incident.';
  let location = 'North entrance';
  let timeRange = 'No signals recorded yet';
  let riskText = 'No correlated risk is currently active in this synthetic demo.';

  if (rows.length) {
    timeRange = `${clockOf(rows[0].payload.event.at)}–${clockOf(rows.at(-1).payload.event.at)} UTC`;
  }

  if (!verified && rows.length) {
    statusKind = 'alert';
    statusText = 'Verification failed';
    countText = 'Evidence check failed — review required';
    headline = 'Evidence integrity check failed.';
    summary = 'One or more recorded events no longer match their sealed record. Export the packet and inspect the proof before acting.';
    riskText = 'When an evidence chain fails verification, incident timelines should be treated as potentially altered until audited.';
  } else if (c) {
    statusKind = 'attention';
    statusText = 'Attention needed';
    countText = `${count} incident${count === 1 ? '' : 's'} need${count === 1 ? 's' : ''} attention`;
    headline = 'Access denied. The door stayed open. These events may be related.';
    const gapTxt = pair.gap !== null ? fmtMinutes(pair.gap) : 'shortly';
    const holdTxt = pair.hold !== null ? fmtMinutes(pair.hold) : 'over 2 minutes';
    summary = `A badge was rejected at the archive reader, and ${gapTxt} later the North entrance stayed open for ${holdTxt}.`;
    location = 'North entrance · Archive reader';
    riskText = 'A rejected badge followed closely by a held-open entrance often indicates tailgating, a propped door, or a latch that failed to secure.';
  } else if (rows.length) {
    statusKind = 'calm';
    statusText = 'No priority incident';
    countText = '0 incidents need attention';
    headline = 'Signals were recorded, with no linked security incident.';
    summary = pair.summary || `${rows.length} synthetic event${rows.length === 1 ? '' : 's'} checked. Timing limits were not exceeded, so no escalation was raised.`;
    riskText = `GhostBridge only links a denied badge and a held-open door when they occur within ${fmtMinutes(WINDOW_SECONDS)} and the door stays open at least ${fmtMinutes(DOOR_HELD_THRESHOLD)}.`;
  }

  const events = rows.map(r => {
    const ev = r.payload.event;
    return {
      seq: r.seq,
      id: ev.event_id,
      time: `${clockOf(ev.at)} UTC`,
      at: ev.at,
      place: locationFromDevice(ev.device_id),
      what: plainEventLabel(ev),
      type: ev.type,
      hash: r.hash,
      previous: r.previous_hash,
    };
  });

  const sequence = c ? [
    {n: '1', label: 'Badge rejected', detail: pair.denied ? `${clockOf(pair.denied.at)} UTC · Archive reader` : 'Archive reader rejected a card'},
    {n: '2', label: 'Door stayed open', detail: pair.door ? `${clockOf(pair.door.at)} UTC · North entrance (${fmtMinutes(pair.hold)})` : 'North entrance remained open'},
    {n: '3', label: 'Connected into 1 incident', detail: pair.gap !== null ? `${fmtMinutes(pair.gap)} apart — inside the 5-minute rule` : 'Linked by deterministic timing rule'},
  ] : events.slice(-3).map((e, i) => ({n: String(i + 1), label: e.what, detail: `${e.time} · ${e.place}`}));

  const trustTitle = !rows.length ? 'Ready to verify' : verified ? 'Evidence verified' : 'Verification failed';
  const trustSub = !rows.length
    ? 'Run the 60-second investigation to generate and verify synthetic records.'
    : verified
      ? `${rows.length} recorded event${rows.length === 1 ? '' : 's'} checked — nothing was altered after sealing.`
      : 'At least one record does not match its sealed hash. Open View proof to inspect.';

  return {
    statusKind,
    statusText,
    count,
    countText,
    headline,
    summary,
    location,
    timeRange,
    riskText,
    verified,
    hasRows: rows.length > 0,
    hasCase: Boolean(c),
    caseId: c ? c.id : null,
    trustTitle,
    trustSub,
    events,
    sequence,
  };
}

/** Mount Operator Mode controller on docs/index.html. */
export function mountOperatorMode({doc = document, bridge, cr, reducedMotion = false}) {
  const $ = id => doc.getElementById(id);
  const shell = $('op-shell');
  if (!shell) return null;

  const state = {
    tier: 'operator',
    view: 'home',
    integrity: {valid: true},
    wtActive: false,
    wtPaused: false,
    wtIndex: 0,
    wtTimer: null,
  };

  const scrollOpt = () => ({block: 'start', behavior: reducedMotion ? 'auto' : 'smooth'});

  function setTier(tier, {focusTarget} = {}) {
    if (tier !== 'operator' && tier !== 'investigation') return;
    state.tier = tier;
    doc.body.setAttribute('data-ui-tier', tier);
    const btnOp = $('op-tier-operator'), btnInv = $('op-tier-investigation');
    if (btnOp) btnOp.setAttribute('aria-pressed', String(tier === 'operator'));
    if (btnInv) btnInv.setAttribute('aria-pressed', String(tier === 'investigation'));
    if (tier === 'investigation') stopWalkthrough();
    if (focusTarget) {
      const el = $(focusTarget);
      if (el) {
        el.scrollIntoView(scrollOpt());
        if (typeof el.focus === 'function' && el.hasAttribute('tabindex')) el.focus();
      }
    }
  }

  function setView(view, {scroll = false} = {}) {
    if (!OPERATOR_VIEWS.includes(view)) return;
    if (state.tier !== 'operator') setTier('operator');
    state.view = view;
    shell.setAttribute('data-op-view', view);
    for (const v of OPERATOR_VIEWS) {
      const btn = $('op-nav-' + v);
      if (btn) {
        const on = v === view;
        btn.classList.toggle('is-active', on);
        btn.setAttribute('aria-current', on ? 'page' : 'false');
      }
      const panel = $('op-panel-' + v);
      if (panel && v !== 'home') panel.hidden = v !== view;
    }
    if (scroll) {
      const target = view === 'home' ? $('op-shell') : $('op-panel-' + view);
      if (target) target.scrollIntoView(scrollOpt());
    }
  }

  function paint() {
    const rows = bridge.getRows();
    const cases = bridge.getCases();
    const m = buildOperatorSummary(rows, cases, state.integrity);

    const bar = $('op-status-bar');
    if (bar) bar.setAttribute('data-kind', m.statusKind);
    if ($('op-status-label')) $('op-status-label').textContent = m.statusText;
    if ($('op-status-count')) $('op-status-count').textContent = m.countText;
    if ($('op-status-place')) $('op-status-place').textContent = m.location;

    if ($('op-headline')) $('op-headline').textContent = m.headline;
    if ($('op-summary')) $('op-summary').textContent = m.summary;
    if ($('op-location-time')) $('op-location-time').textContent = `${m.location} · ${m.timeRange}`;

    const trustCard = $('op-trust-card');
    if (trustCard) trustCard.setAttribute('data-valid', !m.hasRows ? 'idle' : m.verified ? 'true' : 'false');
    if ($('op-trust-badge')) $('op-trust-badge').textContent = m.trustTitle;
    if ($('op-trust-sub')) $('op-trust-sub').textContent = m.trustSub;

    // Incidents view
    if ($('op-inc-headline')) $('op-inc-headline').textContent = m.headline;
    if ($('op-inc-summary')) $('op-inc-summary').textContent = m.summary;
    if ($('op-inc-meta')) $('op-inc-meta').textContent = `${m.location} · ${m.timeRange}${m.caseId ? ' · ' + m.caseId : ''}`;
    if ($('op-inc-risk')) $('op-inc-risk').textContent = m.riskText;

    const seqHost = $('op-inc-sequence');
    if (seqHost) {
      seqHost.replaceChildren(...(m.sequence.length ? m.sequence.map(s =>
        h(doc, 'li', {class: 'op-seq-item'},
          h(doc, 'span', {class: 'op-seq-num', text: s.n}),
          h(doc, 'div', {class: 'op-seq-body'},
            h(doc, 'strong', {text: s.label}),
            h(doc, 'small', {text: s.detail})))
      ) : [h(doc, 'li', {class: 'op-seq-empty', text: 'Run the 60-second investigation to trace an incident step by step.'})]));
    }

    // Evidence / View proof view
    const evBanner = $('op-ev-banner');
    if (evBanner) evBanner.setAttribute('data-valid', !m.hasRows ? 'idle' : m.verified ? 'true' : 'false');
    if ($('op-ev-title')) $('op-ev-title').textContent = m.trustTitle;
    if ($('op-ev-sub')) $('op-ev-sub').textContent = m.trustSub;

    const evList = $('op-ev-table-body');
    if (evList) {
      evList.replaceChildren(...(m.events.length ? m.events.map(e =>
        h(doc, 'tr', {},
          h(doc, 'td', {class: 'op-td-time', text: e.time}),
          h(doc, 'td', {text: e.place}),
          h(doc, 'td', {text: e.what}))
      ) : [h(doc, 'tr', {}, h(doc, 'td', {colspan: '3', text: 'No synthetic events recorded yet.'}))]));
    }

    const techList = $('op-ev-hashes');
    if (techList) {
      techList.replaceChildren(...(m.events.length ? m.events.map(e =>
        h(doc, 'li', {class: 'op-hash-row'},
          h(doc, 'strong', {text: `#${e.seq} · ${e.id} · ${e.time}`}),
          h(doc, 'code', {text: `SHA-256: ${e.hash}`}),
          h(doc, 'code', {class: 'op-hash-prev', text: `Previous: ${e.previous}`}))
      ) : [h(doc, 'li', {text: 'No hashes sealed yet.'})]));
    }
  }

  // ----- 60-Second Interactive Investigation Walkthrough -----
  function clearWtTimer() {
    if (state.wtTimer) { clearTimeout(state.wtTimer); state.wtTimer = null; }
  }

  function renderWalkthroughStep() {
    const box = $('op-wt');
    if (!box) return;
    box.hidden = !state.wtActive;
    if (!state.wtActive) return;
    const step = WALKTHROUGH_STEPS[state.wtIndex];
    if ($('op-wt-badge')) $('op-wt-badge').textContent = step.badge;
    if ($('op-wt-title')) $('op-wt-title').textContent = step.title;
    if ($('op-wt-detail')) $('op-wt-detail').textContent = step.detail;
    const pauseBtn = $('op-wt-pause');
    if (pauseBtn) pauseBtn.textContent = state.wtPaused ? 'Resume' : 'Pause';
    const nextBtn = $('op-wt-next');
    if (nextBtn) nextBtn.textContent = state.wtIndex >= WALKTHROUGH_STEPS.length - 1 ? 'Replay' : 'Next step';

    const dots = $('op-wt-steps');
    if (dots) {
      dots.replaceChildren(...WALKTHROUGH_STEPS.map((s, idx) => {
        const b = h(doc, 'button', {
          type: 'button',
          class: 'op-wt-dot' + (idx === state.wtIndex ? ' is-current' : idx < state.wtIndex ? ' is-done' : ''),
          'aria-label': `Go to step ${s.step}: ${s.title}`,
          text: String(s.step),
        });
        b.addEventListener('click', () => goWalkthroughStep(idx));
        return b;
      }));
    }

    setView(step.view);
    if (step.node && cr && typeof cr.selectNode === 'function') {
      cr.selectNode(step.node);
    }
    const pins = doc.querySelectorAll('.cr-pin');
    pins.forEach(p => p.classList.toggle('is-wt-focus', Boolean(step.node && p.getAttribute('data-node') === step.node)));
  }

  function scheduleNextStep() {
    clearWtTimer();
    if (!state.wtActive || state.wtPaused) return;
    if (state.wtIndex >= WALKTHROUGH_STEPS.length - 1) return;
    const step = WALKTHROUGH_STEPS[state.wtIndex];
    state.wtTimer = setTimeout(() => {
      state.wtIndex += 1;
      renderWalkthroughStep();
      scheduleNextStep();
    }, step.durationMs);
  }

  function goWalkthroughStep(idx) {
    state.wtIndex = Math.max(0, Math.min(WALKTHROUGH_STEPS.length - 1, idx));
    renderWalkthroughStep();
    scheduleNextStep();
  }

  async function startWalkthrough() {
    setTier('operator');
    if (bridge.runLegacy) await bridge.runLegacy();
    if (bridge.verify) state.integrity = await bridge.verify();
    paint();
    state.wtActive = true;
    state.wtPaused = false;
    state.wtIndex = 0;
    renderWalkthroughStep();
    scheduleNextStep();
    const wt = $('op-wt');
    if (wt) wt.scrollIntoView(scrollOpt());
  }

  function stopWalkthrough() {
    clearWtTimer();
    state.wtActive = false;
    state.wtPaused = false;
    const box = $('op-wt');
    if (box) box.hidden = true;
    doc.querySelectorAll('.cr-pin.is-wt-focus').forEach(p => p.classList.remove('is-wt-focus'));
  }

  // ----- Event Wiring -----
  if ($('op-tier-operator')) $('op-tier-operator').addEventListener('click', () => setTier('operator'));
  if ($('op-tier-investigation')) $('op-tier-investigation').addEventListener('click', () => setTier('investigation', {focusTarget: 'control-room'}));

  for (const v of OPERATOR_VIEWS) {
    const btn = $('op-nav-' + v);
    if (btn) btn.addEventListener('click', () => setView(v, {scroll: true}));
  }

  if ($('op-review-btn')) $('op-review-btn').addEventListener('click', () => setView('incidents', {scroll: true}));
  if ($('op-proof-btn')) $('op-proof-btn').addEventListener('click', () => setView('evidence', {scroll: true}));
  if ($('op-inc-proof-btn')) $('op-inc-proof-btn').addEventListener('click', () => setView('evidence', {scroll: true}));
  if ($('op-tour-btn')) $('op-tour-btn').addEventListener('click', () => { startWalkthrough(); });

  if ($('op-inc-export-btn')) $('op-inc-export-btn').addEventListener('click', () => { const ex = $('export'); if (ex) ex.click(); });
  if ($('op-ev-export-btn')) $('op-ev-export-btn').addEventListener('click', () => { const ex = $('export'); if (ex) ex.click(); });

  if ($('op-ev-check-btn')) $('op-ev-check-btn').addEventListener('click', async () => {
    if (!bridge.verify) return;
    state.integrity = await bridge.verify();
    paint();
    const note = $('op-ev-check-note');
    if (note) {
      note.textContent = state.integrity.valid
        ? `Checked ${state.integrity.checked} synthetic records just now — all hashes match.`
        : 'Integrity check failed — one or more records were modified after sealing.';
    }
  });

  if ($('op-inc-advanced-btn')) $('op-inc-advanced-btn').addEventListener('click', () => setTier('investigation', {focusTarget: 'cr-console'}));
  if ($('op-ev-tamper-btn')) $('op-ev-tamper-btn').addEventListener('click', () => {
    setTier('investigation');
    const tab = $('cr-tab-evidence');
    if (tab) tab.click();
    const lab = $('cr-tl-lab');
    if (lab) lab.scrollIntoView(scrollOpt());
  });
  if ($('op-help-advanced-btn')) $('op-help-advanced-btn').addEventListener('click', () => setTier('investigation', {focusTarget: 'control-room'}));

  if ($('op-wt-pause')) $('op-wt-pause').addEventListener('click', () => {
    state.wtPaused = !state.wtPaused;
    renderWalkthroughStep();
    if (!state.wtPaused) scheduleNextStep(); else clearWtTimer();
  });
  if ($('op-wt-next')) $('op-wt-next').addEventListener('click', () => {
    if (state.wtIndex >= WALKTHROUGH_STEPS.length - 1) startWalkthrough();
    else goWalkthroughStep(state.wtIndex + 1);
  });
  if ($('op-wt-close')) $('op-wt-close').addEventListener('click', stopWalkthrough);

  // Respect explicit ?mode=investigation or ?present=1 URL query; otherwise Operator Mode is default.
  const q = typeof location !== 'undefined' ? new URLSearchParams(location.search) : new URLSearchParams();
  const initialTier = (q.get('mode') === 'investigation' || q.get('present') === '1') ? 'investigation' : 'operator';
  setTier(initialTier);
  setView('home');
  paint();

  return {
    refresh: paint,
    setTier,
    setView,
    startWalkthrough,
    stopWalkthrough,
    getState: () => ({...state}),
  };
}
