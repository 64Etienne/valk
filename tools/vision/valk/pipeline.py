"""Chaîne complète : clip + fiche de capture -> rapport d'analyse (dictionnaire JSON).

`analyze_signal` part du signal du regard (réel ou simulé) : les simulations empruntent donc
exactement le même code que la production. `analyze_clip` ajoute extraction et synchronisation.
"""
from __future__ import annotations

import math

import numpy as np

from . import gaze as G
from . import metrics as M
from .events import noise_sigma
from .extract import Extraction, extract
from .stimulus import Stimulus, parse_sidecar
from .sync import SyncResult, frame_mid_times, synchronize

ANALYSIS_VERSION = 3
r = M.round_or_none

# seuils de qualité (degrés, %, ms)
MAX_NOISE_DEG = 0.45
MIN_GLINT_PCT = 60.0
MIN_OPEN_PCT = 80.0
MIN_CALIB_R2 = 0.95
MAX_CALIB_RMS_DEG = 1.2
SCALE_RANGE = (0.70, 1.35)


def _calibrate_eyes(stim: Stimulus, t_ms, sig, dist, external: list | None):
    """Une calibration par œil : dans la capture, sinon externe, sinon échelle physique (signal pccr)."""
    cals = []
    for e in (0, 1):
        s = sig[:, e]
        c = None
        if np.isfinite(s).sum() >= 60:
            x, y = M.fixation_samples(stim, t_ms, s, dist)
            c = M.calibrate(x, y)
            if c is None and external and external[e]:
                x = external[e]
                k = float(x["k"]) * (float(x.get("dist", dist)) / dist if x.get("perMm") else 1.0)
                # le décalage dépend de la pose : relu sur la capture (médiane du signal, cible centrée)
                c = M.EyeCalibration(a=float(np.nanmedian(s)), k=k, q=0.0, r2=float(x.get("r2", "nan")),
                                     rms_deg=float("nan"), n=0, k_se=float(x.get("kSe", 0.0)), source="externe")
            if c is None:
                c = M.physical_calibration(float(np.nanmedian(s)))
        cals.append(c)
    return cals


