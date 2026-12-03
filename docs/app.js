import {devices,scenario,append,verify} from './engine.mjs';
import {filterBySeverity} from './filters.mjs';
import {correlate} from './correlator.mjs';
import {parseRelayCsv,parseAccessWebhook} from './fixture_replay.mjs';
import {RELAY_NIGHT_CSV,ACCESS_DENIED_JSON} from './fixtures.js';
import {buildReconstruction} from './reconstruction.mjs';
import {FORGE_DEFAULTS,makeForgeEvents,evaluateForge} from './signal_forge.mjs';
import {mountReconstruction,mountReconstructionError} from './reconstruction-view.mjs';
import {mountControlRoom} from './control_room_view.mjs';
import {mountShowcase} from './showcase_view.mjs';
import {mountOperatorMode} from './operator_mode.mjs';
import {validCases} from './control_room.mjs';
const scrollBehavior=()=>typeof matchMedia==='function'&&matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth';
const $=id=>document.getElementById(id),key='ghostbridge-ledger-v1';
let rows=[],busy=false,last=null,local=false,caseRenderToken=0,lastForge=null;
// Control Room (UI only): latest derived cases, and the mounted view. Never persisted or exported.
let cr=null,op=null,lastCases=[];

// Interactive reconstruction: UI-only, read-only projection. Never stored or exported.
let recon=null,reconToken=0;
function closeReconstruction(restoreFocus=false){
  reconToken++;
  const host=$('reconstruction'),trigger=recon&&recon.trigger;
  if(recon&&recon.view)recon.view.destroy();
  recon=null;
  if(host){host.replaceChildren();host.hidden=true;}
  if(restoreFocus&&trigger&&trigger.isConnected)trigger.focus();
}
async function openReconstruction(c,trigger){
  const host=$('reconstruction');if(!host||busy)return;
  closeReconstruction();
  const token=++reconToken;
  host.hidden=false;
  const onClose=()=>closeReconstruction(true);
  try{
    const model=await buildReconstruction(rows,c);
    if(token!==reconToken)return; // ledger changed or closed while verifying
    const reduced=typeof matchMedia==='function'&&matchMedia('(prefers-reduced-motion: reduce)').matches;
    const view=mountReconstruction(host,model,{reducedMotion:reduced,onClose});
    recon={view,caseId:c.id,trigger};
    view.focus();
    host.scrollIntoView({block:'start',behavior:reduced?'auto':'smooth'});
    status(`Reconstructing ${c.id} from ${model.integrity.checked} verified ledger records. Use Play, Next, or the timeline.`);
  }catch(e){
    if(token!==reconToken)return;
    const view=mountReconstructionError(host,e,{onClose});
    recon={view,caseId:c.id,trigger};
    view.focus();
    status('Reconstruction unavailable: '+(e.message||e),true);
  }
}

// UI-only severity filter state — ephemeral, never written to ledger or storage.
let activeSeverity='all';

