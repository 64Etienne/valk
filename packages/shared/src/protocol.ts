/**
 * Protocole v2 : une seule capture enchaîne calibration, deux poursuites, sauts de cible et
 * regard maintenu tête tournée. Source de vérité de la chronologie ; miroir Python pour les
 * simulations : `tools/vision/valk/protocol.py` (même suite, vérifiée par un jeu d'essai commun).
 *
 * Toutes les durées sont en ms ; x ∈ [0, 1] le long de la course horizontale de la cible.
 */

export const PROTOCOL_VERSION = 2;

/**
 * Marqueur de synchro : deux flashs SOMBRES (l'écran est clair sinon). Leurs bords, à 0, 190, 405 et
 * 515 ms, tombent chacun à un endroit différent entre deux images de la vidéo (33,3 ms), comme les
 * graduations d'un pied à coulisse : la datation gagne en finesse.
 */
const MARK: ReadonlyArray<readonly [number, number]> = [
  [0, 190],
  [405, 110],
];
const MARK_SPAN = 515;
const CALIB_X = [0.5, 0, 1, 0.25, 0.75];
const CALIB_MS = 1200;
const GAP_MS = 700;
const WAIT_MS = 900;
const PURSUITS: ReadonlyArray<{ label: string; freqHz: number; cycles: number }> = [
  { label: "lente", freqHz: 0.2, cycles: 3 },
  { label: "rapide", freqHz: 0.4, cycles: 6 },
];
const SACC_N = 24;
const SACC_POS = [0, 0.25, 0.5, 0.75, 1];
const HOLD_TURN_MS = 3500;
const HOLD_MS = 6000;
const HOLD_REST_MS = 500;
const RETURN_MS = 1500;

export interface Marker {
  kind: "dark" | "flash";
  scheduledMs: number;
  durationMs: number;
  /** +1 : l'écran devient plus clair ; −1 : plus sombre. */
  polarity: 1 | -1;
}
export interface Point {
  x: number;
  startMs: number;
  durMs?: number;
}
export type ProtocolPhase =
  | { type: "fixation"; label: string; points: Point[] }
  | {
      type: "pursuit";
      label: string;
      waveform: "sine";
      freqHz: number;
      center: number;
      amplitude: number;
      startMs: number;
      durationMs: number;
    }
  | { type: "saccade"; label: string; steps: Point[]; endMs: number }
  | { type: "hold"; label: string; headTurn: "left" | "right"; turnMs: number; points: Point[] };

export interface Timeline {
  protocolVersion: number;
  seed: number;
  markers: Marker[];
  phases: ProtocolPhase[];
  durationMs: number;
}

/** Générateur Park-Miller : même suite en TypeScript et en Python (produits < 2^53). */
export function lcg(seed: number): () => number {
  let s = seed % 2147483647 || 1;
  return () => {
    s = (s * 48271) % 2147483647;
    return (s - 1) / 2147483646;
  };
}

function saccadeSteps(seed: number, t0: number): { steps: Point[]; end: number } {
  const rnd = lcg(seed);
  let x = 0.5;
  let t = t0;
  const steps: Point[] = [{ x, startMs: t }];
  t += 1000;
  for (let i = 0; i < SACC_N; i++) {
    const choices = SACC_POS.filter((p) => Math.abs(p - x) >= 0.5);
    x = choices[Math.min(choices.length - 1, Math.floor(rnd() * choices.length))];
    steps.push({ x, startMs: t });
    t += Math.round(900 + 600 * rnd());
  }
  return { steps, end: t };
}