def analyze_signal(
    t_ms: np.ndarray, sig: np.ndarray, aperture: np.ndarray, head_yaw: np.ndarray, stim: Stimulus, dist: float,
    expo_ms: float, external: list | None = None, signal_kind: str = "pccr",
) -> dict:
    """t_ms : milieu d'exposition (horloge du stimulus) ; sig : (n, 2) signal horizontal par œil."""
    cals = _calibrate_eyes(stim, t_ms, sig, dist, external)
    g_eye = np.full(sig.shape, np.nan)
    use = []
    for e, c in enumerate(cals):
        if c is None:
            continue
        good = c.source != "capture" or (c.r2 >= 0.85 and SCALE_RANGE[0] * 0.8 < abs(c.k) / (M.K_PCCR * math.pi / 180) < SCALE_RANGE[1] * 1.6)
        if signal_kind == "pccr" and not good:
            continue
        g_eye[:, e] = c.to_deg(sig[:, e])
        use.append(e)
    if not use:
        return dict(ok=False, reason="calibration impossible", calibration=[_cal_json(c) for c in cals])
    # moyenne des deux yeux quand les deux sont mesurés ; décalage entre yeux retiré pour éviter
    # une marche artificielle quand un œil manque
    if len(use) == 2:
        d = g_eye[:, 0] - g_eye[:, 1]
        off = float(np.nanmedian(d)) if np.isfinite(d).any() else 0.0
        a, b = g_eye[:, 0] - off / 2, g_eye[:, 1] + off / 2
        g = np.where(np.isfinite(a) & np.isfinite(b), (a + b) / 2, np.where(np.isfinite(a), a, b))
        dd = d - G.smooth(d, 15, 2)
        dd = dd[np.isfinite(d)]
        bino = float(1.4826 * np.median(np.abs(dd - np.median(dd))) / 2) if len(dd) > 30 else float("nan")
        # accord des deux yeux sur les échelles (indépendantes) : contrôle de cohérence
        ratio = cals[0].k / cals[1].k if cals[1].k else float("nan")
    else:
        g, bino, ratio = g_eye[:, use[0]], float("nan"), float("nan")

    pursuits, traces = [], {}
    for ph in stim.of_kind("pursuit"):
        pm, fit, idx = M.analyze_pursuit(t_ms, g, ph, stim, dist, eyes=g_eye if len(use) == 2 else None)
        if pm is None:
            continue
        # gain de chaque œil séparément : deux mesures indépendantes de la même grandeur
        per_eye = []
        for e in use:
            pe, _, _ = M.analyze_pursuit(t_ms, g_eye[:, e], ph, stim, dist, fixed_cuts=[(s.k, s.width) for s in fit.steps])
            per_eye.append(r(pe.gain) if pe else None)
        pursuits.append(dict(
            label=ph.label, freqHz=pm.freq_hz, peakSpeed=r(pm.peak_speed, 1), gain=r(pm.gain, 4), gainSe=r(pm.gain_se, 4),
            phaseMs=r(pm.phase_ms, 1), positionGain=r(pm.position_gain, 4), positionPhaseMs=r(pm.position_phase_ms, 1), smoothFraction=r(pm.smooth_fraction, 4),
            catchupRate=r(pm.catchup_rate, 3), catchupAmp=r(pm.catchup_amp, 3), rmse=r(pm.rmse, 3), nSaccades=pm.n_steps,
            usedS=r(pm.used_s, 1), gainPerEye=per_eye,
            saccades=[dict(t=r(s.t * 1000.0, 0), amp=r(s.amp, 2)) for s in fit.steps],
        ))

    sm = M.analyze_saccades(t_ms, g, stim.of_kind("saccade"), stim, dist, expo_ms)
    saccades = None
    if sm is not None:
        saccades = dict(
            n=sm.n, nOk=sm.n_ok, latencyMs=r(sm.latency_ms, 1), latencySe=r(sm.latency_se, 1), latencySd=r(sm.latency_sd, 1),
            gain=r(sm.gain, 3), gainSd=r(sm.gain_sd, 3), anticipations=sm.anticipations, missed=sm.missed,
            responses=[dict(t=r(x.t_target * 1000.0, 0), target=r(x.amp_target, 1), latencyMs=r(x.latency_ms, 1),
                            gain=r(x.gain, 3), status=x.status) for x in sm.responses],
        )

    holds = []
    calib = [p for p in stim.phases if p.kind == "fixation"]
    m0 = np.zeros(len(t_ms), bool)
    for p in calib:
        m0 |= (t_ms >= p.t0) & (t_ms <= p.t1)
    yaw0 = float(np.nanmedian(head_yaw[m0])) if m0.any() and np.isfinite(head_yaw[m0]).any() else 0.0
    for ph in stim.of_kind("hold"):
        side = ph.params.get("side", 1.0)
        for pt in ph.points():
            h = M.analyze_hold(t_ms, g, head_yaw, pt, stim, dist, ph.label, side, yaw0)
            if h is not None:
                holds.append(dict(label=h.label, eccentricity=r(h.eccentricity, 1), drift=r(h.drift, 2), driftSe=r(h.drift_se, 2),
                                  beatRate=r(h.beat_rate, 2), beatAmp=r(h.beat_amp, 2), usedS=r(h.used_s, 1)))

    target = M.target_deg(stim, t_ms, dist)
    fixation = M.fixation_stability(stim, t_ms, g)
    noise = noise_sigma(g)
    return dict(
        ok=True, signal=signal_kind, distanceMm=r(dist, 0), noiseDeg=r(noise, 3), binocularNoiseDeg=r(bino, 3),
        eyesUsed=use, eyeScaleRatio=r(ratio, 3), calibration=[_cal_json(c) for c in cals],
        pursuit=pursuits, saccades=saccades, hold=holds, fixationSd=r(fixation, 3),
        vigilance=M.vigilance(t_ms / 1000.0, aperture),
        _series=dict(t=t_ms, gaze=g, target=target),
    )


def _cal_json(c: M.EyeCalibration | None):
    if c is None:
        return None
    scale = abs(c.k) / (M.K_PCCR * math.pi / 180.0)
    return dict(source=c.source, a=r(c.a, 5), k=r(c.k, 6), q=r(c.q, 7), r2=r(c.r2, 4), rmsDeg=r(c.rms_deg, 3), n=c.n,
                kSe=r(c.k_se, 7), scaleVsPhysics=r(scale, 3))