function status(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
function save(){if(!local){try{localStorage.setItem(key,JSON.stringify(rows));}catch{status('Storage unavailable. This session works in memory; export before closing.',true);}}}
async function api(path,body){
  const r=await fetch('/api/'+path,{...(body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
  if(!r.ok)throw Error((await r.json()).error||'Local API failed');
  return r.json();
}
function text(tag,value,className){const n=document.createElement(tag);n.textContent=value;if(className)n.className=className;return n;}

function updateSeverityButtons(){
  for(const v of ['all','high','medium']){
    const btn=$('filter-'+v);if(!btn)continue;
    const active=v===activeSeverity;
    btn.setAttribute('aria-pressed',String(active));
    btn.classList.toggle('filter-active',active);
  }
}

async function renderCases(){
  const panel=$('cases-panel');if(!panel)return;
  const token=++caseRenderToken;
  let cases=[],error=null;
  try{
    if(local){
      // The localhost endpoint verifies the ledger before deriving cases.
      const data=await api('cases');
      cases=data.cases||[];
    }else{
      const integrity=await verify(rows);
      if(!integrity.valid)throw new Error('Ledger integrity verification failed');
      cases=await correlate(rows);
    }
  }catch(e){error=e.message||String(e);}
  // A previous async render must not overwrite a more recent Reset/replay.
  if(token!==caseRenderToken)return;
  lastCases=error?[]:cases;if(cr)cr.refresh();if(op)op.refresh();
  const count=$('cases-count');if(count)count.textContent=cases.length;
  // A reconstruction must never outlive the evidence it was built from.
  if(recon&&(error||!cases.some(c=>c.id===recon.caseId))){
    closeReconstruction();
    status('Reconstruction closed because its case is no longer in the verified ledger.');
  }
  if(error){
    panel.replaceChildren(text('p','Correlated cases unavailable: '+error,'empty empty-filter'));
    return;
  }
  if(!cases.length){
    panel.replaceChildren(text('p',rows.length?'No correlated cases in this ledger. A denied access followed within 5 minutes by a held-open door (≥120 s) generates a case.':'Run the Legacy Bridge demo or a scenario to see correlated cases.','empty'));
    return;
  }
  panel.replaceChildren(...cases.map(c=>{
    const item=document.createElement('div');item.className='case-item';
    const b=text('button','','finding case-card');b.type='button';
    const hdr=document.createElement('div');hdr.className='case-hdr';
    hdr.append(text('span','⚡','case-icon'),text('span',c.severity,'severity'),text('strong',c.title));
    b.append(hdr,text('p',c.explanation),text('small',c.rule+' · '+c.event_ids.join(' + ')));
    const hashes=document.createElement('div');hashes.className='case-hashes';
    for(const h of c.evidence_hashes)hashes.append(text('code',h.slice(0,16)+'…'));
    b.append(hashes);
    b.onclick=()=>{$('inspection').textContent=JSON.stringify(c,null,2);$('inspection').scrollIntoView({block:'nearest',behavior:scrollBehavior()});};
    const open=text('button','◎ Reconstruct case','recon-open');open.type='button';
    open.setAttribute('aria-label','Reconstruct case '+c.id+' from the verified ledger');
    open.onclick=()=>openReconstruction(c,open);
    item.append(b,open);
    return item;
  }));
}

function render(){
 const events=rows.map(r=>r.payload.event),findings=rows.filter(r=>r.payload.incident);
 const visibleFindings=filterBySeverity(rows,activeSeverity);
 $('events-count').textContent=events.length;
 $('incidents-count').textContent=findings.length;
 $('finding-label').textContent=findings.length?'EXPLAINABLE FINDINGS':'NO INCIDENTS RECORDED';
 updateSeverityButtons();

 $('devices').replaceChildren(...Object.entries(devices).map(([id,d])=>{const n=text('div','','device'),latest=events.filter(e=>e.device===id).at(-1);n.append(text('span',{contact:'◫',presence:'⌁',access:'▣',camera:'◉'}[d.kind],'icon'));const label=text('div','');label.append(text('strong',d.name),text('small',d.protocol+' · simulated'));n.append(label,text('span',latest?latest.type.split('.')[1]:'Awaiting signal','device-state'+(latest?.type==='camera.offline'?' offline':'')));return n;}));

 let incidentNodes;
 if(!findings.length){
  incidentNodes=[text('p',events.length?'This shift has no detected incidents. Every received event remains available below.':'The quiet before the shift. Run a scenario to inspect the findings.','empty')];
 }else if(!visibleFindings.length){
  incidentNodes=[text('p',`No ${activeSeverity}-severity incidents in this shift. Switch to All or another severity to see recorded findings.`,'empty empty-filter')];
 }else{
  incidentNodes=visibleFindings.map(r=>{const f=r.payload.incident,b=text('button','','finding');b.append(text('span',f.severity,'severity'),text('strong',f.title),text('p',f.explanation),text('small',f.rule+' → '+f.event_id));b.onclick=()=>{$('inspection').textContent=JSON.stringify(r,null,2);$('inspection').scrollIntoView({block:'nearest',behavior:scrollBehavior()});};return b;});
 }
 $('incidents').replaceChildren(...incidentNodes);

 $('timeline-empty').hidden=!!events.length;
 $('timeline').replaceChildren(...rows.map(r=>{const e=r.payload.event,n=document.createElement('tr');for(const v of [e.at.slice(11,19),devices[e.device]?.name??e.device,e.type,r.hash.slice(0,16)+'…'])n.append(text('td',v));return n;}));
 $('replay').disabled=busy||!last;
 renderCases();
 if(cr)cr.refresh();if(op)op.refresh();
}

async function run(name,replay=false){if(busy)return;closeReconstruction();busy=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);let added=0;
 try{
 for(const e of scenario(name)){
  for(let i=0;i<4;i++){$('p'+i).classList.add('active');status(`${e.id}: ${['capturing synthetic signal','validating event contract','evaluating deterministic rules','linking SHA-256 evidence'][i]}`);await new Promise(r=>setTimeout(r,100));}
  if(local){const result=await api('events',e);if(result.created)added++;rows=(await api('state')).ledger;}else if(await append(rows,e))added++;
  save();render();
  for(let i=0;i<4;i++)$('p'+i).classList.remove('active');
 }
 last=name;const result=await verify(rows);$('integrity-label').textContent=result.valid?'Verified':'FAILED';
 status(replay?`Replay complete: ${added} new events. Identical event IDs produce no duplicate evidence or incidents.`:`${name==='night'?'Night Watch':name==='normal'?'Normal Shift':'Access Denied'} complete: ${added} new events, ${rows.filter(r=>r.payload.incident).length} total incidents. Pipeline pacing is visual; rules run locally without an AI request.`);
 }catch(e){status(e.message,true);}finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);for(let i=0;i<4;i++)$('p'+i).classList.remove('active');render();}
}

// Legacy Bridge Demo — synthetic fixtures; local server persists through /api/events.
async function runLegacyBridgeDemo(){
  if(busy)return;closeReconstruction();busy=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);
  status('Legacy Bridge Demo: parsing synthetic CSV and JSON fixtures locally…');
  try{
    // Parse synthetic sources in-browser, then ingest through the correct store.
    const relayEvents=parseRelayCsv(RELAY_NIGHT_CSV);
    const accessEvent=parseAccessWebhook(ACCESS_DENIED_JSON);
    let added=0;
    if(local){
      // Exercise the actual Python access webhook adapter in localhost mode.
      const accessResult=await api('adapters/access',ACCESS_DENIED_JSON);
      if(accessResult.created)added++;
      for(const e of relayEvents){
        const result=await api('events',e);
        if(result.created)added++;
      }
      rows=(await api('state')).ledger;
    }else{
      for(const e of [accessEvent,...relayEvents])if(await append(rows,e))added++;
      save();
    }
    const result=await verify(rows);
    $('integrity-label').textContent=result.valid?'Verified':'FAILED';
    if(!result.valid)throw new Error('Evidence chain integrity verification failed');
    last='legacy';
    const cases=local?(await api('cases')).cases:await correlate(rows);
    const transport=local?'local Python/SQLite API':'browser-only fixture replay';
    status(`Legacy Bridge Demo complete: ${added} new events ingested via synthetic adapter parsers (${transport}). ${cases.length} correlated case${cases.length!==1?'s':''} derived. No live hardware or surveillance.`);
    render();
  }catch(e){
    if(local){try{rows=(await api('state')).ledger;}catch{}}
    status('Legacy Bridge Demo error: '+e.message,true);
    render();
  }finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);if(cr)cr.refresh();if(op)op.refresh();}
}


