# Valk C — Corpus, baseline within-subject, moteur de déviation + protocole HGN — Design

> Sous-projet C. Suite de A (capture/observabilité/synchro) + B (B1 regard, B2 calibration, B3 métriques). Skill de suite : superpowers:writing-plans.

## Objectif

Transformer les *mesures* oculomotrices (gain, retard, RMSE, saccades — B3) en *signal personnel exploitable* : comparer chaque test au **normal sobre de l'utilisateur** (within-subject) et rapporter une **déviation honnête** (« écart dans le sens de l'alcool / la fatigue », en bandes avec marge — **jamais un chiffre de BAC**). Ajouter le **protocole HGN** (nystagmus du regard tenu aux extrêmes), le marqueur le plus spécifique à l'alcool, pour renforcer le signal.

## Cadre d'honnêteté (contrainte dure, non négociable)

- **Aucun chiffre de BAC** produit par l'app. Sortie = **bandes de déviation** (`aucune` / `légère` / `marquée`) + z-scores bruts + confiance + confondeurs listés.
- L'estimation est **within-subject** : elle a besoin d'une **baseline sobre personnelle** (plusieurs captures « sobre »). Sans baseline suffisante → confiance `faible`, pas de bande affirmative.
- L'**éthylotest n'est PAS requis pour l'usage** : il ne servira que plus tard (niveau 3, hors C) à caler un éventuel chiffre+marge et à valider. En C, le BAC saisi est un simple **label de corpus optionnel**.
- **Répétition** : un « test » agrège 3 captures (médiane des métriques) pour réduire le bruit de mesure. Le biais de baseline reste corrigé par la baseline, pas par la répétition.
- Science invoquée (déjà citée côté web) : Roche & King 2010, Tyson 2021 (alcool → gain de poursuite ↓, saccades ↑/ralenties), littérature HGN (nystagmus aux extrêmes → marqueur alcool, classifieur à seuil, pas un chiffre). Directions d'effet seulement, pas de transposition de seuils cliniques.

## Périmètre (une spec, plan en 2 phases)

- **Phase 1 — Pilier I (moteur within-subject)** : contexte de capture étiqueté + corpus + baseline + moteur de déviation + affichage `/debug`. **Mergeable et utile sans alcool ni HGN.**
- **Phase 2 — Pilier II (HGN)** : nouveau protocole device + détection serveur du nystagmus + intégration au corpus/déviation. **Débute par une capture device de dé-risquage** (nystagmus détectable à 30 fps ?).
- Hors C (→ D+) : chiffre de BAC+marge validé éthylotest ; comparaison web/mobile ; marqueurs de fatigue clignement/PERCLOS ; UI de tendances longitudinales avancée.

## Architecture (modules isolés, réutilise A/B)

```
Device: capture (pursuit | calibration | hgn) + FORMULAIRE CONTEXTE (état, verres, h. éveillé)
   └─ upload auto (existant) → context envoyé en champ multipart
Serveur: extract_gaze + métriques B3 (pursuit) | fitCalibration (calib) | computeHgn (hgn, Phase 2)
   └─ CORPUS SQLite (captures.context ajouté) → export JSON/CSV
        ├─ baseline.ts  : computeBaseline(captures 'sober') → stats par métrique {mean,sd,n}
        └─ deviation.ts : computeDeviation(metrics, baseline) → bandes + z + confiance + confondeurs
/debug: carte Baseline (n, mean±sd/métrique) + rapport de Déviation par capture de test
```

