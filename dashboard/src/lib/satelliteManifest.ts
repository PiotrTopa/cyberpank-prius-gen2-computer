// Satellite UI manifests (docs/SATELLITES.md §8): the satellite repo describes
// its telemetry keys and controls in JSON (e.g. prius-airmate-satellite
// manifest/airmate.v1.json), the backend serves the vendored copies at
// GET /api/v1/satellites/manifests and names each node's manifest in
// SatelliteNode.manifest. Everything here is pure (unit-tested); the generic
// SatelliteCard renders from it.

/** Structural node type (no app import, so node unit tests load this file). */
export interface ManifestNode {
  device_id: number;
  name?: string;
  online?: boolean;
  last_seen?: number;
  caps?: string[] | null;
  telemetry?: Record<string, unknown> | null;
  telemetry_ts?: number;
  manifest?: string;
}

export type ManifestTone = 'green' | 'amber' | 'red' | 'cyan' | 'violet' | 'dim';
export type Scalar = string | number | boolean;

export interface ManifestOption { value: Scalar; label?: string; tone?: ManifestTone }

export interface ManifestMetric {
  key: string;
  label: string;
  unit?: string;
  kind: 'number' | 'bool' | 'enum' | 'bitmask' | 'text';
  decimals?: number;
  scale?: number;
  default?: unknown;
  options?: ManifestOption[];
  bits?: { bit: number; label: string }[];
  labels?: { true?: string; false?: string };
  history?: boolean;
  chart?: { min?: number; max?: number };
  warn?: { below?: number; above?: number };
  tone?: ManifestTone;
  primary?: boolean;
  display?: 'value' | 'meter' | 'duration';
  group?: 'main' | 'details' | 'info';
}

export interface ManifestCondition {
  key?: string;
  eq?: Scalar;
  ne?: Scalar;
  mask?: number;
  truthy?: boolean;
  all?: ManifestCondition[];
  any?: ManifestCondition[];
}

export interface ManifestField {
  id: string;
  label: string;
  type: 'switch' | 'enum' | 'number' | 'text';
  unit?: string;
  min?: number;
  max?: number;
  step?: number;
  decimals?: number;
  options?: ManifestOption[];
  max_length?: number;
  pattern?: string;
  placeholder?: string;
  input?: 'stepper' | 'slider' | 'select';
  default?: unknown;
}

export interface ManifestCommand { name: string; params?: Record<string, unknown> }

/** Option of an enum control; `command` / `confirm` replace the control's own for it. */
export interface ManifestControlOption extends ManifestOption { confirm?: string; command?: ManifestCommand }

/** `visible_when` clause: the metric's current value is (`in`) / is not (`not_in`) one of these. */
export interface VisibilityClause { metric: string; in?: Scalar[]; not_in?: Scalar[] }

export interface ManifestControl {
  id: string;
  label: string;
  type: 'switch' | 'enum' | 'number' | 'button';
  value?: string;
  unit?: string;
  min?: number;
  max?: number;
  step?: number;
  decimals?: number;
  default?: unknown;
  options?: ManifestControlOption[];
  fields?: ManifestField[];
  visible_when?: VisibilityClause | VisibilityClause[];
  advanced?: boolean;
  confirm?: string;
  hint?: string;
  tone?: ManifestTone;
  icon?: string;
  placement?: 'body' | 'header';
  command: ManifestCommand;
}

export interface Manifest {
  format: number;
  id: string;
  version: number;
  title: string;
  icon?: string;
  description?: string;
  match_caps?: string[];
  stale_after_s?: number;
  health?: { key: string; missing?: string };
  overview?: { hero?: string; state?: string; charts?: string[]; controls?: string[] };
  advanced_warning?: string;
  metrics: ManifestMetric[];
  notes?: { when: ManifestCondition; text: string; tone?: ManifestTone }[];
  controls?: ManifestControl[];
}

export type Manifests = Record<string, Manifest>;

/** Stale default when a manifest gives none (s). */
export const DEFAULT_STALE_S = 75;
/** The Overview page shows a satellite this long after it was last heard of (s). */
export const OVERVIEW_RECENT_S = 300;

const tel = (n: ManifestNode): Record<string, unknown> =>
  (n.telemetry && typeof n.telemetry === 'object' ? n.telemetry : {}) as Record<string, unknown>;

export const manifestFor = (n: ManifestNode, all: Manifests | null | undefined): Manifest | undefined =>
  (n.manifest && all ? all[n.manifest] : undefined);

