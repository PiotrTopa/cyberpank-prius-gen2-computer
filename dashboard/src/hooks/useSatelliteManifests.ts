import { useEffect, useState } from 'react';
import { API_URL } from '../lib/api';
import type { Manifests } from '../lib/satelliteManifest';

// One fetch per page load, shared by every card (manifests only change when
// the backend is redeployed). Retries every 30 s until the first success.
let cache: Manifests | null = null;
let inflight: Promise<Manifests | null> | null = null;

async function load(): Promise<Manifests | null> {
  if (cache) return cache;
  inflight ??= fetch(`${API_URL}/satellites/manifests`)
    .then(async (res) => {
      if (!res.ok) return null;
      const body = await res.json();
      cache = (body?.manifests ?? {}) as Manifests;
      return cache;
    })
    .catch(() => null)
    .finally(() => { inflight = null; });
  return inflight;
}

/** GET /satellites/manifests: every vendored satellite UI manifest by id. */
export function useSatelliteManifests(): Manifests | null {
  const [data, setData] = useState<Manifests | null>(cache);
  useEffect(() => {
    if (data) return;
    let alive = true;
    const attempt = async () => {
      const m = await load();
      if (alive && m) setData(m);
      return m;
    };
    void attempt();
    const t = setInterval(async () => { if (await attempt()) clearInterval(t); }, 30_000);
    return () => { alive = false; clearInterval(t); };
  }, [data]);
  return data;
}