/** Interactive Signal Forge. Uses the same canonical contract, ledger and correlator.
 *  Authored by ChatGPT direct execution; not a Kiro IDE contribution. */
function forgeConfig(){
 return {delaySeconds:Number($('forge-gap').value),holdSeconds:Number($('forge-hold').value),cameraOffline:$('forge-camera').checked};
}
function previewForge(){
 const cfg=forgeConfig(),decision=evaluateForge(cfg);
 $('forge-gap-value').textContent=cfg.delaySeconds+' s';
 $('forge-hold-value').textContent=cfg.holdSeconds+' s';
 const box=$('forge-preview');
 box.classList.toggle('is-fail',!decision.willCorrelate);
 box.textContent=(decision.willCorrelate?'✓ Predicted correlation. ':'⊘ No correlation predicted. ')+decision.explanation+' Click Run investigation to verify with real ledger hashes.';
}
function forgePreset(delay,hold){
 $('forge-gap').value=String(delay);$('forge-hold').value=String(hold);
 previewForge();$('forge-gap').focus();
}
async function runForge(replay=false){
 if(busy)return;
 closeReconstruction();
 busy=true;
 document.querySelectorAll('button').forEach(b=>b.disabled=true);
 try{
  const config=replay?lastForge:forgeConfig();
  if(!config)throw new Error('No previous Signal Forge investigation to replay');
  const evs=makeForgeEvents(config);
  if(!replay){
   // This is a clearly labeled synthetic lab action; do not touch physical devices.
   if(local)await api('reset',{});
   rows=[];activeSeverity='all';last=null;save();
  }
  let added=0;
  for(const e of evs){
   if(local){
    const result=await api('events',e);
    if(result.created)added++;
   }else if(await append(rows,e))added++;
  }
  if(local)rows=(await api('state')).ledger;
  else save();
  const integrity=await verify(rows);
  if(!integrity.valid)throw new Error('Source evidence SHA-256 chain verification failed');
  const cases=local?(await api('cases')).cases:await correlate(rows);
  const expectation=evaluateForge(config);
  if((cases.length>0)!==expectation.willCorrelate)throw new Error('Correlation engine and threshold explanation disagree');
  const outcome=cases.length
   ?'✓ CORRELATED: '+cases.length+' high-priority case. Source evidence: '+cases[0].event_ids.join(' + ')+'; SHA-256 records '+cases[0].evidence_hashes.map(h=>h.slice(0,16)+'…').join(' / ')+'.'
   :'⊘ NO CORRELATED CASE: '+expectation.explanation;
  $('forge-result').classList.toggle('is-match',cases.length>0);
  $('forge-result').classList.toggle('is-no-match',!cases.length);
  $('forge-result').textContent=outcome+'\n'+(replay?'Replay: ':'Investigation: ')+added+' new events, '+rows.length+' records total. Integrity VERIFIED. Try changing the controls and running again.';
  $('integrity-label').textContent='Verified';
  last='forge';lastForge={...config};
  status('Signal Forge '+(replay?'replay':'investigation')+': '+added+' new synthetic events; '+cases.length+' actual correlated case(s). Source ledger verified.');
  render();
  $('forge-result').scrollIntoView({block:'nearest',behavior:'auto'});
 }catch(e){
  if(local){try{rows=(await api('state')).ledger;}catch{}}
  status('Signal Forge error: '+e.message,true);
  $('forge-result').textContent='Investigation failed: '+e.message;
  render();
 }finally{
  busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);
  render();
 }
}
$('signal-forge').onclick=()=>{
 const panel=$('forge-panel');panel.hidden=false;
 previewForge();$('forge-gap').focus();
 panel.scrollIntoView({block:'start',behavior:scrollBehavior()});
};
$('forge-close').onclick=()=>{$('forge-panel').hidden=true;$('signal-forge').focus();};
$('forge-gap').addEventListener('input',previewForge);
$('forge-hold').addEventListener('input',previewForge);
$('forge-camera').addEventListener('change',previewForge);
$('forge-pass').onclick=()=>forgePreset(299,120);
$('forge-fail').onclick=()=>forgePreset(301,119);
$('forge-run').onclick=()=>runForge(false);
previewForge();

