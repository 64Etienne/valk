import { useEffect, useState } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import type { CaptureContext } from "@valk/shared";

export type CaptureState = "sober" | "test" | "fatigue";
const KEY = "valk.captureState";

/** État de capture persistant (défaut 'sober' → construit la baseline sans friction). */
export function useCaptureState(): [CaptureState, (s: CaptureState) => void] {
  const [s, setS] = useState<CaptureState>("sober");
  useEffect(() => {
    AsyncStorage.getItem(KEY)
      .then((v) => {
        if (v === "test" || v === "fatigue" || v === "sober") setS(v);
      })
      .catch(() => {});
  }, []);
  const set = (v: CaptureState) => {
    setS(v);
    void AsyncStorage.setItem(KEY, v).catch(() => {});
  };
  return [s, set];
}

export function buildContext(state: CaptureState): CaptureContext {
  return { state, localHour: new Date().getHours() };
}
