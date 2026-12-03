/**
 * Unit, wiring, and policy tests for Operator-First Mode & 60-Second Guided Investigation.
 * Run: node --test tests/operator_mode.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {buildOperatorSummary, OPERATOR_VIEWS, WALKTHROUGH_STEPS} from '../docs/operator_mode.mjs';
import {append} from '../docs/engine.mjs';
import {correlate} from '../docs/correlator.mjs';
import {parseRelayCsv, parseAccessWebhook} from '../docs/fixture_replay.mjs';
import {RELAY_NIGHT_CSV, ACCESS_DENIED_JSON} from '../docs/fixtures.js';

const root = new URL('../', import.meta.url);
const read = rel => readFileSync(new URL(rel, root), 'utf8');

test('OPERATOR_VIEWS exposes the 4 required calm operator sections', () => {
  assert.deepEqual(OPERATOR_VIEWS, ['home', 'incidents', 'evidence', 'help']);
});

test('WALKTHROUGH_STEPS covers all 6 steps (~60 seconds total)', () => {
  assert.equal(WALKTHROUGH_STEPS.length, 6);
  const totalMs = WALKTHROUGH_STEPS.reduce((a, s) => a + s.durationMs, 0);
  assert.ok(totalMs >= 50000 && totalMs <= 70000, `expected ~60s walkthrough, got ${totalMs}ms`);
  assert.deepEqual(WALKTHROUGH_STEPS.map(s => s.id), ['denied', 'door', 'correlate', 'incident', 'recommend', 'verified']);
});

test('buildOperatorSummary derives plain-language alert, sequence, and verified status from real ledger', async () => {
  const rows = [];
  for (const e of [parseAccessWebhook(ACCESS_DENIED_JSON), ...parseRelayCsv(RELAY_NIGHT_CSV)]) {
    await append(rows, e);
  }
  const cases = await correlate(rows);
  const m = buildOperatorSummary(rows, cases, {valid: true});
  assert.equal(m.statusKind, 'attention');
  assert.equal(m.count, 1);
  assert.match(m.headline, /Access denied\. The door stayed open/i);
  assert.equal(m.trustTitle, 'Evidence verified');
  assert.equal(m.sequence.length, 3);
  assert.equal(m.events.length, rows.length);
});

test('buildOperatorSummary surfaces Verification failed when integrity check fails', async () => {
  const rows = [];
  await append(rows, parseAccessWebhook(ACCESS_DENIED_JSON));
  const m = buildOperatorSummary(rows, [], {valid: false});
  assert.equal(m.statusKind, 'alert');
  assert.equal(m.trustTitle, 'Verification failed');
  assert.match(m.headline, /integrity check failed/i);
});

test('buildOperatorSummary handles empty ledger calmly', () => {
  const m = buildOperatorSummary([], [], {valid: true});
  assert.equal(m.statusKind, 'calm');
  assert.equal(m.count, 0);
  assert.equal(m.hasRows, false);
});

test('operator_mode.mjs uses zero innerHTML, storage, or network and index.html wires all operator ids', () => {
  const src = read('docs/operator_mode.mjs').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
  assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function/.test(src));
  assert.ok(!/localStorage|sessionStorage|indexedDB|fetch\(|XMLHttpRequest|WebSocket|sendBeacon/.test(src));

  const html = read('docs/index.html');
  const refs = new Set([...src.matchAll(/\$\('([A-Za-z0-9_-]+)'\)/g)].map(m => m[1]));
  const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
  for (const id of refs) {
    assert.ok(ids.has(id), `docs/index.html missing #${id} referenced by operator_mode.mjs`);
  }
});

test('operator.css has zero third-party URLs and honors prefers-reduced-motion', () => {
  const css = read('docs/operator.css');
  assert.doesNotMatch(css, /https?:\/\//i);
  assert.match(css, /prefers-reduced-motion\s*:\s*reduce/);
});
