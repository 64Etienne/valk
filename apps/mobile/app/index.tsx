import { useCallback, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { useFocusEffect, useRouter } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { StateToggle } from "../src/capture/StateToggle";
import { useCaptureState } from "../src/capture/context";
import { fetchCaptures, listPending, uploadCapture, type CaptureView, type PendingCapture } from "../src/server/api";
import { useServer } from "../src/server/settings";
import { verdict } from "../src/ui/verdict";
import { C, ui } from "../src/ui/theme";

const EXPLAIN = {
  sober: "Reposé et sans alcool. Ces séances construisent ta référence personnelle.",
  test: "Séance à comparer à ta référence.",
  fatigue: "Longue journée ou nuit courte, sans alcool. Comparée à ta référence.",
} as const;

function when(ms: number): string {
  const d = new Date(ms);
  const day = d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  return `${day}, ${d.getHours()} h ${String(d.getMinutes()).padStart(2, "0")}`;
}

export default function Home() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { server, ready, reload } = useServer();
  const [state, setState] = useCaptureState();
  const [captures, setCaptures] = useState<CaptureView[] | null>(null);
  const [baseline, setBaseline] = useState({ n: 0, needed: 3 });
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingCapture[]>([]);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    reload();
    setPending(await listPending());
    try {
      const r = await fetchCaptures();
      setCaptures(r.captures);
      setBaseline(r.baseline);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "serveur injoignable");
    }
  }, [reload]);

  useFocusEffect(
    useCallback(() => {
      void refresh();
    }, [refresh]),
  );

  const sendPending = async () => {
    setBusy(true);
    try {
      for (const p of pending) await uploadCapture(p, () => {});
    } catch (e) {
      setError(e instanceof Error ? e.message : "échec de l'envoi");
    }
    setBusy(false);
    await refresh();
  };

  const missing = Math.max(0, baseline.needed - baseline.n);
  return (
    <ScrollView
      style={ui.screen}
      contentContainerStyle={[ui.content, { paddingTop: insets.top + 24, paddingBottom: insets.bottom + 32 }]}
      refreshControl={<RefreshControl refreshing={busy} onRefresh={() => void refresh()} tintColor={C.brandText} />}
    >
      <Text style={ui.h1}>Valk</Text>

      {ready && !server && (
        <View style={[ui.card, { borderColor: C.brand }]}>
          <Text style={ui.h2}>Relie ton téléphone au serveur</Text>
          <Text style={ui.body}>Ouvre la page de suivi sur ton ordinateur et scanne son QR code. À faire une seule fois.</Text>
          <Pressable style={({ pressed }) => [ui.primary, pressed && ui.pressed]} onPress={() => router.push("/connexion")}>
            <Text style={ui.primaryText}>Scanner le QR code</Text>
          </Pressable>
        </View>
      )}

      <View style={ui.card}>
        <Text style={ui.h2}>Ton état maintenant</Text>
        <StateToggle value={state} onChange={setState} />
        <Text style={ui.body}>{EXPLAIN[state]}</Text>
        <Pressable
          style={({ pressed }) => [ui.primary, pressed && ui.pressed, !server && ui.disabled]}
          onPress={() => router.push("/test")}
          disabled={!server}
        >
          <Text style={ui.primaryText}>Lancer le test</Text>
        </Pressable>
        <Text style={ui.small}>1 min 40, téléphone à l&apos;horizontale.</Text>
      </View>

      <View style={ui.card}>
        <View style={styles.row}>
          <Text style={ui.h2}>Ta référence sobre</Text>
          <Text style={[ui.body, { color: missing ? C.warn : C.ok, fontWeight: "700" }]}>
            {baseline.n} séance{baseline.n > 1 ? "s" : ""}
          </Text>
        </View>
        <View style={styles.dots}>
          {Array.from({ length: Math.max(8, baseline.n) }, (_, i) => (
            <View key={i} style={[styles.dot, i < baseline.n && { backgroundColor: C.ok }, i === baseline.needed - 1 && styles.dotKey]} />
          ))}
        </View>
        <Text style={ui.small}>
          {missing
            ? `Encore ${missing} séance${missing > 1 ? "s" : ""} « Sobre » avant de pouvoir comparer, à des jours différents.`
            : baseline.n < 8
              ? "Comparaison active. Elle gagne en finesse jusqu'à 8 séances."
              : "Référence complète."}
        </Text>
      </View>

      {pending.length > 0 && (
        <View style={[ui.card, { borderColor: C.warn }]}>
          <Text style={ui.h2}>
            {pending.length} test{pending.length > 1 ? "s" : ""} non envoyé{pending.length > 1 ? "s" : ""}
          </Text>
          <Pressable
            style={({ pressed }) => [ui.secondary, (pressed || busy) && ui.pressed]}
            onPress={() => void sendPending()}
            disabled={busy}
          >
            <Text style={ui.secondaryText}>{busy ? "Envoi…" : "Envoyer maintenant"}</Text>
          </Pressable>
        </View>
      )}

      <Text style={[ui.h2, { marginTop: 8 }]}>Séances</Text>
      {server && error && <Text style={[ui.body, { color: C.bad }]}>Serveur : {error}.</Text>}
      {captures?.length === 0 && <Text style={ui.body}>Aucune séance pour l&apos;instant.</Text>}
      {captures?.map((c) => {
        const v = verdict(c);
        return (
          <Pressable
            key={c.id}
            style={({ pressed }) => [ui.card, styles.item, pressed && ui.pressed]}
            onPress={() => router.push({ pathname: "/resultat", params: { id: c.id } })}
          >
            <View style={[styles.bullet, { backgroundColor: v.color }]} />
            <View style={{ flex: 1 }}>
              <Text style={[ui.body, { color: C.text, fontWeight: "700" }]}>{v.title}</Text>
              <Text style={ui.small}>
                {when(c.createdAt)} · {c.context?.state === "sober" ? "Sobre" : c.context?.state === "fatigue" ? "Fatigue" : "Test"}
              </Text>
            </View>
            <Text style={ui.small}>›</Text>
          </Pressable>
        );
      })}

      <Pressable style={({ pressed }) => [ui.secondary, pressed && ui.pressed]} onPress={() => router.push("/outils")}>
        <Text style={ui.secondaryText}>Outils</Text>
      </Pressable>
      <Text style={[ui.small, { textAlign: "center" }]}>
        Valk n&apos;est pas un éthylotest. Si tu as bu, ne conduis pas, quel que soit le résultat.
      </Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  dots: { flexDirection: "row", gap: 6, flexWrap: "wrap" },
  dot: { width: 26, height: 8, borderRadius: 4, backgroundColor: C.line },
  dotKey: { borderRightWidth: 2, borderRightColor: C.text },
  item: { flexDirection: "row", alignItems: "center", gap: 12 },
  bullet: { width: 10, height: 10, borderRadius: 5 },
});
