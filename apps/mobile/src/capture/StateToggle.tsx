import { Pressable, StyleSheet, Text, View } from "react-native";
import type { CaptureState } from "./context";

const OPTS: { v: CaptureState; label: string }[] = [
  { v: "sober", label: "Sobre" },
  { v: "test", label: "Test" },
  { v: "fatigue", label: "Fatigue" },
];

/** Sélecteur d'état de capture (label pour le corpus/baseline). */
export function StateToggle({ value, onChange }: { value: CaptureState; onChange: (s: CaptureState) => void }) {
  return (
    <View style={styles.row}>
      {OPTS.map((o) => {
        const active = o.v === value;
        return (
          <Pressable
            key={o.v}
            onPress={() => onChange(o.v)}
            style={({ pressed }) => [styles.pill, active && styles.pillActive, pressed && styles.pressed]}
          >
            <Text style={[styles.txt, active && styles.txtActive]}>{o.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", gap: 8 },
  pill: { paddingHorizontal: 16, paddingVertical: 8, borderRadius: 999, backgroundColor: "rgba(255,255,255,0.10)", borderWidth: 1, borderColor: "rgba(255,255,255,0.15)" },
  pillActive: { backgroundColor: "#7c3aed", borderColor: "#7c3aed" },
  pressed: { opacity: 0.75 },
  txt: { color: "#c4b5fd", fontSize: 13, fontWeight: "700" },
  txtActive: { color: "#fff" },
});
