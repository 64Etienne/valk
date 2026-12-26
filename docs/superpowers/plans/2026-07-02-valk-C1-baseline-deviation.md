# Valk C1 — Corpus + baseline + moteur de déviation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`).

**Goal:** Étiqueter chaque capture (contexte), calculer la baseline sobre personnelle, et produire un rapport de déviation honnête (bandes, jamais un BAC) affiché dans `/debug`.

**Architecture:** `captureContext` (shared zod) envoyé à l'upload → colonne `captures.context` → `baseline.ts` (stats sobres) + `deviation.ts` (z signés sens-alcool, confiance plafonnée) purs → la route `analyze` attache la déviation au signal poursuite → `/debug` carte Baseline + rapport + édition contexte.

**Tech Stack:** zod (`@valk/shared`), `node:sqlite`, Next.js/Node, Expo (AsyncStorage), vitest. Réutilise B3 (métriques), pipeline A4 (upload).

## Global Constraints
- **Honnêteté encodée** : `DeviationReport.bacEstimate` **toujours `null`** ; `confidence` jamais `high` ; confondeurs toujours listés ; bandes = heuristiques affichées comme telles.
- Direction alcool (littérature) : `gain` z<0, `saccadesPerSec`/`lagMs`/`rmse` z>0. `MIN_BASELINE = 3`.
- Baseline = captures `context.state==='sober'` + `metrics` présentes + time-map `verified`. Branche `feat/valk-C1-baseline-deviation`.

### Task 1 — shared `captureContextSchema`
**Files:** Create `packages/shared/src/context.ts` + `__tests__/context.test.ts` ; Modify `src/index.ts`.
**Interfaces:** Produces `captureContextSchema`, `type CaptureContext = { state:'sober'|'test'|'fatigue'; drinks?:number; hoursAwake?:number; bacBreathalyzer?:number; notes?:string; localHour?:number }`.
- [ ] Écrire `context.ts` :
```ts
import { z } from "zod";
export const captureContextSchema = z.object({
  state: z.enum(["sober", "test", "fatigue"]),
  drinks: z.number().min(0).optional(),
  hoursAwake: z.number().min(0).optional(),
  bacBreathalyzer: z.number().min(0).optional(),
  notes: z.string().max(500).optional(),
  localHour: z.number().min(0).max(23).optional(),
});
export type CaptureContext = z.infer<typeof captureContextSchema>;
```
- [ ] `index.ts` : `export { captureContextSchema } from './context'; export type { CaptureContext } from './context';`
- [ ] Test : parse valide ; rejette `state` inconnu ; accepte champs optionnels absents. `npm test -w @valk/shared` vert. Commit.

