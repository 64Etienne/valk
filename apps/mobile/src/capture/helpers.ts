import { useEffect } from "react";
import * as Brightness from "expo-brightness";

// Luminosité au MAX pendant toute la durée de l'écran de capture, en fire-and-forget.
// Pourquoi au montage (et pas juste avant le flash) : sur certaines versions iOS/Expo Go
// `setBrightnessAsync` est lente/capricieuse ; en la lançant dès le montage, elle a plusieurs
// secondes pour s'appliquer avant le flash (au lieu de 0 ms) → l'overlay blanc est réellement
// lumineux → spike de luminance détectable. On n'attend JAMAIS la promesse (un hang gèlerait
// la capture). Filet de sécurité : l'utilisateur met aussi sa luminosité au max manuellement.
export function useMaxBrightness(): void {
  useEffect(() => {
    let prev: number | null = null;
    Brightness.getBrightnessAsync()
      .then((b) => {
        prev = b;
      })
      .catch(() => {});
    // Doc Expo : sur iOS setBrightnessAsync règle l'écran sans permission (l'effet natif
    // s'applique même si la promesse hangue). On tire au montage + relance à 1 s (insurance
    // contre un drop), jamais await. → luminosité au max automatiquement, sans geste manuel.
    const setMax = () => {
      void Brightness.setBrightnessAsync(1).catch(() => {});
    };
    setMax();
    const t = setTimeout(setMax, 1000);
    return () => {
      clearTimeout(t);
      if (prev != null) void Brightness.setBrightnessAsync(prev).catch(() => {});
    };
  }, []);
}
