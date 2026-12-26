"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import type { CaptureContext } from "@valk/shared";

const num = (s: string) => {
  const v = Number(s.replace(",", "."));
  return s.trim() && Number.isFinite(v) && v >= 0 ? v : undefined;
};

/** Étiquettes d'une séance. L'éthylotest se saisit en g/L (affichage français), stocké en % (÷ 10). */
export function ContextEditor({ id, keyParam, current }: { id: string; keyParam: string; current: CaptureContext | null }) {
  const router = useRouter();
  const [state, setState] = useState<CaptureContext["state"] | "">(current?.state ?? "");
  const [drinks, setDrinks] = useState(current?.drinks?.toString() ?? "");
  const [hoursAwake, setHoursAwake] = useState(current?.hoursAwake?.toString() ?? "");
  const [gl, setGl] = useState(current?.bacBreathalyzer != null ? String(Math.round(current.bacBreathalyzer * 1000) / 100) : "");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    if (!state) return;
    setBusy(true);
    setMsg(null);
    const g = num(gl);
    const body: CaptureContext = {
      ...(current ?? {}),
      state,
      drinks: num(drinks),
      hoursAwake: num(hoursAwake),
      bacBreathalyzer: g != null ? g / 10 : undefined,
    };
    try {
      const r = await fetch(`/api/captures/${encodeURIComponent(id)}/context?key=${keyParam}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error();
      setMsg("Enregistré.");
      router.refresh();
    } catch {
      setMsg("Échec de l'enregistrement.");
    } finally {
      setBusy(false);
    }
  };

  const inp = "h-10 w-full rounded-lg bg-black/40 px-3 text-sm text-zinc-100 ring-1 ring-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500";
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <label className="text-xs text-zinc-400">
        État
        <select value={state} onChange={(e) => setState(e.target.value as CaptureContext["state"])} className={`${inp} mt-1`}>
          <option value="" disabled>
            Choisir…
          </option>
          <option value="sober">Sobre</option>
          <option value="test">Test</option>
          <option value="fatigue">Fatigue</option>
        </select>
      </label>
      <label className="text-xs text-zinc-400">
        Verres bus
        <input inputMode="decimal" value={drinks} onChange={(e) => setDrinks(e.target.value)} className={`${inp} mt-1`} />
      </label>
      <label className="text-xs text-zinc-400">
        Heures d&apos;éveil
        <input inputMode="decimal" value={hoursAwake} onChange={(e) => setHoursAwake(e.target.value)} className={`${inp} mt-1`} />
      </label>
      <label className="text-xs text-zinc-400">
        Éthylotest (g/L de sang)
        <input inputMode="decimal" value={gl} onChange={(e) => setGl(e.target.value)} className={`${inp} mt-1`} />
      </label>
      <div className="col-span-full flex items-center gap-3">
        <button
          onClick={save}
          disabled={busy || !state}
          className="rounded-lg bg-violet-600 px-4 py-2 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
        >
          {busy ? "Enregistrement…" : "Enregistrer"}
        </button>
        {msg && <span className="text-sm text-zinc-300">{msg}</span>}
      </div>
    </div>
  );
}
