import type { Features } from "./report";

/**
 * Compare une séance à la ligne de base SOBRE de la même personne.
 *
 * Portage de `tools/vision/valk/stats.py`, qui porte les explications et les sources ; les deux
 * sont vérifiés par le même jeu d'essai (`tools/vision/tests/fixtures/deviation_cases.json`).
 * En bref : t prédictif à variance modérée (peu de séances de référence), score pondéré par l'effet
 * attendu, seuils contrôlés par Monte Carlo. Aucune alcoolémie n'est estimée.
 */
const NU0 = 6;
export const P_ALERT = 0.01;
export const P_WARN = 0.05;
export const MIN_BASELINE = 3;

interface FeatureSpec {
  key: string;
  label: string;
  unit: string;
  direction: 1 | -1;
  effect: number;
  rel: boolean;
  sd0: number;
}
export const FEATURES: readonly FeatureSpec[] = [
  { key: "gainFast", label: "Gain de poursuite rapide", unit: "", direction: -1, effect: 0.195, rel: true, sd0: 0.065 },
  { key: "catchupAmp", label: "Amplitude des rattrapages", unit: "°", direction: 1, effect: 0.4, rel: true, sd0: 0.15 },
  { key: "saccLatency", label: "Temps de réaction des yeux", unit: "ms", direction: 1, effect: 0.0625, rel: true, sd0: 0.06 },
  { key: "holdDrift", label: "Dérive du regard de côté", unit: "°/s", direction: 1, effect: 0.8, rel: false, sd0: 0.4 },
];
const CORR: Record<string, number> = { "gainFast|catchupAmp": 0.5 };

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
  weight?: number;
}
export interface Deviation {
  ready: boolean;
  reason?: string;
  items: DeviationItem[];
  score: number | null;
  p: number | null;
  level: "normal" | "leger" | "net" | null;
  power05?: number;
  profile?: "alcool" | "fatigue" | "indetermine" | null;
  bacEstimate: null;
}

