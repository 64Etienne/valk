import { useEffect, useRef, useState } from "react";
import { KeyboardAvoidingView, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useRouter } from "expo-router";
import { CameraView, useCameraPermissions } from "expo-camera";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { getServer, parsePairing, safeServerUrl, setServer, type ServerSettings } from "../src/server/settings";
import { C, ui } from "../src/ui/theme";

/** Relie le téléphone au serveur : QR code de la page de suivi, ou saisie à la main. */
export default function Connexion() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [perm, requestPerm] = useCameraPermissions();
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const seen = useRef<string | null>(null);

  useEffect(() => {
    void getServer().then((s) => {
      if (s) {
        setUrl(s.url);
        setKey(s.key);
      }
    });
  }, []);

  const connect = async (s: ServerSettings) => {
    if (busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await fetch(`${s.url}/api/captures?vue=mobile`, {
        headers: { "ngrok-skip-browser-warning": "true", "x-valk-debug-key": s.key },
      });
      if (res.status === 401) throw new Error("clé refusée");
      if (!res.ok) throw new Error(`le serveur répond ${res.status}`);
      await setServer(s);
      setMsg({ ok: true, text: "Connecté." });
      setTimeout(() => (router.canGoBack() ? router.back() : router.replace("/")), 700);
    } catch (e) {
      setMsg({ ok: false, text: `Connexion impossible : ${e instanceof Error ? e.message : "réseau"}.` });
    }
    setBusy(false);
  };

  const manualUrl = safeServerUrl(url);
  return (
    <KeyboardAvoidingView style={ui.screen} behavior="padding">
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={[ui.content, { paddingTop: insets.top + 20, paddingBottom: insets.bottom + 32 }]}>
        <Pressable onPress={() => router.back()} hitSlop={12}>
          <Text style={ui.secondaryText}>‹ Accueil</Text>
        </Pressable>
        <Text style={ui.h1}>Connexion</Text>
        <Text style={ui.body}>Vise le QR code affiché sur la page de suivi de ton ordinateur.</Text>
        <View style={styles.cam}>
          {perm?.granted ? (
            <CameraView
              style={StyleSheet.absoluteFill}
              facing="back"
              barcodeScannerSettings={{ barcodeTypes: ["qr"] }}
              onBarcodeScanned={({ data }) => {
                if (seen.current === data) return;
                seen.current = data;
                const s = parsePairing(data);
                if (!s) {
                  setMsg({ ok: false, text: "Ce QR code n'est pas celui de Valk." });
                  return;
                }
                setUrl(s.url);
                setKey(s.key);
                void connect(s);
              }}
            />
          ) : (
            <Pressable style={({ pressed }) => [ui.secondary, pressed && ui.pressed]} onPress={() => void requestPerm()}>
              <Text style={ui.secondaryText}>Autoriser la caméra</Text>
            </Pressable>
          )}
        </View>
        {msg && <Text style={[ui.body, { color: msg.ok ? C.ok : C.bad, fontWeight: "700" }]}>{msg.text}</Text>}
        {msg && !msg.ok && perm?.granted && (
          <Pressable
            style={({ pressed }) => [ui.secondary, pressed && ui.pressed]}
            onPress={() => {
              seen.current = null; // un code refusé n'est relu que sur demande, jamais en boucle
              setMsg(null);
            }}
          >
            <Text style={ui.secondaryText}>Scanner à nouveau</Text>
          </Pressable>
        )}

        <Text style={ui.h2}>Ou à la main</Text>
        <TextInput
          style={ui.input}
          value={url}
          onChangeText={setUrl}
          placeholder="Adresse du serveur (https://…)"
          placeholderTextColor={C.faint}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          accessibilityLabel="Adresse du serveur"
        />
        {url.length > 8 && !manualUrl && (
          <Text style={[ui.small, { color: C.warn }]}>L&apos;adresse doit commencer par https://</Text>
        )}
        <TextInput
          style={ui.input}
          value={key}
          onChangeText={setKey}
          placeholder="Clé"
          placeholderTextColor={C.faint}
          autoCapitalize="none"
          autoCorrect={false}
          secureTextEntry
          accessibilityLabel="Clé du serveur"
        />
        <Pressable
          style={({ pressed }) => [ui.primary, (pressed || busy) && ui.pressed, !manualUrl && ui.disabled]}
          disabled={busy || !manualUrl}
          onPress={() => manualUrl && void connect({ url: manualUrl, key: key.trim() })}
        >
          <Text style={ui.primaryText}>{busy ? "Vérification…" : "Se connecter"}</Text>
        </Pressable>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  cam: { height: 260, borderRadius: 18, overflow: "hidden", backgroundColor: C.card, alignItems: "center", justifyContent: "center" },
});