### Contexte de capture — `@valk/shared`
`captureContextSchema` (zod) :
```
CaptureContext = {
  state: 'sober' | 'test' | 'fatigue';      // label principal (baseline vs test)
  drinks?: number;                            // nb de verres standard (optionnel)
  hoursAwake?: number;                        // heures d'éveil (confondeur fatigue)
  bacBreathalyzer?: number;                   // % BAC éthylotest (label optionnel, niveau 3)
  notes?: string;
  localHour?: number;                         // 0-23, dérivé côté device (fenêtre circadienne)
}
```
Rempli sur device après capture (form court, avant/pendant l'upload) ; **éditable ensuite** dans `/debug` (le BAC éthylotest arrive souvent après). Envoyé en champ multipart `context` à `/api/captures`.

### DB — `captures.context TEXT` (+ édition)
Colonne `context` (ALTER idempotent, pattern `analysis`/`calibration`). `setCaptureContext(id, ctx)`. Lecture dans get/list. `POST /api/captures/[id]/context` (gaté) pour éditer après coup. `GET /api/corpus?key=` : dump aplati (id, createdAt, context, timeMap.status, metrics, calibration) pour analyse + `?format=csv`.

### Baseline — `apps/web/src/lib/analysis/baseline.ts` (pur)
`computeBaseline(rows: {metrics, context}[]): BaselineStats` : filtre `context.state==='sober'` + `metrics` présentes + capture `verified`. Par métrique (`gain, lagMs, rmse, saccadesPerSec, rPeak`) → `{mean, sd, n}` (sd = écart-type échantillon, `null` si n<2). `n` global = nb de captures sobres retenues. `ready = n >= MIN_BASELINE (=3)`.

### Déviation — `apps/web/src/lib/analysis/deviation.ts` (pur)
`computeDeviation(metrics, baseline): DeviationReport` :
- par métrique : `z = (x - mean)/sd` (si sd>0). **Direction alcool** (littérature) : `gain` négatif, `saccadesPerSec` positif, `lagMs` positif, `rmse` positif.
- `alcoholScore` = moyenne des z **orientés sens-alcool** des métriques disponibles ; `band` : |score|<1 `aucune`, 1–2 `légère`, >2 `marquée` (bornes conservatrices, affichées comme heuristiques).
- `fatigue` : sous-ensemble (lag, saccades, gain drift) + confondeur `hoursAwake>16` ou `localHour∈[22,6]` **toujours** signalé.
- `confidence` : `low` si `!baseline.ready` (n<3) OU qualité de capture faible ; sinon `moderate` (jamais `high` sans validation externe).
- `caveats[]` : toujours listés (fatigue, café, médic, lumière, qualité, taille baseline). `bacEstimate: null` **toujours** (garde-fou honnêteté).

### HGN — Phase 2
- **Sidecar** : nouveau `gaze_hold_h = { type:'gaze_hold_h', holds:[{side:'left'|'right', x, startMs, durMs}] }` (union étendue).
- **Device** `app/hgn.tsx` : flash → point à l'extrême gauche, « garde les yeux dessus » ~15 s → extrême droite ~15 s → flash. Réutilise helpers (brightness auto, upload auto, ClipPlayback).
- **Serveur** `hgn.ts` : par fenêtre de hold, série `gazeH` détrendée → densité spectrale (périodogramme) → **puissance de bande 2–5 Hz / puissance totale**, `peakFreqHz`, `nystagmusPresent` (seuil de puissance relative, calé au dé-risquage). Métriques ajoutées au corpus, direction alcool = présence/puissance ↑.
- **Dé-risquage device OBLIGATOIRE avant le détecteur complet** : capturer un hold réel, vérifier via FFT que le bruit d'iris MediaPipe à 30 fps ne noie pas la bande 2–5 Hz (Nyquist=15 Hz OK en théorie ; amplitude réelle à confirmer). Si non détectable → documenter la limite, garder HGN comme capture brute sans métrique affirmative.

## Gestion d'erreurs
- Baseline non prête (n<3) → déviation en confiance `low`, message « calibre ton normal : fais N captures sobres ». Jamais de bande affirmative.
- Métriques absentes (sync non vérifiée, pas de calib) → métrique exclue du z, notée dans caveats.
- HGN non détectable → `nystagmusPresent=null`, pas de faux positif.
- Contexte manquant → capture rangée `state` indéfini, exclue de la baseline, éditable ensuite.

## Tests
- **baseline.test** : filtre sobre, mean/sd corrects, n<2→sd null, ready au seuil.
- **deviation.test** : z signés corrects, direction alcool (gain↓→score+), bandes aux bornes, confiance low sans baseline, `bacEstimate` toujours null, confondeur circadien signalé.
- **corpus/context** : POST context édite, GET corpus JSON+CSV, colonne rétro-compatible.
- **hgn.test** (Phase 2) : signal synthétique 3 Hz injecté → détecté ; bruit blanc → non détecté.
- **Device** : Phase 1 — étiqueter ≥3 captures sobres → baseline `ready`, une capture `test` → rapport de déviation cohérent, affiché dans `/debug`. Phase 2 — capture HGN → dé-risquage nystagmus puis métrique.

## Self-review
Couvre les 5 objectifs (contexte, corpus, baseline, déviation, HGN). Honnêteté encodée dans le type (`bacEstimate` toujours null, confiance plafonnée). Réutilise A/B (upload, extract_gaze, calibration, métriques). Découpage 2 phases : Pilier I livrable seul. Risque HGN explicite avec gate de dé-risquage device.
