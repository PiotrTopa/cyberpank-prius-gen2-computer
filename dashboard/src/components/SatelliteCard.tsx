// Generic satellite card rendered from the satellite's UI manifest
// (docs/SATELLITES.md §8, lib/satelliteManifest): readings from
// SatelliteNode.telemetry, controls through the manifest-mapped REST commands
// (sendCommand: same auth as every other command), small history charts from
// GET /satellites/<id>/history. `variant="overview"` is the compact card on the
// Overview page; `full` is the Satellites tab card with every metric,
// details and the advanced controls.
import { lazy, Suspense, useState, type ComponentType } from 'react';
import {
  ChevronDown, ChevronRight, Fan, Gauge, Heater, Lightbulb, Minus, Plus, RefreshCw, SatelliteDish,
  Thermometer, TriangleAlert, Zap,
} from 'lucide-react';
import type { SatelliteNode } from '../types';
import { cx, fmtAge } from '../lib/format';
import { sendCommand } from '../lib/api';
import {
  activeNotes, buildParams, chartDomain, clampStep, commandFor, confirmFor, controlValue, controlVisible, fieldDefaults,
  fieldValid, formatValue, historyLabel,
  manifestFor, metricByKey, metricTone, showOnOverview, staleReason, typedValue,
  type Manifest, type ManifestControl, type ManifestField, type ManifestMetric, type ManifestTone, type Scalar,
} from '../lib/satelliteManifest';
import { useSatelliteHistory } from '../hooks/useSatelliteHistory';
import { Btn, Chip, DataRow, Dot, Meter, Panel, Segmented, Sparkline, StatusRow, type Tone } from './ui';

export type Run = (key: string, name: string, params?: Record<string, unknown>) => Promise<boolean>;

type IconType = ComponentType<{ size?: number | string; className?: string }>;
const ICONS: Record<string, IconType> = {
  heater: Heater, fan: Fan, light: Lightbulb, sensor: Gauge, temp: Thermometer, power: Zap,
  refresh: RefreshCw,
};
const iconFor = (name?: string): IconType => (name && ICONS[name]) || SatelliteDish;

const CHART_TONES: Tone[] = ['amber', 'cyan', 'green', 'violet', 'magenta'];
// recharts stays out of the main bundle (the Overview card uses Sparkline).
const SatelliteHistoryPanel = lazy(() => import('./SatelliteHistoryPanel'));

const input = 'bg-ink-950 border border-ink-500 focus:border-hud-cyan/60 outline-none px-2 py-1 text-xs text-slate-100 tnum';

const Label = ({ children }: { children: React.ReactNode }) => (
  <span className="text-slate-500 text-xs uppercase tracking-wider">{children}</span>
);

const tone = (t?: ManifestTone): Tone | undefined => t;

// ── metric rows ─────────────────────────────────────────────────────────────

function MetricRow({ metric, t }: { metric: ManifestMetric; t: Record<string, unknown> }) {
  const v = typedValue(metric, t);
  const mt = tone(metricTone(metric, v));
  if (metric.kind === 'bool' && !metric.labels) {
    return <StatusRow label={metric.label} on={v === undefined ? null : (v as boolean)} />;
  }
  if (metric.kind === 'number' && metric.display === 'meter') {
    const n = v === undefined ? undefined : (v as number) * (metric.scale ?? 1);
    return <Meter label={metric.label} value={formatValue(metric, v)} unit={metric.unit} pct={n}
      tone={mt ?? (n ? 'amber' : 'cyan')} />;
  }
  return <DataRow label={metric.label} value={formatValue(metric, v)}
    unit={v === undefined || metric.display === 'duration' ? undefined : metric.unit} tone={mt} />;
}

