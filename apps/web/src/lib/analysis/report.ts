/** Rapport produit par `tools/vision/valk` (Python). Le serveur le stocke et l'affiche, sans recalcul. */

export interface QualityIssue {
  code: string;
  level: "bloquant" | "attention";
  message: string;
  fix: string;
}
export interface EyeCalibration {
  source: "capture" | "externe" | "physique";
  a: number | null;
  k: number | null;
  r2: number | null;
  rmsDeg: number | null;
  scaleVsPhysics: number | null;
}
export interface PursuitReport {
  label: string;
  freqHz: number;
  peakSpeed: number | null;
  gain: number | null;
  gainSe: number | null;
  phaseMs: number | null;
  positionGain: number | null;
  smoothFraction: number | null;
  catchupRate: number | null;
  catchupAmp: number | null;
  rmse: number | null;
  nSaccades: number;
  usedS: number | null;
  gainPerEye: (number | null)[];
  saccades: { t: number; amp: number }[];
}
export interface SaccadeReport {
  n: number;
  nOk: number;
  latencyMs: number | null;
  latencySe: number | null;
  latencySd: number | null;
  gain: number | null;
  anticipations: number;
  missed: number;
}
export interface HoldReport {
  label: string;
  eccentricity: number | null;
  drift: number | null;
  driftSe: number | null;
  beatRate: number | null;
  beatAmp: number | null;
}
export type Features = Partial<Record<string, number | null>>;

export interface Series {
  t: number[];
  gaze: (number | null)[];
  target: (number | null)[];
  phases: { kind: string; label: string; t0: number; t1: number }[];
}
export interface AnalysisReport {
  analysisVersion: number;
  protocolVersion: number;
  ok: boolean;
  reason?: string;
  signal?: "pccr" | "limbe";
  distanceMm?: number | null;
  noiseDeg?: number | null;
  binocularNoiseDeg?: number | null;
  sync: { status: "verified" | "sync_unverified"; channel: string; uncertaintyMs: number | null; score: number | null };
  video: { width: number; height: number; fps: number | null; frames: number; facePct?: number; rotation?: number };
  calibration: (EyeCalibration | null)[];
  pursuit?: PursuitReport[];
  saccades?: SaccadeReport | null;
  hold?: HoldReport[];
  fixationSd?: number | null;
  vigilance?: { blinkRate: number | null; blinkMs: number | null; perclos: number | null; blinks: number };
  quality: { status: "bonne" | "moyenne" | "inexploitable"; usable: boolean; issues: QualityIssue[] };
  features: Features;
  elapsedS?: number;
}

export interface JobState {
  status: "none" | "queued" | "running" | "done" | "failed";
  progress: number;
  error?: string | null;
  updatedAt: number;
}
export const NO_JOB: JobState = { status: "none", progress: 0, error: null, updatedAt: 0 };
