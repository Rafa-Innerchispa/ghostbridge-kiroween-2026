import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

const require = createRequire(import.meta.url);
const L = require('../live_lab/lab.js');
const html = readFileSync(new URL('../live_lab/index.html', import.meta.url), 'utf8');
const js = readFileSync(new URL('../live_lab/lab.js', import.meta.url), 'utf8');

// Minimal DOM that records how text reaches the page.
function fakeDoc() {
  const doc = {
    innerHTMLWrites: 0,
    createElement(tag) {
      const n = {
        tag, children: [], attrs: {}, listeners: {}, className: '', _text: '',
        set textContent(v) { this._text = String(v); }, get textContent() { return this._text; },
        set innerHTML(_) { doc.innerHTMLWrites++; },
        appendChild(c) { this.children.push(c); return c; },
        setAttribute(k, v) { this.attrs[k] = v; },
        addEventListener(ev, fn) { this.listeners[ev] = fn; },
      };
      return n;
    },
  };
  return doc;
}
const flat = (n) => [n, ...n.children.flatMap(flat)];
const texts = (n) => flat(n).map((x) => x._text).filter(Boolean);

const NOW = 1_000_000;
const fresh = { mode: 'live', fetchOk: true, haConnected: true, lastOkAt: NOW - 1000, now: NOW, showEntityIds: false, formatTime: (s) => s };

test('provenance: LIVE only with a fresh read, connected HA and a LIVE source', () => {
  assert.equal(L.provenance(fresh, { source: 'LIVE' }), 'LIVE');
  assert.equal(L.provenance({ ...fresh, mode: 'synthetic' }, { source: 'LIVE' }), 'SYNTHETIC');
  assert.equal(L.provenance({ ...fresh, fetchOk: false }, { source: 'LIVE' }), 'OFFLINE');
  assert.equal(L.provenance({ ...fresh, lastOkAt: NOW - L.STALE_AFTER_MS - 1 }, { source: 'LIVE' }), 'STALE');
  assert.equal(L.provenance({ ...fresh, lastOkAt: null }, { source: 'LIVE' }), 'STALE');
  assert.equal(L.provenance({ ...fresh, haConnected: false }, { source: 'LIVE' }), 'STALE');
  assert.equal(L.provenance(fresh, { source: 'RECORDED' }), 'STALE');
  assert.equal(L.provenance(fresh, {}), 'STALE');
  assert.equal(L.recordedProvenance(fresh), 'RECORDED');
  assert.equal(L.recordedProvenance({ ...fresh, fetchOk: false }), 'OFFLINE');
  assert.equal(L.recordedProvenance({ ...fresh, mode: 'synthetic' }), 'SYNTHETIC');
});

test('state labels distinguish contacts, motion and unknown values', () => {
  assert.equal(L.stateLabel('contact', 'on'), 'OPEN');
  assert.equal(L.stateLabel('contact', 'off'), 'CLOSED');
  assert.equal(L.stateLabel('motion', 'on'), 'MOTION');
  assert.equal(L.stateLabel('motion', 'off'), 'CLEAR');
  assert.equal(L.stateLabel('contact', 'unavailable'), 'UNAVAILABLE');
  assert.equal(L.stateLabel('contact', undefined), 'UNKNOWN');
  assert.equal(L.stateClass('CLOSED'), 'state-closed');
  assert.equal(L.stateClass('UNKNOWN'), 'state-unknown');
});

const HOSTILE = '<img src=x onerror=alert(1)>"\'</td><script>alert(2)</script>';

test('hostile API values reach the page only as text', () => {
  const doc = fakeDoc();
  const sensor = { entity_id: HOSTILE, id: HOSTILE, name: HOSTILE, kind: HOSTILE, live_state: HOSTILE, last_changed: HOSTILE, source: 'LIVE' };
  const card = L.sensorCard(doc, sensor, { ...fresh, showEntityIds: true });
  const incident = L.incidentRow(doc, { id: HOSTILE, rule: HOSTILE, zone_id: HOSTILE, severity: HOSTILE, at: HOSTILE }, fresh, () => { throw new Error('must not run'); });
  const event = L.eventRow(doc, { seq: HOSTILE, event_id: HOSTILE, hash: HOSTILE, previous: HOSTILE }, fresh, () => { throw new Error('must not run'); });
  assert.equal(doc.innerHTMLWrites, 0);
  for (const node of [card, incident, event]) {
    assert.ok(texts(node).length > 0);
    for (const n of flat(node)) assert.ok(!/on\w+/.test(Object.keys(n.attrs).join(' ')), 'no inline handler attributes');
  }
  assert.ok(texts(card).some((t) => t.includes('<img')));
});

test('identifiers with unsafe characters get no click action', () => {
  const doc = fakeDoc();
  const row = L.incidentRow(doc, { id: '"><x>', rule: 'r', severity: 'high', at: 'a' }, fresh, () => {});
  const button = flat(row).find((n) => n.tag === 'button');
  assert.equal(button.attrs.disabled, 'disabled');
  assert.equal(button.listeners.click, undefined);
  const ok = L.incidentRow(doc, { id: 'case:abc123', rule: 'r', severity: 'high', at: 'a' }, fresh, () => {});
  assert.equal(typeof flat(ok).find((n) => n.tag === 'button').listeners.click, 'function');
});