// Compact tile for the Overview card: label above, value below, three per row.
function MetricTile({ metric, t }: { metric: ManifestMetric; t: Record<string, unknown> }) {
  const v = typedValue(metric, t);
  const mt = tone(metricTone(metric, v));
  let text: string;
  let cls = 'text-slate-100';
  if (metric.kind === 'bool' && !metric.labels) {
    text = v === undefined ? '--' : (v ? 'ON' : 'OFF');
    cls = v ? 'text-hud-green' : 'text-slate-500';
  } else {
    text = formatValue(metric, v) ?? '--';
    if (mt === 'red') cls = 'text-hud-red';
    else if (mt === 'amber') cls = 'text-hud-amber';
    else if (mt === 'green') cls = 'text-hud-green';
  }
  const unit = v === undefined || metric.display === 'duration' || (metric.kind === 'bool' && !metric.labels) ? '' : metric.unit;
  return (
    <div className="flex flex-col min-w-0">
      <span className="text-[0.6rem] uppercase tracking-wider text-slate-500 truncate">{metric.label}</span>
      <span className={cx('text-sm tnum truncate', cls)}>{text}{unit ? <span className="text-slate-600 text-[0.65rem]"> {unit}</span> : null}</span>
    </div>
  );
}

// ── history ─────────────────────────────────────────────────────────────────

