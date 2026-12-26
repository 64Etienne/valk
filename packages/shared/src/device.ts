/**
 * Taille physique de l'écran : iOS ne la donne pas, on la déduit du modèle.
 * points par pouce = pixels par pouce ÷ échelle (fiches techniques Apple).
 */
const PT_PER_INCH: Record<string, number> = {
  // 460 ppp @3x
  default: 153.33,
  // 458 ppp @3x : iPhone X, XS, XS Max, 11 Pro, 11 Pro Max, 12/13/14 Pro Max & Plus 428×926
  "iPhone10,3": 152.67,
  "iPhone10,6": 152.67,
  "iPhone11,2": 152.67,
  "iPhone11,4": 152.67,
  "iPhone11,6": 152.67,
  "iPhone12,3": 152.67,
  "iPhone12,5": 152.67,
  "iPhone13,4": 152.67,
  "iPhone14,3": 152.67,
  "iPhone14,8": 152.67,
  // 326 ppp @2x : XR, 11, SE 2 et 3
  "iPhone11,8": 163,
  "iPhone12,1": 163,
  "iPhone12,8": 163,
  "iPhone14,6": 163,
  // 476 ppp, rendu 375 pt mis à l'échelle : 12 mini, 13 mini
  "iPhone13,1": 165.3,
  "iPhone14,4": 165.3,
};

export interface ScreenGeometry {
  ptPerInch: number;
  /** Longueur de la course de la cible, en mm et en points. */
  travelMm: number;
  travelPt: number;
  /** false si le modèle n'est pas dans la table (valeur la plus courante supposée). */
  known: boolean;
}

const MAX_TRAVEL_MM = 112;
const MARGIN_MM = 14;

export function screenGeometry(modelId: string | null | undefined, longSidePt: number): ScreenGeometry {
  const known = !!modelId && (modelId in PT_PER_INCH || /^iPhone1[3-9],/.test(modelId));
  const ptPerInch = (modelId && PT_PER_INCH[modelId]) || PT_PER_INCH.default;
  const longMm = (longSidePt / ptPerInch) * 25.4;
  const travelMm = Math.min(MAX_TRAVEL_MM, longMm - 2 * MARGIN_MM);
  return { ptPerInch, travelMm, travelPt: (travelMm / 25.4) * ptPerInch, known };
}
