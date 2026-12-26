import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { fetchCapture, type CaptureView, type DeviationItem } from "../src/server/api";
import { formatChange, formatValue, verdict } from "../src/ui/verdict";
import { C, ui } from "../src/ui/theme";

const HELP: Record<string, string> = {
  gainFast: "À quel point tes yeux suivent un point rapide sans décrocher (1 = parfait).",
  catchupAmp: "Taille des petits sauts que font tes yeux pour rattraper le point.",
  saccLatency: "Temps entre l'apparition du point et le départ de tes yeux.",
  holdDrift: "Vitesse à laquelle tes yeux glissent quand tu regardes de côté.",
};

/** Position de la valeur par rapport à tes variations habituelles : centre = ta moyenne. */
function Gauge({ z }: { z: number }) {
  const p = Math.max(-4, Math.min(4, z));
  const color = z > 2.33 ? C.bad : z > 1.64 ? C.warn : C.ok;
  return (
    <View style={styles.gauge}>
      <View style={styles.gaugeNormal} />
      <View style={[styles.gaugeDot, { left: `${50 + p * 12}%`, backgroundColor: color }]} />
    </View>
  );
}

function Row({ i }: { i: DeviationItem }) {
  const change = formatChange(i);
  return (
    <View style={styles.metric}>
      <View style={styles.between}>
        <Text style={[ui.body, { color: C.text, fontWeight: "700", flex: 1 }]}>{i.label}</Text>
        <Text style={[ui.body, { color: C.text, fontWeight: "700" }]}>
          {formatValue(i)}
          {change ? <Text style={{ color: C.dim, fontWeight: "500" }}>{`  ${change}`}</Text> : null}
        </Text>
      </View>
      {i.z != null && <Gauge z={i.z} />}
      <Text style={ui.small}>{HELP[i.key]}</Text>
    </View>
  );
}

export default function Resultat() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { id } = useLocalSearchParams<{ id: string }>();
  const [c, setC] = useState<CaptureView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const v = await fetchCapture(id);
        if (stop) return;
        setC(v);
        setError(null);
        if (v.job.status === "queued" || v.job.status === "running") timer = setTimeout(poll, 2500);
      } catch (e) {
        if (stop) return;
        setError(e instanceof Error ? e.message : "serveur injoignable");
        timer = setTimeout(poll, 5000);
      }
    };
    void poll();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [id]);

  const busy = c && (c.job.status === "queued" || c.job.status === "running");
  const v = c ? verdict(c) : null;
  return (
    <ScrollView style={ui.screen} contentContainerStyle={[ui.content, { paddingTop: insets.top + 20, paddingBottom: insets.bottom + 32 }]}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace("/"))} hitSlop={12}>
        <Text style={ui.secondaryText}>‹ Accueil</Text>
      </Pressable>

      {error && <Text style={[ui.body, { color: C.bad }]}>Serveur : {error}. Nouvel essai automatique.</Text>}
      {!c && !error && <ActivityIndicator color={C.brandText} style={{ marginTop: 60 }} />}

      {c && v && (
        <>
          <View style={[ui.card, { borderColor: v.color, borderWidth: 2 }]}>
            <Text style={[ui.h1, { fontSize: 24, color: v.color }]}>{v.title}</Text>
            {busy ? (
              <>
                <View style={styles.track}>
                  <View style={[styles.fill, { width: `${Math.max(3, Math.round(c.job.progress * 100))}%` }]} />
                </View>
                <Text style={ui.body}>
                  {c.job.status === "queued" ? "En file d'attente." : "Lecture de tes yeux image par image, quelques minutes."} Tu peux fermer cet écran.
                </Text>
              </>
            ) : (
              <Text style={ui.body}>{v.detail}</Text>
            )}
            {c.notes.map((n) => (
              <Text key={n} style={[ui.small, { color: C.warn }]}>
                {n}
              </Text>
            ))}
          </View>

          {c.quality && c.quality.issues.length > 0 && (
            <View style={ui.card}>
              <Text style={ui.h2}>{c.quality.usable ? "À améliorer" : "Pour réussir la prochaine"}</Text>
              {c.quality.issues.map((i) => (
                <View key={i.code} style={{ gap: 2 }}>
                  <Text style={[ui.body, { color: C.text }]}>{i.message}</Text>
                  <Text style={ui.small}>→ {i.fix}</Text>
                </View>
              ))}
            </View>
          )}

          {c.job.status === "done" && c.quality?.usable && c.deviation?.items.some((i) => i.value != null) && (
            <View style={ui.card}>
              <Text style={ui.h2}>Tes mesures</Text>
              {c.deviation.items.map((i) => (
                <Row key={i.key} i={i} />
              ))}
              {c.deviation.ready && <Text style={ui.small}>Zone claire : tes variations habituelles. À droite : dans le sens d&apos;une altération.</Text>}
            </View>
          )}

          {!busy && (
            <Pressable style={({ pressed }) => [ui.primary, pressed && ui.pressed]} onPress={() => router.replace("/test")}>
              <Text style={ui.primaryText}>Refaire un test</Text>
            </Pressable>
          )}
          <Text style={[ui.small, { textAlign: "center" }]}>
            Valk n&apos;est pas un éthylotest. Si tu as bu, ne conduis pas, quel que soit le résultat.
          </Text>
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  between: { flexDirection: "row", justifyContent: "space-between", gap: 12 },
  metric: { gap: 6, paddingVertical: 8, borderTopWidth: 1, borderTopColor: C.line },
  gauge: { height: 12, borderRadius: 6, backgroundColor: C.bg, justifyContent: "center" },
  gaugeNormal: { position: "absolute", left: "30.3%", width: "39.4%", height: 12, borderRadius: 6, backgroundColor: "#2f2f45" },
  gaugeDot: { position: "absolute", width: 12, height: 12, borderRadius: 6, marginLeft: -6 },
  track: { height: 8, borderRadius: 4, backgroundColor: C.line, overflow: "hidden" },
  fill: { height: 8, borderRadius: 4, backgroundColor: C.brand },
});
