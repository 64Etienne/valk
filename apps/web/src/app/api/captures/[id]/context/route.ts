import { captureContextSchema } from "@valk/shared";
import { getStore } from "@/lib/observability/db";
import { checkDebugKey, unauthorized } from "@/lib/observability/auth";

export const runtime = "nodejs";

/** Édite le contexte d'une capture (state/verres/heures/BAC/notes). Gaté. */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  if (!checkDebugKey(request)) return unauthorized();
  const { id } = await params;
  if (!getStore().getCapture(id)) return Response.json({ ok: false, error: "not found" }, { status: 404 });
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ ok: false, error: "json invalide" }, { status: 400 });
  }
  const parsed = captureContextSchema.safeParse(body);
  if (!parsed.success) return Response.json({ ok: false, error: "contexte invalide" }, { status: 400 });
  getStore().setCaptureContext(id, parsed.data);
  return Response.json({ ok: true });
}
