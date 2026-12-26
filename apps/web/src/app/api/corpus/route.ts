import { getStore } from "@/lib/observability/db";
import { toView } from "@/lib/analysis/view";
import { checkDebugKey, unauthorized, NO_LEAK_HEADERS } from "@/lib/observability/auth";

export const runtime = "nodejs";

const FEATURES = [
  "gainFast", "gainSlow", "phaseFast", "catchupRate", "catchupAmp", "smoothFraction", "saccLatency", "saccGain",
  "holdDrift", "holdBeats", "fixationSd", "blinkMs", "perclos",
] as const;

/** Échappe une cellule CSV (guillemets, et formules : un « = » en tête est neutralisé). */
function cell(v: unknown): string {
  if (v == null) return "";
  const s = String(v);
  const safe = typeof v === "string" && /^[=+\-@]/.test(s) ? `'${s}` : s;
  return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

/** Toutes les séances à plat (contexte + mesures), pour une analyse à part. `?format=csv` pour l'export. */
export async function GET(request: Request) {
  if (!checkDebugKey(request)) return unauthorized();
  const all = getStore().listCaptures();
  const rows = all.map((c) => {
    const v = toView(c, all);
    return {
      id: c.id,
      createdAt: new Date(c.createdAt).toISOString(),
      state: c.context?.state ?? null,
      drinks: c.context?.drinks ?? null,
      hoursAwake: c.context?.hoursAwake ?? null,
      bacBreathalyzer: c.context?.bacBreathalyzer ?? null,
      localHour: c.context?.localHour ?? null,
      quality: c.report?.quality.status ?? null,
      protocol: c.report?.protocolVersion ?? null,
      noiseDeg: c.report?.noiseDeg ?? null,
      distanceMm: c.report?.distanceMm ?? null,
      syncUncertaintyMs: c.report?.sync.uncertaintyMs ?? null,
      ...Object.fromEntries(FEATURES.map((k) => [k, c.report?.features[k] ?? null])),
      score: v.deviation?.score ?? null,
      p: v.deviation?.p ?? null,
      level: v.deviation?.level ?? null,
    } as Record<string, unknown>;
  });
  if (new URL(request.url).searchParams.get("format") === "csv") {
    const cols = Object.keys(rows[0] ?? { id: "" });
    const body = [cols.join(","), ...rows.map((r) => cols.map((k) => cell(r[k])).join(","))].join("\n");
    return new Response(`${body}\n`, { headers: { ...NO_LEAK_HEADERS, "content-type": "text/csv; charset=utf-8" } });
  }
  return Response.json({ rows }, { headers: NO_LEAK_HEADERS });
}