def feature_vector(rep: dict) -> dict:
    """Les grandeurs suivies d'une séance à l'autre (None si non mesurée)."""
    out: dict[str, float | None] = {}
    # grandeurs propres au protocole v2 : les anciennes captures (0,25 Hz, course de 5°) ne sont pas
    # comparables et ne remplissent donc aucune de ces cases
    by = {round(p["freqHz"], 2): p for p in rep.get("pursuit", [])}
    fast, slow = by.get(0.4), by.get(0.2)
    if fast:
        out["gainFast"] = fast["gain"]
        out["phaseFast"] = fast["phaseMs"]
        out["catchupRate"] = fast["catchupRate"]
        out["catchupAmp"] = fast["catchupAmp"]
        out["smoothFraction"] = fast["smoothFraction"]
    if slow:
        out["gainSlow"] = slow["gain"]
    s = rep.get("saccades")
    if s and s["nOk"] >= 8:
        out["saccLatency"] = s["latencyMs"]
        out["saccGain"] = s["gain"]
    h = rep.get("hold") or []
    if h:
        out["holdDrift"] = r(float(np.mean([x["drift"] for x in h])), 3)
        out["holdBeats"] = r(float(np.mean([x["beatRate"] for x in h])), 3)
    out["fixationSd"] = rep.get("fixationSd")
    v = rep.get("vigilance") or {}
    out["blinkMs"] = v.get("blinkMs")
    out["perclos"] = v.get("perclos")
    return out


def quality(rep: dict, sync: SyncResult | None, eyes: list | None, ex: Extraction | None, frames: dict | None = None) -> dict:
    """Verdict de qualité avec raisons lisibles par l'utilisateur et consigne de correction."""
    issues = []

    def add(code, level, msg, fix):
        issues.append(dict(code=code, level=level, message=msg, fix=fix))

    if ex is not None:
        face = 100 * float(ex.ok.mean())
        if face < 90:
            add("visage", "bloquant", f"Visage visible sur {face:.0f} % des images seulement.",
                "Garde tout le visage dans le cadre, téléphone à hauteur des yeux.")
    if sync is not None and sync.status != "verified":
        add("synchro", "bloquant", "Les flashs de synchronisation n'ont pas été retrouvés dans la vidéo.",
            "Baisse un peu la lumière de la pièce et rapproche le téléphone (25 à 30 cm).")
    if eyes is not None:
        op = max(e.quality["openPct"] for e in eyes)
        gl = max(e.quality["glintPct"] for e in eyes)
        if op < MIN_OPEN_PCT:
            add("paupieres", "bloquant", f"Iris mesurable sur {op:.0f} % des images seulement.",
                "Ouvre bien les yeux et tiens le téléphone à hauteur du regard, pas plus bas.")
        if gl < MIN_GLINT_PCT:
            add("reflet", "bloquant", f"Reflet de l'écran visible dans l'œil sur {gl:.0f} % des images.",
                "Mets-toi dos à la fenêtre ou aux lampes, luminosité de l'écran au maximum, sans lunettes.")
    if frames and frames.get("n") and (frames["late"] / frames["n"] > 0.03 or frames["maxGapMs"] > 400):
        add("affichage", "attention", "Le point s'est affiché par à-coups pendant le test.",
            "Ferme les autres apps et désactive le mode économie d'énergie.")
    if not rep.get("ok"):
        add("calibration", "bloquant", "La calibration n'a pas pu être calculée.", "Suis bien chaque point du début du test.")
    else:
        n = rep.get("noiseDeg")
        if n is not None and n > MAX_NOISE_DEG:
            add("bruit", "bloquant", f"Mesure trop bruitée ({n:.2f}° par image).", "Plus de lumière sur le visage, téléphone stable.")
        cs = [c for i, c in enumerate(rep["calibration"]) if c and i in rep["eyesUsed"]]
        cap = [c for c in cs if c["source"] == "capture"]
        if cap:
            best = max(cap, key=lambda c: c["r2"] or 0)
            if (best["r2"] or 0) < MIN_CALIB_R2 or (best["rmsDeg"] or 9) > MAX_CALIB_RMS_DEG:
                add("calibration", "bloquant", "Calibration peu fiable.", "Regarde chaque point jusqu'à ce qu'il se déplace.")
            if not any(SCALE_RANGE[0] <= c["scaleVsPhysics"] <= SCALE_RANGE[1] for c in cap):
                add("echelle", "attention", "Échelle de l'œil inhabituelle par rapport au modèle physique.",
                    "Vérifie qu'aucune lampe ne se reflète dans l'œil.")
        elif any(c["source"] == "externe" for c in cs):
            add("calibration_empruntee", "attention", "Calibration empruntée à une autre prise du même moment.",
                "Le nouveau test calibre et mesure en une seule prise.")
        elif rep.get("signal") == "pccr":
            add("sans_calibration", "attention", "Pas de calibration dans cette capture : gains à ±10 %.",
                "Refais le test complet (nouveau protocole).")
        if len(rep["eyesUsed"]) < 2:
            add("un_oeil", "attention", "Un seul œil exploitable.", "Éclaire les deux côtés du visage de la même façon.")
    blocking = any(i["level"] == "bloquant" for i in issues)
    return dict(status="inexploitable" if blocking else ("moyenne" if issues else "bonne"), usable=not blocking, issues=issues)


