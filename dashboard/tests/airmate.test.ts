import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  airmateTelemetry, clampSp, decodeButtons, decodeErrors, heaterState, isAirmate, manualParams,
  modeParams, staleReason, displayTextOk, linkLossNote,
} from '../src/lib/airmate.ts';

const node = (over: Record<string, unknown> = {}) => ({
  device_id: 301, online: true, caps: ['airmate', 'temp'], telemetry_ts: 1000,
  telemetry: { board: true, t: 21.4, sp: 21.5, th: true, h: 100, fan: true, usb: true, mode: 'L',
    op: 'auto', man: false, err: 0, vin: 24.3, btn: 5, lls: 'ok', llp: 3, rst: 'power', extra: 'kept' },
  ...over,
});

test('telemetry is typed, wrong types read as absent, extras kept', () => {
  const t = airmateTelemetry(node({ telemetry: { t: '21', th: 1, sp: 20, extra: 7 } }));
  assert.equal(t.t, undefined);
  assert.equal(t.th, undefined);
  assert.equal(t.sp, 20);
  assert.equal(t.extra, 7);
  const full = airmateTelemetry(node());
  assert.equal(full.lls, 'ok');
  assert.equal(full.rst, 'power');
  assert.equal(full.llp, 3);
  assert.deepEqual(airmateTelemetry({ device_id: 1 }).t, undefined);
});

test('heater state: reported, then derived', () => {
  assert.equal(heaterState(airmateTelemetry(node())), 'auto');
  assert.equal(heaterState({ mode: 'R', th: true }), 'manual');
  assert.equal(heaterState({ man: true, mode: 'L', th: true }), 'manual');
  assert.equal(heaterState({ mode: 'L', th: false }), 'off');
  assert.equal(heaterState({ op: 'off', th: true }), 'off');
  assert.equal(heaterState({}), undefined);
});

test('error and button bits decode', () => {
  assert.deepEqual(decodeErrors(0), []);
  assert.deepEqual(decodeErrors(0x41), ['NTC open', 'ESP lost']);
  assert.deepEqual(decodeErrors(0x08 | 0x100), ['over-temp latch', '0x100']);
  assert.deepEqual(decodeButtons(5), ['power', 'up']);
  assert.deepEqual(decodeButtons(undefined), []);
});

test('caps select heaters', () => {
  assert.equal(isAirmate(node()), true);
  assert.equal(isAirmate(node({ caps: ['relay'] })), false);
  assert.equal(isAirmate({ device_id: 3 }), false);
});

test('set-point clamp + command params', () => {
  assert.equal(clampSp(40.5), 40);
  assert.equal(clampSp(-7), -5);
  assert.equal(clampSp(21.54), 21.5);
  assert.deepEqual(modeParams(301, 'auto', 22.04), { sat_id: 301, mode: 'auto', setpoint: 22 });
  assert.deepEqual(modeParams(301, 'off', 22), { sat_id: 301, mode: 'off' });
  assert.deepEqual(manualParams(301, 120, false), { sat_id: 301, mode: 'manual', heat: 100, fan: false });
  assert.ok(displayTextOk('HEAt') && displayTextOk('') && displayTextOk('auto') && displayTextOk('21.5.'));
  assert.ok(!displayTextOk('HELLO') && !displayTextOk('1.2.3.4.5'));
});

test('stale reasons', () => {
  const n = node();
  const t = airmateTelemetry(n);
  assert.equal(staleReason(n, t, 1010_000), null);
  assert.equal(staleReason(n, t, 1200_000), 'stale');
  assert.equal(staleReason(node({ online: false }), t, 1010_000), 'offline');
  assert.equal(staleReason(n, { ...t, board: false }, 1010_000), 'board missing');
  assert.equal(staleReason(node({ telemetry_ts: 0 }), t, 1010_000), 'no data');
});

test('link-loss note', () => {
  assert.equal(linkLossNote({ lls: 'ok' }), null);
  assert.match(linkLossNote({ lls: 'off' }) ?? '', /until Auto/);
  assert.match(linkLossNote({ lls: 'cooldown' }) ?? '', /until Auto/);
});
