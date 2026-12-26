import { getStore } from "@/lib/observability/db";
import { toView } from "@/lib/analysis/view";
import { checkDebugKey, unauthorized, NO_LEAK_HEADERS } from "@/lib/observability/auth";

export const runtime = "nodejs";

/** Une séance : avancement de l'analyse, qualité, comparaison à la référence. `?detail=1` ajoute le rapport complet. */
export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  if (!checkDebugKey(request)) return unauthorized();
  const { id } = await params;
  const store = getStore();
  const all = store.listCaptures();
  const cap = all.find((c) => c.id === id);
  if (!cap) return Response.json({ ok: false, error: "séance inconnue" }, { status: 404 });
  const detail = new URL(request.url).searchParams.get("detail") === "1";
  return Response.json(
    { ...toView(cap, all), ...(detail ? { report: cap.report, series: store.getSeries(id) } : {}) },
    { headers: NO_LEAK_HEADERS },
  );
}
