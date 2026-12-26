import type { CaptureView } from "./view";

export type Tone = "ok" | "warn" | "bad" | "info";
export interface VerdictText {
  title: string;
  detail: string;
  tone: Tone;
}

/** Une séance en une phrase (même logique que l'app : apps/mobile/src/ui/verdict.ts). Jamais d'alcoolémie. */
export function verdictText(c: CaptureView): VerdictText {
  if (c.job.status === "failed") return { title: "Analyse échouée", detail: c.job.error ?? "Erreur du serveur.", tone: "bad" };
  if (c.job.status === "none") return { title: "Pas encore analysée", detail: "Lance l'analyse avec le bouton ci-dessous.", tone: "info" };
  if (c.job.status !== "done") {
    return {
      title: "Analyse en cours",
      detail: c.job.status === "queued" ? "En file d'attente." : `${Math.round(100 * c.job.progress)} %`,
      tone: "info",
    };
  }
  if (c.quality && !c.quality.usable) return { title: "Séance à refaire", detail: c.quality.issues[0]?.message ?? "", tone: "warn" };
  if (c.context?.state === "sober" && !c.reference) {
    return { title: "Ancienne prise, hors référence", detail: "Mesurée, mais avec l'ancien protocole : non comparable au nouveau.", tone: "info" };
  }
  if (c.context?.state === "sober") {
    return { title: "Ajoutée à la référence", detail: "Séance sobre : elle définit ton état normal.", tone: "ok" };
  }
  const d = c.deviation;
  if (!d?.ready) return { title: "Mesurée, pas encore comparable", detail: d?.reason ?? "Référence absente.", tone: "info" };
  if (d.level === "net") {
    return {
      title: "Écart net avec ton état normal",
      detail:
        d.profile === "alcool"
          ? "Profil proche de celui de l'alcool : rattrapages plus grands."
          : d.profile === "fatigue"
            ? "Profil proche de celui de la fatigue : suivi ralenti sans rattrapages plus grands."
            : "Cause non identifiable (alcool, fatigue, médicament…).",
      tone: "bad",
    };
  }
  if (d.level === "leger") return { title: "Léger écart avec ton état normal", detail: "À la limite de tes variations habituelles.", tone: "warn" };
  return { title: "Dans ta normale", detail: "Aucun écart mesurable. Un petit effet peut passer inaperçu.", tone: "ok" };
}
