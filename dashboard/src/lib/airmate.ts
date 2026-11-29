// Airmate heater satellite (github.com/PiotrTopa/prius-airmate-satellite):
// decode its generic telemetry (SatelliteNode.telemetry, docs/SATELLITES.md §5)
// and build airmate_* command params. Pure functions, unit-tested.

/** The SatelliteNode fields used here (structural: no import, so the node
 *  unit tests can load this file without the app's module resolution). */
interface SatelliteNode {
  device_id: number;
  online?: boolean;
  caps?: string[] | null;
  telemetry?: Record<string, unknown> | null;
  telemetry_ts?: number;
}

export const SP_MIN = -5;
export const SP_MAX = 40;
export const SP_STEP = 0.5;
/** status every 30 s at the latest; older than this = stale */
export const TELEMETRY_STALE_S = 75;

/** Board error bits (openairmate protocol). */
export const ERROR_BITS: [number, string][] = [
  [0x01, 'NTC open'],
  [0x02, 'NTC short'],
  [0x04, 'NTC latch'],
  [0x08, 'over-temp latch'],
  [0x10, 'comm watchdog'],
  [0x20, 'UART rx error'],
  [0x40, 'ESP lost'],
];

/** Button-event bitmask in `btn`. */
export const BUTTON_BITS: [number, string][] = [
  [1, 'power'], [2, 'purifier'], [4, 'up'], [8, 'down'],
];

export type HeaterState = 'auto' | 'manual' | 'off';

export interface AirmateTelemetry {
  board?: boolean;
  t?: number;
  sp?: number;
  th?: boolean;
  h?: number;
  fan?: boolean;
  usb?: boolean;
  /** raw board mode: L thermostat, R manual */
  mode?: string;
  /** auto | manual | off (satellite-derived) */
  op?: string;
  /** the satellite holds the board in manual mode for the car */
  man?: boolean;
  err?: number;
  age?: number;
  bfw?: string;
  vin?: number;
  /** compiled link-loss policy (default 3: cooldown, thermostat stays off) */
  llp?: number;
  /** outcome of the latest link gap: ok | cooldown | off */
  lls?: string;
  /** button events since the previous status */
  btn?: number;
  /** satellite reset reason (latched by the backend) */
  rst?: string;
  ver?: string;
  up?: number;
  [k: string]: unknown;
}

const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const bool = (v: unknown): boolean | undefined => (typeof v === 'boolean' ? v : undefined);
const str = (v: unknown): string | undefined => (typeof v === 'string' ? v : undefined);

/** Typed view of a node's telemetry; wrong-typed values read as absent. */
export function airmateTelemetry(n: SatelliteNode): AirmateTelemetry {
  const t = (n.telemetry && typeof n.telemetry === 'object' ? n.telemetry : {}) as Record<string, unknown>;
  return {
    ...t,
    board: bool(t.board), t: num(t.t), sp: num(t.sp), th: bool(t.th), h: num(t.h),
    fan: bool(t.fan), usb: bool(t.usb), mode: str(t.mode), op: str(t.op), man: bool(t.man),
    err: num(t.err), age: num(t.age), bfw: str(t.bfw), vin: num(t.vin), llp: num(t.llp),
    lls: str(t.lls), btn: num(t.btn), rst: str(t.rst), ver: str(t.ver), up: num(t.up),
  };
}

/** A node is shown as a heater when its certificate carries the `airmate` cap. */
export const isAirmate = (n: SatelliteNode): boolean =>
  Array.isArray(n.caps) && n.caps.includes('airmate');

/** Satellite-reported `op`, or derived from `man` / `mode` / `th` (older firmware). */
export function heaterState(t: AirmateTelemetry): HeaterState | undefined {
  if (t.op === 'auto' || t.op === 'manual' || t.op === 'off') return t.op;
  if (t.man === true || t.mode === 'R') return 'manual';
  if (t.th === true) return 'auto';
  if (t.th === false) return 'off';
  return undefined;
}

const bits = (mask: number | undefined, table: [number, string][]): string[] =>
  mask ? table.filter(([b]) => (mask & b) !== 0).map(([, l]) => l) : [];

export const decodeErrors = (err?: number): string[] => {
  const known = bits(err, ERROR_BITS);
  const rest = (err ?? 0) & ~ERROR_BITS.reduce((m, [b]) => m | b, 0);
  return rest ? [...known, `0x${rest.toString(16)}`] : known;
};

export const decodeButtons = (btn?: number): string[] => bits(btn, BUTTON_BITS);

/** Clamp to the board's range and round to the 0.1 °C it stores. */
export const clampSp = (v: number): number =>
  Math.round(Math.min(SP_MAX, Math.max(SP_MIN, v)) * 10) / 10;

/** Why the readings should be greyed out, or null when they are live. */
export function staleReason(n: SatelliteNode, t: AirmateTelemetry, nowMs: number): string | null {
  if (!n.telemetry_ts) return 'no data';
  if (!n.online) return 'offline';
  if (t.board === false) return 'board missing';
  if (nowMs / 1000 - n.telemetry_ts > TELEMETRY_STALE_S) return 'stale';
  return null;
}

/** airmate_set params for the primary Auto / Off control. */
export const modeParams = (satId: number, mode: 'auto' | 'off', setpoint?: number): Record<string, unknown> =>
  mode === 'auto' && setpoint !== undefined
    ? { sat_id: satId, mode, setpoint: clampSp(setpoint) }
    : { sat_id: satId, mode };

/** airmate_set params for manual heater duty + fan (advanced). */
export const manualParams = (satId: number, heat: number, fan: boolean): Record<string, unknown> =>
  ({ sat_id: satId, mode: 'manual', heat: Math.round(Math.min(100, Math.max(0, heat))), fan });

/** Display text accepted by the satellite: "auto", or up to 4 printable ASCII
 *  glyphs where '.' (decimal point) does not count. */
export const displayTextOk = (s: string): boolean =>
  s === 'auto' || (/^[\x20-\x7e]{0,8}$/.test(s) && s.replace(/\./g, '').length <= 4);

/** Link-gap outcome (`lls`) in words; null when there is nothing to say. */
export function linkLossNote(t: AirmateTelemetry): string | null {
  if (t.lls === 'off') return 'Last link loss switched the heating off; the thermostat stays off until Auto.';
  if (t.lls === 'cooldown') return 'Last link loss started the cooldown (cut short by the reconnect); thermostat off until Auto.';
  return null;
}
