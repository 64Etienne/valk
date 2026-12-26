// @vitest-environment node
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
import { buildTimeline } from "@valk/shared";

const root = mkdtempSync(join(tmpdir(), "valk-cap-"));
process.env.VALK_DB_PATH = join(root, "db.sqlite");
process.env.VALK_MEDIA_DIR = join(root, "media");
process.env.VALK_DEBUG_KEY = "testkey";

import { GET, POST } from "../route";
import { GET as GET_ONE } from "../[id]/route";
import { POST as ANALYZE } from "../[id]/analyze/route";
import { GET as CORPUS } from "../../corpus/route";
import { idle, setRunner, resumeJobs, type Runner } from "@/lib/analysis/queue";
import { getStore } from "@/lib/observability/db";

const H = { "x-valk-debug-key": "testkey" };
const url = (p: string) => `http://localhost/api/${p}`;

function sidecar(id = "s1") {
  const tl = buildTimeline(1);
  return {
    schemaVersion: 2, sessionId: id, clock: { domain: "ui-frame", t0Monotonic: 0, t0Wall: 1 },
    recording: { requestedQuality: "1080p", mirror: false, orientation: "landscape" },
    device: { modelId: "iPhone15,2", screenPt: [852, 393], ptPerInch: 153.33 },
    stimulus: { travelMm: 112, protocolVersion: 2, seed: 1 }, syncMarkers: tl.markers, phases: tl.phases,
  };
}

/** Faux analyseur : écrit un rapport comme le fait l'outil Python. */
let next: { features: Record<string, number>; usable?: boolean } | Error = { features: {} };
const fake: Runner = async ({ clipPath }, ev) => {
  ev.onProgress(0.5);
  await new Promise((r) => setTimeout(r, 5));
  if (next instanceof Error) throw next;
  const usable = next.usable ?? true;
  writeFileSync(
    join(dirname(clipPath), "report.json"),
    JSON.stringify({
      analysisVersion: 3, protocolVersion: 2, ok: true, calibration: [null, null], sync: { status: "verified", uncertaintyMs: 4 },
      quality: { status: usable ? "bonne" : "inexploitable", usable, issues: usable ? [] : [{ code: "reflet", level: "bloquant", message: "m", fix: "f" }] },
      features: usable ? next.features : {}, video: {}, series: { t: [0, 33], gaze: [1, null], target: [1, 1], phases: [] },
    }),
  );
  ev.onReport();
};

let serial = 0;
async function send(state: string, opts: { sc?: unknown; hour?: number; session?: string } = {}) {
  const form = new FormData();
  form.append("clip", new File([new Uint8Array([1, 2, 3])], "clip.mov", { type: "video/quicktime" }));
  form.append("sidecar", JSON.stringify(opts.sc ?? sidecar()));
  form.append("sessionId", opts.session ?? `s${++serial}`);
  form.append("context", JSON.stringify({ state, localHour: opts.hour ?? 10 }));
  return POST(new Request(url("captures"), { method: "POST", body: form, headers: H }));
}
const one = async (id: string, q = "") =>
  (await GET_ONE(new Request(url(`captures/${id}${q}`), { headers: H }), { params: Promise.resolve({ id }) })).json();

beforeEach(() => setRunner(fake));
afterAll(() => {
  setRunner(null);
  rmSync(root, { recursive: true, force: true });
});

const sober = (d = 0) => ({ gainFast: 0.82 + 0.02 * d, catchupAmp: 1.65 - 0.1 * d, saccLatency: 190 + 4 * d, holdDrift: 0.1 + 0.05 * d });