/** Chronologie complète. `hold` = false retire le regard de côté (test plus court). */
export function buildTimeline(seed: number, options: { hold?: boolean } = {}): Timeline {
  const hold = options.hold ?? true;
  const markers: Marker[] = [];
  const phases: ProtocolPhase[] = [];
  const mark = (at: number) => {
    for (const [off, dur] of MARK) markers.push({ kind: "dark", scheduledMs: at + off, durationMs: dur, polarity: -1 });
  };
  let t = 0;
  mark(t);
  t += MARK_SPAN + GAP_MS;
  const points: Point[] = [];
  for (const x of CALIB_X) {
    points.push({ x, startMs: t, durMs: CALIB_MS });
    t += CALIB_MS;
  }
  phases.push({ type: "fixation", label: "calibration", points });
  for (const p of PURSUITS) {
    phases.push({ type: "fixation", label: "attente", points: [{ x: 0.5, startMs: t, durMs: WAIT_MS }] });
    t += WAIT_MS;
    const durationMs = (1000 * p.cycles) / p.freqHz;
    phases.push({
      type: "pursuit",
      label: p.label,
      waveform: "sine",
      freqHz: p.freqHz,
      center: 0.5,
      amplitude: 0.5,
      startMs: t,
      durationMs,
    });
    t += durationMs;
  }
  t += 300;
  mark(t);
  t += MARK_SPAN + GAP_MS;
  const { steps, end } = saccadeSteps(seed, t);
  phases.push({ type: "saccade", label: "sauts", steps, endMs: end });
  t = end + 300;
  if (hold) {
    for (const [side, x] of [
      ["left", 0.75],
      ["right", 0.25],
    ] as const) {
      phases.push({
        type: "hold",
        label: side === "left" ? "tête à gauche" : "tête à droite",
        headTurn: side,
        turnMs: HOLD_TURN_MS,
        points: [{ x, startMs: t + HOLD_TURN_MS, durMs: HOLD_MS }],
      });
      t += HOLD_TURN_MS + HOLD_MS + HOLD_REST_MS;
    }
    t += RETURN_MS;
  }
  mark(t);
  t += MARK_SPAN;
  return { protocolVersion: PROTOCOL_VERSION, seed, markers, phases, durationMs: t };
}

/** Segment d'affichage : cible immobile (f = 0) ou sinusoïde, sur [t0, t1). */
export interface DisplaySegment {
  t0: number;
  t1: number;
  x: number;
  amp: number;
  f: number;
}
export interface DisplayPlan {
  segments: DisplaySegment[];
  dark: Array<[number, number]>;
  prompts: Array<{ t0: number; t1: number; text: string; arrow: "left" | "right" | "front" | null }>;
  durationMs: number;
}

/** Aplati la chronologie pour la boucle d'affichage (recherche simple, sans allocation). */
export function displayPlan(tl: Timeline): DisplayPlan {
  const raw: DisplaySegment[] = [];
  const prompts: DisplayPlan["prompts"] = [];
  let lastHoldEnd: number | null = null;
  for (const ph of tl.phases) {
    if (ph.type === "pursuit") {
      raw.push({ t0: ph.startMs, t1: ph.startMs + ph.durationMs, x: ph.center, amp: ph.amplitude, f: ph.freqHz });
    } else if (ph.type === "saccade") {
      ph.steps.forEach((s, i) => {
        raw.push({ t0: s.startMs, t1: ph.steps[i + 1]?.startMs ?? ph.endMs, x: s.x, amp: 0, f: 0 });
      });
    } else {
      for (const p of ph.points) {
        const lead = ph.type === "hold" ? ph.turnMs : 0;
        raw.push({ t0: p.startMs - lead, t1: p.startMs + (p.durMs ?? 0), x: p.x, amp: 0, f: 0 });
        if (ph.type === "hold") {
          const left = ph.headTurn === "left";
          prompts.push({
            t0: p.startMs - lead,
            t1: p.startMs - 200,
            text: left ? "Tourne la tête à GAUCHE, garde les yeux sur le point" : "Tourne la tête à DROITE, garde les yeux sur le point",
            arrow: ph.headTurn,
          });
          lastHoldEnd = p.startMs + (p.durMs ?? 0);
        }
      }
    }
  }
  if (lastHoldEnd != null) {
    raw.push({ t0: lastHoldEnd, t1: tl.durationMs, x: 0.5, amp: 0, f: 0 });
    prompts.push({ t0: lastHoldEnd + 100, t1: lastHoldEnd + 1900, text: "Reviens de face", arrow: "front" });
  }
  // comble les trous : la cible attend à la première position du segment suivant
  raw.sort((a, b) => a.t0 - b.t0);
  const segments: DisplaySegment[] = [];
  let t = 0;
  let x = raw[0]?.x ?? 0.5;
  for (const s of raw) {
    if (s.t0 > t) segments.push({ t0: t, t1: s.t0, x, amp: 0, f: 0 });
    segments.push(s);
    t = s.t1;
    x = s.x;
  }
  if (t < tl.durationMs) segments.push({ t0: t, t1: tl.durationMs, x, amp: 0, f: 0 });
  return {
    segments,
    dark: tl.markers.map((m) => [m.scheduledMs, m.scheduledMs + m.durationMs]),
    prompts,
    durationMs: tl.durationMs,
  };
}

