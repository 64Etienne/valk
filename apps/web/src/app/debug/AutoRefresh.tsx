"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";

/** Recharge les données tant qu'une analyse est en cours. */
export function AutoRefresh({ active }: { active: boolean }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(t);
  }, [active, router]);
  return null;
}
