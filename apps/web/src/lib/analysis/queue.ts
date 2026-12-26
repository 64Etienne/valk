import { spawn } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { getStore, type ObservabilityStore } from "@/lib/observability/db";
import type { AnalysisReport, Series } from "./report";

/**
 * File d'analyse : une vidéo à la fois (la lecture occupe 3 cœurs), dans l'ordre d'arrivée. L'état
 * vit en base : un redémarrage du serveur reprend les analyses interrompues (`resumeJobs`).
 */
const JOB_TIMEOUT_MS = 20 * 60 * 1000;
/** Une calibration séparée (ancien protocole) n'est valable que pour la même pose, juste avant ou après. */
const CALIBRATION_WINDOW_MS = 30 * 60 * 1000;

export function visionDir(): string {
  const candidates = [process.env.VALK_VISION_DIR, "../../tools/vision", "tools/vision"].filter(Boolean) as string[];
  return resolve(candidates.find((c) => existsSync(join(c, "valk"))) ?? candidates[0]);
}

interface RunEvents {
  onProgress: (p: number) => void;
  /** Le rapport est écrit ; la vidéo de contrôle est encore en fabrication. */
  onReport: () => void;
}
export type Runner = (args: { id: string; clipPath: string; external: string | null }, ev: RunEvents) => Promise<void>;

/** Lance l'analyse Python ; se termine quand le rapport ET la vidéo de contrôle sont prêts. */
const runPython: Runner = ({ clipPath, external }, { onProgress, onReport }) =>
  new Promise((ok, fail) => {
    const dir = dirname(resolve(clipPath));
    const root = visionDir();
    const python = process.env.VALK_PYTHON || join(root, ".venv/bin/python");
    const args = [
      "-m", "valk.cli", "analyze", "--clip", resolve(clipPath), "--sidecar", join(dir, "sidecar.json"),
      "--model", process.env.VALK_FACE_MODEL || join(root, "models/face_landmarker.task"),
      "--out", join(dir, "report.json"), "--overlay", join(dir, "overlay.mp4"),
      ...(external ? ["--external", external] : []),
    ];
    // Groupe de processus à part : l'analyse lance ses propres sous-processus (calcul, ffmpeg), qui
    // doivent tous s'arrêter avec elle, au délai dépassé comme à l'arrêt du serveur.
    const child = spawn(python, args, { cwd: root, stdio: ["ignore", "pipe", "pipe"], detached: true });
    const killAll = () => {
      try {
        if (child.pid) process.kill(-child.pid, "SIGKILL");
      } catch {
        /* groupe déjà terminé */
      }
    };
    process.once("exit", killAll);
    let err = "";
    let late = false;
    const timer = setTimeout(() => {
      late = true;
      killAll();
      settle(() => fail(new Error("analyse trop longue, interrompue")));
    }, JOB_TIMEOUT_MS);
    const settle = (f: () => void) => {
      clearTimeout(timer);
      process.off("exit", killAll);
      f();
    };
    child.stdout.on("data", (b: Buffer) => {
      const text = b.toString();
      for (const m of text.matchAll(/PROGRESS ([\d.]+)/g)) onProgress(Number(m[1]));
      if (text.includes("REPORT")) onReport();
    });
    child.stderr.on("data", (b: Buffer) => {
      err = (err + b.toString()).slice(-4000);
    });
    child.on("error", (e) => settle(() => fail(e)));
    child.on("close", (code) => {
      if (late) return;
      settle(() => {
        if (code === 0) return ok();
        killAll();
        fail(new Error(/ERREUR (.+)/.exec(err)?.[1] ?? `analyse arrêtée (code ${code})`));
      });
    });
  });

interface QueueState {
  waiting: string[];
  running: string | null;
  runner: Runner;
}
const g = globalThis as unknown as { __valkQueue?: QueueState };
const state = (): QueueState => (g.__valkQueue ??= { waiting: [], running: null, runner: runPython });

