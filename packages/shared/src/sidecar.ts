import { z } from "zod";

/** Marqueur de synchro in-band (flash plein écran) capté dans la vidéo. */
export const syncMarkerSchema = z.object({
  kind: z.literal("flash"),
  edge: z.enum(["start", "end"]),
  scheduledMs: z.number(),
  durationMs: z.number(),
});
export type SyncMarker = z.infer<typeof syncMarkerSchema>;

/** Stimulus de poursuite horizontale (le serveur reconstruit la position via pursuitX). */
export const pursuitModelSchema = z.object({
  type: z.literal("smooth_pursuit_h"),
  center: z.number(),
  amplitude: z.number(),
  cycles: z.number(),
  startMs: z.number(),
  durationMs: z.number(),
});
export type PursuitModel = z.infer<typeof pursuitModelSchema>;

/** Stimulus de calibration : fixations successives de points à x connus. */
export const fixationModelSchema = z.object({
  type: z.literal("fixation_h"),
  points: z.array(z.object({ x: z.number(), startMs: z.number(), durMs: z.number() })),
});
export type FixationModel = z.infer<typeof fixationModelSchema>;

/** Union discriminée sur `type` : poursuite ou calibration. */
export const stimulusModelSchema = z.discriminatedUnion("type", [pursuitModelSchema, fixationModelSchema]);
export type StimulusModel = z.infer<typeof stimulusModelSchema>;

/** Fiche v1 (clips de juin-juillet 2026, encore analysables) : marqueurs de synchro + modèle de stimulus, sur une horloge monotone unique. */
export const sidecarSchema = z.object({
  schemaVersion: z.number(),
  sessionId: z.string(),
  clock: z.object({
    domain: z.literal("performance.now"),
    t0Monotonic: z.number(),
    t0Wall: z.number(),
  }),
  recording: z.object({
    requestedQuality: z.string(),
    mirror: z.boolean(),
  }),
  syncMarkers: z.array(syncMarkerSchema),
  stimuli: z.array(
    z.object({
      type: z.string(),
      model: stimulusModelSchema,
      samples: z.array(z.object({ tMs: z.number(), x: z.number() })),
    }),
  ),
});
export type Sidecar = z.infer<typeof sidecarSchema>;

export const SIDECAR_SCHEMA_VERSION = 1;

const pointSchema = z.object({ x: z.number(), startMs: z.number(), durMs: z.number().optional() });
const phaseV2Schema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("fixation"), label: z.string(), points: z.array(pointSchema).min(1) }),
  z.object({
    type: z.literal("pursuit"),
    label: z.string(),
    waveform: z.literal("sine"),
    freqHz: z.number().positive(),
    center: z.number(),
    amplitude: z.number(),
    startMs: z.number(),
    durationMs: z.number().positive(),
  }),
  z.object({ type: z.literal("saccade"), label: z.string(), steps: z.array(pointSchema).min(2), endMs: z.number() }),
  z.object({
    type: z.literal("hold"),
    label: z.string(),
    headTurn: z.enum(["left", "right"]),
    turnMs: z.number(),
    points: z.array(pointSchema).min(1),
  }),
]);

/** Fiche v2 : une capture = tout le protocole, horloge unique du fil d'affichage. */
export const sidecarV2Schema = z.object({
  schemaVersion: z.literal(2),
  sessionId: z.string(),
  clock: z.object({ domain: z.string(), t0Monotonic: z.number(), t0Wall: z.number() }),
  recording: z.object({
    requestedQuality: z.string(),
    mirror: z.boolean(),
    orientation: z.enum(["landscape", "portrait"]),
  }),
  device: z.object({
    modelId: z.string().nullable(),
    screenPt: z.array(z.number()).length(2),
    ptPerInch: z.number().positive(),
    known: z.boolean().optional(),
  }),
  stimulus: z.object({ travelMm: z.number().positive(), protocolVersion: z.number(), seed: z.number() }),
  /** Régularité de l'affichage pendant le test (images affichées, plus long trou). */
  frames: z.object({ n: z.number(), maxGapMs: z.number(), late: z.number() }).optional(),
  syncMarkers: z
    .array(
      z.object({
        kind: z.enum(["dark", "flash"]),
        scheduledMs: z.number(),
        durationMs: z.number().positive(),
        polarity: z.union([z.literal(1), z.literal(-1)]),
      }),
    )
    .min(2),
  phases: z.array(phaseV2Schema).min(1),
});
export type SidecarV2 = z.infer<typeof sidecarV2Schema>;
export const SIDECAR_V2 = 2;

/** Toute fiche acceptée par le serveur. */
export const anySidecarSchema = z.union([sidecarV2Schema, sidecarSchema]);
export type AnySidecar = z.infer<typeof anySidecarSchema>;

/**
 * Position horizontale (0..1) du point de poursuite à l'instant `tMs`
 * (même horloge que `model.startMs`). Pur — réutilisé device ET serveur.
 */
export function pursuitX(model: PursuitModel, tMs: number): number {
  const elapsed = tMs - model.startMs;
  const progress = Math.max(0, Math.min(1, elapsed / model.durationMs));
  return model.center + model.amplitude * Math.sin(2 * Math.PI * model.cycles * progress);
}
