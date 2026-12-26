"""Synchronisation stimulus (horloge du téléphone) <-> vidéo (horodatage des images).

Principe : l'écran émet des marqueurs lumineux (flash clair ou « flash sombre ») à des instants
connus de l'horloge du stimulus. Ils modulent (a) la luminance du visage éclairé par l'écran et
(b) l'intensité du reflet de l'écran sur la cornée. On cherche le décalage `b` tel que
    t_vidéo = t_stimulus + b
en ajustant un MODÈLE de la forme d'onde attendue (créneaux intégrés sur le temps d'exposition
de chaque image) sur le signal mesuré : c'est un filtre adapté. Tous les fronts de tous les
marqueurs contribuent, et l'intégration sur l'exposition donne une précision bien inférieure à
la durée d'une image (33 ms), là où la détection par seuil date chaque flash à l'image près.

La pente est fixée à 1 : les horloges du téléphone (stimulus) et de sa caméra dérivent de
quelques millionièmes, soit < 0,1 ms sur une minute. L'ancienne méthode ajustait la pente sur
2 points datés à ±1 image, d'où des pentes fausses de −0,25 % (≈ 21 ms d'erreur sur 8,5 s).

Convention : l'image de PTS t intègre la lumière sur [t, t + e·Δ] (Δ = intervalle entre
images, e = fraction d'exposition estimée) ; la mesure du regard de cette image est donc
datée t + e·Δ/2 (cf. `frame_mid_times`).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np


@dataclass
class Marker:
    onset_ms: float  # horloge du stimulus
    duration_ms: float
    polarity: int = 1  # +1 : l'écran devient plus clair ; −1 : plus sombre


@dataclass
class SyncResult:
    b_ms: float  # t_vidéo(ms) = t_stimulus(ms) + b
    a: float  # toujours 1.0 (pente fixée)
    status: str  # "verified" | "sync_unverified"
    score: float  # corrélation modèle/mesure au meilleur décalage (0..1)
    contrast: float  # amplitude ajustée du marqueur / bruit du signal
    exposure_frac: float  # fraction d'exposition retenue
    channel: str  # signal utilisé : "glint" | "face" | "all"
    uncertainty_ms: float  # demi-largeur de l'intervalle à 95 % sur b (vraisemblance profilée)
    second_best_ratio: float  # score du meilleur pic concurrent / score du pic (plus petit = mieux)
    n_markers: int
    free_slope: float | None = None  # pente estimée librement (contrôle : doit valoir ≈ 1)

    def to_json(self) -> dict:
        d = asdict(self)
        d["anchors"] = self.n_markers
        d["b"] = self.b_ms
        return d


def _expected(t_ms: np.ndarray, dt_ms: float, markers: list[Marker], b: float, e: float) -> np.ndarray:
    """Forme d'onde attendue : part de l'exposition [t, t+e·Δ] couverte par chaque marqueur (signée)."""
    w = np.zeros_like(t_ms)
    lo = t_ms
    hi = t_ms + e * dt_ms
    for m in markers:
        a0 = m.onset_ms + b
        a1 = a0 + m.duration_ms
        overlap = np.clip(np.minimum(hi, a1) - np.maximum(lo, a0), 0, None) / (e * dt_ms)
        w += m.polarity * overlap
    return w


def _detrend(t_ms: np.ndarray, y: np.ndarray, win_ms: float = 1500.0) -> np.ndarray:
    """Retire la dérive lente (exposition automatique, mouvements) par médiane glissante."""
    n = len(y)
    dt = float(np.median(np.diff(t_ms))) if n > 1 else 33.3
    k = max(5, int(round(win_ms / dt)) | 1)
    h = k // 2
    # Fenêtre tronquée aux bords (pas de recopie de la dernière valeur) : un marqueur coupé par
    # la fin de la vidéo doit rester visible, sinon la médiane « de bord » l'efface.
    med = np.array([np.median(y[max(0, i - h) : min(n, i + h + 1)]) for i in range(n)])
    return y - med


def _score(y: np.ndarray, w: np.ndarray) -> tuple[float, float]:
    """Corrélation de Pearson et amplitude (pente de y sur w)."""
    wm = w - w.mean()
    ym = y - y.mean()
    den = float(np.sqrt((wm * wm).sum() * (ym * ym).sum()))
    if den < 1e-12:
        return 0.0, 0.0
    return float((wm * ym).sum() / den), float((wm * ym).sum() / max(1e-12, (wm * wm).sum()))


def _scan(t_ms: np.ndarray, dt: float, yd: np.ndarray, markers: list[Marker], bs: np.ndarray) -> np.ndarray:
    """Corrélation modèle/mesure pour chaque décalage de `bs` (exposition pleine), par table au ms près."""
    u0 = float(t_ms[0] - bs[-1]) - 2.0
    u = np.arange(u0, float(t_ms[-1] - bs[0]) + 2.0, 1.0)  # temps du stimulus
    tab = _expected(u, dt, markers, 0.0, 1.0)
    y = yd - yd.mean()
    ny = float(np.sqrt((y * y).sum())) + 1e-12
    out = np.empty(len(bs))
    for i in range(0, len(bs), 256):
        b = bs[i : i + 256]
        w = tab[np.rint(t_ms[None, :] - b[:, None] - u0).astype(np.int64)]
        w = w - w.mean(axis=1, keepdims=True)
        out[i : i + 256] = (w @ y) / (np.sqrt((w * w).sum(axis=1)) * ny + 1e-12)
    return out


def estimate_offset(
    t_s: np.ndarray,
    signal: np.ndarray,
    markers: list[Marker],
    channel: str = "face",
    min_score: float = 0.5,
    min_contrast: float = 5.0,
) -> SyncResult:
    """Estime le décalage b par filtre adapté. `signal` peut contenir des NaN (images sans mesure)."""
    t_ms = np.asarray(t_s, float) * 1000.0
    y = np.asarray(signal, float).copy()
    good = np.isfinite(y)
    fail = SyncResult(0.0, 1.0, "sync_unverified", 0.0, 0.0, 1.0, channel, float("inf"), 1.0, len(markers))
    if good.sum() < 20 or len(markers) < 1:
        return fail
    y[~good] = np.interp(t_ms[~good], t_ms[good], y[good])
    dt = float(np.median(np.diff(t_ms)))
    yd = _detrend(t_ms, y)
    noise = 1.4826 * float(np.median(np.abs(yd - np.median(yd)))) + 1e-9

    first = min(m.onset_ms for m in markers)
    last = max(m.onset_ms + m.duration_ms for m in markers)
    # La vidéo couvre tout le test, à une seconde près (premier ou dernier marqueur coupé).
    b_lo = t_ms[0] - first - 1000.0
    b_hi = t_ms[-1] - last + 1000.0
    coarse = np.arange(b_lo, b_hi + 1e-9, 4.0)
    if len(coarse) < 3:
        return fail
    sc = _scan(t_ms, dt, yd, markers, coarse)
    i0 = int(np.argmax(sc))
    b0 = float(coarse[i0])
    # meilleur pic concurrent : hors de ±1,5 image autour du pic principal
    far = np.abs(coarse - b0) > 1.5 * dt
    second = float(sc[far].max()) if far.any() else 0.0

    # Recherche fine sur les seules images proches d'un front (± 350 ms) : ailleurs le signal
    # ne dit rien de l'instant du marqueur et ses dérives lentes gonfleraient le résidu.
    near_edge = np.zeros(len(t_ms), bool)
    for m in markers:
        for edge in (m.onset_ms, m.onset_ms + m.duration_ms):
            near_edge |= np.abs(t_ms - (edge + b0)) < 350.0
    if near_edge.sum() < 8:
        near_edge[:] = True
    yl = yd[near_edge]

    def rss(b: float, e: float) -> float:
        w = _expected(t_ms, dt, markers, b, e)[near_edge]
        A = np.column_stack([w, np.ones_like(w)])
        sol, res, *_ = np.linalg.lstsq(A, yl, rcond=None)
        r = yl - A @ sol
        return float((r * r).sum())

    fine = np.arange(b0 - 1.5 * dt, b0 + 1.5 * dt + 1e-9, 0.5)
    best = None
    # L'exposition pleine (e = 1) est le cas normal en intérieur ; une exposition plus courte
    # n'est retenue que si elle explique nettement mieux les images de transition.
    for e, handicap in ((1.0, 1.0), (0.75, 1.08), (0.5, 1.08), (0.3, 1.08), (0.15, 1.08)):
        vals = np.array([rss(b, e) for b in fine])
        j = int(np.argmin(vals))
        if best is None or vals[j] * handicap < best[0]:
            best = (float(vals[j] * handicap), float(fine[j]), e)
    _, b, e = best
    fine = np.arange(b - 15.0, b + 15.0 + 1e-9, 0.25)
    vals = np.array([rss(x, e) for x in fine])
    j = int(np.argmin(vals))
    if 0 < j < len(fine) - 1:
        den = vals[j - 1] - 2 * vals[j] + vals[j + 1]
        if den > 1e-12:
            b = float(fine[j] + 0.25 * 0.5 * (vals[j - 1] - vals[j + 1]) / den)
        else:
            b = float(fine[j])
    # intervalle à 95 % par vraisemblance profilée : RSS(b) ≤ RSS_min · (1 + F/(n − 3)), F ≈ 4
    dof = max(1, int(near_edge.sum()) - 3)
    inside = fine[vals <= vals[j] * (1.0 + 4.0 / dof)]
    # + 1,5 ms : part que le bruit ne montre pas (forme réelle du flash, balayage de l'obturateur)
    unc = float(np.hypot((inside.max() - inside.min()) / 2, 1.5)) if len(inside) else float("inf")
    score, amp = _score(yd, _expected(t_ms, dt, markers, b, e))
    contrast = abs(amp) / noise

    # contrôle : pente libre (si ≥ 2 marqueurs bien séparés), informative seulement
    free = None
    if len(markers) >= 2 and (last - first) > 2000:
        half = (first + last) / 2
        try:
            b1 = _local_offset(t_ms, dt, yd, [m for m in markers if m.onset_ms < half], b, e)
            b2 = _local_offset(t_ms, dt, yd, [m for m in markers if m.onset_ms >= half], b, e)
            c1 = np.mean([m.onset_ms for m in markers if m.onset_ms < half])
            c2 = np.mean([m.onset_ms for m in markers if m.onset_ms >= half])
            free = float(1.0 + (b2 - b1) / (c2 - c1))
        except ValueError:
            free = None

    ok = score >= min_score and contrast >= min_contrast and second <= 0.92 * score and amp > 0 and unc <= 12.0
    return SyncResult(
        b_ms=b, a=1.0, status="verified" if ok else "sync_unverified", score=score, contrast=float(contrast),
        exposure_frac=e, channel=channel, uncertainty_ms=unc,
        second_best_ratio=float(second / score) if score > 0 else 1.0, n_markers=len(markers), free_slope=free,
    )


def _local_offset(t_ms, dt, yd, markers, b0, e) -> float:
    if not markers:
        raise ValueError("aucun marqueur")
    fine = np.arange(b0 - 1.5 * dt, b0 + 1.5 * dt, 0.5)
    sf = np.array([_score(yd, _expected(t_ms, dt, markers, b, e))[0] for b in fine])
    return float(fine[int(np.argmax(sf))])


def synchronize(t_s: np.ndarray, channels: dict[str, np.ndarray], markers: list[Marker]) -> SyncResult:
    """Essaie chaque canal disponible et garde le plus fiable (vérifié d'abord, puis meilleur score)."""
    results = []
    for name, sig in channels.items():
        if sig is None or np.isfinite(sig).sum() < 20:
            continue
        results.append(estimate_offset(t_s, sig, markers, channel=name))
    if not results:
        return SyncResult(0.0, 1.0, "sync_unverified", 0.0, 0.0, 1.0, "none", float("inf"), 1.0, len(markers))
    results.sort(key=lambda r: (r.status == "verified", r.score * min(1.0, r.contrast / 20.0)), reverse=True)
    return results[0]


def frame_mid_times(t_s: np.ndarray, sync: SyncResult) -> np.ndarray:
    """Instant (horloge du stimulus, ms) du milieu d'exposition de chaque image."""
    t_ms = np.asarray(t_s, float) * 1000.0
    dt = float(np.median(np.diff(t_ms))) if len(t_ms) > 1 else 33.3
    return t_ms + 0.5 * sync.exposure_frac * dt - sync.b_ms
