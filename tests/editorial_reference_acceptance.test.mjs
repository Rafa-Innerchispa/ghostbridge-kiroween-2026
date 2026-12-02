/**
 * Acceptance tests for PR #34 / Issue #35:
 * Reference-to-code photorealistic building + coded interactive pins + integrated dashboard + honest provenance.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = rel => readFileSync(path.join(ROOT, rel), 'utf8');

const html = read('docs/index.html');
const editorialCss = read('docs/editorial.css');
const viewJs = read('docs/control_room_view.mjs');

test('photorealistic architectural hero assets exist locally as vendored WebP files', () => {
  assert.ok(existsSync(path.join(ROOT, 'docs/img/hero-building-photo.webp')), 'desktop hero photo WebP missing');
  assert.ok(existsSync(path.join(ROOT, 'docs/img/hero-building-photo-mobile.webp')), 'mobile hero photo WebP missing');
  assert.match(editorialCss, /hero-building-photo\.webp/);
});

test('interactive architectural pins, SVG link overlay, verification pill and dashboard shell exist in DOM', () => {
  for (const id of ['cr-photo-overlay', 'cr-pin-links', 'cr-pins', 'cr-ev-pill', 'cr-console', 'cr-case-hero', 'cr-verify-card', 'cr-summary-chip', 'cr-summary-verify']) {
    assert.ok(html.includes(`id="${id}"`), `expected #${id} in docs/index.html`);
  }
  assert.match(viewJs, /cr-pins/, 'control_room_view.mjs must populate interactive architectural pins');
  assert.match(viewJs, /cr-pin-links/, 'control_room_view.mjs must bind SVG link overlay states to ledger');
});

test('synthetic browser HUD never displays ambiguous "live" badge', () => {
  assert.doesNotMatch(viewJs, /scene\.bounds\s*\?\s*'live'/, 'cr-elapsed must not label synthetic browser data as live');
  assert.match(viewJs, /scene\.bounds\s*\?\s*'synthetic'/, 'cr-elapsed must label synthetic browser data honestly');
  assert.match(html, /Browser lab · synthetic data/);
  assert.match(html, /SYNTHETIC DIAGRAM/);
});

test('no invented concept reference copy (GB-4827, Access granted, fake CCTV) leaks into production UI', () => {
  for (const forbidden of [/GB-4827/i, /Access granted/i, /Jan 26, 2025/i, /Unauthorized after-hours entry/i]) {
    assert.doesNotMatch(html, forbidden, `docs/index.html must not contain invented concept text ${forbidden}`);
    assert.doesNotMatch(viewJs, forbidden, `docs/control_room_view.mjs must not contain invented concept text ${forbidden}`);
  }
});

test('editorial.css makes zero third-party network requests and honors prefers-reduced-motion', () => {
  assert.doesNotMatch(editorialCss, /https?:\/\//i, 'editorial.css must contain zero external URLs');
  assert.match(editorialCss, /prefers-reduced-motion\s*:\s*reduce/);
});
