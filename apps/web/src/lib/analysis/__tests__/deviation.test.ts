import { describe, it, expect } from "vitest";
import { computeDeviation } from "../deviation";
import type { BaselineStats } from "../baseline";
import type { PursuitMetrics } from "../metrics";

// baseline sobre : gain μ=0.9 σ=0.05, saccadesPerSec μ=0.2 σ=0.1, lagMs μ=60 σ=20, rmse μ=0.05 σ=0.02
function baseline(ready = true): BaselineStats {
  return {
    ready,
    n: ready ? 4 : 1,
    metrics: {
      gain: { mean: 0.9, sd: 0.05, n: 4 },
      lagMs: { mean: 60, sd: 20, n: 4 },
      rmse: { mean: 0.05, sd: 0.02, n: 4 },
      saccadesPerSec: { mean: 0.2, sd: 0.1, n: 4 },
      rPeak: { mean: 0.95, sd: 0.02, n: 4 },
    },
  };
}
function metrics(o: Partial<PursuitMetrics> = {}): PursuitMetrics {
  return {
    gain: 0.9, lagMs: 60, rPeak: 0.95, rmse: 0.05, saccades: 1, saccadesPerSec: 0.2,
    calibrationId: "c", calibrationR2: 0.95, calibrationAgeMs: 1000, status: "ok", ...o,
  };
}
/** Décalage cohérent de k σ dans le sens alcool sur les 4 métriques. */
function shifted(k: number): PursuitMetrics {
  return metrics({ gain: 0.9 - k * 0.05, saccadesPerSec: 0.2 + k * 0.1, lagMs: 60 + k * 20, rmse: 0.05 + k * 0.02 });
}

describe("computeDeviation", () => {
  it("décalage cohérent 3σ sens alcool -> marquée, score>0, gain z<0, bacEstimate null", () => {
    const d = computeDeviation(shifted(3), baseline(), null);
    expect(d.alcoholScore).toBeCloseTo(3, 1);
    expect(d.band).toBe("marquée");
    expect(d.confidence).toBe("moderate");
    expect(d.bacEstimate).toBeNull();
    expect(d.perMetric.find((p) => p.key === "gain")!.z).toBeLessThan(0);
  });

  it("métriques au normal -> band aucune", () => {
    expect(computeDeviation(metrics(), baseline(), null).band).toBe("aucune");
  });

  it("bandes : ~1.2σ cohérent -> légère ; ~2.5σ -> marquée", () => {
    expect(computeDeviation(shifted(1.2), baseline(), null).band).toBe("légère");
    expect(computeDeviation(shifted(2.5), baseline(), null).band).toBe("marquée");
  });

  it("décalage incohérent (gain↓ mais saccades↓) -> se compense -> pas marquée", () => {
    const d = computeDeviation(metrics({ gain: 0.75, saccadesPerSec: 0.0 }), baseline(), null);
    expect(Math.abs(d.alcoholScore)).toBeLessThan(2);
  });

  it("baseline non prête -> confidence low", () => {
    expect(computeDeviation(shifted(3), baseline(false), null).confidence).toBe("low");
  });

  it("fenêtre circadienne / éveil long -> caveat fatigue", () => {
    const d = computeDeviation(metrics(), baseline(), { state: "test", hoursAwake: 18 });
    expect(d.caveats.some((c) => /fatigue/i.test(c))).toBe(true);
  });

  it("métrique sans sd exclue du score", () => {
    const b = baseline();
    b.metrics.gain.sd = null;
    const d = computeDeviation(shifted(3), b, null);
    expect(d.perMetric.some((p) => p.key === "gain")).toBe(false);
  });
});
