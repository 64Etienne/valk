import { z } from "zod";

/** Contexte étiqueté d'une capture (within-subject). `state` = label de baseline vs test. */
export const captureContextSchema = z.object({
  state: z.enum(["sober", "test", "fatigue"]),
  drinks: z.number().min(0).optional(),
  hoursAwake: z.number().min(0).optional(),
  /** % BAC éthylotest — label de corpus optionnel (niveau 3 seulement, jamais estimé par l'app). */
  bacBreathalyzer: z.number().min(0).optional(),
  notes: z.string().max(500).optional(),
  /** Heure locale 0-23 (fenêtre circadienne, confondeur fatigue), dérivée côté device. */
  localHour: z.number().min(0).max(23).optional(),
});
export type CaptureContext = z.infer<typeof captureContextSchema>;
