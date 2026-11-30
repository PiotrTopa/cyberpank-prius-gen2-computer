import { useEffect, useState } from 'react';
import { API_URL } from '../lib/api';

export type SatRange = '1h' | '6h' | '24h' | '7d';
export interface SatPoint { t: number; avg: number; min: number; max: number }
export type SatSeries = Record<string, SatPoint[]>;

/** Tier per range: the satellite rows are sparse (>= 10 s), so short ranges
 *  read the raw tier and the day ranges the 1-minute rollups. */
const RES: Record<SatRange, string> = { '1h': 'raw', '6h': '1m', '24h': '1m', '7d': '1h' };

/** GET /satellites/<id>/history for some metrics, refreshed every 60 s while
 *  mounted and the page is visible (the backend samples every >= 10 s). */
export function useSatelliteHistory(satId: number, metrics: string[], range: SatRange, enabled = true): SatSeries | null {
  const [data, setData] = useState<{ key: string; series: SatSeries } | null>(null);
  const key = `${satId}|${metrics.join(',')}|${range}`;
  useEffect(() => {
    if (!enabled || metrics.length === 0) return;
    let alive = true;
    const loadOnce = async () => {
      if (document.hidden) return;
      try {
        const q = new URLSearchParams({ metric: metrics.join(','), range, res: RES[range] });
        const res = await fetch(`${API_URL}/satellites/${satId}/history?${q}`);
        if (res.ok && alive) setData({ key, series: (await res.json()).series ?? {} });
      } catch {
        // offline: keep the last series
      }
    };
    void loadOnce();
    const t = setInterval(loadOnce, 60_000);
    const onVis = () => { if (!document.hidden) void loadOnce(); };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      alive = false;
      clearInterval(t);
      document.removeEventListener('visibilitychange', onVis);
    };
    // `key` covers satId, metrics and range
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);
  return data?.key === key ? data.series : null;
}