/**
 * Ce que l'écran doit afficher à l'instant t : position de la cible, écran sombre ou non, numéro
 * du segment. Exécutée à chaque image sur le fil d'affichage du téléphone (directive « worklet »).
 */
export function stimulusAt(plan: DisplayPlan, t: number, hint: number): { x: number; dark: boolean; seg: number } {
  "worklet";
  const segs = plan.segments;
  let i = hint >= 0 && hint < segs.length && segs[hint].t0 <= t ? hint : 0;
  while (i < segs.length - 1 && t >= segs[i].t1) i++;
  const s = segs[i];
  const x = s.f > 0 ? s.x + s.amp * Math.sin((2 * Math.PI * s.f * (Math.min(t, s.t1) - s.t0)) / 1000) : s.x;
  let dark = false;
  for (let k = 0; k < plan.dark.length; k++) {
    if (t >= plan.dark[k][0] && t < plan.dark[k][1]) {
      dark = true;
      break;
    }
  }
  return { x, dark, seg: i };
}

/**
 * Remplace les instants PRÉVUS par les instants RÉELS d'affichage relevés image par image
 * (l'écran ne change qu'à ses propres rafraîchissements : 8 à 17 ms de quantification).
 */
export function applyActualTimes(
  tl: Timeline,
  plan: DisplayPlan,
  darkOn: number[],
  darkOff: number[],
  segOn: number[],
): Timeline {
  const near = (v: number | undefined, planned: number) => (v != null && Math.abs(v - planned) < 60 ? v : planned);
  const markers = tl.markers.map((m, k) => {
    const on = near(darkOn[k], m.scheduledMs);
    const off = near(darkOff[k], m.scheduledMs + m.durationMs);
    return { ...m, scheduledMs: on, durationMs: off - on };
  });
  const actual = new Map<number, number>();
  plan.segments.forEach((s, i) => {
    const v = segOn[i];
    if (v != null && v >= 0 && Math.abs(v - s.t0) < 60) actual.set(s.t0, v);
  });
  const fix = (t: number) => actual.get(t) ?? t;
  const phases = tl.phases.map((ph): ProtocolPhase => {
    if (ph.type === "saccade") return { ...ph, steps: ph.steps.map((s) => ({ ...s, startMs: fix(s.startMs) })) };
    if (ph.type === "fixation") return { ...ph, points: ph.points.map((p) => ({ ...p, startMs: fix(p.startMs) })) };
    return ph; // poursuite : la position est calculée à l'instant exact de chaque image
  });
  return { ...tl, markers, phases };
}

/** Étapes lisibles, pour l'écran d'explication et la barre d'avancement. */
export function steps(tl: Timeline): Array<{ label: string; t0: number; t1: number }> {
  const out: Array<{ label: string; t0: number; t1: number }> = [];
  for (const ph of tl.phases) {
    if (ph.type === "fixation" && ph.label === "calibration") {
      out.push({ label: "Repères", t0: 0, t1: ph.points[ph.points.length - 1].startMs + CALIB_MS });
    } else if (ph.type === "pursuit") {
      out.push({ label: ph.label === "lente" ? "Poursuite lente" : "Poursuite rapide", t0: ph.startMs, t1: ph.startMs + ph.durationMs });
    } else if (ph.type === "saccade") {
      out.push({ label: "Sauts", t0: ph.steps[0].startMs, t1: ph.endMs });
    } else if (ph.type === "hold") {
      const p = ph.points[0];
      out.push({ label: ph.headTurn === "left" ? "Tête à gauche" : "Tête à droite", t0: p.startMs - ph.turnMs, t1: p.startMs + (p.durMs ?? 0) });
    }
  }
  return out;
}
