"""Protocole v2 : une seule capture enchaîne calibration, poursuites, sauts de cible et maintien.

Miroir Python de `packages/shared/src/protocol.ts` (source de vérité côté téléphone), utilisé par
les simulations. Le test `test_protocol.py` vérifie que les deux produisent la même chronologie.

Pourquoi ces choix :
- paysage : course de 11 cm au lieu de 4,8 cm, donc ±10 à 12° et des vitesses de 13 et 27 °/s. Le
  gain de poursuite plafonne à 1 aux vitesses lentes et n'y distingue personne (fiabilité 0,10 à
  12 °/s contre 0,70 à 0,77 au-delà de 36 °/s, Ettinger 2003) ;
- 24 sauts de cible à instants et positions imprévisibles : l'erreur de latence d'une médiane
  descend à quelques millisecondes malgré les 30 images/s ;
- maintien tête tournée : seule façon d'atteindre 35 à 45° d'excentricité avec un téléphone, là où
  apparaît le nystagmus dû à l'alcool (Tharp 1981 : 51° − 105 × alcoolémie en %).
"""
from __future__ import annotations

PROTOCOL_VERSION = 2

# Marqueurs de synchronisation : flashs SOMBRES (l'écran est clair le reste du temps), en code
# asymétrique, au début, au milieu et à la fin. Les bords tombent à 0, 190, 405 et 515 ms, soit à
# 0, 23, 5 et 15 ms du début d'une image vidéo (33,3 ms) : comme sur un pied à coulisse, chaque bord
# précise le décalage à un endroit différent. Avec des multiples de 33,3 ms (200/400/500), tous les
# bords donneraient la même information.
MARK = ((0.0, 190.0), (405.0, 110.0))
MARK_SPAN = 515.0

CALIB_X = (0.5, 0.0, 1.0, 0.25, 0.75)
CALIB_MS = 1200.0
GAP_MS = 700.0
WAIT_MS = 900.0
PURSUITS = (("lente", 0.2, 3), ("rapide", 0.4, 6))
SACC_N = 24
SACC_POS = (0.0, 0.25, 0.5, 0.75, 1.0)
HOLD_TURN_MS = 3500.0
HOLD_MS = 6000.0
HOLD_REST_MS = 500.0
RETURN_MS = 1500.0


def lcg(seed: int):
    """Générateur congruentiel (Park-Miller) : même suite en Python et en TypeScript."""
    s = seed % 2147483647 or 1

    def nxt() -> float:
        nonlocal s
        s = s * 48271 % 2147483647
        return (s - 1) / 2147483646

    return nxt


def _round(x: float) -> float:
    """Arrondi de Math.round (JavaScript), pas l'arrondi bancaire de Python."""
    return float(int(x + 0.5))


def saccade_steps(seed: int, t0: float) -> tuple[list[dict], float]:
    """Suite de positions imprévisibles (écart ≥ 0,5 de course) et de durées (900 à 1500 ms)."""
    rnd = lcg(seed)
    x, t = 0.5, t0
    steps = [dict(x=x, startMs=t)]
    t += 1000.0
    for _ in range(SACC_N):
        choices = [p for p in SACC_POS if abs(p - x) >= 0.5]
        x = choices[min(len(choices) - 1, int(rnd() * len(choices)))]
        steps.append(dict(x=x, startMs=t))
        t += _round(900.0 + 600.0 * rnd())
    return steps, t


def build(seed: int = 1, hold: bool = True) -> dict:
    """Chronologie complète, en ms depuis le début (t = 0 : premier marqueur)."""
    markers: list[dict] = []
    phases: list[dict] = []

    def mark(at: float) -> None:
        for off, dur in MARK:
            markers.append(dict(kind="dark", scheduledMs=at + off, durationMs=dur, polarity=-1))

    t = 0.0
    mark(t)
    t += MARK_SPAN + GAP_MS
    pts = []
    for x in CALIB_X:
        pts.append(dict(x=x, startMs=t, durMs=CALIB_MS))
        t += CALIB_MS
    phases.append(dict(type="fixation", label="calibration", points=pts))
    for label, f, cycles in PURSUITS:
        phases.append(dict(type="fixation", label="attente", points=[dict(x=0.5, startMs=t, durMs=WAIT_MS)]))
        t += WAIT_MS
        dur = 1000.0 * cycles / f
        phases.append(dict(type="pursuit", label=label, waveform="sine", freqHz=f, center=0.5, amplitude=0.5,
                           startMs=t, durationMs=dur))
        t += dur
    t += 300.0
    mark(t)
    t += MARK_SPAN + GAP_MS
    steps, end = saccade_steps(seed, t)
    phases.append(dict(type="saccade", label="sauts", steps=steps, endMs=end))
    t = end + 300.0
    if hold:
        for side, x in (("left", 0.75), ("right", 0.25)):
            phases.append(dict(type="hold", label="tête à gauche" if side == "left" else "tête à droite",
                               headTurn=side, turnMs=HOLD_TURN_MS,
                               points=[dict(x=x, startMs=t + HOLD_TURN_MS, durMs=HOLD_MS)]))
            t += HOLD_TURN_MS + HOLD_MS + HOLD_REST_MS
        t += RETURN_MS
    mark(t)
    t += MARK_SPAN
    return dict(protocolVersion=PROTOCOL_VERSION, seed=seed, markers=markers, phases=phases, durationMs=t)


def sidecar(timeline: dict, travel_mm: float = 112.0, session_id: str = "sim", device: dict | None = None,
            t0: float = 0.0) -> dict:
    """Fiche de capture v2 correspondant à une chronologie (décalée de t0 sur l'horloge du téléphone)."""

    def sh(o):
        if isinstance(o, list):
            return [sh(v) for v in o]
        if isinstance(o, dict):
            return {k: (v + t0 if k in ("startMs", "endMs", "scheduledMs") else sh(v)) for k, v in o.items()}
        return o

    return dict(
        schemaVersion=2, sessionId=session_id,
        clock=dict(domain="performance.now", t0Monotonic=t0, t0Wall=1_796_000_000_000),
        recording=dict(requestedQuality="1080p", mirror=False, orientation="landscape"),
        device=device or dict(modelId="iPhone15,2", screenPt=[852, 393], ptPerInch=153.3),
        stimulus=dict(travelMm=travel_mm, protocolVersion=PROTOCOL_VERSION, seed=timeline["seed"]),
        syncMarkers=sh(timeline["markers"]), phases=sh(timeline["phases"]),
    )
