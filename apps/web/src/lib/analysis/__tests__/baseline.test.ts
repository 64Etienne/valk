import { describe, it, expect } from "vitest";
import { computeBaseline, type BaselineRow } from "../baseline";
import type { PursuitMetrics } from "../metrics";

function m(gain: number, extra: Partial<PursuitMetrics> = {}): PursuitMetrics {
  return {
    gain,
    lagMs: 60,
    rPeak: 0.95,
    rmse: 0.05,
    saccades: 1,
    saccadesPerSec: 0.2,
    calibrationId: "c",
    calibrationR2: 0.95,
    calibrationAgeMs: 1000,
    status: "ok",
    ...extra,
  };
}
const sober = (gain: number): BaselineRow => ({ context: { state: "sober" }, metrics: m(gain), syncVerified: true });

describe("computeBaseline", () => {
  it("agrège les captures sobres (mean/sd) et est ready à n>=3", () => {
    const b = computeBaseline([sober(0.9), sober(0.8), sober(0.85), sober(0.95)]);
    expect(b.ready).toBe(true);
    expect(b.n).toBe(4);
    expect(b.metrics.gain.mean).toBeCloseTo(0.875, 3);
    expect(b.metrics.gain.sd).not.toBeNull();
  });

  it("n<3 -> pas ready ; sd null si n<2", () => {
    const b = computeBaseline([sober(0.9), sober(0.8)]);
    expect(b.ready).toBe(false);
    const one = computeBaseline([sober(0.9)]);
    expect(one.metrics.gain.sd).toBeNull();
  });

  it("exclut non-sobre, non-verified, et métriques absentes", () => {
    const rows: BaselineRow[] = [
      sober(0.9),
      sober(0.8),
      sober(0.85),
      { context: { state: "test" }, metrics: m(0.5), syncVerified: true }, // exclu (test)
      { context: { state: "sober" }, metrics: m(0.5), syncVerified: false }, // exclu (non verified)
      { context: { state: "sober" }, metrics: m(0.5, { gain: null }), syncVerified: true }, // gain exclu de l'agrégat
    ];
    const b = computeBaseline(rows);
    expect(b.n).toBe(4); // 3 sobres + celle au gain null (comptée mais gain absent)
    expect(b.metrics.gain.n).toBe(3); // gain null exclu de son agrégat
    expect(b.metrics.gain.mean).toBeCloseTo(0.85, 3);
  });
});
