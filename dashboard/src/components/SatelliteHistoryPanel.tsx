// History chart of the full SatelliteCard (lazy: recharts lives in its own chunk).
import { useState } from 'react';
import type { SatelliteNode } from '../types';
import { cx } from '../lib/format';
import { chartDomain, historyLabel, historyMetrics, metricByKey, type Manifest } from '../lib/satelliteManifest';
import { useSatelliteHistory, type SatRange } from '../hooks/useSatelliteHistory';
import { Segmented, type Tone } from './ui';
import { ChartArea } from './Chart';

const TONE_HEX: Record<Tone, string> = {
  amber: '#ffb454', cyan: '#6ee7f2', green: '#47d17c', red: '#ff5c57', violet: '#a78bfa', magenta: '#e879c8', dim: '#64748b',
};
const CHART_TONES: Tone[] = ['amber', 'cyan', 'green', 'violet', 'magenta'];

const fmtTime = (ts: number, range: SatRange) => {
  const d = new Date(ts * 1000);
  return range === '7d'
    ? d.toLocaleDateString([], { month: 'short', day: 'numeric', hour: '2-digit' })
    : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
};

/** Full card: one chart, metric + range pickers. */
export default function SatelliteHistoryPanel({ n, m }: { n: SatelliteNode; m: Manifest }) {
  const metrics = historyMetrics(m);
  const first = m.overview?.charts?.[0] ?? metrics[0]?.key;
  const [key, setKey] = useState<string | undefined>(first);
  const [range, setRange] = useState<SatRange>('6h');
  const metric = metricByKey(m, key);
  const series = useSatelliteHistory(n.device_id, key ? [key] : [], range, !!key);
  if (!metric) return null;
  const pts = series?.[metric.key] ?? [];
  const data = pts.map((p) => ({ time: fmtTime(p.t, range), value: p.avg }));
  const isState = metric.kind !== 'number';
  const idx = metrics.indexOf(metric);
  const color = TONE_HEX[CHART_TONES[(idx < 0 ? 0 : idx) % CHART_TONES.length]];
  const domain = chartDomain(metric, data.map((p) => p.value));
  return (
    <div className="flex flex-col gap-2 border-t border-ink-700 pt-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-slate-500 text-xs uppercase tracking-wider">History</span>
        <div className="w-44">
          <Segmented<SatRange> value={range} options={[['1h', '1h'], ['6h', '6h'], ['24h', '24h'], ['7d', '7d']]}
            onChange={setRange} />
        </div>
      </div>
      <div className="flex flex-wrap gap-1">
        {metrics.map((x) => (
          <button key={x.key} onClick={() => setKey(x.key)}
            className={cx('border px-1.5 py-0.5 text-[0.6rem] uppercase tracking-wider',
              x.key === key ? 'border-hud-cyan/50 text-hud-cyan' : 'border-ink-500 text-slate-500 hover:text-slate-200')}>
            {x.label}
          </button>
        ))}
      </div>
      {data.length < 2
        ? <div className="text-[0.65rem] text-slate-600 h-[120px] flex items-center justify-center">
            {series ? 'no history yet' : 'loading…'}
          </div>
        : <ChartArea id={`sat-${n.device_id}-${metric.key}`} data={data} color={color} height={140}
            domain={domain} step={isState} unit={metric.unit}
            fmt={(v) => historyLabel(metric, v)} />}
    </div>
  );
}