/** Remplace l'exécutant (tests). */
export function setRunner(r: Runner | null): void {
  state().runner = r ?? runPython;
}

/** Calibration séparée la plus proche dans le temps, pour une poursuite de l'ancien protocole. */
function externalCalibration(store: ObservabilityStore, id: string, createdAt: number): string | null {
  const cap = store.getCapture(id);
  if (!cap || cap.sidecar.schemaVersion !== 1) return null;
  if (!("stimuli" in cap.sidecar) || cap.sidecar.stimuli[0]?.model.type !== "smooth_pursuit_h") return null;
  const best = store
    .listCaptures()
    .filter((c) => c.id !== id && c.report?.quality.usable && c.report.calibration.some((e) => e?.source === "capture"))
    .map((c) => ({ c, d: Math.abs(c.createdAt - createdAt) }))
    .filter((x) => x.d <= CALIBRATION_WINDOW_MS)
    .sort((a, b) => a.d - b.d)[0];
  if (!best) return null;
  const path = join(dirname(resolve(cap.clipPath)), "calibration.json");
  writeFileSync(path, JSON.stringify(best.c.report!.calibration));
  return path;
}

async function runOne(id: string): Promise<void> {
  const store = getStore();
  const cap = store.getCapture(id);
  if (!cap) return;
  const set = (status: "running" | "done" | "failed", progress: number, error: string | null = null) =>
    store.setJob(id, { status, progress, error, updatedAt: Date.now() });
  /** Appelé depuis un évènement du processus : une erreur non rattrapée y arrêterait le serveur. */
  const safely = (f: () => void) => {
    try {
      f();
    } catch (e) {
      console.error("VALK suivi d'analyse:", id, e);
    }
  };
  set("running", 0);
  let last = 0;
  let stored = false;
  const load = () => {
    if (stored) return;
    const path = join(dirname(resolve(cap.clipPath)), "report.json");
    const { series, ...report } = JSON.parse(readFileSync(path, "utf8")) as AnalysisReport & { series?: Series };
    store.setReport(id, report, series ?? null);
    stored = true;
    set("done", 1);
  };
  try {
    await state().runner(
      { id, clipPath: cap.clipPath, external: externalCalibration(store, id, cap.createdAt) },
      {
        onProgress: (p) => {
          if (!stored && p - last >= 0.02) {
            last = p;
            safely(() => set("running", p));
          }
        },
        onReport: () => safely(load), // relu à la fin si cette lecture échoue
      },
    );
    load();
  } catch (e) {
    console.error("VALK analyse échouée:", id, e);
    if (!stored) set("failed", last, e instanceof Error ? e.message : String(e));
  }
}

async function pump(): Promise<void> {
  const s = state();
  if (s.running) return;
  while (s.waiting.length) {
    s.running = s.waiting.shift()!;
    try {
      await runOne(s.running);
    } finally {
      s.running = null;
    }
  }
}

/** Met une capture en file (sans doublon) et rend la main tout de suite. */
export function enqueue(id: string): void {
  const s = state();
  if (s.running === id || s.waiting.includes(id)) return;
  s.waiting.push(id);
  getStore().setJob(id, { status: "queued", progress: 0, error: null, updatedAt: Date.now() });
  void pump();
}

/** Au démarrage : reprend ce qui était en attente ou en cours quand le serveur s'est arrêté. */
export function resumeJobs(): number {
  const todo = getStore()
    .listCaptures()
    .filter((c) => c.job.status === "queued" || c.job.status === "running")
    .sort((a, b) => a.createdAt - b.createdAt);
  todo.forEach((c) => enqueue(c.id));
  return todo.length;
}

/** Attend que la file soit vide (tests, scripts). */
export async function idle(): Promise<void> {
  while (state().running || state().waiting.length) await new Promise((r) => setTimeout(r, 20));
}
