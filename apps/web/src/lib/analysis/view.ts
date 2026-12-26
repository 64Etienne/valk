import type { CaptureContext } from "@valk/shared";
import type { CaptureSummary } from "@/lib/observability/db";
import { compare, FEATURES, MIN_BASELINE, type Deviation } from "./deviation";
import type { AnalysisReport, JobState } from "./report";

export interface CaptureView {
  id: string;
  createdAt: number;
  context: CaptureContext | null;
  job: JobState;
  quality: AnalysisReport["quality"] | null;
  deviation: Deviation | null;
  baseline: { n: number; needed: number };
  /** Cette séance fait partie de la référence sobre. */
  reference: boolean;
  notes: string[];
}

/** Une séance sert de référence si elle est sobre, exploitable, et mesurée avec le protocole actuel. */
export function isBaseline(c: CaptureSummary): boolean {
  if (c.context?.state !== "sober" || !c.report?.quality.usable) return false;
  return FEATURES.filter((f) => c.report!.features[f.key] != null).length >= 2;
}

const circular = (a: number, b: number) => {
  const d = Math.abs(a - b) % 24;
  return Math.min(d, 24 - d);
};

/** Écart horaire (h) à l'heure la plus proche des séances de référence : le suivi varie dans la journée. */
function hourGap(c: CaptureSummary, ref: CaptureSummary[]): number | null {
  const h = c.context?.localHour;
  const hs = ref.map((r) => r.context?.localHour).filter((v): v is number => v != null);
  return h == null || !hs.length ? null : Math.min(...hs.map((x) => circular(h, x)));
}

export function toView(c: CaptureSummary, all: CaptureSummary[]): CaptureView {
  const refs = all.filter(isBaseline);
  const others = refs.filter((r) => r.id !== c.id);
  const usable = !!c.report?.quality.usable;
  const deviation = c.report && usable ? compare(others.map((r) => r.report!.features), c.report.features) : null;
  const notes: string[] = [];
  const gap = hourGap(c, others);
  if (deviation?.ready && gap != null && gap >= 5) {
    notes.push(`Test fait à une heure inhabituelle (${gap} h d'écart avec tes séances sobres) : l'heure seule peut modifier le suivi.`);
  }
  return {
    id: c.id, createdAt: c.createdAt, context: c.context, job: c.job, quality: c.report?.quality ?? null, deviation,
    baseline: { n: refs.length, needed: MIN_BASELINE }, reference: refs.some((r) => r.id === c.id), notes,
  };
}
