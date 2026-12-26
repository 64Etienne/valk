import Link from "next/link";
import { headers } from "next/headers";
import QRCode from "qrcode";
import { isAuthorizedKey } from "@/lib/observability/auth";
import { getStore } from "@/lib/observability/db";
import { isBaseline, toView, type CaptureView } from "@/lib/analysis/view";
import { FEATURES, MIN_BASELINE, type DeviationItem } from "@/lib/analysis/deviation";
import { verdictText, type Tone } from "@/lib/analysis/verdict-text";
import type { AnalysisReport } from "@/lib/analysis/report";
import { AnalyzeButton } from "./AnalyzeButton";
import { AutoRefresh } from "./AutoRefresh";
import { ContextEditor } from "./ContextEditor";
import { GazeTrace } from "./GazeTrace";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const LEVEL_STYLES: Record<string, string> = {
  trace: "text-zinc-400",
  debug: "text-sky-300",
  info: "text-emerald-300",
  warn: "text-amber-300",
  error: "text-red-300",
};
const TONE: Record<Tone, { dot: string; text: string; ring: string }> = {
  ok: { dot: "bg-emerald-400", text: "text-emerald-300", ring: "ring-emerald-500/40" },
  warn: { dot: "bg-amber-400", text: "text-amber-300", ring: "ring-amber-500/40" },
  bad: { dot: "bg-red-400", text: "text-red-300", ring: "ring-red-500/40" },
  info: { dot: "bg-violet-400", text: "text-violet-300", ring: "ring-violet-500/40" },
};
const STATE = { sober: "Sobre", test: "Test", fatigue: "Fatigue" } as const;
const card = "rounded-2xl bg-[#15151f] p-5 ring-1 ring-white/10";

const date = (ms: number) =>
  new Date(ms).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Paris" });
const fr = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toFixed(d).replace(".", ","));

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <main className="min-h-screen bg-[#0b0b12] text-zinc-200">
      <meta name="referrer" content="no-referrer" />
      <div className="mx-auto max-w-6xl px-4 pt-8 pb-28 sm:px-6">{children}</div>
    </main>
  );
}

function Unauthorized() {
  return (
    <Shell>
      <div className={`${card} mx-auto mt-24 max-w-md text-center`}>
        <p className="text-lg font-semibold">Clé requise</p>
        <p className="mt-2 text-sm text-zinc-400">
          Ajoute <code className="rounded bg-black/40 px-1.5 py-0.5 text-violet-300">?key=…</code> à l&apos;adresse, avec la valeur de{" "}
          <code>VALK_DEBUG_KEY</code>.
        </p>
      </div>
    </Shell>
  );
}

/** Écart à la normale : centre = moyenne personnelle, zone claire = variations habituelles (±1,64 σ). */
function Gauge({ z }: { z: number }) {
  const p = Math.max(-4, Math.min(4, z));
  const tone = z > 2.33 ? "bg-red-400" : z > 1.64 ? "bg-amber-400" : "bg-emerald-400";
  return (
    <div className="relative h-3 w-full min-w-32 rounded-full bg-black/40" title={`écart : ${fr(z, 1)}`}>
      <div className="absolute inset-y-0 left-[30.3%] w-[39.4%] rounded-full bg-white/10" />
      <div className={`absolute top-0 h-3 w-3 -translate-x-1/2 rounded-full ring-2 ring-[#15151f] ${tone}`} style={{ left: `${50 + p * 12}%` }} />
    </div>
  );
}

function change(i: DeviationItem): string {
  if (i.change == null) return "";
  const s = i.change >= 0 ? "+" : "−";
  return i.relative ? `${s}${Math.abs(100 * i.change).toFixed(0)} %` : `${s}${fr(Math.abs(i.change))}${i.unit.startsWith("°") ? "" : " "}${i.unit}`;
}

