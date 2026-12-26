import { mkdirSync } from "node:fs";
import { dirname } from "node:path";
import type { LogBatch, LogEntry, DeviceContext, AnySidecar, CaptureContext } from "@valk/shared";
import { NO_JOB, type AnalysisReport, type JobState, type Series } from "../analysis/report";

// Typage minimal maison de node:sqlite (évite de dépendre de @types/node récents).
interface SqliteStatement {
  run(...params: unknown[]): unknown;
  all(...params: unknown[]): Record<string, unknown>[];
  get(...params: unknown[]): Record<string, unknown> | undefined;
}
interface SqliteDb {
  exec(sql: string): void;
  prepare(sql: string): SqliteStatement;
}
type DatabaseSyncCtor = new (path: string) => SqliteDb;

// `node:sqlite` (intégré Node 24) chargé PARESSEUSEMENT via process.getBuiltinModule :
// appel runtime non analysé par Vite/Turbopack → aucune erreur de bundling, et le
// module n'est sollicité qu'à l'ouverture effective d'une base (pas à l'import).
function loadDatabaseSync(): DatabaseSyncCtor {
  const proc = process as unknown as {
    getBuiltinModule(id: string): { DatabaseSync: DatabaseSyncCtor };
  };
  return proc.getBuiltinModule("node:sqlite").DatabaseSync;
}

export interface SessionSummary {
  sessionId: string;
  device: DeviceContext;
  firstSeen: number;
  lastSeen: number;
  logCount: number;
}

export interface StoredLog extends LogEntry {
  id: number;
}

export interface CaptureSummary {
  id: string;
  sessionId: string;
  createdAt: number;
  size: number | null;
  context: CaptureContext | null;
  report: AnalysisReport | null;
  job: JobState;
}

export interface CaptureRecord extends CaptureSummary {
  clipPath: string;
  sidecar: AnySidecar;
}

export interface ObservabilityStore {
  insertLogs(batch: LogBatch): void;
  listSessions(): SessionSummary[];
  getSessionLogs(sid: string): StoredLog[];
  insertCapture(rec: Omit<CaptureRecord, "report" | "job">): void;
  listCaptures(): CaptureSummary[];
  getCapture(id: string): CaptureRecord | null;
  /** Capture déjà reçue pour cet identifiant de séance et cette taille de vidéo (envoi répété). */
  findCapture(sessionId: string, size: number): string | null;
  setReport(id: string, report: AnalysisReport, series: Series | null): void;
  getSeries(id: string): Series | null;
  setJob(id: string, job: JobState): void;
  setCaptureContext(id: string, context: CaptureContext): void;
}

function migrate(db: SqliteDb): void {
  db.exec(`
    CREATE TABLE IF NOT EXISTS sessions (
      session_id TEXT PRIMARY KEY,
      device     TEXT NOT NULL,
      first_seen INTEGER NOT NULL,
      last_seen  INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS logs (
      id           INTEGER PRIMARY KEY AUTOINCREMENT,
      session_id   TEXT NOT NULL,
      ts_monotonic REAL NOT NULL,
      ts_wall      INTEGER NOT NULL,
      level        TEXT NOT NULL,
      category     TEXT NOT NULL,
      message      TEXT NOT NULL,
      data         TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_logs_session ON logs(session_id, id);
    CREATE TABLE IF NOT EXISTS captures (
      id         TEXT PRIMARY KEY,
      session_id TEXT NOT NULL,
      created_at INTEGER NOT NULL,
      clip_path  TEXT NOT NULL,
      size       INTEGER,
      sidecar    TEXT NOT NULL,
      time_map   TEXT,
      status     TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_captures_created ON captures(created_at DESC);
  `);
  // Colonnes ajoutées après coup. `analysis` et `calibration` (ancienne analyse) ne sont plus lues :
  // les captures d'avant se réanalysent depuis leur vidéo.
  const have = new Set(db.prepare(`PRAGMA table_info(captures)`).all().map((r) => r.name as string));
  for (const col of ["analysis", "calibration", "context", "report", "series", "job"]) {
    if (!have.has(col)) db.exec(`ALTER TABLE captures ADD COLUMN ${col} TEXT`);
  }
}

/**
 * Crée un store d'observabilité adossé à une SQLite locale via `node:sqlite`
 * (intégré à Node 24, aucune dépendance ni compilation native).
 * `path` = ":memory:" pour les tests, sinon un fichier (le dossier est créé au besoin).
 */