export const metricByKey = (m: Manifest, key?: string): ManifestMetric | undefined =>
  key == null ? undefined : m.metrics.find((x) => x.key === key);

/** Raw telemetry value of a metric; an absent key reads as its `default`. */
export function rawValue(metric: ManifestMetric, t: Record<string, unknown>): unknown {
  return metric.key in t ? t[metric.key] : metric.default;
}

/** Typed value or undefined when the satellite sent the wrong type. */
export function typedValue(metric: ManifestMetric, t: Record<string, unknown>): Scalar | undefined {
  const v = rawValue(metric, t);
  switch (metric.kind) {
    case 'number':
    case 'bitmask':
      return typeof v === 'number' && Number.isFinite(v) ? v : undefined;
    case 'bool':
      return typeof v === 'boolean' ? v : undefined;
    case 'enum':
      return typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean' ? v : undefined;
    default:
      return typeof v === 'string' ? v : typeof v === 'number' ? String(v) : undefined;
  }
}

/** Scaled number (raw × scale) of a number metric. */
export const scaled = (metric: ManifestMetric, v: number): number => v * (metric.scale ?? 1);

/** Labels of set bits; unknown bits as one hex entry. */
export function decodeBits(metric: ManifestMetric, mask?: number): string[] {
  if (!mask) return [];
  const bits = metric.bits ?? [];
  const known = bits.filter(({ bit }) => (mask & bit) !== 0).map(({ label }) => label);
  const rest = mask & ~bits.reduce((m, { bit }) => m | bit, 0);
  return rest ? [...known, `0x${rest.toString(16)}`] : known;
}

