"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import type { CaptureContext } from "@valk/shared";

/** Édition inline du contexte d'une capture (state/verres/heures/BAC). */
export function ContextEditor({
  id,
  keyParam,
  current,
}: {
  id: string;
  keyParam: string;
  current: CaptureContext | null;
}) {
  const router = useRouter();
  const [state, setState] = useState<CaptureContext["state"]>(current?.state ?? "sober");
  const [drinks, setDrinks] = useState(current?.drinks?.toString() ?? "");
  const [hoursAwake, setHoursAwake] = useState(current?.hoursAwake?.toString() ?? "");
  const [bac, setBac] = useState(current?.bacBreathalyzer?.toString() ?? "");
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    const body: CaptureContext = { state };
    if (drinks) body.drinks = Number(drinks);
    if (hoursAwake) body.hoursAwake = Number(hoursAwake);
    if (bac) body.bacBreathalyzer = Number(bac);
    if (current?.localHour != null) body.localHour = current.localHour;
    try {
      await fetch(`/api/captures/${encodeURIComponent(id)}/context?key=${keyParam}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      });
      router.refresh();
    } finally {
      setBusy(false);
    }
  };

  const inp = "w-14 rounded bg-black/40 px-1 py-0.5 text-zinc-200 ring-1 ring-white/10";
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
      <select
        value={state}
        onChange={(e) => setState(e.target.value as CaptureContext["state"])}
        className="rounded bg-black/40 px-1 py-0.5 text-zinc-200 ring-1 ring-white/10"
      >
        <option value="sober">Sobre</option>
        <option value="test">Test</option>
        <option value="fatigue">Fatigue</option>
      </select>
      <input value={drinks} onChange={(e) => setDrinks(e.target.value)} placeholder="verres" className={inp} />
      <input value={hoursAwake} onChange={(e) => setHoursAwake(e.target.value)} placeholder="h éveil" className={inp} />
      <input value={bac} onChange={(e) => setBac(e.target.value)} placeholder="BAC%" className={inp} />
      <button
        onClick={save}
        disabled={busy}
        className="rounded bg-violet-500/20 px-2 py-0.5 text-violet-200 ring-1 ring-violet-500/30 disabled:opacity-50"
      >
        {busy ? "…" : "maj contexte"}
      </button>
    </div>
  );
}
