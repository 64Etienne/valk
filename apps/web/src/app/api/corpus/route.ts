import { getStore } from "@/lib/observability/db";
import { checkDebugKey, unauthorized, NO_LEAK_HEADERS } from "@/lib/observability/auth";

export const runtime = "nodejs";

interface Row {
  id: string;
  createdAt: number;
  state: string | null;
  drinks: number | null;
  hoursAwake: number | null;
  bacBreathalyzer: number | null;
  localHour: number | null;
  syncStatus: string;
  gain: number | null;
  lagMs: number | null;
  rmse: number | null;
  saccadesPerSec: number | null;
  rPeak: number | null;
  calibrationR2: number | null;
}

/** Corpus aplati (contexte + métriques) pour analyse. Gaté. `?format=csv` pour l'export. */
export async function GET(request: Request) {
  if (!checkDebugKey(request)) return unauthorized();
  const rows: Row[] = getStore()
    .listCaptures()
    .map((c) => {
      const m = c.analysis?.metrics;
      return {
        id: c.id,
        createdAt: c.createdAt,
        state: c.context?.state ?? null,
        drinks: c.context?.drinks ?? null,
        hoursAwake: c.context?.hoursAwake ?? null,
        bacBreathalyzer: c.context?.bacBreathalyzer ?? null,
        localHour: c.context?.localHour ?? null,
        syncStatus: c.timeMap?.status ?? "none",
        gain: m?.gain ?? null,
        lagMs: m?.lagMs ?? null,
        rmse: m?.rmse ?? null,
        saccadesPerSec: m?.saccadesPerSec ?? null,
        rPeak: m?.rPeak ?? null,
        calibrationR2: c.calibration?.r2 ?? null,
      };
    });

  const format = new URL(request.url).searchParams.get("format");
  if (format === "csv") {
    const cols = Object.keys(rows[0] ?? { id: "" }) as (keyof Row)[];
    const head = cols.join(",");
    const body = rows.map((r) => cols.map((k) => (r[k] ?? "")).join(",")).join("\n");
    return new Response(`${head}\n${body}\n`, {
      headers: { ...NO_LEAK_HEADERS, "content-type": "text/csv; charset=utf-8" },
    });
  }
  return Response.json({ rows }, { headers: NO_LEAK_HEADERS });
}