/** Seconds -> "45s" / "12m" / "3h 12m" / "2d 4h". */
export function fmtDuration(s: number): string {
  if (s < 60) return `${Math.floor(s)}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

/** Display text of a metric value (without unit); null when unknown. */
export function formatValue(metric: ManifestMetric, v: Scalar | undefined): string | null {
  if (v === undefined) return null;
  switch (metric.kind) {
    case 'number': {
      const n = scaled(metric, v as number);
      if (metric.display === 'duration') return fmtDuration(n);
      return metric.decimals != null ? n.toFixed(metric.decimals) : String(n);
    }
    case 'bool':
      return v ? metric.labels?.true ?? 'on' : metric.labels?.false ?? 'off';
    case 'enum': {
      const opt = metric.options?.find((o) => o.value === v);
      return opt ? opt.label ?? String(opt.value) : String(v);
    }
    case 'bitmask': {
      const list = decodeBits(metric, v as number);
      return list.length ? list.join(' · ') : 'none';
    }
    default:
      return String(v);
  }
}

export function formatMetric(metric: ManifestMetric, t: Record<string, unknown>): string | null {
  return formatValue(metric, typedValue(metric, t));
}

/** Tone of a metric value: warn range, enum option tone, set bitmask / true bool. */
export function metricTone(metric: ManifestMetric, v: Scalar | undefined): ManifestTone | undefined {
  if (v === undefined) return undefined;
  if (metric.kind === 'number' && metric.warn) {
    const n = scaled(metric, v as number);
    if ((metric.warn.below != null && n < metric.warn.below) || (metric.warn.above != null && n > metric.warn.above)) return 'amber';
  }
  if (metric.kind === 'enum') return metric.options?.find((o) => o.value === v)?.tone;
  if (metric.kind === 'bitmask' && v) return metric.tone ?? 'amber';
  if (metric.kind === 'bool' && v === true && metric.tone) return metric.tone;
  return undefined;
}

/** Evaluate a note / visibility condition against the telemetry. */
export function evalCondition(c: ManifestCondition | undefined, m: Manifest, t: Record<string, unknown>): boolean {
  if (!c) return false;
  if (c.all && !c.all.every((x) => evalCondition(x, m, t))) return false;
  if (c.any && !c.any.some((x) => evalCondition(x, m, t))) return false;
  if (c.key == null) return !!(c.all || c.any);
  const metric = metricByKey(m, c.key);
  const v = metric ? rawValue(metric, t) : t[c.key];
  if (c.eq !== undefined && v !== c.eq) return false;
  if (c.ne !== undefined && v === c.ne) return false;
  if (c.mask !== undefined && !(typeof v === 'number' && (v & c.mask) !== 0)) return false;
  if (c.truthy !== undefined && !!v !== c.truthy) return false;
  return true;
}

export const activeNotes = (m: Manifest, t: Record<string, unknown>) =>
  (m.notes ?? []).filter((n) => evalCondition(n.when, m, t));

/** Why the readings should be greyed out, or null when they are live. */
export function staleReason(n: ManifestNode, m: Manifest, nowMs: number): string | null {
  if (!n.telemetry_ts) return 'no data';
  if (!n.online) return 'offline';
  if (m.health && tel(n)[m.health.key] === false) return m.health.missing ?? `${m.health.key} missing`;
  if (nowMs / 1000 - n.telemetry_ts > (m.stale_after_s ?? DEFAULT_STALE_S)) return 'stale';
  return null;
}

/** Overview page: online, or heard from within OVERVIEW_RECENT_S. */
export function showOnOverview(n: ManifestNode, nowMs: number, recentS = OVERVIEW_RECENT_S): boolean {
  if (!n.manifest) return false;
  if (n.online) return true;
  const last = Math.max(n.telemetry_ts ?? 0, n.last_seen ?? 0);
  return last > 0 && nowMs / 1000 - last <= recentS;
}

/** Can `v` be a value of this metric? (wrong-typed telemetry reads as unknown) */
function valueFits(metric: ManifestMetric, v: unknown): v is Scalar {
  switch (metric.kind) {
    case 'enum': return (metric.options ?? []).some((o) => o.value === v);
    case 'bool': return typeof v === 'boolean';
    case 'number': return typeof v === 'number' && Number.isFinite(v);
    case 'bitmask': return typeof v === 'number' && Number.isInteger(v);
    default: return typeof v === 'string';
  }
}

/** Is a control shown for this telemetry? Every `visible_when` clause must hold; a metric whose
 *  value is unknown (absent without default, wrong type, unknown enum value) hides the control. */
export function controlVisible(c: ManifestControl, m: Manifest, t: Record<string, unknown>): boolean {
  const vw = c.visible_when;
  if (!vw) return true;
  for (const clause of Array.isArray(vw) ? vw : [vw]) {
    const metric = metricByKey(m, clause.metric);
    if (!metric) return false;
    const v = rawValue(metric, t);
    if (!valueFits(metric, v)) return false;
    if (clause.in && !clause.in.includes(v)) return false;
    if (clause.not_in && clause.not_in.includes(v)) return false;
  }
  return true;
}

/** The option of an enum control for a value. */
export const controlOption = (c: ManifestControl, value: unknown): ManifestControlOption | undefined =>
  c.type === 'enum' ? c.options?.find((o) => o.value === value) : undefined;

/** Command sent for a value: an enum option's own command, else the control's. */
export const commandFor = (c: ManifestControl, value?: unknown): ManifestCommand =>
  controlOption(c, value)?.command ?? c.command;

/** Confirm text for a value: an enum option's own, else the control's. */
export const confirmFor = (c: ManifestControl, value?: unknown): string | undefined =>
  controlOption(c, value)?.confirm ?? c.confirm;

/** Current value of a control from its `value` metric. */
export function controlValue(c: ManifestControl, m: Manifest, t: Record<string, unknown>): Scalar | undefined {
  const metric = metricByKey(m, c.value);
  return metric ? typedValue(metric, t) : undefined;
}

/** Clamp to [min, max], snap to `step` from min and round to `decimals`. */
export function clampStep(c: { min?: number; max?: number; step?: number; decimals?: number }, v: number): number {
  let x = v;
  if (c.step && c.step > 0) {
    const base = c.min ?? 0;
    x = base + Math.round((x - base) / c.step) * c.step;
  }
  if (c.min != null) x = Math.max(c.min, x);
  if (c.max != null) x = Math.min(c.max, x);
  const d = c.decimals ?? (c.step != null ? Math.max(0, (String(c.step).split('.')[1] ?? '').length) : 6);
  return Number(x.toFixed(d));
}

/** Is a field value acceptable (pattern, length, range)? */
export function fieldValid(f: ManifestField, v: unknown): boolean {
  if (f.type === 'text') {
    if (typeof v !== 'string') return false;
    if (f.max_length != null && v.length > f.max_length) return false;
    if (f.pattern) {
      try {
        if (!new RegExp(f.pattern).test(v)) return false;
      } catch {
        return false;
      }
    }
    return true;
  }
  if (f.type === 'number') {
    return typeof v === 'number' && Number.isFinite(v) && (f.min == null || v >= f.min) && (f.max == null || v <= f.max);
  }
  if (f.type === 'switch') return typeof v === 'boolean';
  return f.options ? f.options.some((o) => o.value === v) : v != null;
}

export const fieldDefaults = (c: ManifestControl): Record<string, unknown> =>
  Object.fromEntries((c.fields ?? []).map((f) => [
    f.id,
    f.default !== undefined ? f.default
      : f.type === 'switch' ? false : f.type === 'number' ? f.min ?? 0 : f.type === 'text' ? '' : f.options?.[0]?.value,
  ]));

/** Params of `commandFor(c, value)` with placeholders filled: `$sat_id`, `$value`, `$field.<id>`,
 *  `$metric.<key>` and `{"$metric": key, "default": v}` (current telemetry; needs `manifest` and
 *  `telemetry`); null / "" placeholders drop the param. */
export function buildParams(c: ManifestControl, ctx: {
  satId: number; value?: unknown; fields?: Record<string, unknown>; manifest?: Manifest; telemetry?: Record<string, unknown>;
}): Record<string, unknown> {
  const metricValue = (key: unknown): unknown => {
    const metric = ctx.manifest && typeof key === 'string' ? metricByKey(ctx.manifest, key) : undefined;
    if (!metric) return undefined;
    const v = rawValue(metric, ctx.telemetry ?? {});
    return valueFits(metric, v) ? v : undefined;
  };
  const fill = (v: unknown): unknown => {
    if (v === '$sat_id') return ctx.satId;
    if (v === '$value') return ctx.value;
    if (typeof v === 'string' && v.startsWith('$field.')) return ctx.fields?.[v.slice(7)];
    if (typeof v === 'string' && v.startsWith('$metric.')) return metricValue(v.slice(8));
    if (v && typeof v === 'object' && '$metric' in v) {
      const ph = v as { $metric: unknown; default?: unknown };
      return metricValue(ph.$metric) ?? ph.default;
    }
    return v;
  };
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(commandFor(c, ctx.value).params ?? {})) {
    const x = fill(v);
    if (x === undefined || x === null || x === '') continue;
    out[k] = x;
  }
  return out;
}

/** Metrics charted for a node: number/bool/enum/bitmask with history. */
export const historyMetrics = (m: Manifest): ManifestMetric[] =>
  m.metrics.filter((x) => x.history && x.kind !== 'text');

/** A history sample back in display terms (enum index -> label, scale). */
export function historyLabel(metric: ManifestMetric, v: number): string {
  if (metric.kind === 'enum') return metric.options?.[Math.round(v)]?.label ?? String(v);
  if (metric.kind === 'bool') return formatValue(metric, v >= 0.5) ?? String(v);
  if (metric.kind === 'bitmask') return formatValue(metric, Math.round(v)) ?? String(v);
  return metric.decimals != null ? v.toFixed(metric.decimals) : String(v);
}

/** Y range for a history chart: the data's own range (so a 2 °C swing is
 *  visible), at least a tenth of the manifest's chart range (or 1 unit) wide
 *  so noise is not blown up, and kept inside the chart range when it covers
 *  the data. Bool / enum use their fixed index range. */
export function chartDomain(metric: ManifestMetric, values: number[]): [number, number] {
  if (metric.kind === 'bool') return [0, 1];
  if (metric.kind === 'enum') return [0, Math.max(1, (metric.options?.length ?? 1) - 1)];
  const cmin = metric.chart?.min;
  const cmax = metric.chart?.max;
  if (!values.length) return [cmin ?? 0, cmax ?? 1];
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  const minSpan = cmin != null && cmax != null ? (cmax - cmin) / 10 : 1;
  if (hi - lo < minSpan) {
    const mid = (hi + lo) / 2;
    lo = mid - minSpan / 2;
    hi = mid + minSpan / 2;
  }
  if (cmin != null && lo < cmin && Math.min(...values) >= cmin) [lo, hi] = [cmin, Math.max(hi, cmin + (hi - lo))];
  if (cmax != null && hi > cmax && Math.max(...values) <= cmax) [lo, hi] = [Math.min(lo, cmax - (hi - lo)), cmax];
  const d = metric.decimals ?? 1;
  const f = 10 ** d;
  return [Math.floor(lo * f) / f, Math.ceil(hi * f) / f];
}
