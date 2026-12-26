#!/usr/bin/env python3
"""Épreuves à réponse connue sur des clips RÉELS (sans vérité terrain).

On modifie la fiche d'une façon dont l'effet est calculable, et on vérifie que la mesure bouge
exactement comme prévu. Attrape les erreurs de signe, d'échelle et d'horloge que rien d'autre ne montre.
"""
import copy
import json
import sys

import numpy as np

sys.path.insert(0, "../vision")
from common import DATA, MEDIA  # noqa: E402
from valk.extract import Extraction  # noqa: E402
from valk.pipeline import analyze_extraction  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402

CAL, PUR = "calib-1782948109142-mr2p9xar-k9i7", "proto-1782948127905-mr2paaen-y2rs"


def load(n):
    return Extraction.load(f"{DATA}/{n}.ex.npz"), json.load(open(f"{MEDIA}/{n}/sidecar.json"))


exc, scc = load(CAL)
ext = analyze_extraction(exc, parse_sidecar(scc))["calibration"]
ex, sc = load(PUR)


def run(s, e=ex):
    r = analyze_extraction(e, parse_sidecar(s), ext)
    return r["pursuit"][0], r


base, _ = run(sc)
print("référence      gain position %.3f  retard %.1f ms" % (base["positionGain"], base["positionPhaseMs"]))
ok = True


def check(name, got, want, tol):
    global ok
    good = abs(got - want) <= tol
    ok &= good
    print(f"{'OK ' if good else 'NON'} {name:52s} attendu {want:8.3f}  mesuré {got:8.3f}  (±{tol})")


for d in (-100.0, 50.0, 150.0):
    s = copy.deepcopy(sc)
    s["stimuli"][0]["model"]["startMs"] += d
    check(f"consigne décalée de {d:+.0f} ms : retard", run(s)[0]["positionPhaseMs"], base["positionPhaseMs"] - d, 12)
for f in (0.8, 1.25):
    s = copy.deepcopy(sc)
    s["stimuli"][0]["model"]["amplitude"] *= f
    check(f"amplitude annoncée × {f} : gain de position", run(s)[0]["positionGain"], base["positionGain"] / f, 0.02)
s = copy.deepcopy(sc)
for m in s["syncMarkers"]:
    m["scheduledMs"] += 123456.7
s["stimuli"][0]["model"]["startMs"] += 123456.7
check("horloge du téléphone décalée : retard inchangé", run(s)[0]["positionPhaseMs"], base["positionPhaseMs"], 1.0)
e2 = copy.deepcopy(ex)
e2.t = e2.t + 5.0
check("vidéo commençant 5 s plus tard : retard inchangé", run(sc, e2)[0]["positionPhaseMs"], base["positionPhaseMs"], 1.0)
s = copy.deepcopy(sc)
s["stimuli"][0]["model"]["amplitude"] *= -1
p, _ = run(s)
half = 1000 / (2 * p["freqHz"])
check("sens de la cible inversé : gain changé de signe", p["positionGain"], -base["positionGain"], 0.01)
# image miroir : l'œil gauche devient le droit, le signal change de signe
e3 = copy.deepcopy(ex)
W = e3.width
for a in (e3.lb, e3.gl, e3.mp, e3.mid):
    a[..., 0] = W - a[..., 0]
for n in ("lb", "lb_rms", "gl", "mp", "mid", "aperture"):
    setattr(e3, n, getattr(e3, n)[:, ::-1].copy())
p, _ = run(sc, e3)
check("vidéo en miroir : détectée comme inversée", abs(abs(p["positionPhaseMs"] - base["positionPhaseMs"]) - half) < 40, True, 0)
print("tout est cohérent" if ok else "INCOHÉRENCE")
sys.exit(0 if ok else 1)
