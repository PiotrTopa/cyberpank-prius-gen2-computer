import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  activeNotes, buildParams, chartDomain, clampStep, commandFor, confirmFor, controlValue, controlVisible, decodeBits, fieldDefaults, fieldValid, formatMetric,
  formatValue, historyLabel, historyMetrics, manifestFor, metricByKey, metricTone, showOnOverview,
  staleReason, typedValue, type Manifest,
} from '../src/lib/satelliteManifest.ts';

// The vendored airmate manifest (repo satellites/manifests, synced from the satellite repo;
// path relative to the compiled .unit-tests/tests/ file).
const m = JSON.parse(readFileSync(new URL('../../../satellites/manifests/airmate.v1.json', import.meta.url), 'utf8')) as Manifest;
const metric = (k: string) => metricByKey(m, k)!;
const control = (id: string) => m.controls!.find((c) => c.id === id)!;

const tel = { board: true, t: 21.4, sp: 21.5, th: true, h: 40, fan: true, usb: false, mode: 'L', op: 'auto',
  vin: 24.3, lls: 'ok', llp: 3, up: 7300, ver: 'airmate-sat-0.4', ui: 'airmate@1' };
const node = (over: Record<string, unknown> = {}) => ({
  device_id: 301, name: 'airmate', online: true, telemetry_ts: 1000, last_seen: 1000,
  manifest: 'airmate@1', telemetry: tel, ...over,
});

test('manifest lookup by node.manifest', () => {
  assert.equal(manifestFor(node(), { 'airmate@1': m }), m);
  assert.equal(manifestFor(node({ manifest: '' }), { 'airmate@1': m }), undefined);
  assert.equal(manifestFor(node(), null), undefined);
});

test('typed values: wrong types read as absent, defaults for absent keys', () => {
  assert.equal(typedValue(metric('t'), { t: '21' }), undefined);
  assert.equal(typedValue(metric('th'), { th: 1 }), undefined);
  assert.equal(typedValue(metric('err'), {}), 0);           // default 0
  assert.equal(typedValue(metric('man'), {}), false);       // default false
  assert.equal(typedValue(metric('sp'), {}), undefined);
});

test('formatting per kind', () => {
  assert.equal(formatMetric(metric('t'), tel), '21.4');
  assert.equal(formatMetric(metric('h'), tel), '40');
  assert.equal(formatMetric(metric('fan'), tel), 'on');
  assert.equal(formatMetric(metric('board'), { board: false }), 'missing');
  assert.equal(formatMetric(metric('op'), { op: 'manual' }), 'manual');
  assert.equal(formatMetric(metric('op'), { op: 'weird' }), 'weird');
  assert.equal(formatMetric(metric('up'), tel), '2h 1m');
  assert.equal(formatMetric(metric('err'), {}), 'none');
  assert.equal(formatMetric(metric('err'), { err: 0x41 }), 'NTC open · ESP lost');
  assert.deepEqual(decodeBits(metric('err'), 0x08 | 0x100), ['over-temp latch', '0x100']);
  assert.deepEqual(decodeBits(metric('btn'), 5), ['power', 'up']);
  assert.equal(formatValue({ key: 'x', label: 'X', kind: 'number', scale: 0.1, decimals: 1 }, 215), '21.5');
});

test('tones: warn range, enum tone, set bitmask', () => {
  assert.equal(metricTone(metric('vin'), 24.3), undefined);
  assert.equal(metricTone(metric('vin'), 19.5), 'amber');
  assert.equal(metricTone(metric('vin'), 28.5), 'amber');
  assert.equal(metricTone(metric('op'), 'auto'), 'green');
  assert.equal(metricTone(metric('err'), 0), undefined);
  assert.equal(metricTone(metric('err'), 64), 'red');
});

test('notes follow their conditions', () => {
  assert.deepEqual(activeNotes(m, tel), []);
  assert.equal(activeNotes(m, { ...tel, err: 64 }).length, 1);
  assert.match(activeNotes(m, { ...tel, op: 'manual' })[0].text, /Manual mode/);
  assert.equal(activeNotes(m, { ...tel, op: 'off', lls: 'off' }).length, 1);
  assert.equal(activeNotes(m, { ...tel, op: 'auto', lls: 'off' }).length, 0);
});

