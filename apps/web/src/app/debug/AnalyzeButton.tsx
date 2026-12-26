"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";

export function AnalyzeButton({ id, keyParam, busy }: { id: string; keyParam: string; busy: boolean }) {
  const router = useRouter();
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <button
        disabled={sending || busy}
        onClick={async () => {
          setSending(true);
          setError(null);
          try {
            const r = await fetch(`/api/captures/${encodeURIComponent(id)}/analyze?key=${keyParam}`, { method: "POST" });
            if (!r.ok) throw new Error(`le serveur répond ${r.status}`);
            router.refresh();
          } catch (e) {
            setError(e instanceof Error ? e.message : "échec");
          } finally {
            setSending(false);
          }
        }}
        className="rounded-lg bg-white/5 px-3 py-2 text-sm font-semibold text-zinc-200 ring-1 ring-white/10 hover:bg-white/10 disabled:opacity-50"
      >
        {busy ? "Analyse en cours…" : "Refaire l'analyse"}
      </button>
      {error && <span className="text-sm text-red-300">{error}</span>}
    </>
  );
}
