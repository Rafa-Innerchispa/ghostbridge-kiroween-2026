#!/usr/bin/env python3
"""
Local Playwright Chromium visual QA & reference comparison tool for GhostBridge.
Captures desktop (1440x900, 1586x992) and mobile (390x844) views, verifies
interactive flows (pins, Challenge A/B 299s vs 301s, Time Machine, Trust Lab,
Response before/after, keyboard Tab focus, mobile 0px horizontal overflow),
and optionally computes a side-by-side comparison PNG against a reference image.

Usage:
  python3 tools/visual_qa.py --mode screenshots --out /tmp/gb_qa
  python3 tools/visual_qa.py --mode compare --ref /path/to/ref.png --out /tmp/gb_qa
"""
import argparse
import http.server
import json
import os
import socketserver
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DOCS_DIR), **kwargs)

    def log_message(self, format, *args):
        pass


def make_side_by_side(ref_path: Path, actual_path: Path, out_path: Path) -> dict:
    from PIL import Image, ImageChops, ImageStat

    ref = Image.open(ref_path).convert("RGB")
    act = Image.open(actual_path).convert("RGB").resize(ref.size)
    diff = ImageChops.difference(ref, act)
    mean_diff = sum(ImageStat.Stat(diff).mean) / 3.0
    canvas = Image.new("RGB", (ref.width * 2, ref.height), (8, 15, 22))
    canvas.paste(ref, (0, 0))
    canvas.paste(act, (ref.width, 0))
    canvas.save(out_path)
    return {"mean_abs_pixel_diff": round(mean_diff, 2), "side_by_side": str(out_path)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["screenshots", "compare"], default="screenshots")
    parser.add_argument("--ref", default="", help="Optional reference PNG for --mode compare")
    parser.add_argument("--out", default=str(REPO_ROOT / ".visual_qa_out"))
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    httpd = socketserver.TCPServer(("127.0.0.1", 0), QuietHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}/"

    report = {"url": url, "errors": [], "checks": {}, "files": {}}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            # 1586x992 (canonical reference aspect)
            c1 = browser.new_context(viewport={"width": 1586, "height": 992})
            p1 = c1.new_page()
            p1.on("pageerror", lambda e: report["errors"].append(str(e)))
            p1.goto(url, wait_until="networkidle")
            p1.wait_for_timeout(700)
            f_ref = out_dir / "desktop_1586x992.png"
            p1.screenshot(path=str(f_ref))
            report["files"]["desktop_1586x992"] = str(f_ref)

            # 1440x900 desktop + interactive acceptance checks
            c2 = browser.new_context(viewport={"width": 1440, "height": 900})
            p2 = c2.new_page()
            p2.on("pageerror", lambda e: report["errors"].append(str(e)))
            p2.goto(url, wait_until="networkidle")
            p2.wait_for_timeout(700)
            f_desk = out_dir / "desktop_1440x900.png"
            p2.screenshot(path=str(f_desk))
            report["files"]["desktop_1440x900"] = str(f_desk)

            # Keyboard Tab focus check
            p2.keyboard.press("Tab")
            report["checks"]["keyboard_skip_link_focus"] = (
                p2.evaluate("() => document.activeElement?.className || ''") == "skip-link"
            )
            # Pin click -> real inspector
            p2.locator(".cr-pin-reader").click()
            p2.wait_for_timeout(350)
            report["checks"]["pin_click_inspects_event"] = "access:A001" in p2.locator("#cr-b-node").inner_text()
            f_dash = out_dir / "desktop_1440x900_dashboard.png"
            p2.locator("#cr-console").scroll_into_view_if_needed()
            p2.wait_for_timeout(300)
            p2.screenshot(path=str(f_dash))
            report["files"]["desktop_1440x900_dashboard"] = str(f_dash)

            # Boundary Challenge A (299/120) vs B (301/119)
            p2.locator("#cr-chal-a").click()
            p2.wait_for_timeout(450)
            report["checks"]["challenge_299_120_pass"] = "CORRELATED: 1 high-priority case" in p2.locator("#forge-result").inner_text()
            p2.locator("#cr-chal-b").click()
            p2.wait_for_timeout(450)
            report["checks"]["challenge_301_119_fail"] = "NO CORRELATED CASE" in p2.locator("#forge-result").inner_text()
            p2.locator("#cr-chal-a").click()
            p2.wait_for_timeout(450)
            p2.locator("#forge-close").click()

            # Timeline + Evidence Trust Lab + Response
            p2.locator("#cr-tab-timeline").click()
            p2.wait_for_timeout(300)
            report["checks"]["time_machine_beats_present"] = p2.locator("#cr-tm .cr-tm-beat").count() > 0
            p2.locator("#cr-tab-evidence").click()
            p2.wait_for_timeout(300)
            p2.locator("#cr-tl-lab-summary").click()
            p2.wait_for_timeout(250)
            p2.locator("#cr-tl-lab-tamper").click()
            p2.wait_for_timeout(450)
            report["checks"]["trust_lab_tamper_detected"] = "Altered" in p2.locator("#cr-tl-lab").inner_text()
            p2.locator("#cr-tab-response").click()
            p2.wait_for_timeout(250)
            p2.locator("#cr-ba-toggle").click()
            p2.wait_for_timeout(350)
            report["checks"]["response_before_after_toggle"] = p2.locator("#cr-ba").get_attribute("data-joined") == "true"

            # Mobile 390x844 + 0px horizontal overflow check
            c3 = browser.new_context(viewport={"width": 390, "height": 844})
            p3 = c3.new_page()
            p3.on("pageerror", lambda e: report["errors"].append(str(e)))
            p3.goto(url, wait_until="networkidle")
            p3.wait_for_timeout(700)
            scroll_w = p3.evaluate("() => document.documentElement.scrollWidth")
            inner_w = p3.evaluate("() => window.innerWidth")
            report["checks"]["mobile_zero_horizontal_overflow"] = scroll_w <= inner_w
            report["mobile_dims"] = {"scrollWidth": scroll_w, "innerWidth": inner_w}
            f_mob = out_dir / "mobile_390x844.png"
            p3.screenshot(path=str(f_mob))
            report["files"]["mobile_390x844"] = str(f_mob)

            browser.close()
    finally:
        httpd.shutdown()

    if args.mode == "compare" and args.ref and Path(args.ref).exists():
        report["compare"] = make_side_by_side(Path(args.ref), Path(report["files"]["desktop_1586x992"]), out_dir / "side_by_side_ref_vs_real.png")

    (out_dir / "visual_qa_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    all_ok = (not report["errors"]) and all(report["checks"].values())
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