/** Overview: one sparkline per overview chart metric, last 6 h. */
function OverviewCharts({ n, m, keys }: { n: SatelliteNode; m: Manifest; keys: string[] }) {
  const series = useSatelliteHistory(n.device_id, keys, '6h');
  return (
    <div className="flex flex-col gap-1.5 border-t border-ink-700 pt-2">
      <span className="text-[0.6rem] uppercase tracking-wider text-slate-600">History · 6 h</span>
      <div className={cx('grid gap-3', keys.length > 1 && 'grid-cols-2')}>
        {keys.map((k, i) => {
          const metric = metricByKey(m, k);
          if (!metric) return null;
          const pts = (series?.[k] ?? []).map((p) => p.avg);
          const [lo, hi] = chartDomain(metric, pts);
          return (
            <div key={k} className="flex flex-col gap-1 min-w-0">
              <div className="flex justify-between text-[0.6rem] uppercase tracking-wider text-slate-500 gap-2">
                <span className="truncate">{metric.label}</span>
                <span className="tnum text-slate-400 shrink-0 normal-case">
                  {pts.length ? `${historyLabel(metric, Math.min(...pts))}–${historyLabel(metric, Math.max(...pts))}` : ''}
                  {pts.length && metric.unit ? ` ${metric.unit}` : ''}
                </span>
              </div>
              <Sparkline points={pts} height={32} tone={CHART_TONES[i % CHART_TONES.length]} lo={lo} hi={hi} />
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── controls ────────────────────────────────────────────────────────────────

function FieldInput({ f, value, onChange }: { f: ManifestField; value: unknown; onChange: (v: unknown) => void }) {
  if (f.type === 'switch') {
    return (
      <div className="flex items-center justify-between gap-2">
        <Label>{f.label}</Label>
        <div className="w-32">
          <Segmented<'on' | 'off'> value={value ? 'on' : 'off'} options={[['on', 'On'], ['off', 'Off']]}
            onChange={(v) => onChange(v === 'on')} />
        </div>
      </div>
    );
  }
  if (f.type === 'number' && f.input === 'slider') {
    return (
      <label className="flex flex-col gap-1">
        <span className="flex justify-between"><Label>{f.label}</Label>
          <span className="text-xs tnum text-slate-100">{String(value)}{f.unit ? ` ${f.unit}` : ''}</span></span>
        <input type="range" min={f.min} max={f.max} step={f.step ?? 1} value={Number(value)}
          onChange={(e) => onChange(Number(e.target.value))} />
      </label>
    );
  }
  if (f.type === 'number' || f.type === 'enum') {
    const opts: [string, string][] = f.type === 'enum'
      ? (f.options ?? []).map((o) => [String(o.value), o.label ?? String(o.value)])
      : f.min != null && f.max != null && (f.max - f.min) / (f.step ?? 1) <= 20
        ? Array.from({ length: Math.floor((f.max - f.min) / (f.step ?? 1)) + 1 }, (_, i) => {
          const v = clampStep(f, f.min! + i * (f.step ?? 1));
          return [String(v), String(v)];
        })
        : [];
    if (opts.length) {
      return (
        <label className="flex flex-col gap-1">
          <Label>{f.label}</Label>
          <select className={cx(input, 'w-20')} value={String(value)}
            onChange={(e) => {
              const o = f.options?.find((x) => String(x.value) === e.target.value);
              onChange(f.type === 'enum' ? o?.value : Number(e.target.value));
            }}>
            {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      );
    }
    return (
      <label className="flex flex-col gap-1">
        <Label>{f.label}</Label>
        <input className={cx(input, 'w-20', !fieldValid(f, value) && 'border-hud-red/60')} type="number"
          min={f.min} max={f.max} step={f.step} value={String(value ?? '')}
          onChange={(e) => onChange(e.target.value === '' ? undefined : Number(e.target.value))} />
      </label>
    );
  }
  return (
    <label className="flex flex-col gap-1">
      <Label>{f.label}</Label>
      <input className={cx(input, 'w-24', !fieldValid(f, value) && 'border-hud-red/60')} value={String(value ?? '')}
        maxLength={f.max_length} placeholder={f.placeholder} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** One control. `busyKey` disables it while its command is in flight. */
function Control({ c, n, m, t, busy, run, compact }: {
  c: ManifestControl; n: SatelliteNode; m: Manifest; t: Record<string, unknown>;
  busy: string | null; run: Run; compact?: boolean;
}) {
  const key = `sat:${n.device_id}:${c.id}`;
  const current = controlValue(c, m, t);
  const [draft, setDraft] = useState<number | null>(null);
  const [fields, setFields] = useState<Record<string, unknown>>(() => fieldDefaults(c));
  const [confirming, setConfirming] = useState<Scalar | null | 'go'>(null);
  const isBusy = busy === key;

  const send = async (value?: unknown) => {
    const ok = await run(key, commandFor(c, value).name,
      buildParams(c, { satId: n.device_id, value, fields, manifest: m, telemetry: t }));
    setConfirming(null);
    return ok;
  };
  // Controls (or enum options) with `confirm` ask inline first (two-step, like forget/revoke).
  const ask = (value?: Scalar) => (confirmFor(c, value) ? setConfirming(value ?? 'go') : void send(value));
  const hint = c.hint && c.type !== 'button' && (
    <span className="text-[0.6rem] text-slate-600 normal-case">{c.hint}</span>
  );
  const confirmBar = confirming != null && (
    <div className="flex flex-col gap-1.5 border border-hud-amber/40 p-2">
      <span className="text-[0.65rem] text-hud-amber">{confirmFor(c, confirming === 'go' ? undefined : confirming)}</span>
      <div className="flex gap-2">
        <Btn tone="amber" active className="flex-1 py-1" disabled={isBusy}
          onClick={() => void send(confirming === 'go' ? undefined : confirming)}>Confirm</Btn>
        <Btn className="flex-1 py-1" onClick={() => setConfirming(null)}>Cancel</Btn>
      </div>
    </div>
  );

  if (c.type === 'enum') {
    const opts = (c.options ?? []).map((o): [string, string] => [String(o.value), o.label ?? String(o.value)]);
    const cur = current === undefined ? null : String(current);
    return (
      <div className="flex flex-col gap-2">
        <Label>{c.label}</Label>
        <Segmented<string> value={opts.some(([v]) => v === cur) ? cur : null} options={opts}
          tone={tone(c.tone) ?? 'green'} disabled={isBusy}
          onChange={(v) => ask(c.options?.find((o) => String(o.value) === v)?.value)} />
        {hint}
        {confirmBar}
      </div>
    );
  }
  if (c.type === 'switch') {
    const on = typeof current === 'boolean' ? current : null;
    return (
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <Label>{c.label}</Label>
          <div className="w-32">
            <Segmented<'on' | 'off'> value={on == null ? null : on ? 'on' : 'off'} options={[['on', 'On'], ['off', 'Off']]}
              disabled={isBusy} onChange={(v) => ask(v === 'on')} />
          </div>
        </div>
        {hint}
        {confirmBar}
      </div>
    );
  }
  if (c.type === 'number') {
    const metric = metricByKey(m, c.value);
    const reported = typeof current === 'number' ? current * (metric?.scale ?? 1) : undefined;
    const fallback = typeof c.default === 'number' ? c.default : c.min ?? 0;
    const val = draft ?? reported ?? fallback;
    const dirty = draft != null && draft !== reported;
    const step = c.step ?? 1;
    const d = c.decimals ?? 0;
    return (
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <Label>{c.label}</Label>
          <div className="flex items-center gap-1.5">
            <Btn className="px-2 py-1" disabled={c.min != null && val <= c.min} onClick={() => setDraft(clampStep(c, val - step))}><Minus size={12} /></Btn>
            <span className={cx('text-center text-base tnum', compact ? 'w-14' : 'w-16', dirty ? 'text-hud-cyan' : 'text-slate-100')}>
              {val.toFixed(d)}
            </span>
            <Btn className="px-2 py-1" disabled={c.max != null && val >= c.max} onClick={() => setDraft(clampStep(c, val + step))}><Plus size={12} /></Btn>
            <Btn tone="cyan" active={dirty} disabled={!dirty || isBusy} className="px-2 py-1"
              title={`${c.command.name} · ${c.min}..${c.max}${c.unit ? ` ${c.unit}` : ''}`}
              onClick={async () => { if (await send(clampStep(c, val))) setDraft(null); }}>Set</Btn>
          </div>
        </div>
        {hint}
        {confirmBar}
      </div>
    );
  }
  // button (optionally with fields)
  const fs = c.fields ?? [];
  const valid = fs.every((f) => fieldValid(f, fields[f.id]));
  return (
    <div className={cx('flex flex-col gap-2', fs.length > 0 && 'border-t border-ink-700 pt-2')}>
      {fs.length > 0 && (
        <div className={cx('flex gap-2', fs.some((f) => f.input === 'slider' || f.type === 'switch') ? 'flex-col' : 'flex-wrap items-end')}>
          {fs.map((f) => (
            <FieldInput key={f.id} f={f} value={fields[f.id]} onChange={(v) => setFields((s) => ({ ...s, [f.id]: v }))} />
          ))}
        </div>
      )}
      <Btn tone={tone(c.tone) ?? 'cyan'} disabled={!valid || isBusy} title={c.hint ?? c.command.name}
        onClick={() => ask()}>{c.label}</Btn>
      {c.hint && <span className="text-[0.6rem] text-slate-600 normal-case">{c.hint}</span>}
      {confirmBar}
    </div>
  );
}

// ── card ────────────────────────────────────────────────────────────────────

export function SatelliteCard({ n, m, now, busy, run, variant = 'full', className }: {
  n: SatelliteNode;
  m: Manifest;
  now: number;
  busy: string | null;
  run: Run;
  variant?: 'full' | 'overview';
  className?: string;
}) {
  const [advanced, setAdvanced] = useState(false);
  const [details, setDetails] = useState(false);
  const [ctlOpen, setCtlOpen] = useState(false);   // Overview: controls folded until needed
  const overview = variant === 'overview';
  const t = (n.telemetry && typeof n.telemetry === 'object' ? n.telemetry : {}) as Record<string, unknown>;
  const stale = staleReason(n, m, now);
  const hero = metricByKey(m, m.overview?.hero);
  const stateMetric = metricByKey(m, m.overview?.state);
  const stateVal = stateMetric ? typedValue(stateMetric, t) : undefined;
  const stateTone: Tone = (stateMetric && tone(metricTone(stateMetric, stateVal))) ?? 'dim';
  // visible_when follows the telemetry (e.g. the heater's mode `op`): the control set changes with it
  const controls = (m.controls ?? []).filter((c) => controlVisible(c, m, t));
  const headerCtl = controls.filter((c) => c.placement === 'header');
  const bodyCtl = controls.filter((c) => c.placement !== 'header' && !c.advanced
    && (!overview || (m.overview?.controls ?? []).includes(c.id)));
  const advCtl = overview ? [] : controls.filter((c) => c.placement !== 'header' && c.advanced);
  const showCtl = !overview || ctlOpen;
  // values bound to a visible control are shown by the control; when the Overview controls are
  // folded they appear in the compact value grid instead
  const controlled = new Set(showCtl ? bodyCtl.map((c) => c.value).filter(Boolean) : []);
  const alarms = m.metrics.filter((x) => x.kind === 'bitmask' && (x.group ?? 'main') === 'main'
    && (typedValue(x, t) as number | undefined));
  const shown = (x: ManifestMetric) => x !== hero && x !== stateMetric && !controlled.has(x.key)
    && !(x.kind === 'bitmask' && (x.group ?? 'main') === 'main');
  const rows = m.metrics.filter((x) => shown(x) && (overview ? x.primary : (x.group ?? 'main') === 'main'));
  const detailRows = m.metrics.filter((x) => x.group === 'details');
  const info = m.metrics.filter((x) => x.group === 'info')
    .map((x) => formatValue(x, typedValue(x, t))).filter(Boolean);
  const notes = activeNotes(m, t);
  const chartKeys = (m.overview?.charts ?? []).filter((k) => metricByKey(m, k)?.history);
  const ack = n.last_ack;
  const heroVal = hero ? typedValue(hero, t) : undefined;
  const Icon = iconFor(m.icon);
  const primaryAside = overview ? [] : m.metrics.filter((x) => x.primary && x !== hero && x !== stateMetric
    && x.kind === 'number' && controlled.has(x.key));

  return (
    <Panel title={`${m.title} · ${n.name || `dev-${n.device_id}`}`} icon={Icon} tone={alarms.length ? 'red' : 'amber'}
      className={className}
      stale={stale ? `${stale}${n.telemetry_ts ? ` · ${fmtAge(n.telemetry_ts, now)}` : ''}` : null}
      right={
        <span className="flex items-center gap-2">
          {stateMetric && (
            <Chip tone={stateTone}><Dot tone={stateTone} pulse={stateTone === 'green'} />{formatValue(stateMetric, stateVal) ?? '--'}</Chip>
          )}
          {headerCtl.map((c) => {
            const HIcon = iconFor(c.icon);
            const k = `sat:${n.device_id}:${c.id}`;
            return (
              <Btn key={c.id} className="px-2 py-0.5 text-[0.6rem]" disabled={busy === k} title={c.hint ?? `${c.label} · ${c.command.name}`}
                onClick={() => run(k, c.command.name, buildParams(c, { satId: n.device_id, manifest: m, telemetry: t }))}>
                {c.icon ? <HIcon size={11} /> : c.label}
              </Btn>
            );
          })}
        </span>
      }>
      {/* Readout */}
      {hero && (
        <div className="flex items-end justify-between gap-3">
          <div className="flex items-baseline gap-1.5">
            <span className={cx(overview ? 'text-3xl' : 'text-4xl', 'tnum text-slate-50')}>{formatValue(hero, heroVal) ?? '--'}</span>
            {hero.unit && <span className="text-slate-600 text-xs">{hero.unit}</span>}
          </div>
          <div className="flex flex-col items-end text-[0.7rem] uppercase tracking-wider">
            {primaryAside.map((x) => (
              <span key={x.key} className="text-slate-500">{x.label.toLowerCase()} <span className="text-slate-100 tnum">
                {formatValue(x, typedValue(x, t)) ?? '--'}{x.unit ? ` ${x.unit}` : ''}</span></span>
            ))}
            <span className="text-slate-600">link {n.online ? 'up' : 'down'} · status {n.telemetry_ts ? `${fmtAge(n.telemetry_ts, now)} ago` : 'never'}</span>
          </div>
        </div>
      )}

      {alarms.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {alarms.flatMap((x) => (formatValue(x, typedValue(x, t)) ?? '').split(' · ').map((label) => (
            <Chip key={`${x.key}:${label}`} tone={tone(x.tone) ?? 'amber'}><TriangleAlert size={11} />{label}</Chip>
          )))}
        </div>
      )}
      {notes.map((note) => (
        <p key={note.text} className={cx('text-[0.65rem]', note.tone === 'red' ? 'text-hud-red' : note.tone === 'dim' ? 'text-slate-500' : 'text-hud-amber')}>
          {note.text}
        </p>
      ))}

      {!overview && bodyCtl.map((c) => <Control key={c.id} c={c} n={n} m={m} t={t} busy={busy} run={run} />)}

      {rows.length > 0 && (overview ? (
        <div className="grid grid-cols-3 gap-x-3 gap-y-1.5">
          {rows.map((x) => <MetricTile key={x.key} metric={x} t={t} />)}
        </div>
      ) : (
        <div className="flex flex-col gap-2 border-t border-ink-700 pt-2">
          {rows.map((x) => <MetricRow key={x.key} metric={x} t={t} />)}
        </div>
      ))}

      {overview && bodyCtl.length > 0 && (
        <>
          <button className="flex items-center gap-1.5 text-[0.7rem] uppercase tracking-wider text-slate-500 hover:text-slate-200 self-start"
            onClick={() => setCtlOpen(!ctlOpen)}>
            {ctlOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />} Controls
          </button>
          {ctlOpen && (
            <div className="flex flex-col gap-2 border-t border-ink-700 pt-2">
              {bodyCtl.map((c) => <Control key={c.id} c={c} n={n} m={m} t={t} busy={busy} run={run} compact />)}
            </div>
          )}
        </>
      )}

      {overview && chartKeys.length > 0 && <OverviewCharts n={n} m={m} keys={chartKeys} />}
      {!overview && (
        <Suspense fallback={<div className="h-[180px]" />}>
          <SatelliteHistoryPanel n={n} m={m} />
        </Suspense>
      )}

      {!overview && (detailRows.length > 0 || ack?.cmd || info.length > 0) && (
        <>
          <button className="flex items-center gap-1.5 text-[0.7rem] uppercase tracking-wider text-slate-500 hover:text-slate-200 self-start"
            onClick={() => setDetails(!details)}>
            {details ? <ChevronDown size={12} /> : <ChevronRight size={12} />} Details
          </button>
          {details && (
            <div className="flex flex-col gap-2">
              {detailRows.map((x) => <MetricRow key={x.key} metric={x} t={t} />)}
              {ack?.cmd && (
                <div className="flex justify-between items-baseline gap-3 text-[0.7rem]">
                  <span className="text-slate-500 uppercase tracking-wider">Last ack</span>
                  <span className={ack.ok === false ? 'text-hud-red' : 'text-hud-green'}>
                    {ack.cmd} {ack.ok === false ? `failed: ${ack.err ?? '?'}` : 'ok'}
                    <span className="text-slate-600"> · {fmtAge(ack.ts, now)}</span>
                  </span>
                </div>
              )}
              <span className="text-[0.6rem] text-slate-600 normal-case">
                {[...info, n.manifest ? `ui ${n.manifest}` : null].filter(Boolean).join(' · ')}
              </span>
            </div>
          )}
        </>
      )}
      {!overview && ack?.ok === false && !details && (
        <span className="text-[0.65rem] text-hud-red">{ack.cmd} failed: {ack.err ?? '?'} · {fmtAge(ack.ts, now)} ago</span>
      )}

      {advCtl.length > 0 && (
        <>
          <button className="flex items-center gap-1.5 text-[0.7rem] uppercase tracking-wider text-slate-500 hover:text-slate-200 self-start"
            onClick={() => setAdvanced(!advanced)}>
            {advanced ? <ChevronDown size={12} /> : <ChevronRight size={12} />} Advanced
          </button>
          {advanced && (
            <div className="flex flex-col gap-3 border border-hud-amber/30 p-3">
              {m.advanced_warning && (
                <p className="text-[0.65rem] text-hud-amber flex gap-1.5">
                  <TriangleAlert size={12} className="shrink-0 mt-0.5" />{m.advanced_warning}
                </p>
              )}
              {advCtl.map((c) => <Control key={c.id} c={c} n={n} m={m} t={t} busy={busy} run={run} />)}
            </div>
          )}
        </>
      )}
    </Panel>
  );
}

/** Overview page: compact cards for manifest-backed satellites that are online
 *  or were heard from within the last few minutes (lib showOnOverview). */
export function SatelliteOverviewCards({ nodes, manifests, now }: {
  nodes: SatelliteNode[];
  manifests: Record<string, Manifest> | null;
  now: number;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const run: Run = async (key, name, params = {}) => {
    setBusy(key);
    const ok = await sendCommand(name, params);
    setBusy(null);
    return ok;
  };
  const list = nodes.filter((n) => showOnOverview(n, now) && manifestFor(n, manifests));
  if (!list.length) return null;
  return (
    <>
      {list.map((n) => (
        <SatelliteCard key={n.device_id} n={n} m={manifestFor(n, manifests)!} now={now} busy={busy} run={run} variant="overview" />
      ))}
    </>
  );
}
