# Requirements: Operator-First UX & 60-Second Guided Investigation

## Overview
GhostBridge must be immediately understandable in under 30 seconds by a building manager, security guard, or operations lead with zero programming or cryptography background, while keeping every forensic investigation capability accessible in one click.

## EARS Requirements
1. **WHEN** a user opens GhostBridge (`docs/index.html`), **THE SYSTEM SHALL** open in **Operator Mode** (`data-ui-tier="operator"`) by default, showing a calm building status bar, plain-language active alert, location, and incident count without cryptographic jargon dominating the screen.
2. **THE SYSTEM SHALL** answer three questions immediately above the fold in Operator Mode:
   - **A. What is happening?** Building status, count of incidents needing attention, plain-language main alert, and location.
   - **B. What should I do?** One clear primary action (**Review incident**) plus an interactive walkthrough (**Try a 60-second investigation**).
   - **C. How do I know it is true?** A clear trust badge (**Evidence verified** or **Verification failed**) paired with a **View proof** button.
3. **WHEN** the user activates **Review incident** or the **Incidents** view, **THE SYSTEM SHALL** display a plain-language summary, a 3-step visual event sequence, a risk explanation, an advisory operator checklist, and real working actions (View proof, Download incident packet JSON, Open Investigation Mode) with zero decorative or simulated physical door-control buttons.
4. **WHEN** the user activates **View proof** or the **Evidence** view, **THE SYSTEM SHALL** display verification status derived from the real SHA-256 chain verifier, a plain-language event table, a working **Verify integrity now** button, and expandable technical hash details without cluttering the primary screen.
5. **WHEN** the user activates **Try a 60-second investigation**, **THE SYSTEM SHALL** run a 6-step deterministic walkthrough using the real synthetic GhostBridge engine (`access denied` -> `door held open` -> `events linked` -> `explained incident` -> `operator steps` -> `evidence verified`) with Pause/Resume, Next, and Replay controls.
6. **WHEN** the user switches to **Investigation Mode**, **THE SYSTEM SHALL** reveal 100% of existing advanced tools (Signal Forge / Test the Rules, Challenge A/B, Incident Time Machine, Evidence Trust Lab, Your Own Log CSV import, standalone verifier, Architecture, Integrations) with zero deleted features and all existing tests passing.
7. **THE SYSTEM SHALL** label synthetic demo data and advisory-only scope prominently across both modes, use zero `innerHTML`, zero third-party network requests, `>= 40px` touch targets, keyboard accessibility, and `prefers-reduced-motion` support.