describe("de l'envoi au verdict", () => {
  it("refuse sans clé, sans fiche, ou avec une fiche invalide", async () => {
    expect((await GET(new Request(url("captures")))).status).toBe(401);
    expect((await CORPUS(new Request(url("corpus")))).status).toBe(401);
    const form = new FormData();
    form.append("clip", new File([new Uint8Array([1])], "c.mov"));
    expect((await POST(new Request(url("captures"), { method: "POST", body: form, headers: H }))).status).toBe(400);
    expect((await send("test", { sc: { ...sidecar(), phases: [] } })).status).toBe(400);
  });

  it("répond tout de suite, analyse en arrière-plan, construit la référence puis compare", async () => {
    for (const d of [-1, 0, 1]) {
      next = { features: sober(d) };
      const j = await (await send("sober")).json();
      expect(j.ok).toBe(true);
      await idle();
      const v = await one(j.captureId);
      expect(v.job).toMatchObject({ status: "done", progress: 1 });
      expect(v.context.state).toBe("sober");
    }
    next = { features: sober(0.3) };
    const normal = await (await send("test")).json();
    await idle();
    const n = await one(normal.captureId);
    expect(n.baseline).toEqual({ n: 3, needed: 3 });
    expect(n.deviation).toMatchObject({ ready: true, level: "normal" });
    expect(n.notes).toEqual([]);

    next = { features: { gainFast: 0.6, catchupAmp: 2.6, saccLatency: 212, holdDrift: 1.2 } };
    const drunk = await (await send("test", { hour: 23 })).json();
    await idle();
    const d = await one(drunk.captureId, "?detail=1");
    expect(d.deviation).toMatchObject({ level: "net", profile: "alcool", bacEstimate: null });
    expect(d.notes[0]).toContain("heure inhabituelle");
    expect(d.series.gaze).toEqual([1, null]);
    expect(d.report.series).toBeUndefined();

    const list = await (await GET(new Request(url("captures"), { headers: H }))).json();
    expect(list.captures).toHaveLength(5);
    expect(list.baseline).toEqual({ n: 3, needed: 3 });
    const csv = await (await CORPUS(new Request(url("corpus?format=csv"), { headers: H }))).text();
    expect(csv.split("\n")[0]).toContain("gainFast");
    expect(csv.trim().split("\n")).toHaveLength(6);
  });

  it("une séance inexploitable n'entre jamais dans la référence", async () => {
    next = { features: sober(), usable: false };
    const j = await (await send("sober")).json();
    await idle();
    const v = await one(j.captureId);
    expect(v.quality.usable).toBe(false);
    expect(v.deviation).toBeNull();
    expect(v.baseline.n).toBe(3);
  });

  it("un échec est affiché, et l'analyse peut être relancée", async () => {
    next = new Error("clip illisible");
    const j = await (await send("test")).json();
    await idle();
    expect((await one(j.captureId)).job).toMatchObject({ status: "failed", error: "clip illisible" });
    next = { features: sober() };
    const r = await ANALYZE(new Request(url("x"), { method: "POST", headers: H }), { params: Promise.resolve({ id: j.captureId }) });
    expect(r.status).toBe(202);
    await idle();
    expect((await one(j.captureId)).job.status).toBe("done");
  });

  it("reprend au démarrage une analyse interrompue", async () => {
    next = { features: sober() };
    const j = await (await send("test")).json();
    await idle();
    getStore().setJob(j.captureId, { status: "running", progress: 0.3, updatedAt: 0 });
    expect(resumeJobs()).toBe(1);
    await idle();
    expect((await one(j.captureId)).job.status).toBe("done");
  });

  it("la même séance envoyée deux fois n'est enregistrée qu'une fois", async () => {
    next = { features: sober() };
    const before = getStore().listCaptures().length;
    const a = await (await send("sober", { session: "test-42" })).json();
    const b = await (await send("sober", { session: "test-42" })).json();
    await idle();
    expect(b).toMatchObject({ ok: true, captureId: a.captureId, duplicate: true });
    expect(getStore().listCaptures()).toHaveLength(before + 1);
  });

  it("séance inconnue : 404", async () => {
    const r = await GET_ONE(new Request(url("captures/zzz"), { headers: H }), { params: Promise.resolve({ id: "zzz" }) });
    expect(r.status).toBe(404);
  });
});
