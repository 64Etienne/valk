"""Simulateur oculomoteur avec vérité terrain.

Produit, pour un stimulus donné, le mouvement des yeux d'une personne fictive à 1000 Hz, puis ce
que la caméra en voit : images à 30 Hz, intégration sur l'exposition, bruit de mesure, clignements,
erreur de synchronisation, tête tournée. Les effets de l'alcool suivent les pentes mesurées par
Tyson et al. 2021 (J Physiol 599:1225, 16 personnes) ; la variabilité d'un jour à l'autre chez une
même personne suit Bargary et al. 2017 (Vision Res 141:157, ~104 personnes revues à 19 jours).

Il sert à répondre à trois questions que des vidéos sans vérité terrain ne peuvent pas trancher :
l'analyse retrouve-t-elle les vraies valeurs ? avec quelle dispersion ? quel écart est détectable ?
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .events import saccade_duration_ms
from .metrics import K_PCCR
from .stimulus import Stimulus

FS = 1000.0


@dataclass
class Subject:
    gain_slow: float = 0.93  # gain de vitesse à ~13 °/s
    gain_fast: float = 0.82  # gain de vitesse à ~27 °/s
    phase_ms: float = 25.0  # retard du mouvement lisse (la cible sinusoïdale est prévisible)
    catch_thr: float = 1.45  # erreur de position (°) qui déclenche une saccade de rattrapage
    catch_thr_sd: float = 0.35
    sacc_latency_ms: float = 190.0
    sacc_latency_sd: float = 32.0
    sacc_gain: float = 0.93
    sacc_gain_sd: float = 0.06
    fix_sd: float = 0.12  # dérive lente en fixation (°)
    landing_sd: float = 0.35  # erreur de position d'une fixation à l'autre (°)
    micro_rate: float = 1.0
    micro_amp: float = 0.25
    hgn_drift: float = 0.0  # vitesse de phase lente en regard excentré (°/s)
    sensitivity: float = 1.0  # sensibilité personnelle à l'alcool (multiplie tous les effets)
    blink_per_min: float = 12.0
    blink_ms: float = 160.0


# variabilité d'une séance à l'autre chez la même personne (écart-type)
SESSION_SD = dict(gain=0.052, sacc_latency_ms=7.4, catch_thr=0.12, phase_ms=5.0, sacc_gain=0.015, fix_sd=0.02, hgn_drift=0.25)


def session_of(sub: Subject, rng: np.random.Generator, scale: float = 1.0) -> Subject:
    """La même personne, un autre jour (sobre)."""
    dg = rng.normal(0, SESSION_SD["gain"] * scale)
    return replace(
        sub,
        gain_slow=min(1.05, sub.gain_slow + 0.6 * dg),
        gain_fast=min(1.05, sub.gain_fast + dg),
        sacc_latency_ms=sub.sacc_latency_ms + rng.normal(0, SESSION_SD["sacc_latency_ms"] * scale),
        catch_thr=max(0.6, sub.catch_thr + rng.normal(0, SESSION_SD["catch_thr"] * scale)),
        phase_ms=sub.phase_ms + rng.normal(0, SESSION_SD["phase_ms"] * scale),
        sacc_gain=sub.sacc_gain + rng.normal(0, SESSION_SD["sacc_gain"] * scale),
        fix_sd=max(0.04, sub.fix_sd + rng.normal(0, SESSION_SD["fix_sd"] * scale)),
        # nystagmus physiologique en regard très excentré : présent chez la moitié des sobres
        hgn_drift=max(0.0, sub.hgn_drift + rng.normal(0, SESSION_SD["hgn_drift"] * scale)),
    )


def random_subject(rng: np.random.Generator) -> Subject:
    """Une autre personne (dispersion entre personnes : Bargary 2017)."""
    g = rng.normal(0, 0.10)
    return replace(
        Subject(),
        gain_fast=float(np.clip(0.82 + g, 0.55, 1.0)),
        gain_slow=float(np.clip(0.93 + 0.5 * g, 0.7, 1.02)),
        sacc_latency_ms=float(np.clip(rng.normal(190, 18), 150, 250)),
        catch_thr=float(np.clip(rng.normal(1.45, 0.25), 0.8, 2.2)),
        blink_per_min=float(np.clip(rng.normal(12, 5), 3, 30)),
        hgn_drift=float(max(0.0, rng.normal(0.0, 0.5))),
        sensitivity=float(np.exp(rng.normal(0.0, 0.35))),
    )


def with_alcohol(sub: Subject, bac_pct: float) -> Subject:
    """Applique les effets de l'alcool (alcoolémie en %, 0,05 = 0,5 g/L).

    Tyson 2021, par 0,01 % : gain −3,89 % (cible à 16-24 °/s), amplitude des rattrapages +8,17 %,
    latence de poursuite +1,43 %. Latence des saccades : +10 % à 0,08 % (Lockemann & Westhofen 1996).
    Dérive du regard excentré : ×2,2 à 0,06 % (Romano 2017) ; nystagmus net à 35-40° d'excentricité
    au-delà de 0,10 % (Tharp 1981). La vitesse de dérive (100 °/s par % au-delà de 0,04 %) est une
    approximation : aucune source lue ne la donne à cette excentricité. Les chiffres de détection du
    dépôt sont donc donnés SANS cette grandeur. La sensibilité varie d'une personne à l'autre (±35 %).
    """
    u = sub.sensitivity * bac_pct / 0.01
    return replace(
        sub,
        gain_slow=sub.gain_slow * (1 - 0.0389 * 0.6 * u),
        gain_fast=sub.gain_fast * (1 - 0.0389 * u),
        catch_thr=sub.catch_thr * (1 + 0.0817 * u),
        sacc_latency_ms=sub.sacc_latency_ms * (1 + 0.0125 * u),
        phase_ms=sub.phase_ms * (1 + 0.0143 * u),
        hgn_drift=sub.hgn_drift + sub.sensitivity * max(0.0, bac_pct - 0.04) * 100.0,
    )


@dataclass
class Trace:
    t_ms: np.ndarray  # horloge du stimulus, 1 kHz
    target: np.ndarray  # degrés
    eye: np.ndarray  # degrés, vérité terrain
    saccades: list[tuple[float, float]]  # (instant ms, amplitude °)
    blinks: list[tuple[float, float]]
    latencies: list[tuple[float, float]]  # (instant du saut de cible, latence ms)


def _prof(x: float) -> float:
    return x * x * x * (10 - 15 * x + 6 * x * x)


def simulate_eye(stim: Stimulus, sub: Subject, dist: float, rng: np.random.Generator) -> Trace:
    t0, t1 = stim.span_ms()
    t = np.arange(t0, t1, 1000.0 / FS)
    n = len(t)
    target = np.degrees(np.arctan2(stim.x_mm(t), dist))
    known = np.where(np.isfinite(target))[0]
    if len(known):  # entre deux phases, la cible reste où elle est
        last = np.maximum.accumulate(np.where(np.isfinite(target), np.arange(n), 0))
        target = np.where(np.isfinite(target), target, target[last])
        target[: known[0]] = target[known[0]]
    kind = np.zeros(n, int)  # 0 fixe, 1 poursuite, 2 maintien excentré
    gain = np.zeros(n)
    since = np.zeros(n)
    side = np.zeros(n)
    for ph in stim.phases:
        m = (t >= ph.t0) & (t <= ph.t1)
        if ph.kind == "pursuit":
            kind[m] = 1
            gain[m] = sub.gain_slow if ph.params["freqHz"] < 0.3 else sub.gain_fast
            since[m] = t[m] - ph.t0
        elif ph.kind == "hold":
            kind[m] = 2
            side[m] = ph.params.get("side", 1.0)
    # vitesse du mouvement lisse : la cible retardée, multipliée par le gain
    lag = int(round(sub.phase_ms * FS / 1000.0))
    vT = np.gradient(target) * FS
    vlag = np.concatenate([np.zeros(max(0, lag)), vT[: n - lag]]) if lag >= 0 else vT
    ramp = 1.0 / (1.0 + np.exp(-(since - 160.0) / 25.0))
    smooth = np.where(kind == 1, gain * vlag * ramp, 0.0)
    smooth = np.where(kind == 2, -side * sub.hgn_drift, smooth)
    jump = np.abs(np.diff(target, prepend=target[0])) > 0.5
    noise = rng.normal(0, 1, n)
    uni = rng.random(n)
    th = math.exp(-1.0 / (0.6 * FS))  # dérive de fixation : processus d'Ornstein-Uhlenbeck (0,6 s)
    dn = sub.fix_sd * math.sqrt(1 - th * th)

    eye = np.zeros(n)
    pos = float(target[0])
    offset = float(rng.normal(0, sub.landing_sd))
    drift = 0.0
    saccades, latencies = [], []
    plan = None
    refractory, carry = -1e9, 0.0
    pending = resp_at = corrective = None
    thr, beat_thr = sub.catch_thr, 1.7
    for i in range(n):
        ti = t[i]
        if kind[i] == 0 and jump[i]:
            lat = max(75.0, rng.normal(sub.sacc_latency_ms, sub.sacc_latency_sd) + rng.exponential(12.0) - 12.0)
            resp_at = ti + lat
            latencies.append((float(ti), float(lat)))
        if plan is not None:
            s0, dur, amp, p0 = plan
            x = (ti - s0) / dur
            if x < 1.0:
                # la poursuite continue pendant la saccade (sommation, de Brouwer et al. 2002)
                carry += smooth[i] / FS
                eye[i] = p0 + amp * _prof(x) + carry + drift
                continue
            pos = p0 + amp + carry
            plan = None
            refractory = ti
            if kind[i] == 0 and abs(target[i] + offset - pos) > 0.45:
                corrective = ti + rng.normal(160.0, 25.0)
        pos += smooth[i] / FS
        drift = th * drift + dn * noise[i]
        err = target[i] - pos
        go = None
        if resp_at is not None and ti >= resp_at:
            offset = float(rng.normal(0, sub.landing_sd))
            go = (target[i] + offset - pos) * rng.normal(sub.sacc_gain, sub.sacc_gain_sd)
            resp_at = None
        elif corrective is not None and ti >= corrective:
            go = target[i] + offset - pos
            corrective = None
        elif kind[i] == 1:
            if pending is None and abs(err) > thr and ti - refractory > 180.0:
                pending = ti + rng.normal(70.0, 20.0)
            if pending is not None and ti >= pending:
                go = err * rng.normal(0.97, 0.10)
                pending = None
                thr = max(0.4, rng.normal(sub.catch_thr, sub.catch_thr_sd))
        elif kind[i] == 2 and sub.hgn_drift > 0:
            # secousse rapide vers l'extérieur quand l'œil a assez dérivé (seuil tiré après chaque secousse)
            if abs(err + offset) > beat_thr and ti - refractory > 200.0:
                go = err + offset
                beat_thr = max(0.7, rng.normal(1.7, 0.4))
        elif abs(err + offset) > 2.0 and resp_at is None and corrective is None and ti - refractory > 250.0:
            go = err + offset
        elif uni[i] < sub.micro_rate / FS and ti - refractory > 250.0:
            go = float(np.clip(0.6 * (err + offset - drift) + rng.normal(0, sub.micro_amp), -0.8, 0.8))
        if go is not None and abs(go) > 0.05:
            plan = (ti, saccade_duration_ms(go), float(go), pos)
            carry = 0.0
            saccades.append((float(ti), float(go)))
        eye[i] = pos + drift
    bl = []
    mean_gap = 60000.0 / max(0.1, sub.blink_per_min)
    tb = t0 + rng.exponential(mean_gap)
    while tb < t1:
        d = max(80.0, rng.normal(sub.blink_ms, 30.0))
        bl.append((float(tb), float(tb + d)))
        tb += d + rng.exponential(mean_gap)
    return Trace(t, target, eye, saccades, bl, latencies)


@dataclass
class CameraModel:
    fps: float = 30.0
    exposure_frac: float = 0.6
    noise_r: float = 0.0035  # bruit de chaque œil sur le signal pccr, en rayons d'iris (mesuré : 0,0030 à 0,0040)
    sync_sd_ms: float = 3.0  # erreur résiduelle de synchronisation
    drop_prob: float = 0.0
    kappa: tuple = (0.06, -0.04)
    k_sd: float = 0.04  # dispersion de l'échelle K


@dataclass
class Sampled:
    t_ms: np.ndarray  # milieu d'exposition, horloge du stimulus (avec erreur de synchro)
    pccr: np.ndarray  # (n, 2)
    aperture: np.ndarray  # (n, 2)
    head_yaw: np.ndarray
    truth: np.ndarray  # degrés
    exposure_ms: float


def sample(tr: Trace, stim: Stimulus, cam: CameraModel, rng: np.random.Generator) -> Sampled:
    dt = 1000.0 / cam.fps
    starts = np.arange(tr.t_ms[0] + rng.uniform(0, dt), tr.t_ms[-1] - dt, dt)
    if cam.drop_prob > 0:
        starts = starts[rng.random(len(starts)) > cam.drop_prob]
    n = len(starts)
    ex = cam.exposure_frac * dt
    sub = (np.arange(12) + 0.5) / 12 * ex
    e = np.interp((starts[:, None] + sub[None, :]).ravel(), tr.t_ms, tr.eye).reshape(n, -1).mean(axis=1)
    closed = np.zeros(n)
    for a, b in tr.blinks:
        mid, half = 0.5 * (a + b), 0.5 * (b - a) + 15.0
        closed = np.maximum(closed, np.clip(1.25 * (1 - np.abs(starts + ex / 2 - mid) / half), 0, 1))
    ap = 0.66 * (1 - 0.95 * closed)
    k = K_PCCR * (1 + rng.normal(0, cam.k_sd))
    out = np.zeros((n, 2))
    for j in (0, 1):
        out[:, j] = cam.kappa[j] - k * np.sin(np.radians(e)) + rng.normal(0, cam.noise_r, n)
        out[ap < 0.6 * 0.66, j] = np.nan
    yaw = np.zeros(n)
    for ph in stim.phases:
        if ph.kind == "hold":
            yaw[(starts >= ph.t0 - 1500) & (starts <= ph.t1)] = -ph.params.get("side", 1.0) * 28.0
    tm = starts + ex / 2 + rng.normal(0, cam.sync_sd_ms)
    aps = np.stack([ap, ap], axis=1) * rng.normal(1, 0.02, (n, 2))
    return Sampled(tm, out, aps, yaw + rng.normal(0, 0.4, n), e, ex)