export function createSqliteStore(path: string): ObservabilityStore {
  if (path !== ":memory:") {
    mkdirSync(dirname(path), { recursive: true });
  }
  const DatabaseSync = loadDatabaseSync();
  const db = new DatabaseSync(path);
  db.exec("PRAGMA busy_timeout = 5000"); // deux connexions possibles (démarrage, routes)
  migrate(db);

  const upsertSession = db.prepare(`
    INSERT INTO sessions (session_id, device, first_seen, last_seen)
    VALUES (?, ?, ?, ?)
    ON CONFLICT(session_id) DO UPDATE SET
      last_seen = MAX(sessions.last_seen, excluded.last_seen),
      device    = excluded.device
  `);
  const insertLog = db.prepare(`
    INSERT INTO logs (session_id, ts_monotonic, ts_wall, level, category, message, data)
    VALUES (?, ?, ?, ?, ?, ?, ?)
  `);
  const selSessions = db.prepare(`
    SELECT s.session_id, s.device, s.first_seen, s.last_seen, COUNT(l.id) AS log_count
    FROM sessions s LEFT JOIN logs l ON l.session_id = s.session_id
    GROUP BY s.session_id
    ORDER BY s.last_seen DESC
  `);
  const selLogs = db.prepare(
    `SELECT * FROM logs WHERE session_id = ? ORDER BY id ASC`,
  );
  const insCapture = db.prepare(`
    INSERT INTO captures (id, session_id, created_at, clip_path, size, sidecar, context, status)
    VALUES (?, ?, ?, ?, ?, ?, ?, 'v3')
  `);
  const selCaptures = db.prepare(
    `SELECT id, session_id, created_at, size, context, report, job FROM captures ORDER BY created_at DESC`,
  );
  const selCapture = db.prepare(
    `SELECT id, session_id, created_at, size, context, report, job, clip_path, sidecar FROM captures WHERE id = ?`,
  );
  const selSame = db.prepare(`SELECT id FROM captures WHERE session_id = ? AND size = ? LIMIT 1`);
  const selSeries = db.prepare(`SELECT series FROM captures WHERE id = ?`);
  const updReport = db.prepare(`UPDATE captures SET report = ?, series = ? WHERE id = ?`);
  const updJob = db.prepare(`UPDATE captures SET job = ? WHERE id = ?`);
  const updContext = db.prepare(`UPDATE captures SET context = ? WHERE id = ?`);

  const parse = <T,>(v: unknown): T | null => (v != null ? (JSON.parse(v as string) as T) : null);
  const summary = (r: Record<string, unknown>): CaptureSummary => ({
    id: r.id as string,
    sessionId: r.session_id as string,
    createdAt: r.created_at as number,
    size: (r.size as number | null) ?? null,
    context: parse<CaptureContext>(r.context),
    report: parse<AnalysisReport>(r.report),
    job: parse<JobState>(r.job) ?? NO_JOB,
  });

  return {
    insertLogs(batch) {
      const walls = batch.entries.map((e) => e.tsWall);
      const first = walls.length ? Math.min(...walls) : Date.now();
      const last = walls.length ? Math.max(...walls) : first;
      upsertSession.run(batch.sessionId, JSON.stringify(batch.device), first, last);
      for (const e of batch.entries) {
        insertLog.run(
          batch.sessionId,
          e.tsMonotonic,
          e.tsWall,
          e.level,
          e.category,
          e.message,
          e.data !== undefined ? JSON.stringify(e.data) : null,
        );
      }
    },
    listSessions() {
      return (selSessions.all() as Record<string, unknown>[]).map((r) => ({
        sessionId: r.session_id as string,
        device: JSON.parse(r.device as string) as DeviceContext,
        firstSeen: r.first_seen as number,
        lastSeen: r.last_seen as number,
        logCount: r.log_count as number,
      }));
    },
    getSessionLogs(sid) {
      return (selLogs.all(sid) as Record<string, unknown>[]).map((r) => ({
        id: r.id as number,
        tsMonotonic: r.ts_monotonic as number,
        tsWall: r.ts_wall as number,
        level: r.level as StoredLog["level"],
        category: r.category as string,
        message: r.message as string,
        data: r.data != null ? JSON.parse(r.data as string) : undefined,
      }));
    },
    insertCapture(rec) {
      insCapture.run(
        rec.id,
        rec.sessionId,
        rec.createdAt,
        rec.clipPath,
        rec.size,
        JSON.stringify(rec.sidecar),
        rec.context ? JSON.stringify(rec.context) : null,
      );
    },
    listCaptures() {
      return selCaptures.all().map(summary);
    },
    getCapture(id) {
      const r = selCapture.get(id);
      if (!r) return null;
      return { ...summary(r), clipPath: r.clip_path as string, sidecar: JSON.parse(r.sidecar as string) as AnySidecar };
    },
    findCapture(sessionId, size) {
      return (selSame.get(sessionId, size)?.id as string | undefined) ?? null;
    },
    setReport(id, report, series) {
      updReport.run(JSON.stringify(report), series ? JSON.stringify(series) : null, id);
    },
    getSeries(id) {
      return parse<Series>(selSeries.get(id)?.series);
    },
    setJob(id, job) {
      updJob.run(JSON.stringify(job), id);
    },
    setCaptureContext(id, context) {
      updContext.run(JSON.stringify(context), id);
    },
  };
}

// Sur globalThis : le démarrage et chaque route sont des modules distincts, ils doivent partager la connexion.
const shared = globalThis as unknown as { __valkStore?: ObservabilityStore };

/** Store singleton sur `data/valk.sqlite` (override via VALK_DB_PATH). */
export function getStore(): ObservabilityStore {
  return (shared.__valkStore ??= createSqliteStore(process.env.VALK_DB_PATH || "data/valk.sqlite"));
}
