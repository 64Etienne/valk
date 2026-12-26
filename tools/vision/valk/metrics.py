"""Du signal du regard aux métriques : géométrie, calibration, poursuite, saccades, maintien.

Convention d'angle : degrés, 0 = milieu de l'écran, + = droite de l'utilisateur.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .events import PiecewiseFit, SaccadeResponse, blinks, fit_piecewise, fit_saccade, noise_sigma
from .stimulus import Phase, Stimulus

IRIS_RADIUS_MM = 5.85  # demi-diamètre horizontal visible de l'iris (11,7 ± 0,5 mm)
FOCAL_LONG_SIDE = 0.80  # focale vidéo de la caméra frontale / grand côté de l'image (mesurée, iPhone 14 Pro)
K_PCCR = 0.786  # (10,2 − 5,6) / 5,85 : pccr par unité de sin(rotation)
SETTLE_MS = 350.0  # temps laissé à l'œil pour rejoindre un point fixe avant de le lire
# Fin de fixation ignorée : quand le rythme est régulier, l'œil part AVANT la cible. Vu sur les clips
# réels de juillet 2026 : départ 0,3 s en avance dès le 3e point, ce qui faussait la calibration.
ANTICIPATION_MS = 330.0


def round_or_none(x: float | None, nd: int = 3):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def distance_mm(iris_radius_px: float, width: int, height: int) -> float:
    """Distance œil-caméra d'après la taille apparente de l'iris."""
    return FOCAL_LONG_SIDE * max(width, height) * IRIS_RADIUS_MM / iris_radius_px


def target_deg(stim: Stimulus, t_ms: np.ndarray, dist_mm: float) -> np.ndarray:
    return np.degrees(np.arctan2(stim.x_mm(t_ms), dist_mm))


# --- calibration -------------------------------------------------------------------------------


@dataclass
class EyeCalibration:
    a: float  # décalage : signal quand l'œil regarde le milieu de l'écran
    k: float  # signal par degré
    q: float  # terme quadratique (signal par degré²), 0 si non estimé
    r2: float
    rms_deg: float  # dispersion des points autour de l'ajustement
    n: int
    k_se: float
    source: str  # "capture" | "externe" | "physique"

    def to_deg(self, s: np.ndarray) -> np.ndarray:
        s = np.asarray(s, float)
        if self.q == 0.0:
            return (s - self.a) / self.k
        # racine de q·θ² + k·θ + (a − s) = 0 la plus proche de la solution linéaire
        disc = self.k**2 - 4 * self.q * (self.a - s)
        disc = np.where(disc > 0, disc, np.nan)
        return (-self.k + np.sign(self.k) * np.sqrt(disc)) / (2 * self.q)


def fixation_samples(stim: Stimulus, t_ms: np.ndarray, s: np.ndarray, dist: float) -> tuple[np.ndarray, np.ndarray]:
    """(angle de la cible, signal médian) pour chaque cible immobile (calibration et sauts)."""
    xs, ys = [], []
    for ph in stim.phases:
        if ph.kind not in ("fixation", "saccade"):
            continue
        for pt in ph.points():
            settle, early = (SETTLE_MS, ANTICIPATION_MS) if ph.kind == "fixation" else (480.0, 0.0)
            m = (t_ms >= pt["t0"] + settle) & (t_ms < pt["t1"] - early) & np.isfinite(s)
            if m.sum() >= 6:
                xs.append(math.degrees(math.atan2((pt["x"] - 0.5) * stim.travel_mm, dist)))
                ys.append(float(np.median(s[m])))
    return np.array(xs), np.array(ys)


def calibrate(x_deg: np.ndarray, y: np.ndarray, quadratic: bool = True) -> EyeCalibration | None:
    """Ajuste signal = a + k·θ (+ q·θ²) par moindres carrés robustes (poids de Tukey)."""
    if len(x_deg) < 4 or np.ptp(x_deg) < 3.0:
        return None
    quad = quadratic and len(x_deg) >= 10
    A = np.column_stack([np.ones_like(x_deg), x_deg] + ([x_deg**2] if quad else []))
    w = np.ones(len(y))
    beta = np.zeros(A.shape[1])
    for _ in range(12):
        W = A * w[:, None]
        beta = np.linalg.lstsq(W.T @ A, W.T @ y, rcond=None)[0]
        res = y - A @ beta
        s = 1.4826 * np.median(np.abs(res)) + 1e-6
        u = res / (4.685 * s)
        w = np.where(np.abs(u) < 1, (1 - u * u) ** 2, 0.0)
        if (w > 0.05).sum() < A.shape[1] + 1:
            w = np.ones(len(y))
            break
    keep = w > 0.05
    res = y - A @ beta
    dof = max(1, int(keep.sum()) - A.shape[1])
    s2 = float((w * res * res).sum() / dof)
    cov = s2 * np.linalg.pinv((A * w[:, None]).T @ A)
    yk = y[keep]
    ss = float(((yk - yk.mean()) ** 2).sum())
    r2 = 1 - float((res[keep] ** 2).sum()) / ss if ss > 0 else 0.0
    k = float(beta[1])
    if abs(k) < 1e-9:
        return None
    return EyeCalibration(
        a=float(beta[0]), k=k, q=float(beta[2]) if quad else 0.0, r2=r2, rms_deg=math.sqrt(s2) / abs(k),
        n=int(keep.sum()), k_se=float(math.sqrt(max(0.0, cov[1, 1]))), source="capture",
    )


def physical_calibration(a: float, sign: float = -1.0) -> EyeCalibration:
    """Échelle théorique du signal iris − reflet, sans calibration (±10 % d'une personne à l'autre)."""
    return EyeCalibration(a=a, k=sign * K_PCCR * math.pi / 180.0, q=0.0, r2=float("nan"), rms_deg=float("nan"),
                          n=0, k_se=0.1 * K_PCCR * math.pi / 180.0, source="physique")


# --- poursuite ---------------------------------------------------------------------------------


@dataclass
class PursuitMetrics:
    freq_hz: float
    peak_speed: float  # vitesse de pointe de la cible (°/s)
    gain: float  # gain de VITESSE du mouvement lisse, saccades retirées
    gain_se: float
    phase_ms: float  # retard (+) ou avance (−) du mouvement lisse
    position_gain: float  # gain de position, saccades comprises
    position_phase_ms: float  # retard de la position, saccades comprises
    smooth_fraction: float  # part du trajet de la cible couverte sans saccade
    catchup_rate: float  # saccades de rattrapage par seconde
    catchup_amp: float  # amplitude médiane (degrés)
    rmse: float  # écart regard − cible (degrés)
    n_steps: int
    used_s: float
    noise: float


def _conjugate(t: np.ndarray, eyes: np.ndarray, B: np.ndarray, fit: PiecewiseFit) -> list[tuple[int, int]]:
    """Garde les saccades présentes dans les DEUX yeux. Les yeux bougent ensemble (loi de Hering),
    le bruit de mesure de chaque œil est indépendant : une marche vue d'un seul côté est du bruit.
    Vérifié sur clips réels (tools/lab/conjugacy.py) : 98 à 100 % des marches ≥ 1° sont conjuguées,
    79 % seulement entre 0,5 et 1°."""
    cuts = [(s.k, s.width) for s in fit.steps]
    amps = []
    for e in (0, 1):
        if np.isfinite(eyes[:, e]).mean() < 0.5:
            return cuts
        f = fit_piecewise(t, eyes[:, e], B, fixed_cuts=cuts)
        amps.append({s.k: s.amp for s in f.steps})
    keep = []
    for s in fit.steps:
        a, b = amps[0].get(s.k), amps[1].get(s.k)
        if a is None or b is None or min(a * np.sign(s.amp), b * np.sign(s.amp)) >= 0.3 * abs(s.amp):
            keep.append((s.k, s.width))
    return keep


def analyze_pursuit(t_ms: np.ndarray, g: np.ndarray, ph: Phase, stim: Stimulus, dist: float, skip_ms: float = 1000.0,
                    fixed_cuts: list | None = None, eyes: np.ndarray | None = None) -> tuple[PursuitMetrics | None, PiecewiseFit | None, np.ndarray]:
    m = (t_ms >= ph.t0 + skip_ms) & (t_ms <= ph.t1 - 50.0)
    idx = np.where(m)[0]
    if len(idx) < 60 or np.isfinite(g[idx]).mean() < 0.6:
        return None, None, idx
    t = t_ms[idx] / 1000.0
    y = g[idx]
    p = ph.params
    w = 2 * math.pi * p["freqHz"]
    el = t - ph.t0 / 1000.0
    T = target_deg(stim, t_ms[idx], dist)
    amp_deg = math.degrees(math.atan2(p["amplitude"] * stim.travel_mm, dist))
    B = np.column_stack([np.sin(w * el), np.cos(w * el)])
    fit = fit_piecewise(t, y, B, fixed_cuts=fixed_cuts)
    if eyes is not None and fixed_cuts is None and fit.steps:
        good = _conjugate(t, eyes[idx], B, fit)
        if len(good) < len(fit.steps):
            fit = fit_piecewise(t, y, B, fixed_cuts=good)
    a, b = fit.coef
    gain = float(math.hypot(a, b) / amp_deg)
    # propagation : dG = (a·da + b·db) / (|c|·A)
    j = np.array([a, b]) / max(1e-9, math.hypot(a, b)) / amp_deg
    gain_se = float(math.sqrt(max(0.0, j @ fit.cov @ j)))
    phase_ms = float(-math.atan2(b, a) / w * 1000.0)
    ok = np.isfinite(y)
    A = np.column_stack([B[ok], np.ones(ok.sum())])
    c, *_ = np.linalg.lstsq(A, y[ok], rcond=None)
    pos_gain = float(math.hypot(c[0], c[1]) / amp_deg)
    used = float(ok.sum()) * float(np.median(np.diff(t)))
    # trajet de la cible couvert par les saccades (signées dans le sens de la cible)
    vT = np.gradient(T, t)
    path = float(np.nansum(np.abs(np.diff(T[ok])))) if ok.sum() > 2 else float("nan")
    comp = 0.0
    catch = []
    for s in fit.steps:
        v = float(np.interp(s.t, t, vT))
        comp += s.amp * np.sign(v)
        catch.append(abs(s.amp))
    err = y - T
    return (
        PursuitMetrics(
            freq_hz=p["freqHz"], peak_speed=amp_deg * w, gain=gain, gain_se=gain_se, phase_ms=phase_ms,
            position_gain=pos_gain, position_phase_ms=float(-math.atan2(c[1], c[0]) / w * 1000.0), smooth_fraction=float(1 - comp / path) if path > 0 else float("nan"),
            catchup_rate=len(fit.steps) / used if used > 0 else float("nan"),
            catchup_amp=float(np.median(catch)) if catch else float("nan"),
            rmse=float(np.sqrt(np.nanmean((err - np.nanmedian(err)) ** 2))), n_steps=len(fit.steps), used_s=used,
            noise=fit.sigma,
        ),
        fit,
        idx,
    )


# --- sauts de cible ------------------------------------------------------------------------------


@dataclass
class SaccadeMetrics:
    n: int
    n_ok: int
    latency_ms: float
    latency_se: float
    latency_sd: float
    gain: float
    gain_sd: float
    anticipations: int
    missed: int
    responses: list[SaccadeResponse] = field(default_factory=list)


def analyze_saccades(t_ms: np.ndarray, g: np.ndarray, phases: list[Phase], stim: Stimulus, dist: float,
                     expo_ms: float) -> SaccadeMetrics | None:
    t = t_ms / 1000.0
    sigma = noise_sigma(g)
    out: list[SaccadeResponse] = []
    for ph in phases:
        pts = ph.points()
        for p0, p1 in zip(pts[:-1], pts[1:]):
            x0 = math.degrees(math.atan2((p0["x"] - 0.5) * stim.travel_mm, dist))
            x1 = math.degrees(math.atan2((p1["x"] - 0.5) * stim.travel_mm, dist))
            if abs(x1 - x0) < 2.0:
                continue
            out.append(fit_saccade(t, g, p1["t0"] / 1000.0, x0, x1, sigma, expo_ms, t_next=p1["t1"] / 1000.0))
    if not out:
        return None
    lat = np.array([r.latency_ms for r in out if r.status == "ok"])
    gn = np.array([r.gain for r in out if r.status == "ok"])
    if len(lat) >= 3:
        med = float(np.median(lat))
        sd = float(1.4826 * np.median(np.abs(lat - med)))
        se = 1.2533 * max(sd, 1.0) / math.sqrt(len(lat))
        gmed, gsd = float(np.median(gn)), float(1.4826 * np.median(np.abs(gn - np.median(gn))))
    else:
        med = sd = se = gmed = gsd = float("nan")
    return SaccadeMetrics(
        n=len(out), n_ok=len(lat), latency_ms=med, latency_se=se, latency_sd=sd, gain=gmed, gain_sd=gsd,
        anticipations=sum(r.status == "anticipation" for r in out),
        missed=sum(r.status == "aucune réponse" for r in out), responses=out,
    )


# --- maintien du regard (nystagmus) ---------------------------------------------------------------


@dataclass
class HoldMetrics:
    label: str
    eccentricity: float  # rotation de l'œil dans l'orbite (degrés) : cible + rotation de la tête
    drift: float  # vitesse de phase lente (°/s), + = vers le centre (sens du nystagmus)
    drift_se: float
    beat_rate: float  # secousses rapides vers l'extérieur, par seconde
    beat_amp: float
    used_s: float
    noise: float


def analyze_hold(t_ms: np.ndarray, g: np.ndarray, head_yaw: np.ndarray, pt: dict, stim: Stimulus, dist: float,
                 label: str, side: float, yaw0: float = 0.0, settle_ms: float = 600.0) -> HoldMetrics | None:
    """Dérive lente et secousses pendant un regard maintenu.

    `side` : +1 si l'œil est tourné vers la droite de l'utilisateur dans son orbite, −1 à gauche.
    Modèle : une pente commune à tous les segments séparés par des marches. `yaw0` : lacet de la
    tête de face (médiane pendant la calibration).
    """
    m = (t_ms >= pt["t0"] + settle_ms) & (t_ms < pt["t1"] - 30.0)
    idx = np.where(m)[0]
    if len(idx) < 45 or np.isfinite(g[idx]).mean() < 0.6:
        return None
    t = t_ms[idx] / 1000.0
    y = g[idx]
    fit = fit_piecewise(t, y, (t - t.mean())[:, None])
    v = float(fit.coef[0])
    used = float(np.isfinite(y).sum()) * float(np.median(np.diff(t)))
    # sens du nystagmus évoqué par le regard : dérive lente vers le centre, secousse vers l'extérieur
    outward = [s for s in fit.steps if np.sign(s.amp) == np.sign(side)]
    x = math.degrees(math.atan2((pt["x"] - 0.5) * stim.travel_mm, dist))
    yaw = float(np.nanmedian(head_yaw[idx])) if np.isfinite(head_yaw[idx]).any() else yaw0
    return HoldMetrics(
        label=label, eccentricity=side * x + abs(yaw - yaw0), drift=-side * v, drift_se=float(math.sqrt(max(0.0, fit.cov[0, 0]))),
        beat_rate=len(outward) / used if used > 0 else float("nan"),
        beat_amp=float(np.median([abs(s.amp) for s in outward])) if outward else 0.0, used_s=used, noise=fit.sigma,
    )


# --- stabilité et vigilance -------------------------------------------------------------------------


def fixation_stability(stim: Stimulus, t_ms: np.ndarray, g: np.ndarray) -> float:
    """Dispersion lente du regard sur une cible immobile (degrés). NaN si indisponible.

    Écart-type de moyennes de 4 images consécutives, part du bruit de mesure (σ²/4) retirée. Indicatif :
    à 30 images/s, une dérive de moins de ~0,1° se confond avec le bruit."""
    out = []
    for ph in stim.phases:
        if ph.kind not in ("fixation", "saccade"):
            continue
        for pt in ph.points():
            m = (t_ms >= pt["t0"] + 500.0) & (t_ms < pt["t1"]) & np.isfinite(g)
            y = g[m]
            if len(y) < 14:
                continue
            nb = len(y) // 4
            blocks = y[: 4 * nb].reshape(nb, 4).mean(axis=1)
            d2 = y[2:] - 2 * y[1:-1] + y[:-2]
            out.append(float(np.var(blocks, ddof=1) - np.mean(d2**2) / 6.0 / 4.0))
    if len(out) < 4:
        return float("nan")
    return float(math.sqrt(max(0.0, np.median(out))))


def vigilance(t_s: np.ndarray, aperture: np.ndarray) -> dict:
    bl, perclos, ref = blinks(t_s, aperture)
    dur = float(t_s[-1] - t_s[0]) if len(t_s) > 1 else float("nan")
    d = [1000 * (b.t1 - b.t0) for b in bl]
    return dict(
        blinkRate=round_or_none(60.0 * len(bl) / dur if dur else None, 2),
        blinkMs=round_or_none(float(np.median(d)) if d else None, 0),
        perclos=round_or_none(perclos, 4), aperture=round_or_none(ref, 3), blinks=len(bl),
    )
