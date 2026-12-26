// @vitest-environment node
import { describe, it, expect } from "vitest";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { CaptureContext } from "@valk/shared";
import { createSqliteStore } from "../db";

describe("sqlite observability store", () => {
  it("insère un batch et le relit dans l'ordre", () => {
    const store = createSqliteStore(":memory:");
    store.insertLogs({
      sessionId: "s1",
      device: { platform: "ios", osVersion: "26.5", runtime: "expoGo" },
      entries: [
        { tsMonotonic: 1, tsWall: 100, level: "info", category: "app", message: "start" },
        { tsMonotonic: 2, tsWall: 200, level: "warn", category: "net", message: "slow", data: { ms: 800 } },
      ],
    });
    const logs = store.getSessionLogs("s1");
    expect(logs).toHaveLength(2);
    expect(logs[0].message).toBe("start");
    expect(logs[1].level).toBe("warn");
    expect(logs[1].data).toEqual({ ms: 800 });
    expect(logs[0].data).toBeUndefined();
  });

  it("résume les sessions avec device et compte", () => {
    const store = createSqliteStore(":memory:");
    store.insertLogs({
      sessionId: "s1",
      device: { platform: "ios", runtime: "expoGo" },
      entries: [{ tsMonotonic: 1, tsWall: 100, level: "info", category: "a", message: "m" }],
    });
    const sessions = store.listSessions();
    expect(sessions).toHaveLength(1);
    expect(sessions[0].sessionId).toBe("s1");
    expect(sessions[0].logCount).toBe(1);
    expect(sessions[0].device.platform).toBe("ios");
  });

  it("agrège plusieurs batches dans la même session", () => {
    const store = createSqliteStore(":memory:");
    const dev = { platform: "web", runtime: "web" as const };
    store.insertLogs({ sessionId: "s1", device: dev, entries: [{ tsMonotonic: 1, tsWall: 1, level: "info", category: "a", message: "m1" }] });
    store.insertLogs({ sessionId: "s1", device: dev, entries: [{ tsMonotonic: 2, tsWall: 2, level: "info", category: "a", message: "m2" }] });
    expect(store.getSessionLogs("s1")).toHaveLength(2);
    expect(store.listSessions()[0].logCount).toBe(2);
  });

  it("sépare les sessions", () => {
    const store = createSqliteStore(":memory:");
    store.insertLogs({ sessionId: "a", device: { platform: "ios", runtime: "expoGo" }, entries: [{ tsMonotonic: 1, tsWall: 1, level: "info", category: "x", message: "ma" }] });
    store.insertLogs({ sessionId: "b", device: { platform: "ios", runtime: "expoGo" }, entries: [{ tsMonotonic: 1, tsWall: 1, level: "info", category: "x", message: "mb" }] });
    expect(store.listSessions()).toHaveLength(2);
    expect(store.getSessionLogs("a")).toHaveLength(1);
  });

  const cap = (id: string, context: CaptureContext | null = null) => ({
    id, sessionId: "s", createdAt: 1, clipPath: "/x/clip.mov", size: 10, sidecar: {} as never, context,
  });

  it("enregistre l'étiquette DÈS l'insertion (elle était perdue avant)", () => {
    const store = createSqliteStore(":memory:");
    store.insertCapture(cap("c0", { state: "sober", localHour: 9 }));
    expect(store.getCapture("c0")?.context).toEqual({ state: "sober", localHour: 9 });
    expect(store.listCaptures()[0].context?.state).toBe("sober");
  });

  it("setReport, setJob et setCaptureContext mettent à jour et se relisent", () => {
    const store = createSqliteStore(":memory:");
    store.insertCapture(cap("c1"));
    expect(store.getCapture("c1")?.job.status).toBe("none");
    store.setJob("c1", { status: "running", progress: 0.4, error: null, updatedAt: 5 });
    expect(store.listCaptures()[0].job.progress).toBeCloseTo(0.4);
    store.setReport("c1", { features: { gainFast: 0.8 } } as never, { t: [0], gaze: [1], target: [null], phases: [] });
    expect(store.getCapture("c1")?.report?.features.gainFast).toBe(0.8);
    expect(store.getSeries("c1")?.gaze).toEqual([1]);
    store.setCaptureContext("c1", { state: "test", drinks: 2, localHour: 23 });
    expect(store.listCaptures()[0].context?.drinks).toBe(2);
  });

  it("ouvre une ancienne base (colonnes manquantes) sans perdre les captures", () => {
    const dir = mkdtempSync(join(tmpdir(), "valk-db-"));
    const path = join(dir, "old.sqlite");
    const { DatabaseSync } = (process as unknown as { getBuiltinModule(id: string): { DatabaseSync: new (p: string) => { exec(s: string): void; close(): void } } }).getBuiltinModule("node:sqlite");
    const old = new DatabaseSync(path);
    old.exec(`CREATE TABLE captures (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, created_at INTEGER NOT NULL,
      clip_path TEXT NOT NULL, size INTEGER, sidecar TEXT NOT NULL, time_map TEXT, status TEXT NOT NULL, analysis TEXT);
      INSERT INTO captures VALUES ('old','s',1,'/x','2','{}',NULL,'verified','{"r":1}')`);
    old.close();
    const store = createSqliteStore(path);
    expect(store.listCaptures()[0]).toMatchObject({ id: "old", report: null, job: { status: "none" } });
    rmSync(dir, { recursive: true, force: true });
  });
});