def _downsample(series: dict, sync: SyncResult, stim: Stimulus) -> dict:
    t0 = stim.span_ms()[0]
    g = series["gaze"]
    return dict(
        t=[round(float(x) - t0) for x in series["t"]],
        gaze=[None if not np.isfinite(v) else round(float(v), 2) for v in g],
        target=[None if not np.isfinite(v) else round(float(v), 2) for v in series["target"]],
        phases=[dict(kind=p.kind, label=p.label, t0=round(p.t0 - t0), t1=round(p.t1 - t0)) for p in stim.phases],
    )


def analyze_extraction(ex: Extraction, stim: Stimulus, external: list | None = None) -> dict:
    gz = G.build(ex)
    strength = np.stack([e.glint_strength for e in gz.eyes])
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            glint = np.nanmean(strength, axis=0)
    sync = synchronize(ex.t, dict(face=ex.luma_face, all=ex.luma_all, glint=glint), stim.markers)
    t_ms = frame_mid_times(ex.t, sync)
    dt = float(np.median(np.diff(ex.t))) * 1000.0
    rr = [e.r for e in gz.eyes if np.isfinite(e.r)]
    dist = M.distance_mm(float(np.mean(rr)), ex.width, ex.height) if rr else float("nan")
    base = dict(
        analysisVersion=ANALYSIS_VERSION, protocolVersion=stim.version,
        sync=dict(status=sync.status, channel=sync.channel, uncertaintyMs=r(sync.uncertainty_ms, 1), score=r(sync.score, 3),
                  contrast=r(sync.contrast, 1), exposureFrac=sync.exposure_frac, bMs=r(sync.b_ms, 2),
                  freeSlope=r(sync.free_slope, 5), markers=sync.n_markers),
        video=dict(width=ex.width, height=ex.height, fps=r(1000.0 / dt, 2), frames=len(ex.t), **{k: ex.meta[k] for k in ("frameIntervalMs", "facePct", "ptsSource", "rotation") if k in ex.meta}),
        eyes=[e.quality for e in gz.eyes],
    )
    if sync.status != "verified" or not rr:
        rep = dict(ok=False, reason="synchronisation impossible" if rr else "iris non mesuré", calibration=[None, None])
        return {**base, **rep, "quality": quality(rep, sync, gz.eyes, ex, stim.extra.get("frames")), "features": {}}
    pccr_ok = max(e.quality["glintPct"] for e in gz.eyes) >= MIN_GLINT_PCT
    if pccr_ok:
        sig = np.stack([np.where(np.isfinite(e.pccr[:, 0]), e.pccr[:, 0], np.nan) for e in gz.eyes], axis=1)
        for j, e in enumerate(gz.eyes):
            if e.quality["glintPct"] < MIN_GLINT_PCT:
                sig[:, j] = np.nan
        kind = "pccr"
    else:
        sig = np.stack([e.limb for e in gz.eyes], axis=1)
        kind = "limbe"
    rep = analyze_signal(t_ms, sig, ex.aperture, ex.head[:, 0], stim, dist, sync.exposure_frac * dt, external, kind)
    series = rep.pop("_series", None)
    q = quality(rep, sync, gz.eyes, ex, stim.extra.get("frames"))
    out = {**base, **rep, "quality": q, "features": feature_vector(rep) if rep.get("ok") and q["usable"] else {}}
    if series is not None:
        out["series"] = _downsample(series, sync, stim)
    return out


def analyze_clip(clip: str, sidecar: dict, model_path: str, external: list | None = None, workers: int = 1,
                 progress=None) -> tuple[dict, Extraction]:
    stim = parse_sidecar(sidecar)
    ex = extract(clip, model_path, workers=workers, progress=progress)
    return analyze_extraction(ex, stim, external), ex
