"use client";
import { useMemo, useRef, useState } from "react";
import type { Series } from "@/lib/analysis/report";

const W = 920;
const H = 300;
const M = { l: 44, r: 12, t: 12, b: 30 };
const GAZE = "#8b5cf6";
const TARGET = "#d97706";

const NAMES: Record<string, string> = {
  calibration: "Repères",
  lente: "Poursuite lente",
  rapide: "Poursuite rapide",
  sauts: "Sauts",
  poursuite: "Poursuite",
};
const fr = (v: number, d = 1) => v.toFixed(d).replace(".", ",");

/** Regard et cible, étape par étape, en degrés. Les images de clignement sont laissées vides. */
export function GazeTrace({ series }: { series: Series }) {
  const phases = useMemo(() => series.phases.filter((p) => p.label !== "attente"), [series]);
  const [i, setI] = useState(() => Math.max(0, phases.findIndex((p) => p.label === "rapide")));
  const [hover, setHover] = useState<number | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const ph = phases[i];

  const view = useMemo(() => {
    if (!ph) return null;
    const idx = series.t.map((t, k) => k).filter((k) => series.t[k] >= ph.t0 - 200 && series.t[k] <= ph.t1 + 200);
    let lo = Infinity;
    let hi = -Infinity;
    for (const k of idx)
      for (const v of [series.gaze[k], series.target[k]]) if (v != null) [lo, hi] = [Math.min(lo, v), Math.max(hi, v)];
    if (!Number.isFinite(lo)) return null;
    const pad = Math.max(0.6, 0.08 * (hi - lo));
    [lo, hi] = [lo - pad, hi + pad];
    const x = (t: number) => M.l + ((t - ph.t0 + 200) / (ph.t1 - ph.t0 + 400)) * (W - M.l - M.r);
    const y = (v: number) => H - M.b - ((v - lo) / (hi - lo)) * (H - M.t - M.b);
    const path = (vals: (number | null)[]) => {
      let d = "";
      let pen = false;
      for (const k of idx) {
        const v = vals[k];
        if (v == null) pen = false;
        else {
          d += `${pen ? "L" : "M"}${x(series.t[k]).toFixed(1)},${y(v).toFixed(1)}`;
          pen = true;
        }
      }
      return d;
    };
    const span = hi - lo;
    const step = [0.5, 1, 2, 5, 10].find((s) => span / s <= 6) ?? 20;
    const ticks: number[] = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(v);
    return { idx, x, y, gaze: path(series.gaze), target: path(series.target), ticks };
  }, [ph, series]);

  if (!ph || !view) return <p className="text-sm text-zinc-400">Pas de tracé pour cette séance.</p>;

  const move = (clientX: number) => {
    const r = svg.current?.getBoundingClientRect();
    if (!r) return;
    const px = ((clientX - r.left) / r.width) * W;
    let best = view.idx[0];
    for (const k of view.idx) if (Math.abs(view.x(series.t[k]) - px) < Math.abs(view.x(series.t[best]) - px)) best = k;
    setHover(best);
  };
  const hx = hover != null ? view.x(series.t[hover]) : 0;
  const secs = Math.round((ph.t1 - ph.t0) / 1000);
  const every = secs > 20 ? 5 : secs > 8 ? 2 : 1;

  return (
    <div>
      <div className="mb-3 flex flex-wrap gap-2" role="tablist" aria-label="Étape du test">
        {phases.map((p, k) => (
          <button
            key={`${p.label}-${p.t0}`}
            role="tab"
            aria-selected={k === i}
            onClick={() => {
              setI(k);
              setHover(null);
            }}
            className={`rounded-full px-3 py-1.5 text-sm ring-1 transition ${
              k === i ? "bg-violet-600 text-white ring-violet-600" : "bg-white/5 text-zinc-300 ring-white/10 hover:bg-white/10"
            }`}
          >
            {NAMES[p.label] ?? p.label.charAt(0).toUpperCase() + p.label.slice(1)}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto">
      <div className="relative min-w-[36rem]">
        <svg
          ref={svg}
          viewBox={`0 0 ${W} ${H}`}
          className="w-full touch-pan-x select-none"
          role="img"
          aria-label={`Position du regard et de la cible pendant l'étape ${NAMES[ph.label] ?? ph.label}`}
          onPointerMove={(e) => move(e.clientX)}
          onPointerLeave={() => setHover(null)}
        >
          {view.ticks.map((v) => (
            <g key={v}>
              <line x1={M.l} x2={W - M.r} y1={view.y(v)} y2={view.y(v)} stroke="#262635" strokeWidth={1} />
              <text x={M.l - 8} y={view.y(v) + 4} textAnchor="end" fontSize={12} fill="#a1a1b5">
                {fr(v, v % 1 ? 1 : 0)}°
              </text>
            </g>
          ))}
          {Array.from({ length: Math.floor(secs / every) + 1 }, (_, k) => k * every).map((s) => (
            <text key={s} x={view.x(ph.t0 + 1000 * s)} y={H - 8} textAnchor="middle" fontSize={12} fill="#a1a1b5">
              {s} s
            </text>
          ))}
          <path d={view.target} fill="none" stroke={TARGET} strokeWidth={2} strokeLinejoin="round" />
          <path d={view.gaze} fill="none" stroke={GAZE} strokeWidth={2} strokeLinejoin="round" />
          {hover != null && (
            <g>
              <line x1={hx} x2={hx} y1={M.t} y2={H - M.b} stroke="#8a8aa0" strokeWidth={1} />
              {(["target", "gaze"] as const).map((k) => {
                const v = series[k][hover];
                return v == null ? null : (
                  <circle key={k} cx={hx} cy={view.y(v)} r={5} fill={k === "gaze" ? GAZE : TARGET} stroke="#15151f" strokeWidth={2} />
                );
              })}
            </g>
          )}
        </svg>
        {hover != null && (
          <div
            className="pointer-events-none absolute top-2 rounded-lg bg-zinc-900 px-3 py-2 text-xs text-zinc-300 shadow-lg ring-1 ring-white/15"
            style={hx > W / 2 ? { right: `${100 - (100 * hx) / W + 1.5}%` } : { left: `${(100 * hx) / W + 1.5}%` }}
          >
            <p>
              <b className="text-white">{series.gaze[hover] != null ? `${fr(series.gaze[hover]!)}°` : "œil fermé"}</b> regard
            </p>
            <p>
              <b className="text-white">{series.target[hover] != null ? `${fr(series.target[hover]!)}°` : "—"}</b> cible
            </p>
            <p className="text-zinc-400">{fr((series.t[hover] - ph.t0) / 1000, 2)} s</p>
          </div>
        )}
      </div>
      </div>
      <div className="mt-1 flex gap-5 text-sm text-zinc-300">
        <span className="flex items-center gap-2">
          <span className="h-0.5 w-5 rounded" style={{ background: GAZE }} /> Regard mesuré
        </span>
        <span className="flex items-center gap-2">
          <span className="h-0.5 w-5 rounded" style={{ background: TARGET }} /> Cible à l&apos;écran
        </span>
      </div>
    </div>
  );
}
