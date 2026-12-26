"""Du relevé brut (limbe, reflets, repères) au signal du regard de chaque œil.

Deux signaux horizontaux par œil, en « rayons d'iris » le long de l'axe qui relie les yeux :

- `pccr`  : (centre du limbe − reflet de l'écran) / r. Suit la rotation de l'œil dans l'espace
            et ignore, au premier ordre, les translations de la tête. Signal de référence.
- `limb`  : (centre du limbe − repère de tête lissé) / r. Signal de SECOURS quand le reflet est
            invisible : il mélange rotation de l'œil et mouvement de la tête.

Mesuré sur les clips réels (tools/lab/gaze_eval.py) : bruit image à image de 0,16 à 0,20° pour
`pccr` (moyenne des deux yeux), et pente « position de la cible -> signal » stable à ±5 % d'une
capture à l'autre, là où l'ancien signal variait d'un facteur 2,5.

Le reflet de l'écran est choisi parmi plusieurs candidats par programmation dynamique
(Viterbi) : continuité image à image + préférence pour le reflet proche de l'axe de l'œil
(l'écran est la source la plus proche de la caméra) + préférence pour le plus brillant.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.signal import savgol_filter

from .extract import Extraction

K_GLINT = 0.55  # déplacement du reflet / déplacement de l'iris pour une rotation (5,6 mm / 10,2 mm)
SIGMA_CENTER = 0.28  # préférence pour un reflet proche du centre de l'iris (rayons d'iris)
SIGMA_PAIR = 0.12  # écart toléré entre les deux yeux (rayons d'iris)
KAPPA_DIFF = 0.10  # écart attendu entre les deux yeux dû à l'angle kappa (mesuré : 0,08 à 0,10)
SIGMA_STEP = 0.07  # écart toléré à la continuité entre deux images (rayons d'iris)
COST_MISSING = 2.5
COST_SWITCH_MAX = 9.0


def _interp_nan(y: np.ndarray) -> np.ndarray:
    y = np.asarray(y, float).copy()
    ok = np.isfinite(y)
    if ok.sum() == 0:
        return y
    idx = np.arange(len(y))
    y[~ok] = np.interp(idx[~ok], idx[ok], y[ok])
    return y


def smooth(y: np.ndarray, window: int = 11, poly: int = 2) -> np.ndarray:
    """Lissage à phase nulle (Savitzky-Golay) tolérant aux NaN (interpolés avant filtrage)."""
    y = _interp_nan(y)
    n = len(y)
    if n < 5 or not np.isfinite(y).all():
        return y
    w = min(window, n - (1 - n % 2))
    if w % 2 == 0:
        w -= 1
    if w <= poly:
        return y
    return savgol_filter(y, w, poly, mode="interp")


def lowpass(y: np.ndarray, fs: float, fc: float) -> np.ndarray:
    """Passe-bas gaussien à phase nulle (fréquence de coupure fc à −3 dB), bords réfléchis, NaN interpolés."""
    y = _interp_nan(y)
    if not np.isfinite(y).all() or len(y) < 3:
        return y
    sigma = 0.1325 * fs / fc  # écart-type temporel (en images) d'une gaussienne coupant à fc
    half = int(max(1, round(4 * sigma)))
    k = np.exp(-0.5 * (np.arange(-half, half + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(y, (half, half), mode="reflect") if len(y) > half else np.pad(y, (half, half), mode="edge")
    return np.convolve(pad, k, mode="valid")


@dataclass
class EyeTrack:
    pccr: np.ndarray  # (n, 2) le long de u (axe des yeux) et v (perpendiculaire)
    limb: np.ndarray  # (n,) le long de u
    open_: np.ndarray  # (n,) œil ouvert et limbe mesuré
    has_glint: np.ndarray  # (n,)
    glint_strength: np.ndarray  # (n,)
    glint_xy: np.ndarray  # (n, 2) px
    r: float
    limb_per_pccr: float  # rapport d'échelle limbe / pccr mesuré sur le clip (théorie ≈ 2,2)
    quality: dict = field(default_factory=dict)


@dataclass
class GazeRaw:
    t: np.ndarray
    eyes: list[EyeTrack]
    u: np.ndarray  # (n, 2) vecteur unitaire œil 0 -> œil 1
    head_shift: np.ndarray  # (n,) déplacement de la tête le long de u, en rayons d'iris
    head_yaw: np.ndarray
    fs: float


def track_glints(c: np.ndarray, m: np.ndarray, gl: np.ndarray, r: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Choisit, image par image et pour les DEUX yeux ensemble, le reflet de l'écran. Viterbi.

    c : (n, 2, 2) centres du limbe ; m : (n, 2, 2) repères de tête lissés ; gl : (n, 2, J, 4)
    candidats ; r : (2,) rayons d'iris ; u : (n, 2) axe des yeux. Renvoie (n, 2) indices, −1 = aucun.

    Coûts : proximité du centre de l'iris, éclat, continuité image à image, et cohérence entre les
    deux yeux (une même source lumineuse se reflète presque au même endroit relatif des deux côtés,
    à l'angle kappa près : ≈ 0,10 rayon d'iris d'écart, de signe opposé).
    """
    n, _, J, _ = gl.shape
    S1 = J + 1
    unary = np.full((n, 2, S1), 1e6)
    unary[:, :, J] = COST_MISSING
    d = np.full((n, 2, S1, 2), np.nan)
    has = np.zeros((n, 2, S1), bool)
    v = np.stack([-u[:, 1], u[:, 0]], axis=1)
    for e in (0, 1):
        ok = np.isfinite(gl[:, e, :, 0]) & np.isfinite(c[:, e, :1])
        rel = (gl[:, e, :, :2] - c[:, e, None, :]) / r[e]
        d[:, e, :J, 0] = (rel * u[:, None, :]).sum(axis=2)
        d[:, e, :J, 1] = (rel * v[:, None, :]).sum(axis=2)
        st = np.clip(np.nan_to_num(gl[:, e, :, 2]), 0, 120) / 120.0
        cost = (rel**2).sum(axis=2) / SIGMA_CENTER**2 - 1.0 * st
        unary[:, e, :J] = np.where(ok, cost, 1e6)
        has[:, e, :J] = ok
    # coût joint des paires (reflet œil 0, reflet œil 1)
    diff = d[:, 0, :, None, :] - d[:, 1, None, :, :]
    pair = ((diff[..., 0] - KAPPA_DIFF) ** 2 + diff[..., 1] ** 2) / SIGMA_PAIR**2
    both = has[:, 0, :, None] & has[:, 1, None, :]
    joint = unary[:, 0, :, None] + unary[:, 1, None, :] + np.where(both, np.minimum(np.nan_to_num(pair), 12.0), 0.0)
    # transitions par œil
    trans = np.full((n, 2, S1, S1), 1.0)
    trans[:, :, J, J] = 0.0
    for e in (0, 1):
        cc, mm = np.nan_to_num(c[:, e]), np.nan_to_num(m[:, e])
        pred = np.diff(mm, axis=0) + K_GLINT * (np.diff(cc, axis=0) - np.diff(mm, axis=0))
        g = gl[:, e, :, :2]
        step = (g[1:, None, :, :] - g[:-1, :, None, :] - pred[:, None, None, :]) / r[e]
        t2 = np.minimum((step**2).sum(axis=3) / SIGMA_STEP**2, COST_SWITCH_MAX)
        ok2 = has[:-1, e, :J, None] & has[1:, e, None, :J]
        trans[1:, e, :J, :J] = np.where(ok2, np.nan_to_num(t2, nan=COST_SWITCH_MAX), COST_SWITCH_MAX)
    S = S1 * S1
    cost = joint[0].reshape(S)
    back = np.zeros((n, S), int)
    for k in range(1, n):
        T = (trans[k, 0][:, None, :, None] + trans[k, 1][None, :, None, :]).reshape(S, S)
        tot = cost[:, None] + T
        back[k] = np.argmin(tot, axis=0)
        cost = tot[back[k], np.arange(S)] + joint[k].reshape(S)
    path = np.zeros(n, int)
    path[-1] = int(np.argmin(cost))
    for k in range(n - 1, 0, -1):
        path[k - 1] = back[k, path[k]]
    out = np.stack([path // S1, path % S1], axis=1)
    out[out == J] = -1
    return out


def _robust_slope(x: np.ndarray, y: np.ndarray) -> float:
    """Pente de y sur x (centrés), moindres carrés repondérés (Tukey). NaN si indéterminée."""
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 20:
        return float("nan")
    x, y = x[ok] - np.median(x[ok]), y[ok] - np.median(y[ok])
    if np.std(x) < 1e-6:
        return float("nan")
    w = np.ones_like(x)
    k = 0.0
    for _ in range(6):
        k = float((w * x * y).sum() / max(1e-12, (w * x * x).sum()))
        res = y - k * x
        s = 1.4826 * np.median(np.abs(res - np.median(res))) + 1e-9
        u = res / (4.685 * s)
        w = np.where(np.abs(u) < 1, (1 - u * u) ** 2, 0.0)
    return k


def build(ex: Extraction) -> GazeRaw:
    n = len(ex.t)
    dt = float(np.median(np.diff(ex.t))) if n > 1 else 1 / 30
    fs = 1.0 / dt if dt > 0 else 30.0
    # axe des yeux, lissé (les repères MediaPipe bougent de ~0,25 px d'une image à l'autre)
    mid = np.stack([np.stack([smooth(ex.mid[:, e, 0]), smooth(ex.mid[:, e, 1])], axis=1) for e in (0, 1)], axis=1)
    vec = mid[:, 1] - mid[:, 0]
    norm = np.hypot(vec[:, 0], vec[:, 1])
    norm[~np.isfinite(norm) | (norm < 1e-6)] = np.nan
    u = vec / norm[:, None]
    u = np.stack([_interp_nan(u[:, 0]), _interp_nan(u[:, 1])], axis=1)
    v = np.stack([-u[:, 1], u[:, 0]], axis=1)

    eyes: list[EyeTrack] = []
    r_all = [float(np.nanmedian(ex.lb[:, e, 2])) if np.isfinite(ex.lb[:, e, 2]).any() else float("nan") for e in (0, 1)]
    if np.isfinite(r_all).any():
        # un œil non mesuré garde ses coûts « absent » ; son rayon n'intervient que dans les divisions
        r_known = [r if np.isfinite(r) else float(np.nanmean(r_all)) for r in r_all]
        paths = track_glints(ex.lb[:, :, :2], mid, ex.gl, np.array(r_known), u)
    else:
        paths = np.full((n, 2), -1)
    for e in (0, 1):
        c = ex.lb[:, e, :2]
        r = r_all[e]
        ap = ex.aperture[:, e]
        ap_med = float(np.nanmedian(ap)) if np.isfinite(ap).any() else float("nan")
        rms = ex.lb_rms[:, e]
        rms_med = float(np.nanmedian(rms)) if np.isfinite(rms).any() else float("nan")
        open_ = np.isfinite(c[:, 0]) & (ap > 0.6 * ap_med) & (rms < max(3 * rms_med, 0.08 * r))
        # élargit les fermetures d'une image de chaque côté (bords de clignement)
        closed = ~open_
        closed = closed | np.roll(closed, 1) | np.roll(closed, -1)
        closed[0], closed[-1] = ~open_[0], ~open_[-1]
        open_ = ~closed
        path = paths[:, e]
        g = np.full((n, 2), np.nan)
        gs = np.full(n, np.nan)
        sel = path >= 0
        g[sel] = ex.gl[sel, e, path[sel], :2]
        gs[sel] = ex.gl[sel, e, path[sel], 2]
        has_g = sel & open_
        rel = (c - g) / r
        pccr = np.stack([(rel * u).sum(axis=1), (rel * v).sum(axis=1)], axis=1)
        pccr[~has_g] = np.nan
        limb = ((c - mid[:, e]) * u).sum(axis=1) / r
        limb[~open_] = np.nan
        k_lp = _robust_slope(pccr[:, 0], limb)
        # stabilité du reflet retenu (saut d'une image à l'autre, hors mouvement attendu)
        jump = np.hypot(*np.diff(g - K_GLINT * c, axis=0).T) / r if n > 1 else np.array([np.nan])
        eyes.append(
            EyeTrack(
                pccr=pccr, limb=limb, open_=open_, has_glint=has_g, glint_strength=gs, glint_xy=g, r=r,
                limb_per_pccr=k_lp,
                quality=dict(
                    openPct=round(100 * float(open_.mean()), 1),
                    glintPct=round(100 * float(has_g.mean()), 1),
                    glintStrength=None if not np.isfinite(gs).any() else round(float(np.nanmedian(gs)), 1),
                    glintOffset=None if not has_g.any() else [round(float(x), 3) for x in np.nanmedian(-rel[has_g], axis=0)],
                    glintJumpP95=None if not np.isfinite(jump).any() else round(float(np.nanpercentile(jump, 95)), 3),
                    limbPerPccr=None if not np.isfinite(k_lp) else round(k_lp, 3),
                    irisRadiusPx=None if not np.isfinite(r) else round(r, 2),
                    limbusRmsPx=None if not np.isfinite(rms_med) else round(rms_med, 3),
                ),
            )
        )
    r_mean = float(np.nanmean(r_all)) if np.isfinite(r_all).any() else float("nan")
    centre = mid.mean(axis=1)
    c0 = np.nanmedian(centre, axis=0)
    head_shift = ((centre - c0) * u).sum(axis=1) / r_mean
    return GazeRaw(t=ex.t, eyes=eyes, u=u, head_shift=head_shift, head_yaw=ex.head[:, 0], fs=fs)
