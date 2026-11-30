/**
 * Generates the YouTube thumbnail (1280x720) from the PUBLIC synthetic lab: runs Challenge A, closes the Forge panel,
 * then overlays a title on a throwaway layer. No site file is changed.
 * Authored by Kiro (Kiroween 2026). Run: node tests/browser-qa/thumbnail.qa.mjs
 */
import path from 'node:path';
import {ROOT, recorder, serveDocs, withBrowser, sleep} from './lib.mjs';
const OUT = path.join(ROOT, 'docs', 'submission', 'video', 'thumbnail.png');
const srv = await serveDocs();
const rec = recorder('thumbnail');
const G = id => `document.getElementById(${JSON.stringify(id)})`;
await withBrowser(rec, 'thumbnail', async b => {
  await b.viewport(1280, 720);
  await b.goto(srv.origin, "!!document.querySelector('#cr-scene svg')");
  await b.click('#cr-chal-a');
  await b.waitFor(`${G('cases-count')}.textContent==='1'`, 'case formed', 20000);
  await sleep(1200);
  await b.eval(`(()=>{
    [...document.querySelectorAll('button')].filter(x=>/^\\s*\\S?\\s*Close\\s*$/.test(x.textContent)&&x.offsetParent).forEach(x=>x.click());
    window.scrollTo(0,0);
  })()`);
  await sleep(900);
  await b.eval(`(()=>{
    const d=document.createElement('div');
    d.style.cssText='position:fixed;inset:0;z-index:99999;display:flex;flex-direction:column;justify-content:center;padding:0 64px;background:linear-gradient(90deg,rgba(5,9,15,1) 0%,rgba(5,9,15,.985) 50%,rgba(5,9,15,.3) 76%,rgba(5,9,15,0) 100%);font-family:system-ui,Segoe UI,Arial,sans-serif;color:#fff;pointer-events:none';
    d.innerHTML='<div style="max-width:640px"><div style="font-size:92px;font-weight:800;letter-spacing:-2px;line-height:1">GhostBridge</div><div style="font-size:40px;margin-top:14px;color:#9ee7ff">Old signals. New instincts.</div><div style="font-size:27px;margin-top:20px;color:#cbd5e1;line-height:1.35">Legacy alarms become one explained incident, with evidence anyone can verify.</div><div style="margin-top:26px;display:inline-block;font-size:20px;padding:6px 14px;border:1px solid #3b6b7d;border-radius:6px;color:#9ee7ff">Kiroween 2026 \\u00b7 Resurrection</div></div>';
    document.body.appendChild(d);
  })()`);
  await b.shot(OUT, undefined, 800);
});
await srv.close();
const s = rec.summary();
console.log(JSON.stringify({pass: s.pass, fail: s.fail, out: OUT}));
process.exit(s.fail ? 1 : 0);