test('stale reasons and overview visibility', () => {
  const now = 1010 * 1000;
  assert.equal(staleReason(node(), m, now), null);
  assert.equal(staleReason(node({ telemetry_ts: 0 }), m, now), 'no data');
  assert.equal(staleReason(node({ online: false }), m, now), 'offline');
  assert.equal(staleReason(node({ telemetry: { ...tel, board: false } }), m, now), 'board missing');
  assert.equal(staleReason(node(), m, 1100 * 1000), 'stale');
  assert.equal(showOnOverview(node(), now), true);
  assert.equal(showOnOverview(node({ online: false }), 1200 * 1000), true);     // 200 s ago
  assert.equal(showOnOverview(node({ online: false }), 1400 * 1000), false);    // 400 s ago
  assert.equal(showOnOverview(node({ manifest: '' }), now), false);
});

test('controls: current values and command params', () => {
  assert.equal(controlValue(control('mode'), m, tel), 'auto');
  assert.equal(controlValue(control('usb'), m, tel), false);
  assert.equal(controlValue(control('setpoint'), m, tel), 21.5);
  assert.deepEqual(buildParams(control('mode'), { satId: 301, value: 'off' }), { sat_id: 301, mode: 'off' });
  assert.deepEqual(buildParams(control('usb'), { satId: 301, value: true }), { sat_id: 301, usb: true });
  assert.deepEqual(buildParams(control('setpoint'), { satId: 301, value: 22 }), { sat_id: 301, setpoint: 22 });
  assert.deepEqual(buildParams(control('refresh'), { satId: 301 }), { sat_id: 301 });
  assert.deepEqual(buildParams(control('heat'), { satId: 301, value: 35 }), { sat_id: 301, mode: 'manual', heat: 35 });
  assert.deepEqual(buildParams(control('fan'), { satId: 301, value: false }), { sat_id: 301, mode: 'manual', fan: false });
  assert.deepEqual(fieldDefaults(control('display')), { text: '', bright: 4 });
  // empty text drops the param (brightness only)
  const disp = control('display');
  assert.deepEqual(buildParams(disp, { satId: 301, fields: { text: '', bright: 3 } }),
    { sat_id: 301, bright: 3 });
  assert.deepEqual(buildParams(disp, { satId: 301, fields: { text: 'HI', bright: 3 } }),
    { sat_id: 301, text: 'HI', bright: 3 });
});

test('mode switch: Auto / Off / Manual with per-option command and confirm', () => {
  const mode = control('mode');
  assert.deepEqual(mode.options!.map((o) => o.label), ['Auto', 'Off', 'Manual']);
  assert.equal(confirmFor(mode, 'auto'), undefined);
  assert.equal(confirmFor(mode, 'off'), undefined);
  assert.match(confirmFor(mode, 'manual') ?? '', /0 %/);
  assert.equal(commandFor(mode, 'auto'), mode.command);
  assert.equal(commandFor(mode, 'manual').name, 'airmate_set');
  const ctx = { satId: 301, manifest: m };
  // Auto keeps the set-point (none sent); Manual starts at heater 0 %, fan as it is (on when unknown)
  assert.deepEqual(buildParams(mode, { ...ctx, value: 'auto', telemetry: tel }), { sat_id: 301, mode: 'auto' });
  assert.deepEqual(buildParams(mode, { ...ctx, value: 'manual', telemetry: { ...tel, fan: false } }),
    { sat_id: 301, mode: 'manual', heat: 0, fan: false });
  assert.deepEqual(buildParams(mode, { ...ctx, value: 'manual', telemetry: { ...tel, fan: true } }),
    { sat_id: 301, mode: 'manual', heat: 0, fan: true });
  assert.deepEqual(buildParams(mode, { ...ctx, value: 'manual', telemetry: {} }),
    { sat_id: 301, mode: 'manual', heat: 0, fan: true });
  assert.deepEqual(buildParams(mode, { satId: 301, value: 'manual' }),     // no telemetry context: default
    { sat_id: 301, mode: 'manual', heat: 0, fan: true });
});

