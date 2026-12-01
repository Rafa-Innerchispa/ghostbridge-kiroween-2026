# Demo video: final script, storyboard and recording plan

Status (1 Dec 2026): **a complete 2:28 MP4 is built** by `tools/video/capture.mjs` (real screens and real command output) and `tools/video/build.py`.
Narration is the offline Windows voice (Microsoft Zira), not a human voice; the owner may re-record it over the same cut. Output: `artifacts/video/ghostbridge-kiroween-2026.mp4` (git-ignored, ~30 MB, 1080p30, H.264 + AAC).
Captions: `docs/submission/video/ghostbridge-demo.en.srt` (regenerated from the real narration timings). Not uploaded to YouTube yet.

Footage is real and nothing is mocked: the public app, a real terminal and the real Kiro IDE. No stock footage, no unlicensed music.

## Honest labels (say and show them)

| Scene | Source | On-screen label |
|---|---|---|
| 1 to 6 | Public browser lab, synthetic events | *Browser lab · synthetic data* |
| 7 | Real Home Assistant **history export** from the owner's own lab, names and dates sanitized, run offline in a terminal. Not a live feed. | **REAL HOME ASSISTANT DATA · HISTORY EXPORT · SANITIZED** |
| 8 | Kiro IDE | none needed |

Do not call scene 7 "live" and do not show the private console. The live path (Home Assistant to the private API to the console) is not validated yet.

## Recording setup

- Screen **1920 x 1080**, browser window 1440 x 900 centred, zoom 100 %, dark theme, bookmarks and notifications off. Export 1080p, 30 fps.
- Windows 11: record with **Win+Shift+R** (Snipping Tool, MP4). Record narration separately with Win+H off, or in the Voice Recorder, then lay it over the clips.
- Terminal: dark theme, 18 pt font, open in `C:\gb-demo` (neutral path, no user name). Prompt: `PS C:\gb-demo>`.
- Kiro IDE: hide the account and chat history; show files, the MCP panel and the Powers panel.
- Press **Reset** in the lab before each take. Challenge A always gives `case:cfd83deb8d3af576`.
- Transitions: straight cuts or 6-frame crossfades. Music: none, or a licensed quiet track at about -28 LUFS.

## Storyboard and narration

| # | Time | Dur | Record this | Narration | Must be visible |
|---|---|---|---|---|---|
| 1 | 0:00-0:12 | 12 s | Hero, still; cursor rests on the four source markers | "Old buildings speak in alarms: a door relay, a card reader, a camera. Each one talks alone, and at night an operator has to guess which signals belong together." | *Browser lab · synthetic data* |
| 2 | 0:12-0:28 | 16 s | Click one source; inspector shows its last event and hash | "GhostBridge brings those legacy signals together. Every event is normalized, sealed in a SHA-256 chain, and turned into one incident you can read. This runs locally in the browser, on synthetic data." | A hash in the inspector |
| 3 | 0:28-0:52 | 24 s | **Challenge A**, let it reach the case link, pause on Rule check; then **Challenge B** | "The rule is simple and explainable: a rejected badge, then a door held open for two minutes, within five minutes. At 299 and 120 seconds, that is one case. One second later, 301 and 119, no case, and GhostBridge says exactly which condition failed, and by how much." | "1 s inside", "0 s above"; then "1 s outside", "1 s below" |
| 4 | 0:52-1:10 | 18 s | Challenge A again, **Timeline**, Time Machine beats 2, 3, 4, 6 | "Replay the incident beat by beat. Every moment comes from the ledger, and times that are computed say so, instead of pretending to be recorded." | *Derived UTC time* label |
| 5 | 1:10-1:28 | 18 s | **Evidence** > Trust Lab: row 2, Timestamp, **Tamper a copy**, then **Restore** | "Now try to change the past. Edit one field in a copy of the ledger, and the chain breaks at that exact row. The original stays verified." | Red *Altered copy: fails at row 2* |
| 6 | 1:28-1:50 | 22 s | **Seal this ledger** > Download receipt; **Export evidence JSON**; terminal: `python verify_evidence.py ghostbridge-evidence.json --receipt ghostbridge-receipt.json` | "And don't trust our code either. Export the evidence and verify it with a short standard-library Python script that has no GhostBridge code in it. Change one character and it fails at the row you touched." | `VERIFIED` and `RECEIPT OK`, then `NOT VERIFIED: row ...` |
| 7 | 1:50-2:12 | 22 s | Terminal in `C:\gb-demo` (commands below) | "We also ran the same engine on real Home Assistant history from our own lab. Names and dates are sanitized, and this is an export, not a live feed. Same hash chain, same verifier. A door contact that sat open for ten hours with a dead battery is reported as a sensor fault, not an intrusion." | The label from the table; `VERIFIED: 100 row(s)`; case title *Sensor fault, not a door event* |
| 8 | 2:12-2:34 | 22 s | Kiro IDE: `.kiro/specs/.../requirements.md` (2 s), `.kiro/steering/control-room.md` (2 s), `.kiro/hooks/` (2 s), a qa-auditor finding (3 s), Powers panel with **GhostBridge Evidence Power**, a chat answering "Why does 301 and 119 not form a case?" through the `check_timing` tool (8 s) | "GhostBridge was built with Kiro. Specs and steering set the rules, hooks guard every shell command, a custom UI agent built the views and an independent QA agent found real defects. Our own MCP server, packaged as a Kiro Power, lets Kiro audit the evidence through the real engine." | A real tool-call result on screen |
| 9 | 2:34-2:45 | 11 s | End card | "From disconnected alarms to one explained incident, with evidence anyone can verify. GhostBridge: old signals, new instincts." | Name, URL, info@innerchispa.us, "Synthetic demo data unless labelled otherwise." |

