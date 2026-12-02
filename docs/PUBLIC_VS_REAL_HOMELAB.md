# GhostBridge: Public Lab and Real Home Assistant Integration

**One open-source repository, two distinct execution environments.**

GhostBridge's public and private modes share the same MIT-licensed source repository:
https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026

## 1. Public Lab: reproducible synthetic input

- **Try the interactive app:** https://ghostbridge.innerchispa.us/
- **Public UI source:** https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026/tree/main/docs
- **Judge instructions:** https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026/blob/main/docs/submission/JUDGE_GUIDE.md

The public application runs genuine correlation rules, evidence hashing, incident reconstruction, replay and independent verification against **synthetic event inputs** intentionally designed so judges can reproduce boundary conditions. Synthetic inputs are not represented as actual building sensor observations. The code and the test results produced by the running engine are real.

## 2. Private Home Lab: real Home Assistant readings

- **Home Assistant integration source:** https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026/tree/main/ghostbridge/homelab
- **Private Live Lab UI source:** https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026/tree/main/live_lab
- **Read-only tunnel E2E probe:** https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026/blob/main/tools/live_lab_e2e.mjs
- **Configuration and safety reference:** https://github.com/Rafa-Innerchispa/ghostbridge-kiroween-2026/blob/main/docs/HOMELAB.md

The optional private deployment reads **real Home Assistant sensor observations** into a local evidence system. Its FastAPI service is configured for localhost-only access, authenticated operator reads, and a separate owner-approval gate for allowlisted lights. No homeowner credential, house sensor ID, live data dump, network map or private SQLite database belongs in the public repository.

As of the December 1 deployment report, the owner-operated deployment check recorded ten live HA sensor sources, an intact 120-block private SHA-256 evidence ledger and 15 successful read-only loopback E2E checks on the owner-controlled local Linux server. That is evidence of the private deployment, **not proof that the public anonymous website has direct access to those sensors**. The separate Windows-to-server tunnel check requires its own independently saved execution receipt. A physical light actuation must be authorized for a fresh, specific request by the owner and verified after execution before being described as performed.

## Source authenticity policy

- **SYNTHETIC:** test scenario events, reproducible and openly labeled.
- **RECORDED:** historical data or a sanitized export; must not be labeled live.
- **LIVE:** authenticated Home Assistant reading with a recent successful source poll.
- **STALE/OFFLINE:** data that is old or whose upstream system cannot be reached.

We use the same investigation concepts across both modes without exposing private household infrastructure to public visitors.

**Category:** Frankenstein, Kiroween 2026.

For the competition video and screenshots, each scene must identify whether its source is the public synthetic lab or a sanitized, real Home Assistant historical/live capture. No private credentials or identifying topology should appear in public artifacts.