test('visible_when: the control set follows op; unknown op shows nothing conditional', () => {
  const ids = (t: Record<string, unknown>) => m.controls!.filter((c) => controlVisible(c, m, t)).map((c) => c.id);
  const always = ['refresh', 'mode', 'usb', 'display', 'bright'];
  assert.deepEqual(ids({ ...tel, op: 'auto' }), ['refresh', 'mode', 'setpoint', 'usb', 'display', 'bright']);
  assert.deepEqual(ids({ ...tel, op: 'manual' }), ['refresh', 'mode', 'heat', 'fan', 'usb', 'display', 'bright']);
  assert.deepEqual(ids({ ...tel, op: 'off' }), always);
  const { op: _op, ...noOp } = tel;
  void _op;
  for (const t of [{}, noOp, { ...tel, op: 'standby' }, { ...tel, op: 1 }]) assert.deepEqual(ids(t), always);
  // overview controls include the mode-dependent ones; nothing manual left under Advanced
  assert.deepEqual(m.overview!.controls, ['mode', 'setpoint', 'heat', 'fan', 'usb']);
  assert.deepEqual(m.controls!.filter((c) => c.advanced).map((c) => c.id), ['display', 'bright']);
  // generic: not_in, lists ANDed, defaults of absent keys
  const c = { id: 'x', label: 'X', type: 'button' as const, command: { name: 'x' } };
  assert.ok(controlVisible({ ...c, visible_when: { metric: 'op', not_in: ['off'] } }, m, tel));
  assert.ok(!controlVisible({ ...c, visible_when: { metric: 'op', not_in: ['off'] } }, m, {}));
  const both = { ...c, visible_when: [{ metric: 'op', in: ['auto'] }, { metric: 'usb', in: [true] }] };
  assert.ok(!controlVisible(both, m, tel) && controlVisible(both, m, { ...tel, usb: true }));
  assert.ok(controlVisible({ ...c, visible_when: { metric: 'err', in: [0] } }, m, {}));
  assert.ok(!controlVisible({ ...c, visible_when: { metric: 'nope', in: [0] } }, m, tel));
});

test('number clamp/step and field validation', () => {
  const sp = control('setpoint');
  assert.equal(clampStep(sp, 40.5), 40);
  assert.equal(clampStep(sp, -7), -5);
  assert.equal(clampStep(sp, 21.54), 21.5);
  assert.equal(clampStep(sp, 21.8), 22);
  const text = control('display').fields!.find((f) => f.id === 'text')!;
  for (const ok of ['', 'auto', 'HEAt', '21.5.', '.1.2']) assert.ok(fieldValid(text, ok), ok);
  for (const bad of ['HELLO', '1.2.3.4.5', 'ab\ncd']) assert.ok(!fieldValid(text, bad), bad);
  const bright = control('display').fields!.find((f) => f.id === 'bright')!;
  assert.ok(fieldValid(bright, 8) && !fieldValid(bright, 9) && !fieldValid(bright, undefined));
});

test('history metrics and labels', () => {
  const keys = historyMetrics(m).map((x) => x.key);
  for (const k of ['t', 'sp', 'h', 'vin', 'fan', 'usb', 'op', 'th', 'err']) assert.ok(keys.includes(k), k);
  assert.ok(!keys.includes('ver'));
  assert.equal(historyLabel(metric('op'), 1), 'manual');
  assert.equal(historyLabel(metric('fan'), 1), 'on');
  assert.equal(historyLabel(metric('t'), 21.44), '21.4');
  assert.equal(historyLabel(metric('err'), 64), 'ESP lost');
});

test('chart domain: data range, minimum span, chart clamp', () => {
  assert.deepEqual(chartDomain(metric('t'), [15, 25]), [15, 25]);
  assert.deepEqual(chartDomain(metric('t'), [19.5, 21.5]), [17.7, 23.3]);
  assert.deepEqual(chartDomain(metric('t'), [20, 20.2]), [17.3, 22.9]);      // >= 5.5 °C wide (55/10)
  assert.deepEqual(chartDomain(metric('h'), [0, 100]), [0, 100]);
  assert.deepEqual(chartDomain(metric('h'), [100, 100]), [90, 100]);          // kept inside 0..100
  assert.deepEqual(chartDomain(metric('h'), [0, 0]), [0, 10]);
  assert.deepEqual(chartDomain(metric('fan'), [0, 1]), [0, 1]);
  assert.deepEqual(chartDomain(metric('op'), [0]), [0, 2]);
  assert.deepEqual(chartDomain(metric('t'), []), [-10, 45]);
});