Scene 8 uses the `check_timing` tool (renamed from `forge_boundary`, which Kiro's auto-approval blocked). Record it only if the Power answers in Kiro that day.
If it does not, show the MCP panel and say "our own MCP server".

## Scene 7 terminal commands (rehearsed, 25 Nov 2026)

Files live in `C:\gb-demo` (copied from the private folder, dates shifted, names neutral). Run once before the take: `$env:PYTHONPATH="<repo path>"`.

```powershell
cd C:\gb-demo
python -m ghostbridge.homelab --config homelab.json verify
python -m ghostbridge.homelab --config homelab.json cases
python -m ghostbridge.homelab --config homelab.json export out_evidence.json
python verify_evidence.py out_evidence.json
```

Expected: `valid: true, checked: 100`, one case `sensor-fault`, `VERIFIED: 100 row(s); head 9fe1319a...`.
Tamper take (shows the same verifier failing):

```powershell
python -c "import json;d=json.load(open('out_evidence.json'));d['ledger'][40]['payload']['event']['data']['duration_seconds']+=1;json.dump(d,open('tampered.json','w'))"
python verify_evidence.py tampered.json
```

Expected: `NOT VERIFIED: row 41 ... (content changed after sealing). 40 row(s) before it verified.` Delete `tampered.json` afterwards.
Do not `cat homelab.json` on camera (it lists the sanitized zone names only, but keep the take clean).

## Captions and metadata

- English captions: `docs/submission/video/ghostbridge-demo.en.srt` (matches the timings above; shift if the cut differs).
- YouTube title, description and tags: `docs/submission/video/YOUTUBE.md`.
- Thumbnail: `docs/submission/video/thumbnail.png` (1280 x 720, generated from the public lab).
- Shots to match: `docs/evidence/premium/after/1440-*.png` (scenes 1 to 5), `docs/evidence/phase8/*.png` (scene 6).

## Before publishing

- [ ] Every number spoken matches the screen (299/120, 301/119, row 2, case id, 100 rows).
- [ ] No user name, path other than `C:\gb-demo`, IP, token, e-mail inbox or account page on screen.
- [ ] Scene 7 label visible the whole time; narration says "export, not a live feed".
- [ ] Music licensed or absent. No third-party logos.
- [ ] Length 2:30 to 2:50, public on YouTube, English captions uploaded.
