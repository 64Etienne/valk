import type { PursuitMetrics } from "./metrics";
import type { BaselineStats } from "./baseline";
import type { CaptureContext } from "@valk/shared";

// Signe tel que `z * sign > 0` == « sens alcool » (dégradation de la poursuite).
// gain ↓, saccades ↑, retard ↑, RMSE ↑ (Roche & King 2010, Tyson 2021 — directions d'effet).
const ALCOHOL_SIGN: Record<string, number> = { gain: -1, saccadesPerSec: 1, lagMs: 1, rmse: 1 };

export interface DeviationReport {
  perMetric: { key: string; z: number; alcoholDirection: number }[];
  alcoholScore: number;
  band: "aucune" | "légère" | "marquée";
  confidence: "low" | "moderate";
  caveats: string[];
  /** Garde-fou d'honnêteté : l'app ne produit JAMAIS un chiffre de BAC. */
  bacEstimate: null;
}

/**
 * Déviation within-subject : compare les métriques au normal sobre (z-scores orientés sens-alcool).
 * Sortie = bandes + confiance plafonnée + confondeurs. Jamais un BAC.
 */
export function computeDeviation(
  metrics: PursuitMetrics,
  baseline: BaselineStats,
  context: CaptureContext | null,
): DeviationReport {
  const perMetric: DeviationReport["perMetric"] = [];
  const oriented: number[] = [];
  const mRec = metrics as unknown as Record<string, number | null>;
  for (const key of Object.keys(ALCOHOL_SIGN)) {
    const b = baseline.metrics[key as keyof BaselineStats["metrics"]];
    const x = mRec[key];
    if (!b || b.sd == null || b.sd <= 0 || typeof x !== "number") continue;
    const z = (x - b.mean) / b.sd;
    const dir = z * ALCOHOL_SIGN[key];
    perMetric.push({ key, z, alcoholDirection: dir });
    oriented.push(dir);
  }
  const alcoholScore = oriented.length ? oriented.reduce((p, c) => p + c, 0) / oriented.length : 0;
  const abs = Math.abs(alcoholScore);
  const band: DeviationReport["band"] = abs < 1 ? "aucune" : abs <= 2 ? "légère" : "marquée";
  const confidence: DeviationReport["confidence"] = baseline.ready && oriented.length >= 2 ? "moderate" : "low";

  const caveats = [
    "Signal de déviation vs ton normal — PAS un diagnostic ni une alcoolémie.",
    "Confondeurs possibles : fatigue, café, médicaments, lumière, qualité de capture.",
  ];
  if (!baseline.ready) caveats.push(`Baseline incomplète (${baseline.n}/3 captures sobres) — fiabilité réduite.`);
  const h = context?.hoursAwake ?? 0;
  const lh = context?.localHour;
  if (h > 16 || (lh != null && (lh >= 22 || lh < 6)))
    caveats.push("Fenêtre de fatigue (éveil long / nuit) : n'attribue pas la déviation à l'alcool sans en tenir compte.");

  return { perMetric, alcoholScore, band, confidence, caveats, bacEstimate: null };
}
