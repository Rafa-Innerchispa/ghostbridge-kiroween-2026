/**
 * Live Lab console QA in real Chrome against the REAL private FastAPI service, with an invented config and token.
 * No Home Assistant is contacted: the service cannot reach one, which is exactly the OFFLINE/STALE path we want to see.
 * Authored by Kiro (Kiroween 2026). Run: node tests/browser-qa/live-lab.qa.mjs   (needs Chrome and `pip install fastapi uvicorn`)
 * Screenshots go to artifacts/ (git-ignored).
 */
import path from 'node:path';
import os from 'node:os';
import {mkdtempSync, writeFileSync} from 'node:fs';
import {spawn, spawnSync} from 'node:child_process';
import {ROOT, recorder, withBrowser, sleep} from './lib.mjs';

const rec = recorder('Live Lab console');
const {check} = rec;
const TOKEN = 'qa-token-not-a-secret';
const PORT = 8791;
const origin = `http://127.0.0.1:${PORT}`;
const OUT = path.join(ROOT, 'artifacts', 'live-lab');

const tmp = mkdtempSync(path.join(os.tmpdir(), 'gb-livelab-'));
const cfgPath = path.join(tmp, 'homelab.json');
writeFileSync(cfgPath, JSON.stringify({
  timezone_offset_hours: 0, db: path.join(tmp, 'qa.sqlite3'), sensor_faults: [],
  zones: {
    'binary_sensor.qa_door': {id: 'qa-door', name: 'QA door', kind: 'contact', expected_open: [], stuck_after_hours: 4},
    'binary_sensor.qa_motion': {id: 'qa-motion', name: '<b>QA motion</b>', kind: 'motion'},
  },
}));
const csv = path.join(tmp, 'h.csv');
writeFileSync(csv, ['entity_id,state,last_changed',
  'binary_sensor.qa_door,off,2026-01-10T00:00:00Z', 'binary_sensor.qa_door,on,2026-01-10T03:00:00Z', 'binary_sensor.qa_door,off,2026-01-10T03:10:00Z',
  'binary_sensor.qa_motion,off,2026-01-10T00:00:00Z', 'binary_sensor.qa_motion,on,2026-01-10T01:00:00Z', 'binary_sensor.qa_motion,off,2026-01-10T01:00:09Z'].join('\n'));
const env = {...process.env, GHOSTBRIDGE_HOME_CONFIG: cfgPath, GHOSTBRIDGE_OPERATOR_TOKEN: TOKEN, GHOSTBRIDGE_HA_URL: '', GHOSTBRIDGE_HA_TOKEN: ''};
const pyBin = process.env.PYTHON || 'python3';
const imp = spawnSync(pyBin, ['-m', 'ghostbridge.homelab', 'import', csv], {cwd: ROOT, env, encoding: 'utf8'});
if (imp.status !== 0) { console.error(imp.stdout, imp.stderr); process.exit(2); }
const server = spawn(pyBin, ['-m', 'ghostbridge.homelab', 'service', '--port', String(PORT)], {cwd: ROOT, env, stdio: 'ignore'});
for (let i = 0; i < 60; i++) { try { await fetch(origin + '/live-lab'); break; } catch { await sleep(250); } }

const G = id => `document.getElementById(${JSON.stringify(id)})`;
// the provenance matrix is a legend and the modal is hidden until opened; neither is a reading
const badges = b => b.eval(`[...document.querySelectorAll('.badge-source')].filter(e=>!e.closest('#tab-matrix')&&!e.closest('#evidence-modal')).map(e=>e.textContent.trim())`);
try {
  await withBrowser(rec, 'L1 desktop: no token, then token, then demo', async b => {
    await b.viewport(1440, 900);
    await b.goto(origin + '/live-lab', `!!${G('token-input')}`);
    await sleep(1200);
    check('L1.1 before any read nothing claims LIVE', !(await badges(b)).includes('LIVE'), (await badges(b)).join(','));
    check('L1.2 without a token the console says a token is required', /token required/i.test(await b.text('#mode-banner')), await b.text('#mode-banner'));
    check('L1.3 no sensor data is shown without a token', (await b.count('.sensor-item')) === 0);
    await b.shot(path.join(OUT, '1-no-token-1440.png'));

    await b.eval(`(()=>{const i=${G('token-input')};i.value=${JSON.stringify(TOKEN)};i.dispatchEvent(new Event('change'))})()`);
    await b.waitFor(`document.querySelectorAll('.sensor-item').length===2`, 'two sensor cards', 15000);
    const bs = await badges(b);
    check('L1.4 with the token it reads the real service', (await b.count('.sensor-item')) === 2);
    check('L1.5 Home Assistant unreachable is shown as not live', !bs.includes('LIVE') && /not reachable/i.test(await b.text('#mode-banner')), bs.join(',') + ' | ' + await b.text('#mode-banner'));
    check('L1.6 ledger blocks are RECORDED and the chain count is shown', (await b.text('#val-ledger-blocks')).includes('2') && bs.includes('RECORDED'), await b.text('#val-ledger-blocks'));
    check('L1.7 hostile markup in a sensor name renders as text', (await b.eval(`document.querySelectorAll('.sensor-name b').length`)) === 0 && (await b.eval(`[...document.querySelectorAll('.sensor-name')].some(e=>e.textContent==='<b>QA motion</b>')`)));
    check('L1.8 the token is not in the URL or storage', await b.eval(`!location.href.includes(${JSON.stringify(TOKEN)}) && localStorage.length===0 && sessionStorage.length===0`));
    await b.shot(path.join(OUT, '2-token-ha-offline-1440.png'));
    if (await b.count('.hash-cell') > 0) {
      await b.click('.hash-cell');
      await b.waitFor(`${G('evidence-modal')}.classList.contains('open')`, 'receipt modal');
      check('L1.9 a ledger hash opens its receipt', /event_ledger_receipt|VERIFIED/.test(await b.text('#modal-content')));
      await b.click('#modal-close-btn');
    }

    await b.click('#demo-btn');
    await b.waitFor(`document.querySelectorAll('.sensor-item').length===3`, 'demo cards');
    const demo = await badges(b);
    check('L1.10 synthetic demo is labelled and uses invented data', /SYNTHETIC DEMO/.test(await b.text('#mode-banner')) && demo.includes('SYNTHETIC') && !demo.includes('LIVE'), demo.join(','));
    check('L1.11 demo never shows the real entity names', !(await b.eval(`document.body.textContent`)).includes('qa_door'));
    await b.shot(path.join(OUT, '3-synthetic-demo-1440.png'));
    check('L1.12 no console errors', (await b.drainErrors()).length === 0);
  });

  await withBrowser(rec, 'L2 mobile 390: layout and overflow', async b => {
    await b.viewport(390, 844, true);
    await b.goto(origin + '/live-lab?demo=1', `document.querySelectorAll('.sensor-item').length===3`);
    const o = await b.overflow();
    check('L2.1 no horizontal overflow at 390 px', o.scrollW <= o.clientW + 1 && o.bad.length === 0, JSON.stringify(o));
    check('L2.2 badges stay inside their cards', await b.eval(`[...document.querySelectorAll('.sensor-item')].every(c=>[...c.querySelectorAll('.badge-source')].every(x=>x.getBoundingClientRect().right<=c.getBoundingClientRect().right+1))`));
    await b.shot(path.join(OUT, '4-demo-mobile-390.png'));
  });
} finally {
  server.kill();
}
const s = rec.summary();
console.log(JSON.stringify({pass: s.pass, fail: s.fail}));
process.exit(s.fail ? 1 : 0);