for(const name of ['night','normal','denied'])$(name).onclick=()=>run(name);
$('replay').onclick=()=>last==='legacy'?runLegacyBridgeDemo():last==='forge'?runForge(true):run(last,true);
const lbBtn=$('legacy-bridge');if(lbBtn)lbBtn.onclick=runLegacyBridgeDemo;
$('verify').onclick=async()=>{const r=await verify(rows);$('integrity-label').textContent=r.valid?'Verified':'FAILED';$('inspection').textContent=JSON.stringify(r,null,2);status(r.valid?`Verified ${r.checked} ledger records against their chain. See the head hash below.`:'Integrity check failed. Export this ledger for investigation.',!r.valid);};
$('tamper').onclick=async()=>{if(!rows.length){status('Run a scenario before testing tamper detection.');return;}const copy=structuredClone(rows);copy[0].payload.event.data.tampered=true;const r=await verify(copy);$('inspection').textContent=JSON.stringify(r,null,2);status(!r.valid?'Tampering detected in a disposable copy. Your original evidence was not changed.':'Unexpected result: tamper test did not fail.',r.valid);};
$('reset').onclick=async()=>{try{closeReconstruction();if(local)await api('reset',{});rows=[];last=null;lastForge=null;activeSeverity='all';save();render();$('integrity-label').textContent='Unchecked';$('inspection').textContent='Lab reset. Select a scenario.';status('Synthetic lab cleared. Choose a new scenario.');}catch(e){status(e.message,true);}};
$('export').onclick=async()=>{const blob=new Blob([JSON.stringify({schema:'ghostbridge-evidence-v1',mode:local?'LOCAL_SYNTHETIC':'BROWSER_SYNTHETIC',exported_at:new Date().toISOString(),integrity:await verify(rows),ledger:rows},null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='ghostbridge-evidence.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);status('Evidence JSON exported. Includes events, explanations, hashes and current verification.');};

for(const v of ['all','high','medium']){const btn=$('filter-'+v);if(btn)btn.onclick=()=>{activeSeverity=v;render();};}

async function init(){
 try{
  if(['localhost','127.0.0.1'].includes(location.hostname)){
   try{
    const s=await api('state');
    rows=s.ledger;local=true;$('mode').textContent='Local Python + SQLite · synthetic';
   }catch{
    local=false;rows=JSON.parse(localStorage.getItem(key)||'[]');
   }
  }else{rows=JSON.parse(localStorage.getItem(key)||'[]');}
  if(!Array.isArray(rows)||!(await verify(rows)).valid)throw Error('Saved evidence is malformed or has failed integrity. Reset the lab or export for investigation.');
  const q=new URLSearchParams(location.search);
  if(!local&&!rows.length&&!q.has('empty')&&q.get('present')!=='1'){
   // Seed a realistic synthetic incident on first load so visitors never land on an empty screen.
   const seeded=[parseAccessWebhook(ACCESS_DENIED_JSON),...parseRelayCsv(RELAY_NIGHT_CSV)];
   for(const e of seeded)await append(rows,e);
   last='legacy';
  }
  render();if(rows.length){$('integrity-label').textContent='Verified';status('Sample synthetic incident loaded (5 events, 1 correlated case, SHA-256 verified). Click any building source or Test the rules to explore.');}
 }catch(e){status(e.message,true);if(!Array.isArray(rows))rows=[];try{render();}catch{rows=[];render();}}
}

// ---- Control Room bridge: the only way the Control Room touches the ledger. Same append/verify/correlate path as manual use. ----
async function ingestEvents(events){
 let added=0;
 for(const e of events){
  if(local){const r=await api('events',e);if(r.created)added++;}
  else if(await append(rows,e))added++;
 }
 if(local)rows=(await api('state')).ledger;else save();
 const v=await verify(rows);
 $('integrity-label').textContent=v.valid?'Verified':'FAILED';
 if(!v.valid)status('Source evidence SHA-256 chain verification failed',true);
 render();
 return added;
}
function waitForCase(ms=4000){
 return new Promise(resolve=>{
  const t0=Date.now();
  (function poll(){
   const c=validCases(rows,lastCases)[0];
   if(c){resolve(c);return;}
   if(Date.now()-t0>ms){resolve(null);return;}
   setTimeout(poll,60);
  })();
 });
}
const bridge={
 getRows:()=>rows,
 getCases:()=>lastCases,
 isLocal:()=>local,
 status,
 ingest:ingestEvents,
 resetLab:()=>$('reset').onclick(),
 runLegacy:()=>runLegacyBridgeDemo(),
 verify:()=>verify(rows),
 waitForCase,
 openReconstruction:(c,trigger)=>openReconstruction(c,trigger),
 closeReconstruction:restoreFocus=>closeReconstruction(!!restoreFocus),
 reconPlayback:()=>(recon&&recon.view&&recon.view.playback)||null,
};
function startControlRoom(){
 try{
  const reduced=typeof matchMedia==='function'&&matchMedia('(prefers-reduced-motion: reduce)').matches;
  const slot=$('cr-recon-slot'),host=$('reconstruction');
  if(slot&&host)slot.append(host); // keep the reconstruction beside the scene it explains
  cr=mountControlRoom({doc:document,bridge,reducedMotion:reduced});
  if(!cr)return;
  op=mountOperatorMode({doc:document,bridge,cr,reducedMotion:reduced});
  const sc=mountShowcase({doc:document,bridge,cr,reducedMotion:reduced});
  const q=new URLSearchParams(location.search);
  if(sc&&q.get('present')==='1')sc.open({autoplay:q.get('autoplay')==='1'});
 }catch(e){status('Control Room unavailable: '+e.message,true);}
}
init().then(startControlRoom);
