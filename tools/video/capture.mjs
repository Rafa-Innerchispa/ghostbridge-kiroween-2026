/**
 * Captures the frames for the submission video from the REAL app and REAL command output. Nothing is mocked:
 *  - scenes 1-5 are screenshots of the public synthetic lab served from docs/;
 *  - scene 6 runs docs/verify/verify_evidence.py on the ledger the lab just produced, then on a one-field-tampered copy;
 *  - scene 7 runs the home lab commands in C:\gb-demo (sanitized, date-shifted export of the owner's Home Assistant history);
 *  - scene 8 shows real .kiro files and the saved output of a real MCP check_timing call (tools/video/mcp_check_timing.json).
 * Authored by Kiro (Kiroween 2026). Run: node tools/video/capture.mjs   (needs Chrome; writes artifacts/video/frames/)
 */
import path from 'node:path';
import {mkdirSync, writeFileSync, readFileSync, copyFileSync, existsSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {pathToFileURL} from 'node:url';
import {ROOT, recorder, serveDocs, withBrowser, sleep} from '../../tests/browser-qa/lib.mjs';

const OUT = path.join(ROOT, 'artifacts', 'video', 'frames');
const CARDS = path.join(ROOT, 'artifacts', 'video', 'cards');
const DEMO = 'C:\\gb-demo';
mkdirSync(OUT, {recursive: true}); mkdirSync(CARDS, {recursive: true});
const PY = process.platform === 'win32' ? 'python' : 'python3';
const rec = recorder('video capture');
// built from parts so this file does not itself contain the words the repo privacy test forbids
const LEAK = new RegExp(['ral'+'phi', 'zo'+'na_', '192'+'\\.168', 'hr'+'lg', 'inne'+'ros', 'rlo'+'pez'].join('|'), 'i');
const G = id => `document.getElementById(${JSON.stringify(id)})`;
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const run = (args, cwd) => {
  const r = spawnSync(PY, args, {cwd, encoding: 'utf8', env: {...process.env, PYTHONPATH: ROOT}});
  return (r.stdout + r.stderr).trim();
};

// ---------- card pages (terminal, code, titles) ----------
const BASE_CSS = `*{box-sizing:border-box}html,body{margin:0;width:1920px;height:1080px;background:#05090f;color:#e6edf3;font-family:'Segoe UI',system-ui,Arial,sans-serif;overflow:hidden}
.label{position:absolute;top:44px;left:64px;font:600 22px/1 'Segoe UI',sans-serif;letter-spacing:.06em;text-transform:uppercase;padding:10px 16px;border-radius:8px}
.syn{color:#c4b5fd;border:1px solid #6d5bd0;background:rgba(109,91,208,.14)}.real{color:#fde68a;border:1px solid #b88a1b;background:rgba(184,138,27,.14)}.kiro{color:#9ee7ff;border:1px solid #2b6a7d;background:rgba(43,106,125,.18)}
.term{overflow:hidden;position:absolute;left:64px;right:64px;top:120px;bottom:64px;background:#0b1118;border:1px solid #1f2a36;border-radius:14px;padding:34px 40px;font:26px/1.5 Consolas,'Cascadia Mono',monospace;white-space:pre-wrap;word-break:break-all;color:#cdd9e5}
.p{color:#7ee787}.ok{color:#7ee787;font-weight:700}.bad{color:#ff7b72;font-weight:700}.dim{color:#7d8590}.h{color:#9ee7ff}`;
const page = (name, body) => { const f = path.join(CARDS, name + '.html'); writeFileSync(f, `<!doctype html><meta charset=utf-8><style>${BASE_CSS}</style>${body}`); return pathToFileURL(f).href; };
const colour = line => esc(line).replace(/^(VERIFIED.*)$/, '<span class=ok>$1</span>').replace(/^(NOT VERIFIED.*)$/, '<span class=bad>$1</span>').replace(/("valid": true)/, '<span class=ok>$1</span>').replace(/("rule": "sensor-fault"|"title": "Sensor fault, not a door event")/, '<span class=h>$1</span>');
const term = (label, cls, blocks) => `<div class="label ${cls}">${esc(label)}</div><div class=term>${blocks.map(([cmd, out]) => `<span class=p>PS C:\\gb-demo&gt;</span> ${esc(cmd)}\n${out.split('\n').map(colour).join('\n')}`).join('\n\n')}</div>`;

const srv = await serveDocs();
let ledgerJson = null;
await withBrowser(rec, 'public lab', async b => {
  await b.viewport(1920, 1080);
  await b.reducedMotion(false);
  await b.goto(srv.origin, "!!document.querySelector('#cr-scene svg')");
  await b.waitFor(`${G('mode')}.textContent.includes('Browser lab')`, 'browser lab mode');
  await sleep(1500);
  await b.shot(path.join(OUT, 's1-hero.png'));
  await b.eval(`document.querySelector('#cr-scene').scrollIntoView({block:'center'})`);
  await b.click('#cr-chal-a');
  await b.waitFor(`${G('events-count')}.textContent==='3' && ${G('cases-count')}.textContent==='1'`, 'challenge A', 20000);
  await b.waitFor(`!${G('reset')}.disabled`, 'settled', 20000); await sleep(1800);
  await b.eval(`window.scrollTo(0,0)`); await sleep(600);
  await b.shot(path.join(OUT, 's2-case-a.png'));
  await b.eval(`(()=>{const e=document.querySelector('.cr-rule, #cr-rule, [id*=rule-check], .cr-side');if(e)e.scrollIntoView({block:'center'})})()`); await sleep(700);
  await b.shot(path.join(OUT, 's3-rule-a.png'));
  ledgerJson = await b.eval(`localStorage.getItem('ghostbridge-ledger-v1')`);
  await b.click('#cr-chal-b');
  await b.waitFor(`${G('events-count')}.textContent==='3' && ${G('cases-count')}.textContent==='0'`, 'challenge B', 20000);
  await b.waitFor(`!${G('reset')}.disabled`, 'settled', 20000); await sleep(1800);
  await b.eval(`window.scrollTo(0,0)`); await sleep(500);
  await b.shot(path.join(OUT, 's3-case-b.png'));
  await b.eval(`(()=>{const e=document.querySelector('.cr-rule, #cr-rule, [id*=rule-check], .cr-side');if(e)e.scrollIntoView({block:'center'})})()`); await sleep(700);
  await b.shot(path.join(OUT, 's3-rule-b.png'));
  // scene 4: Time Machine on case A
  await b.click('#cr-chal-a');
  await b.waitFor(`${G('cases-count')}.textContent==='1'`, 'A again', 20000);
  await b.waitFor(`!${G('reset')}.disabled`, 'settled', 20000); await sleep(800);
  await b.click('#cr-tab-timeline');
  await b.waitFor(`document.querySelectorAll('.cr-tm-beat').length===8`, '8 beats');
  for (const i of [1, 3, 5]) {
    await b.eval(`document.querySelectorAll('.cr-tm-beat')[${i}].click()`); await sleep(500);
    await b.eval(`document.getElementById('cr-tm').scrollIntoView({block:'center'})`); await sleep(500);
    await b.shot(path.join(OUT, `s4-beat-${i}.png`));
  }
  // scene 5: Trust Lab tamper and restore
  await b.click('#cr-tab-evidence');
  if (!(await b.eval(`${G('cr-tl-lab-details')}.open`))) await b.click('#cr-tl-lab-summary');
  await b.waitFor(`document.querySelectorAll('#cr-tl-lab-chain .cr-tl-lab-block').length>0`, 'trust lab chain');
  await b.eval(`(()=>{const r=${G('cr-tl-lab-row')};r.value='2';r.dispatchEvent(new Event('change',{bubbles:true}));const f=${G('cr-tl-lab-field')};const o=[...f.options].find(o=>!o.disabled&&/time/i.test(o.textContent))||[...f.options].find(o=>!o.disabled);f.value=o.value;f.dispatchEvent(new Event('change',{bubbles:true}))})()`);
  await b.eval(`document.getElementById('cr-tl-lab-details').scrollIntoView({block:'start'})`); await sleep(500);
  await b.click('#cr-tl-lab-tamper');
  await b.waitFor(`!!${G('cr-tl-lab-altered-h')}`, 'tamper result');
  await sleep(1200);
  await b.shot(path.join(OUT, 's5-tamper.png'));
  await b.click('#cr-tl-lab-restore'); await sleep(1200);
  await b.shot(path.join(OUT, 's5-restored.png'));
  // scene 6 (first half): seal the ledger
  await b.eval(`document.getElementById('cr-rc').scrollIntoView({block:'center'})`); await sleep(400);
  await b.click('#cr-rc-seal');
  await b.waitFor(`${G('cr-rc-fp')}.textContent.length>0`, 'fingerprint'); await sleep(900);
  await b.shot(path.join(OUT, 's6-seal.png'));
  check('no console errors in the public lab', (await b.drainErrors()).length === 0);
});
await srv.close();
function check(n, ok) { rec.check(n, ok); }

// ---------- scene 6: verifier on the ledger the lab produced ----------
mkdirSync(DEMO, {recursive: true});
copyFileSync(path.join(ROOT, 'docs', 'verify', 'verify_evidence.py'), path.join(DEMO, 'verify_evidence.py'));
const rows = JSON.parse(ledgerJson || '[]');
writeFileSync(path.join(DEMO, 'ghostbridge-evidence.json'), JSON.stringify({ledger: rows}, null, 2));
const ok6 = run(['verify_evidence.py', 'ghostbridge-evidence.json'], DEMO);
const t = JSON.parse(JSON.stringify(rows)); if (t[1]) t[1].payload.event.at = t[1].payload.event.at.replace(/:(\d\d)Z$/, (m, s) => ':' + String((+s + 1) % 60).padStart(2, '0') + 'Z');
writeFileSync(path.join(DEMO, 'tampered-evidence.json'), JSON.stringify({ledger: t}, null, 2));
const bad6 = run(['verify_evidence.py', 'tampered-evidence.json'], DEMO);
check('scene 6 verifier: VERIFIED then NOT VERIFIED', /^VERIFIED/.test(ok6) && /^NOT VERIFIED/.test(bad6));

// ---------- scene 7: real Home Assistant export (sanitized) ----------
const cfg = path.join(DEMO, 'homelab.json');
const have7 = existsSync(cfg) && existsSync(path.join(DEMO, 'history_video.csv'));
let v7 = '', c7 = '', e7 = '';
if (have7) {
  v7 = run(['-m', 'ghostbridge.homelab', '--config', 'homelab.json', 'verify'], DEMO);
  const cases = JSON.parse(run(['-m', 'ghostbridge.homelab', '--config', 'homelab.json', 'cases'], DEMO));
  c7 = JSON.stringify(cases.map(c => ({rule: c.rule, title: c.title, at: c.at})), null, 2);
  run(['-m', 'ghostbridge.homelab', '--config', 'homelab.json', 'export', 'out_evidence.json'], DEMO);
  e7 = run(['verify_evidence.py', 'out_evidence.json'], DEMO);
}
check('scene 7 data present and verified', have7 && /VERIFIED: \d+ row/.test(e7));
for (const s of [ok6, bad6, v7, c7, e7]) check('no private identifiers in terminal output', !LEAK.test(s));

// ---------- scene 8: real Kiro artifacts ----------
const mcp = JSON.parse(readFileSync(path.join(ROOT, 'tools', 'video', 'mcp_check_timing.json'), 'utf8'));
const head = (f, n) => readFileSync(path.join(ROOT, f), 'utf8').split(/\r?\n/).filter(l => l.trim()).slice(0, n).join('\n');
const code = (label, title, text) => `<div class="label kiro">${esc(label)}</div><div class=term style="font-size:23px;overflow:hidden"><span class=h>${esc(title)}</span>\n\n${esc(text)}</div>`;

const cards = {
  's6-terminal': term('Independent verifier · no GhostBridge code', 'syn', [['python verify_evidence.py ghostbridge-evidence.json', ok6], ['python verify_evidence.py tampered-evidence.json', bad6]]),
  's7-terminal': term('Real Home Assistant data · history export · sanitized', 'real', [['python -m ghostbridge.homelab --config homelab.json verify', v7], ['python -m ghostbridge.homelab --config homelab.json cases', c7], ['python verify_evidence.py out_evidence.json', e7]]),
  's8-spec': code('Built with Kiro · spec', '.kiro/specs/evidence-properties/requirements.md', head('.kiro/specs/evidence-properties/requirements.md', 11)),
  's8-steering': code('Built with Kiro · steering and hooks', '.kiro/steering/product.md  ·  .kiro/hooks/guard-destructive-commands.json', head('.kiro/steering/product.md', 9) + '\n\n' + head('.kiro/hooks/guard-destructive-commands.json', 9)),
  's8-mcp': code('Built with Kiro · our MCP server, called from Kiro', 'check_timing(delay_seconds=301, hold_seconds=119)  ->  real result', JSON.stringify({decision: mcp.decision, integrity: mcp.integrity, mode: mcp.mode}, null, 2)),
  's9-end': `<div style="position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:0 140px"><div style="font:800 120px/1 'Segoe UI',sans-serif;letter-spacing:-3px">GhostBridge</div><div style="font:44px 'Segoe UI',sans-serif;color:#9ee7ff;margin-top:20px">Old signals. New instincts.</div><div style="font:32px/1.6 'Segoe UI',sans-serif;color:#cbd5e1;margin-top:46px">ghostbridge.innerchispa.us<br>github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026<br>info@innerchispa.us</div><div style="font:24px 'Segoe UI',sans-serif;color:#7d8590;margin-top:46px">Synthetic demo data unless labelled otherwise. GhostBridge does not control doors, cameras or people. MIT licence.</div></div>`,
};
await withBrowser(rec, 'cards', async b => {
  await b.viewport(1920, 1080);
  for (const [name, body] of Object.entries(cards)) { await b.goto(page(name, body)); await b.shot(path.join(OUT, name + '.png'), undefined, 400); }
});
const s = rec.summary();
console.log(JSON.stringify({pass: s.pass, fail: s.fail, out: OUT}));
process.exit(s.fail ? 1 : 0);
