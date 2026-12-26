import { useEffect, useMemo, useRef, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import Animated, { useAnimatedStyle, useFrameCallback, useSharedValue } from "react-native-reanimated";
import { scheduleOnRN } from "react-native-worklets";
import { displayPlan, stimulusAt, type Timeline } from "@valk/shared";

export const LIGHT = "#f5f5f7";
const DOT = 28;

export interface DisplayLog {
  darkOn: number[];
  darkOff: number[];
  segOn: number[];
  frames: { n: number; maxGapMs: number; late: number };
}

interface UiLog {
  darkOn: number[];
  darkOff: number[];
  segOn: number[];
  n: number;
  maxGap: number;
  late: number;
}
/** Emplacement du journal dans la mémoire du fil d'affichage. */
type UiGlobal = { __valkLog?: UiLog };

/**
 * Affiche le protocole. Tout se décide dans UNE boucle, sur le fil d'affichage, à partir de
 * l'horodatage de chaque image : la cible, les flashs et les instants enregistrés partagent donc la
 * même horloge, et le délai d'affichage (constant) s'annule entre flashs et cible.
 */
export function StimulusView({
  timeline,
  travelPt,
  active,
  onDone,
}: {
  timeline: Timeline;
  travelPt: number;
  active: boolean;
  onDone: (log: DisplayLog) => void;
}) {
  const plan = useMemo(() => displayPlan(timeline), [timeline]);
  const running = useSharedValue(false);
  const start = useSharedValue(-1);
  const x = useSharedValue(plan.segments[0].x);
  const dark = useSharedValue(false);
  const seg = useSharedValue(-1);
  const last = useSharedValue(-1);
  const [prompt, setPrompt] = useState<{ text: string; arrow: string | null } | null>(null);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const done = useRef(onDone);
  done.current = onDone;

  const armPrompts = () => {
    for (const p of plan.prompts) {
      timers.current.push(setTimeout(() => setPrompt({ text: p.text, arrow: p.arrow }), p.t0));
      timers.current.push(setTimeout(() => setPrompt(null), p.t1));
    }
  };
  const finish = (darkOn: number[], darkOff: number[], segOn: number[], n: number, maxGapMs: number, late: number) =>
    done.current({ darkOn, darkOff, segOn, frames: { n, maxGapMs: Math.round(maxGapMs * 10) / 10, late } });

  useFrameCallback((frame) => {
    "worklet";
    if (!running.value) return;
    const now = frame.timestamp;
    // Le journal est un objet ordinaire du fil d'affichage, PAS une valeur partagée : lire `.value`
    // peut en rendre une copie, et les ajouts faits sur place seraient perdus d'une image à l'autre.
    const ui = globalThis as unknown as UiGlobal;
    if (start.value < 0) {
      start.value = now;
      ui.__valkLog = { darkOn: [], darkOff: [], segOn: [], n: 0, maxGap: 0, late: 0 };
      scheduleOnRN(armPrompts);
    }
    const t = now - start.value;
    const s = stimulusAt(plan, t, seg.value);
    const L = ui.__valkLog!;
    if (last.value >= 0) {
      const gap = now - last.value;
      if (gap > L.maxGap) L.maxGap = gap;
      if (gap > 25) L.late += 1;
    }
    last.value = now;
    L.n += 1;
    if (s.dark && !dark.value) L.darkOn.push(t);
    if (!s.dark && dark.value) L.darkOff.push(t);
    if (s.seg !== seg.value) {
      while (L.segOn.length < s.seg) L.segOn.push(-1); // segment sauté : pas d'instant relevé
      L.segOn[s.seg] = t;
    }
    seg.value = s.seg;
    dark.value = s.dark;
    x.value = s.x;
    if (t >= plan.durationMs) {
      running.value = false;
      dark.value = false;
      if (L.darkOff.length < L.darkOn.length) L.darkOff.push(t);
      scheduleOnRN(finish, L.darkOn.slice(), L.darkOff.slice(), L.segOn.slice(), L.n, L.maxGap, L.late);
    }
  });

  useEffect(() => {
    if (active) {
      start.value = -1;
      seg.value = -1;
      last.value = -1;
      running.value = true;
    } else {
      running.value = false;
    }
    const armed = timers.current;
    return () => {
      running.value = false;
      armed.splice(0).forEach(clearTimeout);
    };
    // les valeurs partagées sont stables
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  const bg = useAnimatedStyle(() => ({ backgroundColor: dark.value ? "#000000" : LIGHT }));
  const dot = useAnimatedStyle(() => ({ transform: [{ translateX: (x.value - 0.5) * travelPt }] }));

  return (
    <Animated.View style={[StyleSheet.absoluteFill, styles.center, bg]} testID="stimulus">
      <Animated.View style={[styles.dot, dot]}>
        <View style={styles.pupil} />
      </Animated.View>
      {prompt && (
        <View style={styles.promptBox} pointerEvents="none">
          <Text style={styles.prompt}>
            {prompt.arrow === "left" ? "←  " : ""}
            {prompt.text}
            {prompt.arrow === "right" ? "  →" : ""}
          </Text>
        </View>
      )}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  center: { alignItems: "center", justifyContent: "center" },
  dot: { width: DOT, height: DOT, borderRadius: DOT / 2, backgroundColor: "#1e1b4b", alignItems: "center", justifyContent: "center" },
  pupil: { width: 6, height: 6, borderRadius: 3, backgroundColor: "#ffffff" },
  promptBox: { position: "absolute", bottom: 44, left: 24, right: 24, alignItems: "center" },
  prompt: { color: "#1e1b4b", fontSize: 20, fontWeight: "800", textAlign: "center" },
});
