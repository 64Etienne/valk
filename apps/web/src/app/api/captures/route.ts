import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { anySidecarSchema, captureContextSchema } from "@valk/shared";
import { getStore } from "@/lib/observability/db";
import { enqueue } from "@/lib/analysis/queue";
import { toView } from "@/lib/analysis/view";
import { MIN_BASELINE } from "@/lib/analysis/deviation";
import { checkDebugKey, unauthorized, NO_LEAK_HEADERS } from "@/lib/observability/auth";

export const runtime = "nodejs";

// Lu au runtime (pas en const d'import) pour rester surchargeable en test.
const mediaRoot = (): string => process.env.VALK_MEDIA_DIR || "data/media";

const MAX_CLIP_BYTES = 300 * 1024 * 1024;

/** id = nom de dossier → sanitize du sessionId (anti path-traversal : pas de `/`, `..`). */
function newCaptureId(sessionId: string): string {
  const safe = sessionId.replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 48) || "anon";
  return `${safe}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

/**
 * Ingestion d'une capture : multipart { clip (.mov), sidecar (JSON), sessionId, context }.
 * Stocke le clip et sa fiche, puis met l'analyse en file : la réponse n'attend pas l'analyse.
 */
export async function POST(request: Request) {
  if (!checkDebugKey(request)) return unauthorized();
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return Response.json({ ok: false, error: "form invalide" }, { status: 400 });
  }
  const clip = form.get("clip");
  const sidecarStr = form.get("sidecar");
  const sessionId = (form.get("sessionId") as string) || "anon";
  if (!(clip instanceof File) || typeof sidecarStr !== "string") {
    return Response.json({ ok: false, error: "clip + sidecar requis" }, { status: 400 });
  }
  if (clip.size > MAX_CLIP_BYTES) {
    return Response.json({ ok: false, error: "clip trop volumineux" }, { status: 413 });
  }
  let sidecar;
  try {
    sidecar = anySidecarSchema.parse(JSON.parse(sidecarStr));
  } catch {
    return Response.json({ ok: false, error: "sidecar invalide" }, { status: 400 });
  }
  // Contexte étiqueté (optionnel) — best-effort, jamais bloquant.
  let context = null;
  const contextStr = form.get("context");
  if (typeof contextStr === "string") {
    try {
      const parsed = captureContextSchema.safeParse(JSON.parse(contextStr));
      if (parsed.success) context = parsed.data;
    } catch {
      /* JSON invalide → contexte ignoré */
    }
  }

  // Réponse perdue en route (gros envoi, réseau mobile) : l'app renvoie la même séance. On rend la
  // première, sinon elle compterait deux fois dans la référence.
  const same = getStore().findCapture(sessionId, clip.size);
  if (same) return Response.json({ ok: true, captureId: same, duplicate: true });

  const id = newCaptureId(sessionId.slice(0, 48));
  const dir = join(mediaRoot(), id);
  mkdirSync(dir, { recursive: true });
  const clipPath = join(dir, "clip.mov");
  const buf = Buffer.from(await clip.arrayBuffer());
  writeFileSync(clipPath, buf);
  writeFileSync(join(dir, "sidecar.json"), sidecarStr);

  getStore().insertCapture({ id, sessionId, createdAt: Date.now(), clipPath, size: buf.length, sidecar, context });
  enqueue(id);
  return Response.json({ ok: true, captureId: id });
}

/** Liste des séances, prête à afficher (verdict et référence compris). */
export async function GET(request: Request) {
  if (!checkDebugKey(request)) return unauthorized();
  const all = getStore().listCaptures();
  const captures = all.slice(0, 100).map((c) => toView(c, all));
  const baseline = captures[0]?.baseline ?? { n: 0, needed: MIN_BASELINE };
  return Response.json({ captures, baseline }, { headers: NO_LEAK_HEADERS });
}
