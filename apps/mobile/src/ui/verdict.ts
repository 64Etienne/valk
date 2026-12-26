import type { CaptureView, DeviationItem } from "../server/api";
import { C } from "./theme";

export interface Verdict {
  title: string;
  detail: string;
  color: string;
}

/** Traduit l'état d'une séance en une phrase courte. Ne parle jamais d'alcoolémie. */
export function verdict(c: CaptureView): Verdict {
  if (c.job.status === "failed") return { title: "Analyse échouée", detail: c.job.error ?? "Erreur du serveur.", color: C.bad };
  if (c.job.status !== "done") {
    return { title: "Analyse en cours", detail: `${Math.round(c.job.progress * 100)} %`, color: C.brandText };
  }
  if (c.quality && !c.quality.usable) {
    return { title: "Séance à refaire", detail: c.quality.issues[0]?.message ?? "Mesure inexploitable.", color: C.warn };
  }
  if (c.context?.state === "sober" && !c.reference) {
    return { title: "Ancienne prise, hors référence", detail: "Mesurée avec l'ancien protocole, non comparable au nouveau.", color: C.brandText };
  }
  if (c.context?.state === "sober") {
    return { title: "Ajoutée à ta référence", detail: "Cette séance sobre sert à définir ton état normal.", color: C.ok };
  }
  const d = c.deviation;
  if (!d || !d.ready) {
    return {
      title: "Mesurée, pas encore comparable",
      detail: `Il faut ${c.baseline.needed} séances sobres, tu en as ${c.baseline.n}.`,
      color: C.brandText,
    };
  }
  if (d.level === "net") {
    const why =
      d.profile === "alcool"
        ? "Le profil ressemble à celui de l'alcool : les rattrapages des yeux sont plus grands."
        : d.profile === "fatigue"
          ? "Le profil ressemble à celui de la fatigue : le suivi ralentit sans rattrapages plus grands."
          : "La cause n'est pas identifiable (alcool, fatigue, médicament…).";
    return { title: "Écart net avec ton état normal", detail: why, color: C.bad };
  }
  if (d.level === "leger") {
    return { title: "Léger écart avec ton état normal", detail: "À la limite de tes variations habituelles.", color: C.warn };
  }
  return { title: "Dans ta normale", detail: "Aucun écart mesurable. Un petit effet peut passer inaperçu.", color: C.ok };
}

/** « 198 ms » mais « 2,60° » : le degré se colle au nombre. */
const spaced = (unit: string) => (unit && !unit.startsWith("°") ? ` ${unit}` : unit);

export function formatValue(i: DeviationItem): string {
  if (i.value == null) return "—";
  const v = i.unit === "ms" ? i.value.toFixed(0) : i.value.toFixed(2);
  return `${v.replace(".", ",")}${spaced(i.unit)}`;
}
export function formatChange(i: DeviationItem): string | null {
  if (i.change == null) return null;
  const s = i.change >= 0 ? "+" : "−";
  const a = Math.abs(i.change);
  return i.relative ? `${s}${(100 * a).toFixed(0)} %` : `${s}${a.toFixed(2).replace(".", ",")}${spaced(i.unit)}`;
}