### Task 2 — DB colonne `context` + endpoints corpus/édition
**Files:** Modify `apps/web/src/lib/observability/db.ts`, `api/captures/route.ts` ; Create `api/captures/[id]/context/route.ts`, `api/corpus/route.ts` ; Modify `db` test.
**Interfaces:** Produces `setCaptureContext(id, ctx: CaptureContext)`, `CaptureRecord.context/CaptureSummary.context: CaptureContext | null`.
- [ ] `db.ts` (pattern identique à `analysis`/`calibration`) : import `CaptureContext` ; `migrate` ALTER `context TEXT` (try/catch) ; champ `context` dans `CaptureRecord`+`CaptureSummary`+interface `setCaptureContext` ; `selCaptures` SELECT `+ context` ; statement `updContext` ; mapping `context` dans get/list ; méthode `setCaptureContext`.
- [ ] `POST /api/captures` : lire champ multipart `context` (JSON) → `captureContextSchema.safeParse` → passer à `insertCapture` (ajouter `context` à l'objet `rec`, défaut `null`). Autres `insertCapture` de test : ajouter `context: null`.
- [ ] `POST /api/captures/[id]/context` (gaté) : body JSON `captureContextSchema` → `setCaptureContext(id, ctx)` → `{ ok:true }`.
- [ ] `GET /api/corpus` (gaté) : `listCaptures()` aplati `[{id, createdAt, state, drinks, hoursAwake, bacBreathalyzer, localHour, syncStatus, metrics, calibrationR2}]` ; `?format=csv` → CSV (entêtes + lignes). `runtime="nodejs"`.
- [ ] Test db : `setCaptureContext` relit ; corpus route (POST context + GET json/csv) sur DB temp. `npm test -w @valk/web` vert. Commit.

### Task 3 — Mobile : état de capture + contexte à l'upload
**Files:** Create `apps/mobile/src/capture/context.ts`, `StateToggle.tsx` ; Modify `src/capture/helpers.ts` (uploadCapture) ; Modify `app/protocol.tsx`, `calibration.tsx`, `capture.tsx` (idle : toggle ; run : contexte).
**Interfaces:** Produces `useCaptureState(): [state, setState]` (AsyncStorage `valk.captureState`, défaut `'sober'`), `buildContext(state): CaptureContext`, `uploadCapture(clipUri, sidecar, context)`.
- [ ] `context.ts` :
```ts
import { useEffect, useState } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import type { CaptureContext } from "@valk/shared";
type St = "sober" | "test" | "fatigue";
export function useCaptureState(): [St, (s: St) => void] {
  const [s, setS] = useState<St>("sober");
  useEffect(() => { AsyncStorage.getItem("valk.captureState").then((v) => { if (v === "test" || v === "fatigue" || v === "sober") setS(v); }); }, []);
  const set = (v: St) => { setS(v); void AsyncStorage.setItem("valk.captureState", v); };
  return [s, set];
}
export function buildContext(state: St): CaptureContext {
  return { state, localHour: new Date().getHours() };
}
```
  (AsyncStorage est déjà une dépendance — utilisée par le logger.)
- [ ] `StateToggle.tsx` : 3 boutons Sobre/Test/Fatigue (état actif surligné), props `{value, onChange}`.
- [ ] `helpers.ts` : `uploadCapture(clipUri, sidecar, context?: CaptureContext)` → si `context`, `form.append("context", JSON.stringify(context))`.
- [ ] Chaque écran : idle affiche `<StateToggle value={state} onChange={setState}/>` (via `useCaptureState`) ; l'appel `uploadCapture(result.uri, sidecar, buildContext(state))`.
- [ ] `tsc` + `expo export` OK. Commit.

### Task 4 — `baseline.ts`
**Files:** Create `apps/web/src/lib/analysis/baseline.ts` + `__tests__/baseline.test.ts`.
**Interfaces:** Consumes `PursuitMetrics` (`./metrics`), `CaptureContext`. Produces `BaselineStats = { ready:boolean; n:number; metrics: Record<'gain'|'lagMs'|'rmse'|'saccadesPerSec'|'rPeak', {mean:number; sd:number|null; n:number}> }` ; `computeBaseline(rows: {context:CaptureContext|null; metrics?:PursuitMetrics|null; syncVerified:boolean}[]): BaselineStats`.
- [ ] Test : 4 rows sobres avec gains variés → mean correct, sd non-null, ready ; 2 rows → ready false ; rows non-sobres/non-verified exclus ; métrique manquante (gain null) exclue de son agrégat.
- [ ] Implémenter :
```ts
import type { PursuitMetrics } from "./metrics";
import type { CaptureContext } from "@valk/shared";

const KEYS = ["gain", "lagMs", "rmse", "saccadesPerSec", "rPeak"] as const;
type Key = (typeof KEYS)[number];
export const MIN_BASELINE = 3;
export interface BaselineStats {
  ready: boolean;
  n: number;
  metrics: Record<Key, { mean: number; sd: number | null; n: number }>;
}
export interface BaselineRow {
  context: CaptureContext | null;
  metrics?: PursuitMetrics | null;
  syncVerified: boolean;
}
function agg(vals: number[]): { mean: number; sd: number | null; n: number } {
  const n = vals.length;
  if (n === 0) return { mean: 0, sd: null, n: 0 };
  const mean = vals.reduce((p, c) => p + c, 0) / n;
  if (n < 2) return { mean, sd: null, n };
  const v = vals.reduce((p, c) => p + (c - mean) ** 2, 0) / (n - 1);
  return { mean, sd: Math.sqrt(v), n };
}
export function computeBaseline(rows: BaselineRow[]): BaselineStats {
  const sober = rows.filter((r) => r.context?.state === "sober" && r.syncVerified && r.metrics);
  const metrics = {} as BaselineStats["metrics"];
  for (const k of KEYS) {
    const vals = sober
      .map((r) => (r.metrics as PursuitMetrics)[k])
      .filter((x): x is number => typeof x === "number" && Number.isFinite(x));
    metrics[k] = agg(vals);
  }
  return { ready: sober.length >= MIN_BASELINE, n: sober.length, metrics };
}
```
- [ ] Tests verts. Commit.

### Task 5 — `deviation.ts`
**Files:** Create `apps/web/src/lib/analysis/deviation.ts` + `__tests__/deviation.test.ts`.
**Interfaces:** Consumes `PursuitMetrics`, `BaselineStats`, `CaptureContext`. Produces `DeviationReport` + `computeDeviation(metrics, baseline, context): DeviationReport`.
- [ ] Test : gain sous la baseline → z<0 → `alcoholScore>0` (sens alcool) ; bandes aux bornes (0.9→aucune, 1.5→légère, 2.5→marquée) ; `!ready` → confidence `low` ; `bacEstimate` **null** toujours ; `hoursAwake=18` → caveat circadien présent ; métrique sans sd exclue.
- [ ] Implémenter :
```ts
import type { PursuitMetrics } from "./metrics";
import type { BaselineStats } from "./baseline";
import type { CaptureContext } from "@valk/shared";

// signe tel que z*sign > 0 == "sens alcool" (dégradation)
const ALCOHOL_SIGN: Record<string, number> = { gain: -1, saccadesPerSec: 1, lagMs: 1, rmse: 1 };

export interface DeviationReport {
  perMetric: { key: string; z: number; alcoholDirection: number }[];
  alcoholScore: number;
  band: "aucune" | "légère" | "marquée";
  confidence: "low" | "moderate";
  caveats: string[];
  bacEstimate: null;
}

export function computeDeviation(
  metrics: PursuitMetrics,
  baseline: BaselineStats,
  context: CaptureContext | null,
): DeviationReport {
  const perMetric: DeviationReport["perMetric"] = [];
  const oriented: number[] = [];
  for (const key of Object.keys(ALCOHOL_SIGN)) {
    const b = baseline.metrics[key as keyof BaselineStats["metrics"]];
    const x = (metrics as unknown as Record<string, number | null>)[key];
    if (!b || b.sd == null || b.sd <= 0 || typeof x !== "number") continue;
    const z = (x - b.mean) / b.sd;
    const dir = z * ALCOHOL_SIGN[key];
    perMetric.push({ key, z, alcoholDirection: dir });
    oriented.push(dir);
  }
  const alcoholScore = oriented.length ? oriented.reduce((p, c) => p + c, 0) / oriented.length : 0;
  const abs = Math.abs(alcoholScore);
  const band: DeviationReport["band"] = abs < 1 ? "aucune" : abs <= 2 ? "légère" : "marquée";
  const confidence: DeviationReport["confidence"] = baseline.ready && oriented.length >= 2 ? "moderate" : "low";
  const caveats = [
    "Signal de déviation vs ton normal — PAS un diagnostic ni une alcoolémie.",
    "Confondeurs possibles : fatigue, café, médicaments, lumière, qualité de capture.",
  ];
  if (!baseline.ready) caveats.push(`Baseline incomplète (${baseline.n}/3 captures sobres) — fiabilité réduite.`);
  if ((context?.hoursAwake ?? 0) > 16 || (context?.localHour != null && (context.localHour >= 22 || context.localHour < 6)))
    caveats.push("Fenêtre de fatigue (éveil long / nuit) : n'attribue pas la déviation à l'alcool sans en tenir compte.");
  return { perMetric, alcoholScore, band, confidence, caveats, bacEstimate: null };
}
```
- [ ] Tests verts. Commit.

### Task 6 — Câblage route + `/debug`
**Files:** Modify `api/captures/[id]/analyze/route.ts`, `lib/analysis/gaze.ts` (type), `app/debug/page.tsx` ; Create `app/debug/ContextEditor.tsx`.
- [ ] `GazeSignal` : `deviation?: import("./deviation").DeviationReport`.
- [ ] `analyze` (branche poursuite, après métriques) : `const rows = getStore().listCaptures().map(c=>({context:c.context, metrics:c.analysis?.metrics, syncVerified:c.timeMap?.status==='verified'}))` ; `const baseline = computeBaseline(rows)` ; si `signal.metrics` : `signal.deviation = computeDeviation(signal.metrics, baseline, cap.context)` ; renvoyer `deviation`.
- [ ] `/debug` : carte **Baseline** en tête (n, ready, mean±sd par métrique) via `computeBaseline` sur `captures` ; par capture poursuite : bloc **Déviation** (band coloré, alcoholScore, confidence, caveats) ; `<ContextEditor>` (state select + drinks/hoursAwake/BAC/notes → `POST /api/captures/[id]/context` → refresh).
- [ ] `npm test -w @valk/web` + `npm run build -w @valk/web` verts. Commit.

### Task 7 — Validation device + merge
- [ ] Republier (recette mémoire, config test). Faire **≥3 captures « Sobre »** (poursuite) → `/debug` : baseline `ready`. Puis 1 capture **« Test »** → rapport de déviation affiché (band/score/caveats, `bacEstimate` absent).
- [ ] Vérifier : édition de contexte dans `/debug` (ajouter verres/BAC) recalcule au ré-analyze. Screenshot. `finishing-a-development-branch` (tests → merge main → push).

## Self-Review
Spec couvert : contexte (T1/T2/T3), corpus (T2), baseline (T4), déviation honnête (T5), câblage+affichage+édition (T6), device (T7). HGN = Phase 2 hors ce plan. Honnêteté : `bacEstimate:null` encodé (T5), confiance plafonnée `moderate`, caveats toujours. Types cohérents (`CaptureContext` T1→partout ; `BaselineStats`/`DeviationReport` T4/T5→T6). Réutilise métriques B3 + colonnes pattern `analysis`. Pas de placeholder (code des modules cœur écrit).
