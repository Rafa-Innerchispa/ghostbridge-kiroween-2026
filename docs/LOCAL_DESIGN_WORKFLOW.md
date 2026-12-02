# Local Web-Design & Visual QA Automation Workflow

This workflow lets contributors (Kiro, Cursor, or local CLI agents) iterate on GhostBridge UI changes and self-validate visual + functional regressions **locally** using Playwright Chromium and an OpenAI-compatible local model endpoint (such as Qwen3-Coder on vLLM), with zero paid API dependency.

## 1. One-Command Scripts (`package.json`)

```bash
# Serve the synthetic browser lab locally on http://127.0.0.1:8765
npm run dev

# Run full regression suites (Python unittest + Node test runner)
npm test

# Capture desktop (1440x900, 1586x992) + mobile (390x844) screenshots & run interactive E2E checks
npm run screenshots

# Compare rendered UI side-by-side against a target visual reference PNG
python3 tools/visual_qa.py --mode compare --ref /path/to/reference.png --out /tmp/gb_qa
```

## 2. Iterative Visual Loop (Code -> Render -> Inspect -> Verify)

1. Edit `docs/index.html`, `docs/editorial.css`, or `docs/control_room_view.mjs` (never touch `docs/engine.mjs` or `docs/correlator.mjs` during styling passes).
2. Run `python3 tools/visual_qa.py --mode compare --ref <reference.png> --out /tmp/gb_qa`.
3. Verify `visual_qa_report.json` reports:
   - `errors: []`
   - `keyboard_skip_link_focus: true`
   - `pin_click_inspects_event: true`
   - `challenge_299_120_pass: true` and `challenge_301_119_fail: true`
   - `time_machine_beats_present: true`
   - `trust_lab_tamper_detected: true`
   - `response_before_after_toggle: true`
   - `mobile_zero_horizontal_overflow: true`
4. Inspect `side_by_side_ref_vs_real.png` and `mobile_390x844.png`, then run `npm test`.

## 3. Connecting Local OpenAI-Compatible Qwen vLLM (Continue / Aider)

When running a local vLLM server on your Linux workstation (e.g. `QuantTrio/Qwen3-Coder-30B-A3B-Instruct-AWQ` bound to `127.0.0.1:8000` or via SSH loopback forward `ssh -L 8000:127.0.0.1:8000 <user>@<local-host>`):

### Aider CLI
```bash
OPENAI_API_BASE="http://127.0.0.1:8000/v1" \
OPENAI_API_KEY="local-vllm" \
aider --model openai/QuantTrio/Qwen3-Coder-30B-A3B-Instruct-AWQ \
  docs/index.html docs/editorial.css docs/control_room_view.mjs
```

### Continue IDE (`config.yaml`)
```yaml
models:
  - name: Local Qwen3-Coder 30B (vLLM)
    provider: openai
    model: QuantTrio/Qwen3-Coder-30B-A3B-Instruct-AWQ
    apiBase: http://127.0.0.1:8000/v1
    apiKey: local-vllm
```

> **Privacy note:** Keep `docs/.visual_qa_out` or temporary screenshots outside git (or in `/tmp/`) so large generated artifacts and private references are never committed to the public repository.