function Measures({ view }: { view: CaptureView }) {
  const items = view.deviation?.items ?? [];
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[34rem] text-sm">
        <thead>
          <tr className="text-left text-xs text-zinc-400">
            <th className="py-2 pr-4 font-medium">Mesure</th>
            <th className="py-2 pr-4 text-right font-medium">Séance</th>
            <th className="py-2 pr-4 text-right font-medium">Ta normale</th>
            <th className="py-2 pr-4 text-right font-medium">Écart</th>
            <th className="w-1/3 py-2 font-medium">Vers la droite : sens d&apos;une altération</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {items.map((i) => (
            <tr key={i.key} className="border-t border-white/5">
              <td className="py-3 pr-4 text-zinc-100">{i.label}</td>
              <td className="py-3 pr-4 text-right font-semibold text-white">
                {fr(i.value, i.unit === "ms" ? 0 : 2)}
                {i.value != null && (i.unit.startsWith("°") ? i.unit : ` ${i.unit}`)}
              </td>
              <td className="py-3 pr-4 text-right text-zinc-300">
                {i.mean != null ? `${fr(i.mean, i.unit === "ms" ? 0 : 2)} ± ${fr(i.sd, i.unit === "ms" ? 0 : 2)}` : "—"}
              </td>
              <td className="py-3 pr-4 text-right text-zinc-300">{change(i) || "—"}</td>
              <td className="py-3">{i.z != null ? <Gauge z={i.z} /> : <span className="text-zinc-400">à venir ({i.n}/{MIN_BASELINE})</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Technical({ r }: { r: AnalysisReport }) {
  const cells: [string, string][] = [
    ["Bruit par image", `${fr(r.noiseDeg)}°`],
    ["Synchronisation", r.sync.status === "verified" ? `± ${fr(r.sync.uncertaintyMs, 1)} ms` : "non trouvée"],
    ["Distance", r.distanceMm != null ? `${(r.distanceMm / 10).toFixed(0)} cm` : "—"],
    ["Vidéo", `${r.video.width} × ${r.video.height}, ${fr(r.video.fps, 0)} i/s`],
    ["Calibration", r.calibration.map((c) => (c?.source === "capture" ? `R² ${fr(c.r2, 3)}` : (c?.source ?? "—"))).join(" · ")],
    ["Échelle / théorie", r.calibration.map((c) => fr(c?.scaleVsPhysics)).join(" · ")],
    ["Signal", r.signal === "pccr" ? "iris − reflet" : r.signal === "limbe" ? "iris seul (secours)" : "—"],
    ["Clignements", r.vigilance?.blinkRate != null ? `${fr(r.vigilance.blinkRate, 0)} / min` : "—"],
  ];
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
      {cells.map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs text-zinc-400">{k}</dt>
          <dd className="mt-0.5 text-zinc-100">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export default async function SuiviPage({ searchParams }: { searchParams: Promise<{ key?: string; s?: string; sid?: string }> }) {
  const { key, s, sid } = await searchParams;
  if (!isAuthorizedKey(key)) return <Unauthorized />;

  const store = getStore();
  const captures = store.listCaptures();
  const views = captures.map((c) => toView(c, captures));
  const selected = views.find((v) => v.id === s) ?? views[0] ?? null;
  const report = selected ? (captures.find((c) => c.id === selected.id)?.report ?? null) : null;
  const series = selected ? store.getSeries(selected.id) : null;
  const refs = captures.filter(isBaseline);
  const sessions = store.listSessions();
  const logs = sid ? store.getSessionLogs(sid) : [];
  const k = encodeURIComponent(key ?? "");
  const working = views.some((v) => v.job.status === "queued" || v.job.status === "running");

  const h = await headers();
  const host = h.get("x-forwarded-host") ?? h.get("host") ?? "";
  const publicUrl = process.env.VALK_PUBLIC_URL || `${h.get("x-forwarded-proto") ?? "http"}://${host}`;
  const secure = publicUrl.startsWith("https://");
  const qr = secure
    ? await QRCode.toDataURL(`valk://serveur?url=${encodeURIComponent(publicUrl)}&key=${k}`, { margin: 1, width: 480 })
    : null;
  const v = selected ? verdictText(selected) : null;

  return (
    <Shell>
      <AutoRefresh active={working} />
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-extrabold tracking-tight">Valk, suivi</h1>
        <div className="flex items-center gap-2">
          <a className="rounded-lg bg-white/5 px-3 py-2 text-sm ring-1 ring-white/10 hover:bg-white/10" href={`/api/corpus?key=${k}&format=csv`}>
            Exporter (CSV)
          </a>
          <details className="relative">
            <summary className="cursor-pointer list-none rounded-lg bg-violet-600 px-3 py-2 text-sm font-semibold text-white hover:bg-violet-500">
              Relier le téléphone
            </summary>
            <div className={`${card} absolute right-0 z-10 mt-2 w-72 shadow-2xl`}>
              {qr ? (
                <>
                  {/* eslint-disable-next-line @next/next/no-img-element -- image générée en mémoire */}
                  <img src={qr} alt="QR code de connexion" className="w-full rounded-xl" />
                  <p className="mt-3 text-sm text-zinc-300">Dans l&apos;app : « Scanner le QR code ». Ce code contient ta clé, ne le partage pas.</p>
                </>
              ) : (
                <p className="text-sm text-amber-300">
                  Ouvre cette page par son adresse publique en https, ou règle VALK_PUBLIC_URL : la clé ne doit pas circuler en clair.
                </p>
              )}
            </div>
          </details>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[19rem_minmax(0,1fr)]">
        <aside className="space-y-4">
          <section className={card}>
            <div className="flex items-baseline justify-between">
              <h2 className="font-semibold">Référence sobre</h2>
              <span className={refs.length >= MIN_BASELINE ? "text-emerald-300" : "text-amber-300"}>
                {refs.length >= MIN_BASELINE ? `${refs.length} séances` : `${refs.length} sur ${MIN_BASELINE}`}
              </span>
            </div>
            <p className="mt-2 text-sm text-zinc-400">
              {refs.length >= MIN_BASELINE
                ? "Comparaison active. Plus fine jusqu'à 8 séances."
                : `Encore ${MIN_BASELINE - refs.length} séance(s) « Sobre » à faire, à des jours différents.`}
            </p>
          </section>
          <section>
            <h2 className="mb-2 px-1 text-sm font-semibold text-zinc-400">Séances ({views.length})</h2>
            {views.length === 0 && <p className={`${card} text-sm text-zinc-400`}>Aucune séance. Relie ton téléphone puis lance un test.</p>}
            <ul className="space-y-2">
              {views.map((c) => {
                const t = verdictText(c);
                const on = c.id === selected?.id;
                return (
                  <li key={c.id}>
                    <Link
                      href={`/debug?key=${k}&s=${encodeURIComponent(c.id)}`}
                      aria-current={on ? "true" : undefined}
                      className={`flex items-center gap-3 rounded-xl px-4 py-3 ring-1 transition ${on ? "bg-violet-500/15 ring-violet-500/50" : "bg-[#15151f] ring-white/10 hover:bg-white/10"}`}
                    >
                      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${TONE[t.tone].dot}`} />
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-semibold text-zinc-100">{t.title}</span>
                        <span className="block text-xs text-zinc-400">
                          {date(c.createdAt)} · {c.context ? STATE[c.context.state] : "sans étiquette"}
                        </span>
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        </aside>

        <div className="min-w-0 space-y-6">
          {selected && v && (
            <>
              <section className={`rounded-2xl bg-[#15151f] p-5 ring-2 ${TONE[v.tone].ring}`}>
                <p className={`text-2xl font-bold ${TONE[v.tone].text}`}>{v.title}</p>
                <p className="mt-1 text-zinc-300">{v.detail}</p>
                {selected.notes.map((n) => (
                  <p key={n} className="mt-2 text-sm text-amber-300">
                    {n}
                  </p>
                ))}
                {(selected.quality?.issues ?? []).length > 0 && (
                  <ul className="mt-4 space-y-2 text-sm">
                    {selected.quality!.issues.map((i) => (
                      <li key={i.code}>
                        <span className="text-zinc-100">{i.message}</span>
                        <span className="block text-zinc-400">→ {i.fix}</span>
                      </li>
                    ))}
                  </ul>
                )}
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <AnalyzeButton id={selected.id} keyParam={k} busy={selected.job.status === "queued" || selected.job.status === "running"} />
                  <a className="rounded-lg bg-white/5 px-3 py-2 text-sm font-semibold ring-1 ring-white/10 hover:bg-white/10" href={`/api/captures/${encodeURIComponent(selected.id)}/clip?key=${k}`}>
                    Voir la vidéo
                  </a>
                  {report && (
                    <a className="rounded-lg bg-white/5 px-3 py-2 text-sm font-semibold ring-1 ring-white/10 hover:bg-white/10" href={`/api/captures/${encodeURIComponent(selected.id)}/overlay?key=${k}`}>
                      Voir ce que l&apos;analyse a mesuré
                    </a>
                  )}
                </div>
              </section>

              {selected.deviation && selected.quality?.usable && FEATURES.some((f) => report?.features[f.key] != null) && (
                <section className={card}>
                  <h2 className="mb-2 font-semibold">Mesures</h2>
                  <Measures view={selected} />
                </section>
              )}
              {series && (
                <section className={card}>
                  <h2 className="mb-3 font-semibold">Ce que tes yeux ont suivi</h2>
                  <GazeTrace key={selected.id} series={series} />
                </section>
              )}
              {report?.ok && (
                <section className={card}>
                  <h2 className="mb-3 font-semibold">Qualité de la mesure</h2>
                  <Technical r={report} />
                </section>
              )}
              <section className={card}>
                <h2 className="mb-3 font-semibold">Étiquettes de la séance</h2>
                <ContextEditor key={selected.id} id={selected.id} keyParam={k} current={selected.context} />
              </section>
            </>
          )}

          <details className={card} open={!!sid}>
            <summary className="cursor-pointer font-semibold">Journal technique de l&apos;app ({sessions.length})</summary>
            <ul className="mt-3 flex flex-wrap gap-2">
              {sessions.slice(0, 20).map((x) => (
                <li key={x.sessionId}>
                  <Link
                    href={`/debug?key=${k}&sid=${encodeURIComponent(x.sessionId)}`}
                    className={`block rounded-lg px-3 py-1.5 text-xs ring-1 ${x.sessionId === sid ? "bg-violet-500/20 ring-violet-500/50" : "bg-black/30 ring-white/10 hover:bg-white/10"}`}
                  >
                    {date(x.lastSeen)} · {x.logCount} lignes
                  </Link>
                </li>
              ))}
              {sessions.length === 0 && <li className="text-sm text-zinc-400">Aucun journal reçu.</li>}
            </ul>
            {sid && (
              <div className="mt-4 max-h-96 overflow-auto rounded-xl bg-black/40 p-3 font-mono text-xs">
                {logs.map((l) => (
                  <p key={l.id} className="py-0.5">
                    <span className="text-zinc-500">{new Date(l.tsWall).toLocaleTimeString("fr-FR", { timeZone: "Europe/Paris" })}</span>{" "}
                    <span className={LEVEL_STYLES[l.level]}>{l.level}</span> <span className="text-zinc-400">{l.category}</span>{" "}
                    <span className="text-zinc-100">{l.message}</span>{" "}
                    {l.data !== undefined && <span className="break-all text-zinc-400">{JSON.stringify(l.data)}</span>}
                  </p>
                ))}
                {logs.length === 0 && <p className="text-zinc-400">Journal vide.</p>}
              </div>
            )}
          </details>
        </div>
      </div>
    </Shell>
  );
}
