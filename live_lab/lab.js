/* GhostBridge Live Lab: pure logic and DOM builders.
 * Every value that comes from the API is written with textContent. There is no innerHTML and no inline handler.
 * The operator token lives in memory only: never in the URL, localStorage or a cookie. */
(function (root) {
  'use strict';

  var STALE_AFTER_MS = 30000;
  var BADGE_CLASS = {
    LIVE: 'badge-live', RECORDED: 'badge-recorded', STALE: 'badge-stale',
    OFFLINE: 'badge-offline', SYNTHETIC: 'badge-synthetic'
  };

  // LIVE needs a fresh successful read, a connected Home Assistant and a backend that says LIVE.
  function provenance(ctx, sensor) {
    if (ctx.mode === 'synthetic') return 'SYNTHETIC';
    if (!ctx.fetchOk) return 'OFFLINE';
    if (ctx.lastOkAt == null || ctx.now - ctx.lastOkAt > STALE_AFTER_MS) return 'STALE';
    if (!ctx.haConnected) return 'STALE';
    if (sensor && sensor.source !== 'LIVE') return 'STALE';
    return 'LIVE';
  }

  function recordedProvenance(ctx) {
    return ctx.mode === 'synthetic' ? 'SYNTHETIC' : (ctx.fetchOk ? 'RECORDED' : 'OFFLINE');
  }

  function stateLabel(kind, raw) {
    var s = String(raw == null ? '' : raw).toLowerCase();
    if (s === 'unavailable') return 'UNAVAILABLE';
    if (kind === 'motion') return s === 'on' ? 'MOTION' : (s === 'off' ? 'CLEAR' : 'UNKNOWN');
    return s === 'on' || s === 'open' ? 'OPEN' : (s === 'off' || s === 'closed' ? 'CLOSED' : 'UNKNOWN');
  }

  function stateClass(label) {
    return label === 'CLOSED' || label === 'CLEAR' ? 'state-closed' : (label === 'UNKNOWN' || label === 'UNAVAILABLE' ? 'state-unknown' : 'state-open');
  }

  function shortHash(h) {
    return typeof h === 'string' && h.length > 16 ? h.slice(0, 12) + '\u2026' : (h || 'N/A');
  }

  function hasHex(id) { return typeof id === 'string' && /^[A-Za-z0-9:_-]{1,120}$/.test(id); }

  function authHeaders(token) {
    var t = (token || '').trim();
    return t ? { 'X-GhostBridge-Token': t } : {};
  }

  // Never puts the token in the URL. Returns {ok, status, data}.
  async function api(fetchImpl, path, token) {
    var res = await fetchImpl(path, { headers: authHeaders(token), credentials: 'same-origin', cache: 'no-store' });
    if (!res.ok) return { ok: false, status: res.status, data: null };
    return { ok: true, status: res.status, data: await res.json() };
  }

  function make(doc, tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }

  function badge(doc, name) {
    return make(doc, 'span', 'badge-source ' + (BADGE_CLASS[name] || 'badge-stale'), name);
  }

  // Classify each sensor as fresh LIVE reading, STALE/old data, or DISCONNECTED/unavailable.
  function freshnessSummary(sensors, ctx) {
    var list = Array.isArray(sensors) ? sensors : [];
    var live = 0, stale = 0, disconnected = 0, latestMs = null, latestIso = null;
    list.forEach(function (s) {
      var p = provenance(ctx, s);
      var raw = String(s && s.live_state != null ? s.live_state : '').toLowerCase();
      if (p === 'OFFLINE' || raw === 'unavailable' || raw === 'unknown' || raw === '') {
        disconnected += 1;
      } else if (p === 'LIVE' || p === 'SYNTHETIC') {
        live += 1;
      } else {
        stale += 1;
      }
      if (s && s.last_changed) {
        var ms = Date.parse(s.last_changed);
        if (!Number.isNaN(ms) && (latestMs === null || ms > latestMs)) {
          latestMs = ms;
          latestIso = s.last_changed;
        }
      }
    });
    var kind = !list.length ? 'offline' : (disconnected > 0 ? 'warn' : (stale > 0 ? 'stale' : 'live'));
    var headline = !list.length
      ? 'No live devices reporting yet'
      : (ctx.mode === 'synthetic'
        ? 'Synthetic demo: ' + live + ' of ' + list.length + ' simulated zones active'
        : (disconnected === 0 && stale === 0
          ? live + ' of ' + list.length + ' devices reporting live'
          : live + ' live · ' + stale + ' stale · ' + disconnected + ' disconnected'));
    return { total: list.length, live: live, stale: stale, disconnected: disconnected, latestIso: latestIso, kind: kind, headline: headline };
  }

  function sensorCard(doc, s, ctx) {
    var prov = provenance(ctx, s);
    var label = stateLabel(s.kind, s.live_state);
    var card = make(doc, 'div', 'sensor-item');
    var top = make(doc, 'div', 'sensor-top');
    var who = make(doc, 'div', 'sensor-who');
    who.appendChild(make(doc, 'div', 'sensor-name', s.name || s.id));
    who.appendChild(make(doc, 'div', 'sensor-id', ctx.showEntityIds ? s.entity_id : s.id));
    top.appendChild(who);
    top.appendChild(badge(doc, prov));
    var row = make(doc, 'div', 'sensor-state-row');
    row.appendChild(make(doc, 'span', 'sensor-kind', s.kind));
    row.appendChild(make(doc, 'span', 'state-pill ' + stateClass(label), prov === 'LIVE' || prov === 'SYNTHETIC' || label === 'UNKNOWN' || label === 'UNAVAILABLE' ? label : 'LAST ' + label));
    var meta = make(doc, 'div', 'sensor-meta');
    meta.appendChild(make(doc, 'span', null, 'Changed: ' + (s.last_changed ? ctx.formatTime(s.last_changed) : 'N/A')));
    meta.appendChild(make(doc, 'span', null, 'Zone: ' + (s.id || '')));
    card.appendChild(top); card.appendChild(row); card.appendChild(meta);
    return card;
  }

  function cell(doc, text, cls) { return make(doc, 'td', cls || null, text); }

  function incidentRow(doc, c, ctx, onInspect) {
    var tr = make(doc, 'tr');
    tr.appendChild(cell(doc, c.id, 'cell-id'));
    var rule = make(doc, 'td'); rule.appendChild(badge(doc, recordedProvenance(ctx)));
    rule.appendChild(make(doc, 'span', 'rule-name', ' ' + c.rule)); tr.appendChild(rule);
    tr.appendChild(cell(doc, c.zone_id || (c.event_ids && c.event_ids[0]) || 'Zone'));
    tr.appendChild(cell(doc, String(c.severity || 'high').toUpperCase(), 'cell-sev'));
    tr.appendChild(cell(doc, c.at || 'N/A'));
    var act = make(doc, 'td');
    var btn = make(doc, 'button', 'btn-action btn-small', 'View proof');
    btn.setAttribute('type', 'button');
    if (hasHex(c.id)) btn.addEventListener('click', function () { onInspect(c.id); });
    else btn.setAttribute('disabled', 'disabled');
    act.appendChild(btn); tr.appendChild(act);
    return tr;
  }

  function eventRow(doc, e, ctx, onReceipt) {
    var tr = make(doc, 'tr');
    var id = e.event_id || (e.payload && e.payload.event && e.payload.event.id) || 'event';
    tr.appendChild(cell(doc, '#' + e.seq, 'cell-id'));
    tr.appendChild(cell(doc, id));
    var h = make(doc, 'td', 'hash-cell');
    h.setAttribute('title', String(e.hash || ''));
    if (hasHex(e.hash)) {
      var hb = make(doc, 'button', 'hash-btn', shortHash(e.hash));
      hb.setAttribute('type', 'button');
      hb.setAttribute('aria-label', 'Open receipt for block ' + e.seq);
      hb.addEventListener('click', function () { onReceipt(e.hash); });
      h.appendChild(hb);
    } else { h.textContent = shortHash(e.hash); }
    tr.appendChild(h);
    var p = make(doc, 'td', 'hash-cell', shortHash(e.prev_hash || e.previous));
    p.setAttribute('title', String(e.prev_hash || e.previous || ''));
    tr.appendChild(p);
    var b = make(doc, 'td'); b.appendChild(badge(doc, recordedProvenance(ctx))); tr.appendChild(b);
    return tr;
  }

  function actionRow(doc, act, ctx, onInspect) {
    var tr = make(doc, 'tr');
    tr.appendChild(cell(doc, act.request_id || 'N/A', 'cell-id'));
    tr.appendChild(cell(doc, act.entity_id || 'N/A'));
    tr.appendChild(cell(doc, String(act.action || '').toUpperCase()));
    var st = make(doc, 'td');
    var cls = act.status === 'APPROVED_AND_EXECUTED' ? 'badge-live' : (act.status === 'PENDING_APPROVAL' ? 'badge-stale' : 'badge-offline');
    st.appendChild(make(doc, 'span', 'badge-source ' + cls, act.status || 'UNKNOWN'));
    tr.appendChild(st);
    tr.appendChild(cell(doc, act.created_at ? ctx.formatTime(act.created_at) : 'N/A'));
    var tdAct = make(doc, 'td');
    if (act.request_id && hasHex(act.request_id)) {
      var btn = make(doc, 'button', 'btn-action btn-small', act.receipt_hash ? 'View receipt' : 'Inspect');
      btn.setAttribute('type', 'button');
      btn.addEventListener('click', function () { onInspect(act.request_id); });
      tdAct.appendChild(btn);
    } else {
      tdAct.appendChild(make(doc, 'span', 'cell-dim', 'N/A'));
    }
    tr.appendChild(tdAct);
    return tr;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  // Invented data for the synthetic demo. Not from any home.
  var DEMO = {
    health: { node: 'demo-node', ledger: { checked: 6, head: 'd'.repeat(64) }, ha_connection: { connected: true } },
    sensors: [
      { entity_id: 'demo.door_front', id: 'demo-door', name: 'Demo front door', kind: 'contact', live_state: 'off', last_changed: '2026-01-10T12:00:00Z', source: 'LIVE' },
      { entity_id: 'demo.door_patio', id: 'demo-patio', name: 'Demo patio door', kind: 'contact', live_state: 'on', last_changed: '2026-01-10T12:30:00Z', source: 'LIVE' },
      { entity_id: 'demo.motion_hall', id: 'demo-hall', name: 'Demo hallway motion', kind: 'motion', live_state: 'off', last_changed: '2026-01-10T12:31:00Z', source: 'LIVE' }
    ],
    incidents: [{ id: 'case:demo0000demo0000', rule: 'open-outside-schedule', zone_id: 'demo-patio', severity: 'high', at: '2026-01-10T03:00:00Z' }],
    events: [
      { seq: 2, event_id: 'demo-patio:open', hash: 'b'.repeat(64), previous: 'a'.repeat(64) },
      { seq: 1, event_id: 'demo-door:open', hash: 'a'.repeat(64), previous: '0'.repeat(64) }
    ]
  };

  var api_ = {
    STALE_AFTER_MS: STALE_AFTER_MS, provenance: provenance, recordedProvenance: recordedProvenance,
    freshnessSummary: freshnessSummary,
    stateLabel: stateLabel, stateClass: stateClass, shortHash: shortHash, authHeaders: authHeaders, api: api,
    sensorCard: sensorCard, incidentRow: incidentRow, eventRow: eventRow, actionRow: actionRow, badge: badge, clear: clear, make: make, DEMO: DEMO
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api_;
  else root.GBLab = api_;
}(typeof globalThis !== 'undefined' ? globalThis : this));

