import AsyncStorage from "@react-native-async-storage/async-storage";
import { File, UploadType } from "expo-file-system";
import type { CaptureContext, SidecarV2 } from "@valk/shared";
import { logger } from "../observability/logger";
import { getServer, type ServerSettings } from "./settings";

export interface QualityIssue {
  code: string;
  level: "bloquant" | "attention";
  message: string;
  fix: string;
}
export interface DeviationItem {
  key: string;
  label: string;
  unit: string;
  value: number | null;
  n: number;
  mean?: number;
  sd?: number;
  z: number | null;
  change?: number;
  relative?: boolean;
}
export interface Deviation {
  ready: boolean;
  reason?: string;
  items: DeviationItem[];
  score: number | null;
  p: number | null;
  level: "normal" | "leger" | "net" | null;
  profile?: "alcool" | "fatigue" | "indetermine" | null;
}
export interface CaptureView {
  id: string;
  createdAt: number;
  context: CaptureContext | null;
  job: { status: "queued" | "running" | "done" | "failed" | "none"; progress: number; error?: string | null };
  quality: { status: "bonne" | "moyenne" | "inexploitable"; usable: boolean; issues: QualityIssue[] } | null;
  deviation: Deviation | null;
  baseline: { n: number; needed: number };
  reference: boolean;
  notes: string[];
}

const headers = (s: ServerSettings): Record<string, string> => ({
  "ngrok-skip-browser-warning": "true",
  ...(s.key ? { "x-valk-debug-key": s.key } : {}),
});

async function getJson<T>(path: string): Promise<T> {
  const s = await getServer();
  if (!s) throw new Error("serveur non configuré");
  const res = await fetch(`${s.url}${path}`, { headers: headers(s) });
  if (res.status === 401) throw new Error("clé refusée par le serveur");
  if (!res.ok) throw new Error(`le serveur répond ${res.status}`);
  return (await res.json()) as T;
}

export const fetchCapture = (id: string) => getJson<CaptureView>(`/api/captures/${encodeURIComponent(id)}`);
export const fetchCaptures = () =>
  getJson<{ captures: CaptureView[]; baseline: { n: number; needed: number } }>("/api/captures?vue=mobile");

export interface PendingCapture {
  uri: string;
  sidecar: SidecarV2;
  context: CaptureContext;
  createdAt: number;
}
const PENDING = "valk.pending";

export async function listPending(): Promise<PendingCapture[]> {
  try {
    const all = JSON.parse((await AsyncStorage.getItem(PENDING)) ?? "[]") as PendingCapture[];
    return all.filter((p) => new File(p.uri).exists);
  } catch {
    return [];
  }
}
async function savePending(list: PendingCapture[]): Promise<void> {
  await AsyncStorage.setItem(PENDING, JSON.stringify(list));
}
/** Met le clip en attente AVANT l'envoi : rien n'est perdu si le réseau coupe ou si l'app se ferme. */
export async function addPending(p: PendingCapture): Promise<void> {
  await savePending([...(await listPending()).filter((x) => x.uri !== p.uri), p]);
}
export async function dropPending(uri: string): Promise<void> {
  await savePending((await listPending()).filter((x) => x.uri !== uri));
  try {
    const f = new File(uri);
    if (f.exists) f.delete();
  } catch {
    /* déjà supprimé */
  }
}

/** Envoie le clip et sa fiche ; supprime la copie du téléphone une fois le serveur servi. */
export async function uploadCapture(p: PendingCapture, onProgress: (ratio: number) => void): Promise<string> {
  const s = await getServer();
  if (!s) throw new Error("serveur non configuré");
  const task = new File(p.uri).createUploadTask(`${s.url}/api/captures`, {
    httpMethod: "POST",
    uploadType: UploadType.MULTIPART,
    fieldName: "clip",
    mimeType: "video/quicktime",
    headers: headers(s),
    parameters: {
      sidecar: JSON.stringify(p.sidecar),
      sessionId: p.sidecar.sessionId,
      context: JSON.stringify(p.context),
    },
    onProgress: ({ bytesSent, totalBytes }) => onProgress(totalBytes > 0 ? bytesSent / totalBytes : 0),
  });
  const res = await task.uploadAsync();
  if (!res) throw new Error("envoi interrompu");
  if (res.status === 401) throw new Error("clé refusée par le serveur");
  let body: { ok?: boolean; captureId?: string; error?: string } = {};
  try {
    body = JSON.parse(res.body) as typeof body;
  } catch {
    /* réponse non JSON : traitée comme un échec ci-dessous */
  }
  if (res.status >= 300 || !body.ok || !body.captureId) throw new Error(body.error ?? `le serveur répond ${res.status}`);
  logger.info("capture", "upload.done", { captureId: body.captureId });
  await dropPending(p.uri);
  return body.captureId;
}
