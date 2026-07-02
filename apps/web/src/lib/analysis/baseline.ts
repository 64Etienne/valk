import type { PursuitMetrics } from "./metrics";
import type { CaptureContext } from "@valk/shared";

const KEYS = ["gain", "lagMs", "rmse", "saccadesPerSec", "rPeak"] as const;
type Key = (typeof KEYS)[number];
export const MIN_BASELINE = 3;

export interface BaselineStats {
  ready: boolean;
  n: number;
  metrics: Record<Key, { mean: number; sd: number | null; n: number }>;
}
export interface BaselineRow {
  context: CaptureContext | null;
  metrics?: PursuitMetrics | null;
  syncVerified: boolean;
}

function agg(vals: number[]): { mean: number; sd: number | null; n: number } {
  const n = vals.length;
  if (n === 0) return { mean: 0, sd: null, n: 0 };
  const mean = vals.reduce((p, c) => p + c, 0) / n;
  if (n < 2) return { mean, sd: null, n };
  const v = vals.reduce((p, c) => p + (c - mean) ** 2, 0) / (n - 1);
  return { mean, sd: Math.sqrt(v), n };
}

/** Baseline sobre personnelle : stats par métrique sur les captures `state==='sober'` vérifiées avec métriques. */
export function computeBaseline(rows: BaselineRow[]): BaselineStats {
  const sober = rows.filter((r) => r.context?.state === "sober" && r.syncVerified && r.metrics);
  const metrics = {} as BaselineStats["metrics"];
  for (const k of KEYS) {
    const vals = sober
      .map((r) => (r.metrics as PursuitMetrics)[k])
      .filter((x): x is number => typeof x === "number" && Number.isFinite(x));
    metrics[k] = agg(vals);
  }
  return { ready: sober.length >= MIN_BASELINE, n: sober.length, metrics };
}
