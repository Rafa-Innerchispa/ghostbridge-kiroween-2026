# Design: Operator-First UX & Two-Tier Progressive Disclosure

## Architecture
- **Zero-regression progressive layer:** `docs/operator_mode.mjs` + `docs/operator.css` layer cleanly over the existing deterministic engine (`docs/engine.mjs`, `docs/correlator.mjs`) and Control Room (`docs/control_room_view.mjs`). No existing DOM IDs or engine behaviors are removed.
- **Two UI tiers via `body[data-ui-tier]`:**
  - `operator` (default): Shows clean 4-item navigation (`Home`, `Incidents`, `Evidence`, `Help`), Mode Switcher (`Operator Mode` | `Investigation Mode`), the 3-question Operator Home paired with the photorealistic interactive building, and focused sub-views.
  - `investigation`: Reveals the full existing Control Room, Signal Forge, Challenge A/B, Incident Time Machine, Evidence Trust Lab, CSV import, Architecture, and Integrations.
- **Pure-model derivation:** `buildOperatorSummary(rows, cases, integrity)` computes every status label, plain-English headline, location, timeline row, and verification verdict purely from live ledger rows so Operator Mode and Investigation Mode can never drift.
- **Safe DOM & A11y:** All dynamic nodes use `document.createElement` + `textContent` (no `innerHTML`). Mode toggle uses `aria-pressed` (preserving single `aria-selected="true"` invariant on Control Room tabs). All controls meet `>= 40px` min-height and honor `prefers-reduced-motion`.
