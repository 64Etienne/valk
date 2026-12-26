import { useCallback, useEffect, useState } from "react";
import { Platform } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as SecureStore from "expo-secure-store";

/**
 * Adresse et clé du serveur personnel. Elles vivent UNIQUEMENT sur le téléphone (trousseau iOS),
 * jamais dans le dépôt ni dans le paquet publié : on les saisit en scannant le QR code de la page
 * de suivi. (Avant, elles étaient écrites dans app.json, donc visibles dans le dépôt public.)
 */
export interface ServerSettings {
  url: string;
  key: string;
}
const KEY = "valk.server";

async function readRaw(): Promise<string | null> {
  if (Platform.OS === "web") return AsyncStorage.getItem(KEY);
  return SecureStore.getItemAsync(KEY);
}
async function writeRaw(v: string | null): Promise<void> {
  if (Platform.OS === "web") {
    await (v == null ? AsyncStorage.removeItem(KEY) : AsyncStorage.setItem(KEY, v));
    return;
  }
  await (v == null ? SecureStore.deleteItemAsync(KEY) : SecureStore.setItemAsync(KEY, v));
}

/**
 * Adresse acceptable : https obligatoire, car la clé et la vidéo de tes yeux y transitent. http n'est
 * toléré que vers la machine elle-même, et seulement en développement. Renvoie l'origine, ou null.
 */
export function safeServerUrl(text: string): string | null {
  let u: URL;
  try {
    u = new URL(text.trim());
  } catch {
    return null;
  }
  const loopback = u.hostname === "localhost" || u.hostname === "127.0.0.1";
  if (u.protocol !== "https:" && !(__DEV__ && loopback && u.protocol === "http:")) return null;
  return `${u.protocol}//${u.host}${u.pathname.replace(/\/+$/, "")}`;
}

/** Accepte le contenu du QR code (`valk://serveur?url=…&key=…`) ; null si ce n'en est pas un. */
export function parsePairing(text: string): ServerSettings | null {
  const m = /^valk:\/\/serveur\?(.+)$/.exec(text.trim());
  if (!m) return null;
  const q = Object.fromEntries(
    m[1].split("&").map((kv) => {
      const i = kv.indexOf("=");
      return [kv.slice(0, i), decodeURIComponent(kv.slice(i + 1))];
    }),
  ) as { url?: string; key?: string };
  const url = q.url ? safeServerUrl(q.url) : null;
  return url ? { url, key: q.key ?? "" } : null;
}

export async function getServer(): Promise<ServerSettings | null> {
  try {
    const raw = await readRaw();
    const s = raw ? (JSON.parse(raw) as ServerSettings) : null;
    const url = s ? safeServerUrl(s.url) : null;
    if (s && url) return { url, key: s.key };
  } catch {
    /* illisible : traité comme non configuré */
  }
  return null;
}

export async function setServer(s: ServerSettings | null): Promise<void> {
  if (s && !safeServerUrl(s.url)) throw new Error("adresse refusée : https obligatoire");
  await writeRaw(s ? JSON.stringify(s) : null);
}

export function useServer(): { server: ServerSettings | null; ready: boolean; reload: () => void } {
  const [server, set] = useState<ServerSettings | null>(null);
  const [ready, setReady] = useState(false);
  const reload = useCallback(() => {
    void getServer().then((s) => {
      set(s);
      setReady(true);
    });
  }, []);
  useEffect(reload, [reload]);
  return { server, ready, reload };
}