function lgamma(x: number): number {
  const g = [
    676.5203681218851, -1259.1392167224028, 771.32342877765313, -176.61502916214059, 12.507343278686905,
    -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7,
  ];
  if (x < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * x)) - lgamma(1 - x);
  x -= 1;
  let a = 0.99999999999980993;
  const t = x + 7.5;
  for (let i = 0; i < 8; i++) a += g[i] / (x + i + 1);
  return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(a);
}
function betacf(a: number, b: number, x: number): number {
  const tiny = 1e-30;
  const fix = (v: number) => (Math.abs(v) > tiny ? v : tiny);
  let c = 1;
  let d = 1 / fix(1 - ((a + b) * x) / (a + 1));
  let h = d;
  for (let m = 1; m < 300; m++) {
    const m2 = 2 * m;
    let aa = (m * (b - m) * x) / ((a - 1 + m2) * (a + m2));
    d = 1 / fix(1 + aa * d);
    c = 1 + aa / fix(c);
    h *= d * c;
    aa = (-(a + m) * (a + b + m) * x) / ((a + m2) * (a + 1 + m2));
    d = 1 / fix(1 + aa * d);
    c = 1 + aa / fix(c);
    const de = d * c;
    h *= de;
    if (Math.abs(de - 1) < 1e-12) break;
  }
  return h;
}
/** Fonction de répartition de la loi de Student. */
export function tCdf(t: number, nu: number): number {
  const x = nu / (nu + t * t);
  const a = nu / 2;
  const b = 0.5;
  let ib = 1;
  if (x < 1) {
    const bt = Math.exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * Math.log(x) + b * Math.log(1 - x));
    ib = x < (a + 1) / (a + b + 2) ? (bt * betacf(a, b, x)) / a : 1 - (bt * betacf(b, a, 1 - x)) / b;
  }
  const p = 0.5 * ib;
  return t > 0 ? 1 - p : p;
}
/** Quantile normal (Acklam 2003). */
export function normPpf(p0: number): number {
  const p = Math.min(Math.max(p0, 1e-12), 1 - 1e-12);
  const a = [-3.969683028665376e1, 2.209460984245205e2, -2.759285104469687e2, 1.38357751867269e2, -3.066479806614716e1, 2.506628277459239];
  const b = [-5.447609879822406e1, 1.615858368580409e2, -1.556989798598866e2, 6.680131188771972e1, -1.328068155288572e1];
  const c = [-7.784894002430293e-3, -3.223964580411365e-1, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
  const d = [7.784695709041462e-3, 3.224671290700398e-1, 2.445134137142996, 3.754408661907416];
  if (p < 0.02425) {
    const q = Math.sqrt(-2 * Math.log(p));
    return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
  }
  if (p > 1 - 0.02425) return -normPpf(1 - p);
  const q = p - 0.5;
  const r = q * q;
  return (
    ((((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q) /
    (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
  );
}
/** Répartition normale, via la loi gamma incomplète (précision ~1e-12). */
export function normCdf(z: number): number {
  // erfc par fraction continue / série : précision suffisante partout où l'on compare des p
  const x = Math.abs(z) / Math.SQRT2;
  let erfc: number;
  if (x < 2.5) {
    let sum = x;
    let term = x;
    for (let n = 1; n < 200; n++) {
      term *= (-x * x) / n;
      const add = term / (2 * n + 1);
      sum += add;
      if (Math.abs(add) < 1e-17) break;
    }
    erfc = 1 - (2 / Math.sqrt(Math.PI)) * sum;
  } else {
    let f = 0;
    for (let k = 80; k > 0; k--) f = (k / 2) / (x + f);
    erfc = Math.exp(-x * x) / Math.sqrt(Math.PI) / (x + f);
  }
  return z >= 0 ? 1 - erfc / 2 : erfc / 2;
}

function profileOf(items: DeviationItem[], level: Deviation["level"]): Deviation["profile"] {
  if (level === "normal") return null;
  const z = (k: string) => items.find((i) => i.key === k)?.z ?? null;
  const amp = z("catchupAmp");
  const gain = z("gainFast");
  const hold = z("holdDrift");
  if ((amp != null && amp > 1.3) || (hold != null && hold > 2)) return "alcool";
  if (gain != null && gain > 1.6 && amp != null && amp < 0.5 && (hold == null || hold < 1)) return "fatigue";
  return "indetermine";
}

export function compare(baseline: Features[], current: Features): Deviation {
  const items: DeviationItem[] = [];
  const zs: number[] = [];
  const ws: number[] = [];
  const keys: string[] = [];
  for (const f of FEATURES) {
    const ref = baseline.map((b) => b[f.key]).filter((v): v is number => v != null);
    const x = current[f.key] ?? null;
    const n = ref.length;
    if (n < MIN_BASELINE || x == null) {
      items.push({ key: f.key, label: f.label, unit: f.unit, value: x, n, z: null });
      continue;
    }
    const mean = ref.reduce((s, v) => s + v, 0) / n;
    const variance = ref.reduce((s, v) => s + (v - mean) ** 2, 0) / (n - 1);
    const scale = f.rel ? Math.abs(mean) : 1;
    const nu = NU0 + n - 1;
    const sd = Math.sqrt((NU0 * (f.sd0 * scale) ** 2 + (n - 1) * variance) / nu);
    const se = sd * Math.sqrt(1 + 1 / n);
    const z = f.direction * normPpf(tCdf((x - mean) / se, nu));
    const w = (f.effect * scale) / se;
    items.push({
      key: f.key, label: f.label, unit: f.unit, value: x, n, mean, sd, z,
      change: f.rel && mean ? (x - mean) / Math.abs(mean) : x - mean, relative: f.rel, weight: w,
    });
    zs.push(z);
    ws.push(w);
    keys.push(f.key);
  }
  if (zs.length < 2) {
    const nRef = Math.min(...items.map((i) => i.n));
    return {
      ready: false,
      reason: nRef < MIN_BASELINE ? `ligne de base insuffisante (${nRef}/${MIN_BASELINE} séances sobres)` : "trop peu de grandeurs mesurées",
      items, score: null, p: null, level: null, bacEstimate: null,
    };
  }
  let v = 0;
  for (let i = 0; i < keys.length; i++)
    for (let j = 0; j < keys.length; j++)
      v += ws[i] * ws[j] * (i === j ? 1 : (CORR[`${keys[i]}|${keys[j]}`] ?? CORR[`${keys[j]}|${keys[i]}`] ?? 0));
  const score = ws.reduce((s, w, i) => s + w * zs[i], 0) / Math.sqrt(v);
  const p = 1 - normCdf(score);
  const level = p < P_ALERT ? "net" : p < P_WARN ? "leger" : "normal";
  const shift = ws.reduce((s, w) => s + w * w, 0) / Math.sqrt(v);
  return {
    ready: true, items, score, p, level, power05: 1 - normCdf(normPpf(1 - P_ALERT) - shift),
    profile: profileOf(items, level), bacEstimate: null,
  };
}
