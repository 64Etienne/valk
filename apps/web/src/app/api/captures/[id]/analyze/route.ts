import { getStore } from "@/lib/observability/db";
import { enqueue } from "@/lib/analysis/queue";
import { checkDebugKey, unauthorized } from "@/lib/observability/auth";

export const runtime = "nodejs";

/** (Re)met l'analyse d'une séance en file ; l'avancement se lit sur GET /api/captures/:id. */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  if (!checkDebugKey(request)) return unauthorized();
  const { id } = await params;
  if (!getStore().getCapture(id)) return Response.json({ ok: false, error: "séance inconnue" }, { status: 404 });
  enqueue(id);
  return Response.json({ ok: true, job: getStore().getCapture(id)?.job }, { status: 202 });
}
