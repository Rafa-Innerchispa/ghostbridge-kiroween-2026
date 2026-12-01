#!/usr/bin/env node
/**
 * Live Lab end-to-end probe through an SSH tunnel to the private service. Read only: it sends no light request and approves nothing.
 *
 *   ssh -i ~/.ssh/gb_tunnel_ed25519 -N -L 127.0.0.1:8770:127.0.0.1:8770 <user>@<private host>     (see docs/PRIVATE_DEPLOYMENT.md)
 *   GB_OPERATOR_TOKEN=<operator token> node tools/live_lab_e2e.mjs [--base http://127.0.0.1:8770]
 *
 * The token is read from the environment and never printed. The base URL must be loopback.
 * Output: a pass/fail list on stdout and artifacts/live-lab/e2e-<time>.json with counts and ages only (no entity ids, no names).
 * Exit codes: 0 all checks passed, 1 a check failed, 3 blocked (tunnel down or no token), so a blocker is never reported as a pass.
 */
import {mkdirSync, writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const argBase = process.argv.indexOf('--base');
const BASE = (argBase > 0 ? process.argv[argBase + 1] : 'http://127.0.0.1:8770').replace(/\/$/, '');
const TOKEN = (process.env.GB_OPERATOR_TOKEN || '').trim();
const out = {at: new Date().toISOString(), checks: [], summary: {}};
let failed = 0;
const check = (name, ok, detail = '') => { out.checks.push({name, ok: !!ok, detail}); console.log((ok ? 'PASS ' : 'FAIL ') + name + (!ok && detail ? '  -> ' + detail : '')); if (!ok) failed++; };

if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(BASE)) { console.error('BLOCKED: --base must be a loopback URL (use the SSH tunnel).'); process.exit(3); }
const call = async (method, p, {token, body} = {}) => {
  const headers = {};
  if (token) headers['X-GhostBridge-Token'] = token;
  if (body) headers['Content-Type'] = 'application/json';
  const res = await fetch(BASE + p, {method, headers, body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(8000)});
  let data = null; try { data = await res.json(); } catch { /* not json */ }
  return {status: res.status, data};
};

try { await call('GET', '/livez'); } catch (e) { console.error(`BLOCKED: nothing answers on ${BASE}. Open the SSH tunnel first. (${e.cause?.code || e.name})`); process.exit(3); }
if (!TOKEN) { console.error('BLOCKED: set GB_OPERATOR_TOKEN in the environment (the operator token, never the Home Assistant token).'); process.exit(3); }

const noAuth = await call('GET', '/api/ghostbridge/health');
check('E1 health without a token is refused (401)', noAuth.status === 401, `HTTP ${noAuth.status}`);
const urlTok = await call('GET', '/api/ghostbridge/health?token=x');
check('E2 a token in the URL is rejected (400)', urlTok.status === 400, `HTTP ${urlTok.status}`);
const bad = await call('GET', '/api/ghostbridge/sensors', {token: 'not-the-token'});
check('E3 a wrong token is refused (401)', bad.status === 401, `HTTP ${bad.status}`);

const health = await call('GET', '/api/ghostbridge/health', {token: TOKEN});
check('E4 health with the operator token answers 200', health.status === 200, `HTTP ${health.status}`);
const ledger = health.data?.ledger || {};
check('E5 the ledger chain verifies on the server', ledger.valid === true && ledger.checked > 0, `valid=${ledger.valid} checked=${ledger.checked}`);
const ha = !!health.data?.ha_connection?.connected;
out.summary.home_assistant_connected = ha;
check('E6 the service reports Home Assistant as connected', ha, 'not connected: sensor values would be STALE, not LIVE');

const sensors = await call('GET', '/api/ghostbridge/sensors', {token: TOKEN});
const list = Array.isArray(sensors.data) ? sensors.data : [];
check('E7 sensors returns real zones', sensors.status === 200 && list.length > 0, `HTTP ${sensors.status}, ${list.length} zones`);
const now = Date.now();
const live = list.filter((s) => s.source === 'LIVE');
const withTime = list.filter((s) => s.last_changed && !Number.isNaN(Date.parse(s.last_changed)));
const ages = withTime.map((s) => Math.round((now - Date.parse(s.last_changed)) / 1000)).sort((a, b) => a - b);
out.summary.zones = list.length; out.summary.live = live.length; out.summary.with_timestamp = withTime.length;
out.summary.state_counts = list.reduce((m, s) => { m[s.live_state] = (m[s.live_state] || 0) + 1; return m; }, {});
out.summary.age_seconds = {min: ages[0] ?? null, median: ages[Math.floor(ages.length / 2)] ?? null, max: ages[ages.length - 1] ?? null};
check('E8 every zone is marked LIVE by the service', list.length > 0 && live.length === list.length, `${live.length}/${list.length} LIVE`);
check('E9 every zone carries a valid last_changed timestamp', list.length > 0 && withTime.length === list.length, `${withTime.length}/${list.length}`);
check('E10 no timestamp is in the future (clock sanity, 5 s)', ages.every((a) => a >= -5), `min age ${ages[0]} s`);

const ev = await call('GET', '/api/ghostbridge/events?limit=5', {token: TOKEN});
check('E11 events are readable', ev.status === 200 && Array.isArray(ev.data), `HTTP ${ev.status}`);
const inc = await call('GET', '/api/ghostbridge/incidents', {token: TOKEN});
out.summary.incidents = Array.isArray(inc.data) ? inc.data.length : null;
check('E12 incidents are readable', inc.status === 200 && Array.isArray(inc.data), `HTTP ${inc.status}`);

const approve = await call('POST', '/api/ghostbridge/actions/does-not-exist/approve', {token: TOKEN, body: {}});
check('E13 the operator token cannot approve an action (403)', approve.status === 403, `HTTP ${approve.status}`);
const reject = await call('POST', '/api/ghostbridge/actions/does-not-exist/reject', {token: TOKEN, body: {}});
check('E14 the operator token cannot reject an action (403)', reject.status === 403, `HTTP ${reject.status}`);
const generic = await call('POST', '/api/ghostbridge/events', {token: TOKEN, body: {}});
check('E15 arbitrary writes are refused (405)', generic.status === 405, `HTTP ${generic.status}`);

out.summary.failed = failed;
const dir = path.join(ROOT, 'artifacts', 'live-lab'); mkdirSync(dir, {recursive: true});
const file = path.join(dir, `e2e-${out.at.replace(/[:.]/g, '-')}.json`);
writeFileSync(file, JSON.stringify(out, null, 2));
console.log(`\n${out.checks.length - failed}/${out.checks.length} checks passed. Summary written to ${path.relative(ROOT, file)}`);
process.exit(failed ? 1 : 0);
