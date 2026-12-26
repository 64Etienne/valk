import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";
import { useRouter } from "expo-router";
import { CameraView, useCameraPermissions } from "expo-camera";
import * as Device from "expo-device";
import { useKeepAwake } from "expo-keep-awake";
import * as ScreenOrientation from "expo-screen-orientation";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { applyActualTimes, buildTimeline, displayPlan, screenGeometry, sidecarV2Schema, type SidecarV2 } from "@valk/shared";
import { StimulusView, LIGHT, type DisplayLog } from "../src/capture/StimulusView";
import { buildContext, useCaptureState } from "../src/capture/context";
import { useMaxBrightness } from "../src/capture/helpers";
import { logger } from "../src/observability/logger";
import { addPending, uploadCapture, type PendingCapture } from "../src/server/api";
import { C, ui } from "../src/ui/theme";

type Step = "placement" | "compte" | "test" | "envoi" | "echec";

const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

const CONSIGNES = [
  "Téléphone à l'horizontale, calé à hauteur des yeux",
  "À 30 cm du visage : la longueur d'une feuille A4",
  "Pièce éclairée, dos à la fenêtre, sans lunettes",
  "Seuls les yeux bougent, la tête reste droite",
];

export default function Test() {
  useKeepAwake();
  useMaxBrightness();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const [perm, requestPerm] = useCameraPermissions();
  const cam = useRef<CameraView>(null);
  const [cameraReady, setCameraReady] = useState(false);
  const [step, setStep] = useState<Step>("placement");
  const [count, setCount] = useState(3);
  const [sent, setSent] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [captureState] = useCaptureState();
  const recording = useRef<Promise<{ uri: string } | undefined> | null>(null);
  const recordedS = useRef(0);
  const cancelled = useRef(false);
  const pending = useRef<PendingCapture | null>(null);
  const [seed] = useState(() => 1 + Math.floor(Math.random() * 2147483000));
  const timeline = useMemo(() => buildTimeline(seed), [seed]);
  const longSide = Math.max(width, height);
  const geo = screenGeometry(Device.modelId, longSide);

  useEffect(() => {
    void ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.LANDSCAPE_RIGHT).catch(() => {});
    return () => {
      cancelled.current = true;
      void ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.PORTRAIT_UP).catch(() => {});
    };
  }, []);

  const send = useCallback(async () => {
    const p = pending.current;
    if (!p) return;
    setError(null);
    setSent(0);
    setStep("envoi");
    try {
      const id = await uploadCapture(p, setSent);
      pending.current = null;
      router.replace({ pathname: "/resultat", params: { id } });
    } catch (e) {
      logger.captureException(e, { where: "upload" });
      setError(e instanceof Error ? e.message : "échec de l'envoi");
      setStep("echec");
    }
  }, [router]);

  const abort = useCallback(() => {
    cancelled.current = true;
    cam.current?.stopRecording();
    router.back();
  }, [router]);

  const begin = async () => {
    cancelled.current = false;
    recordedS.current = 0;
    setStep("compte");
    try {
      // l'enregistrement démarre pendant le compte à rebours : exposition et mise au point se posent
      let failed: unknown = null;
      const rec = cam.current?.recordAsync({
        maxDuration: Math.ceil(timeline.durationMs / 1000) + 15,
        codec: "hvc1",
        progressUpdateInterval: 0.2,
      });
      // l'échec est retenu tout de suite : inutile de faire passer 1 min 40 de test sans vidéo
      recording.current =
        rec?.catch((e: unknown) => {
          failed = e ?? new Error("enregistrement refusé");
          return undefined;
        }) ?? null;
      for (let c = 3; c > 0; c--) {
        setCount(c);
        await wait(1000);
        if (cancelled.current) return;
      }
      for (let i = 0; i < 20 && recordedS.current < 0.5; i++) await wait(100);
      if (cancelled.current) return;
      if (failed || recordedS.current < 0.5) throw failed ?? new Error("aucune image enregistrée");
      logger.info("test", "start", { seed, recorded: recordedS.current, travelMm: geo.travelMm, model: Device.modelId });
      setStep("test");
    } catch (e) {
      logger.captureException(e, { where: "test.begin" });
      cam.current?.stopRecording();
      setError("la caméra n'a pas pu démarrer l'enregistrement");
      setStep("echec");
    }
  };

  const finish = async (log: DisplayLog) => {
    try {
      await wait(500);
      cam.current?.stopRecording();
      const clip = await recording.current;
      if (cancelled.current) return;
      if (!clip?.uri) throw new Error("enregistrement vide");
      // moins de 20 images par seconde affichées : le relevé des instants n'est pas digne de confiance
      if (log.darkOn.length !== timeline.markers.length || log.frames.n < timeline.durationMs / 50) {
        throw new Error("l'affichage du test a été interrompu, recommence sans changer d'app");
      }
      const real = applyActualTimes(timeline, displayPlan(timeline), log.darkOn, log.darkOff, log.segOn);
      const sidecar: SidecarV2 = {
        schemaVersion: 2,
        sessionId: `test-${Date.now()}`,
        clock: { domain: "ui-frame", t0Monotonic: 0, t0Wall: Date.now() - Math.round(timeline.durationMs) },
        recording: { requestedQuality: "1080p", mirror: false, orientation: "landscape" },
        device: { modelId: Device.modelId ?? null, screenPt: [longSide, Math.min(width, height)], ptPerInch: geo.ptPerInch, known: geo.known },
        stimulus: { travelMm: geo.travelMm, protocolVersion: timeline.protocolVersion, seed },
        frames: log.frames,
        syncMarkers: real.markers,
        phases: real.phases,
      };
      sidecarV2Schema.parse(sidecar);
      logger.info("test", "done", { ...log.frames });
      pending.current = { uri: clip.uri, sidecar, context: buildContext(captureState), createdAt: Date.now() };
      await addPending(pending.current);
      await send();
    } catch (e) {
      logger.captureException(e, { where: "test.finish" });
      setError(e instanceof Error ? e.message : "enregistrement impossible");
      setStep("echec");
    }
  };

  if (!perm) {
    return (
      <View style={[ui.screen, styles.center]}>
        <ActivityIndicator color={C.brandText} />
      </View>
    );
  }
  if (!perm.granted) {
    return (
      <View style={[ui.screen, styles.center, { padding: 32, gap: 16 }]}>
        <Text style={ui.h2}>Caméra nécessaire</Text>
        <Text style={[ui.body, { textAlign: "center" }]}>
          Valk filme tes yeux pendant le test, sans le son, et envoie la vidéo à ton propre serveur.
        </Text>
        <Pressable style={({ pressed }) => [ui.primary, pressed && ui.pressed]} onPress={() => void requestPerm()}>
          <Text style={ui.primaryText}>Autoriser la caméra</Text>
        </Pressable>
        <Pressable onPress={() => router.back()} hitSlop={12}>
          <Text style={ui.secondaryText}>Retour</Text>
        </Pressable>
      </View>
    );
  }

  const portrait = height > width;
  return (
    <View style={[ui.screen, { backgroundColor: step === "placement" ? "#000" : LIGHT }]}>
      {(step === "placement" || step === "compte" || step === "test") && (
        <CameraView
          ref={cam}
          style={StyleSheet.absoluteFill}
          facing="front"
          mode="video"
          mute
          videoQuality="1080p"
          videoBitrate={9_000_000}
          videoStabilizationMode="off"
          autofocus={step === "placement" ? "off" : "on"}
          onCameraReady={() => setCameraReady(true)}
          onRecordingProgress={(e) => {
            recordedS.current = e.duration;
          }}
        />
      )}

      {step === "placement" && (
        <View style={[styles.placement, { paddingLeft: insets.left + 20, paddingRight: insets.right + 20, paddingTop: insets.top + 14, paddingBottom: insets.bottom + 14 }]}>
          <View style={styles.guide} pointerEvents="none" />
          <View style={styles.panel}>
            <Text style={ui.h2}>Place-toi</Text>
            {CONSIGNES.map((c, i) => (
              <View key={c} style={styles.rule}>
                <Text style={styles.num}>{i + 1}</Text>
                <Text style={styles.ruleText}>{c}</Text>
              </View>
            ))}
            <Pressable
              style={({ pressed }) => [ui.primary, (pressed || !cameraReady) && ui.pressed]}
              onPress={() => void begin()}
              disabled={!cameraReady}
            >
              <Text style={ui.primaryText}>{cameraReady ? "Démarrer le test" : "Caméra en préparation…"}</Text>
            </Pressable>
            <Pressable onPress={() => router.back()} hitSlop={12} style={styles.center}>
              <Text style={ui.secondaryText}>Annuler</Text>
            </Pressable>
            {portrait && <Text style={[ui.small, { color: C.warn }]}>Tourne le téléphone à l&apos;horizontale.</Text>}
          </View>
        </View>
      )}

      {step === "compte" && (
        <View style={[StyleSheet.absoluteFill, styles.center, { backgroundColor: LIGHT }]}>
          <Text style={styles.count}>{count}</Text>
          <Text style={styles.countHint}>Suis le point des yeux, tête droite</Text>
        </View>
      )}

      {step === "test" && <StimulusView timeline={timeline} travelPt={geo.travelPt} active onDone={(l) => void finish(l)} />}

      {(step === "compte" || step === "test") && (
        <Pressable onPress={abort} hitSlop={16} style={[styles.stop, { right: insets.right + 20 }]}>
          <Text style={styles.stopText}>Arrêter</Text>
        </Pressable>
      )}

      {(step === "envoi" || step === "echec") && (
        <View style={[StyleSheet.absoluteFill, styles.center, { backgroundColor: C.bg, padding: 32, gap: 16 }]}>
          {step === "envoi" ? (
            <>
              <Text style={ui.h2}>Envoi de la vidéo…</Text>
              <View style={styles.track}>
                <View style={[styles.fill, { width: `${Math.round(sent * 100)}%` }]} />
              </View>
              <Text style={ui.body}>{Math.round(sent * 100)} %</Text>
            </>
          ) : (
            <>
              <Text style={ui.h2}>Le test n&apos;est pas parti</Text>
              <Text style={[ui.body, { textAlign: "center" }]}>Cause : {error}.</Text>
              {pending.current && (
                <>
                  <Text style={ui.small}>La vidéo est gardée sur le téléphone.</Text>
                  <Pressable style={({ pressed }) => [ui.primary, pressed && ui.pressed]} onPress={() => void send()}>
                    <Text style={ui.primaryText}>Réessayer l&apos;envoi</Text>
                  </Pressable>
                </>
              )}
              <Pressable onPress={() => router.back()} hitSlop={12}>
                <Text style={ui.secondaryText}>Retour à l&apos;accueil</Text>
              </Pressable>
            </>
          )}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  center: { alignItems: "center", justifyContent: "center" },
  placement: { position: "absolute", top: 0, right: 0, bottom: 0, left: 0, flexDirection: "row", alignItems: "center", justifyContent: "flex-end" },
  guide: { position: "absolute", left: "13%", top: "7%", bottom: "7%", aspectRatio: 0.76, borderRadius: 999, borderWidth: 3, borderColor: "rgba(255,255,255,0.7)", borderStyle: "dashed" },
  panel: { width: 340, maxWidth: "50%", backgroundColor: "rgba(11,11,18,0.88)", borderRadius: 20, padding: 16, gap: 9 },
  rule: { flexDirection: "row", gap: 10, alignItems: "flex-start" },
  num: { color: C.brandText, fontSize: 14, fontWeight: "800", width: 14, lineHeight: 19 },
  ruleText: { color: C.text, fontSize: 14, lineHeight: 19, flex: 1 },
  count: { color: "#1e1b4b", fontSize: 96, fontWeight: "800" },
  countHint: { color: "#3f3f5a", fontSize: 18, fontWeight: "600" },
  stop: { position: "absolute", top: 18 },
  stopText: { color: "#6b6b80", fontSize: 14, fontWeight: "600" },
  track: { width: "60%", height: 8, borderRadius: 4, backgroundColor: C.line, overflow: "hidden" },
  fill: { height: 8, borderRadius: 4, backgroundColor: C.brand },
});
