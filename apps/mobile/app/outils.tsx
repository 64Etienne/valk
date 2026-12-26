import { useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { useRouter } from "expo-router";
import * as Device from "expo-device";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { logger } from "../src/observability/logger";
import { useServer } from "../src/server/settings";
import { ui } from "../src/ui/theme";

export default function Outils() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { server } = useServer();
  const [count, setCount] = useState(0);

  const button = (label: string, onPress: () => void) => (
    <Pressable style={({ pressed }) => [ui.secondary, pressed && ui.pressed]} onPress={onPress}>
      <Text style={ui.secondaryText}>{label}</Text>
    </Pressable>
  );
  return (
    <ScrollView style={ui.screen} contentContainerStyle={[ui.content, { paddingTop: insets.top + 20, paddingBottom: insets.bottom + 32 }]}>
      <Pressable onPress={() => router.back()} hitSlop={12}>
        <Text style={ui.secondaryText}>‹ Accueil</Text>
      </Pressable>
      <Text style={ui.h1}>Outils</Text>
      <View style={ui.card}>
        <Text style={ui.h2}>Serveur</Text>
        <Text style={ui.body} selectable>
          {server ? server.url : "Non configuré"}
        </Text>
        {button(server ? "Changer de serveur" : "Scanner le QR code", () => router.push("/connexion"))}
      </View>
      <View style={ui.card}>
        <Text style={ui.h2}>Vérifications</Text>
        {button("Capture libre (test caméra)", () => router.push("/capture"))}
        {button("Envoyer un log test", () => {
          const n = count + 1;
          setCount(n);
          logger.info("debug", "bouton test", { n });
          void logger.flush();
        })}
        {button("Tester une erreur (Sentry)", () => {
          logger.captureException(new Error(`Valk — erreur de test #${count + 1}`), { n: count + 1 });
          void logger.flush();
        })}
        {count > 0 && <Text style={ui.small}>{count} log(s) envoyé(s)</Text>}
      </View>
      <Text style={ui.small}>Appareil : {Device.modelId ?? "inconnu"}</Text>
    </ScrollView>
  );
}
