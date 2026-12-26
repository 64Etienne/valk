"""Modèle du stimulus : lecture de la fiche de capture (« sidecar ») v1 et v2.

La fiche décrit, sur l'horloge du téléphone (performance.now, en ms), ce que l'écran a affiché :
marqueurs de synchronisation et phases du test. La position de la cible est PARAMÉTRIQUE
(recalculable à n'importe quel instant, donc sans erreur d'échantillonnage).

Position normalisée x ∈ [0, 1] le long de la course de la cible (0 = extrémité gauche vue par
l'utilisateur) ; `travel_mm` = longueur de cette course en millimètres sur l'écran.

v1 (clips de juin-juillet 2026) : un seul stimulus par capture (poursuite OU calibration),
portrait, pas d'information d'appareil -> géométrie de l'iPhone 14 Pro par défaut.
v2 : une capture enchaîne calibration, poursuites, saccades, maintien ; la fiche porte la
géométrie de l'écran.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .sync import Marker

# v1 : écran 393 pt de large, point de 28 pt, 153,3 pt par pouce (iPhone 14 Pro, mesuré sur les clips)
V1_SCREEN_W_PT = 393.0
V1_DOT_PT = 28.0
V1_PT_PER_INCH = 153.3


@dataclass
class Phase:
    kind: str  # "fixation" | "pursuit" | "saccade" | "hold"
    t0: float  # ms (horloge du stimulus)
    t1: float
    label: str = ""
    params: dict = field(default_factory=dict)

    # --- position de la cible ---
    def x(self, t_ms: np.ndarray) -> np.ndarray:
        t = np.asarray(t_ms, float)
        out = np.full(t.shape, np.nan)
        inside = (t >= self.t0) & (t <= self.t1)
        if self.kind == "pursuit":
            p = self.params
            el = (t - self.t0) / 1000.0
            if p.get("waveform", "sine") == "triangle":
                ph = (el * p["freqHz"] + 0.25) % 1.0
                tri = 4 * np.abs(ph - 0.5) - 1.0  # −1..1, départ au centre en montant
                val = p["center"] - p["amplitude"] * tri
            else:
                val = p["center"] + p["amplitude"] * np.sin(2 * math.pi * p["freqHz"] * el)
            out[inside] = val[inside]
        else:
            for pt in self.params["points"]:
                m = (t >= pt["t0"]) & (t < pt["t1"])
                out[m] = pt["x"]
        return out

    def points(self) -> list[dict]:
        return self.params.get("points", [])


@dataclass
class Stimulus:
    version: int
    markers: list[Marker]
    phases: list[Phase]
    travel_mm: float
    device: dict
    recording: dict
    session_id: str = ""
    t0_wall: float | None = None
    extra: dict = field(default_factory=dict)

    def x(self, t_ms: np.ndarray) -> np.ndarray:
        """Position normalisée de la cible ; NaN hors de toute phase."""
        t = np.asarray(t_ms, float)
        out = np.full(t.shape, np.nan)
        for ph in self.phases:
            v = ph.x(t)
            m = np.isfinite(v)
            out[m] = v[m]
        return out

    def x_mm(self, t_ms: np.ndarray) -> np.ndarray:
        """Position de la cible en mm, 0 = milieu de la course, + = droite de l'utilisateur."""
        return (self.x(t_ms) - 0.5) * self.travel_mm

    def span_ms(self) -> tuple[float, float]:
        ts = [m.onset_ms for m in self.markers] + [m.onset_ms + m.duration_ms for m in self.markers]
        ts += [p.t0 for p in self.phases] + [p.t1 for p in self.phases]
        return (min(ts), max(ts)) if ts else (0.0, 0.0)

    def of_kind(self, kind: str) -> list[Phase]:
        return [p for p in self.phases if p.kind == kind]