test('sensor cards never show a stale or offline value as live', () => {
  const doc = fakeDoc();
  const s = { id: 'z', name: 'Z', kind: 'contact', live_state: 'on', last_changed: 'x', source: 'LIVE' };
  const stale = texts(L.sensorCard(doc, s, { ...fresh, haConnected: false }));
  assert.ok(stale.includes('STALE') && stale.includes('LAST OPEN') && !stale.includes('LIVE'));
  const offline = texts(L.sensorCard(doc, s, { ...fresh, fetchOk: false }));
  assert.ok(offline.includes('OFFLINE') && !offline.includes('LIVE'));
  const unknown = texts(L.sensorCard(doc, { ...s, live_state: 'unknown' }, { ...fresh, haConnected: false }));
  assert.ok(unknown.includes('UNKNOWN') && !unknown.includes('LAST UNKNOWN'));
  const demo = texts(L.sensorCard(doc, s, { ...fresh, mode: 'synthetic' }));
  assert.ok(demo.includes('SYNTHETIC'));
});

test('token goes in a header, never in the URL, and 401 is reported', async () => {
  assert.deepEqual(L.authHeaders('  abc '), { 'X-GhostBridge-Token': 'abc' });
  assert.deepEqual(L.authHeaders(''), {});
  const calls = [];
  const fakeFetch = async (url, opts) => { calls.push([url, opts]); return { ok: false, status: 401, json: async () => ({}) }; };
  const res = await L.api(fakeFetch, '/api/ghostbridge/health', 'secret');
  assert.equal(res.status, 401);
  assert.equal(res.ok, false);
  assert.ok(!calls[0][0].includes('secret') && !calls[0][0].includes('token='));
  assert.equal(calls[0][1].headers['X-GhostBridge-Token'], 'secret');
});

test('page source: no innerHTML, no inline handlers, no token storage, no internal names', () => {
  for (const [name, src] of [['index.html', html], ['lab.js', js.replace(/\/\*[\s\S]*?\*\//, '')]]) {
    assert.ok(!/innerHTML/.test(src), `${name} uses innerHTML`);
    assert.ok(!/\son(click|error|load)\s*=/i.test(src), `${name} has an inline handler`);
    assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(src), `${name} stores something`);
    assert.ok(!/[?&]token=/.test(src), `${name} puts a token in a URL`);
    assert.ok(!new RegExp(['192\\.168\\.', 'Inner' + 'OS', 'ral' + 'fi', 'Radeon', 'panel_home', '\\bzona_\\d'].join('|'), 'i').test(src), `${name} names internal infrastructure or real entities`);
  }
});

test('page source: nothing claims LIVE before the first read', () => {
  const body = html.slice(html.indexOf('<body>'), html.indexOf('id="tab-matrix"')); // the matrix tab is a legend, not a reading
  assert.ok(!/badge-live"[^>]*>\s*LIVE/.test(body), 'static LIVE badge in markup');
  assert.match(body, /id="badge-ha-link">OFFLINE</);
  assert.match(html, /SYNTHETIC DEMO/);
});

test('demo data is invented and marked', () => {
  const dump = JSON.stringify(L.DEMO);
  assert.ok(!/ralphi|zona|192\.168/.test(dump));
  assert.ok(L.DEMO.sensors.every((s) => s.entity_id.startsWith('demo.')));
});



test('ledger hashes are keyboard-operable buttons, and unsafe hashes get none', () => {
  const doc = fakeDoc();
  let opened = null;
  const row = L.eventRow(doc, { seq: 3, event_id: 'e', hash: 'a'.repeat(64), previous: '0'.repeat(64) }, fresh, (h) => { opened = h; });
  const btn = flat(row).find((n) => n.tag === 'button');
  assert.ok(btn, 'a real button, not a clickable cell');
  assert.equal(btn.attrs.type, 'button');
  assert.match(btn.attrs['aria-label'], /block 3/);
  btn.listeners.click();
  assert.equal(opened, 'a'.repeat(64));
  const bad = L.eventRow(doc, { seq: 4, event_id: 'e', hash: '"><x>', previous: 'p' }, fresh, () => { throw new Error('must not run'); });
  assert.equal(flat(bad).filter((n) => n.tag === 'button').length, 0);
});

test('page source: tabs, dialog, Escape and the synthetic action guard', () => {
  assert.match(html, /role="tablist"/);
  assert.equal((html.match(/role="tab"/g) || []).length, (html.match(/class="tab-btn/g) || []).length);
  assert.match(html, /role="dialog" aria-modal="true" aria-labelledby="modal-title"/);
  assert.match(html, /aria-label="Close inspector"/);
  assert.match(html, /e\.key === 'Escape'/);
  assert.match(html, /ArrowRight/);
  assert.match(html, /focus-visible/);
  const guard = html.indexOf("state.mode === 'synthetic') { showModal('Synthetic demo'");
  const post = html.indexOf("fetch('/api/ghostbridge/actions/light/requests'");
  assert.ok(guard > 0 && post > 0 && guard < post, 'the synthetic guard runs before any request is sent');
});

test('freshnessSummary distinguishes live, stale, and disconnected sensors for Laboratorio InnerChispa frontpage', () => {
  const mix = [
    { id: 'z1', kind: 'contact', live_state: 'off', last_changed: '2026-12-04T04:20:00Z', source: 'LIVE' },
    { id: 'z2', kind: 'motion', live_state: 'on', last_changed: '2026-12-04T04:25:00Z', source: 'RECORDED' },
    { id: 'z3', kind: 'contact', live_state: 'unavailable', last_changed: '2026-12-03T10:00:00Z', source: 'LIVE' },
  ];
  const res = L.freshnessSummary(mix, fresh);
  assert.equal(res.total, 3);
  assert.equal(res.live, 1);
  assert.equal(res.stale, 1);
  assert.equal(res.disconnected, 1);
  assert.equal(res.latestIso, '2026-12-04T04:25:00Z');
  assert.equal(res.kind, 'warn');
  assert.match(html, /Laboratorio InnerChispa/);
});
