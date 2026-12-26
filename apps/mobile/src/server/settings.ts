import { useCallback, useEffect, useState } from "react";
import { Platform } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import Constants from "expo-constants";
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
  if (!q.url || !/^https?:\/\//.test(q.url)) return null;
  return { url: q.url.replace(/\/+$/, ""), key: q.key ?? "" };
}

export async function getServer(): Promise<ServerSettings | null> {
  try {
    const raw = await readRaw();
    if (raw) return JSON.parse(raw) as ServerSettings;
  } catch {
    /* illisible : traité comme non configuré */
  }
  const extra = Constants.expoConfig?.extra as { apiBaseUrl?: string; debugKey?: string } | undefined;
  return extra?.apiBaseUrl ? { url: extra.apiBaseUrl.replace(/\/+$/, ""), key: extra.debugKey ?? "" } : null;
}

export async function setServer(s: ServerSettings | null): Promise<void> {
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