def _points(raw: list[dict], default_end: float | None = None) -> list[dict]:
    pts = []
    for i, p in enumerate(raw):
        t0 = float(p["startMs"])
        if "durMs" in p:
            t1 = t0 + float(p["durMs"])
        elif i + 1 < len(raw):
            t1 = float(raw[i + 1]["startMs"])
        else:
            t1 = float(default_end if default_end is not None else t0 + 1000.0)
        pts.append(dict(x=float(p["x"]), t0=t0, t1=t1))
    return pts


def parse_sidecar(sc: dict) -> Stimulus:
    """Construit le modèle du stimulus à partir du JSON de la fiche (v1 ou v2). Lève ValueError si invalide."""
    version = int(sc.get("schemaVersion", 1))
    markers = []
    for m in sc.get("syncMarkers", []):
        markers.append(Marker(float(m["scheduledMs"]), float(m["durationMs"]), int(m.get("polarity", 1))))
    phases: list[Phase] = []
    clock = sc.get("clock", {})
    if version <= 1:
        travel_mm = (V1_SCREEN_W_PT - V1_DOT_PT) / V1_PT_PER_INCH * 25.4
        device = dict(modelId="iPhone15,2", assumed=True)
        for st in sc.get("stimuli", []):
            mdl = st["model"]
            if mdl["type"] == "smooth_pursuit_h":
                dur = float(mdl["durationMs"])
                phases.append(
                    Phase(
                        "pursuit", float(mdl["startMs"]), float(mdl["startMs"]) + dur, "poursuite",
                        dict(waveform="sine", center=float(mdl["center"]), amplitude=float(mdl["amplitude"]),
                             freqHz=float(mdl["cycles"]) / (dur / 1000.0)),
                    )
                )
            elif mdl["type"] == "fixation_h":
                pts = _points(mdl["points"])
                phases.append(Phase("fixation", pts[0]["t0"], pts[-1]["t1"], "calibration", dict(points=pts)))
            else:
                raise ValueError(f"stimulus v1 inconnu : {mdl['type']}")
    else:
        stim = sc.get("stimulus", {})
        travel_mm = float(stim["travelMm"])
        device = dict(sc.get("device", {}))
        for ph in sc.get("phases", []):
            typ = ph["type"]
            label = ph.get("label", typ)
            if typ == "pursuit":
                t0 = float(ph["startMs"])
                phases.append(
                    Phase(
                        "pursuit", t0, t0 + float(ph["durationMs"]), label,
                        dict(waveform=ph.get("waveform", "sine"), center=float(ph.get("center", 0.5)),
                             amplitude=float(ph["amplitude"]), freqHz=float(ph["freqHz"])),
                    )
                )
            elif typ in ("fixation", "hold"):
                pts = _points(ph["points"])
                prm: dict = dict(points=pts)
                if typ == "hold":
                    # tête tournée à gauche, yeux sur l'écran : l'œil est tourné vers la DROITE dans son orbite
                    turn = ph.get("headTurn", "none")
                    prm["headTurn"] = turn
                    prm["side"] = {"left": 1.0, "right": -1.0}.get(turn, 1.0 if pts[0]["x"] >= 0.5 else -1.0)
                phases.append(Phase(typ, pts[0]["t0"], pts[-1]["t1"], label, prm))
            elif typ == "saccade":
                pts = _points(ph["steps"], default_end=float(ph["endMs"]))
                phases.append(Phase("saccade", pts[0]["t0"], pts[-1]["t1"], label, dict(points=pts)))
            else:
                raise ValueError(f"phase inconnue : {typ}")
    if travel_mm <= 0 or not math.isfinite(travel_mm):
        raise ValueError("travelMm invalide")
    phases.sort(key=lambda p: p.t0)
    return Stimulus(
        version=version, markers=markers, phases=phases, travel_mm=travel_mm, device=device,
        recording=dict(sc.get("recording", {})), session_id=str(sc.get("sessionId", "")),
        t0_wall=clock.get("t0Wall"), extra=dict(frames=sc.get("frames"), stimulus=sc.get("stimulus")),
    )
