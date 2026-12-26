"""Jeux d'essai communs avec TypeScript (protocole, comparaison) et propriétés statistiques."""
import json
import os

import numpy as np
import pytest

from valk import protocol, stats
from valk.stimulus import parse_sidecar

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def test_meme_chronologie_que_le_telephone():
    for seed, expected in load("protocol_v2.json").items():
        assert json.loads(json.dumps(protocol.build(int(seed)))) == expected


def test_memes_statistiques_que_le_serveur():
    for c in load("deviation_cases.json"):
        r = stats.compare(c["baseline"], c["current"])
        for k, v in c["expected"].items():
            assert r.get(k) == (pytest.approx(v, abs=1e-9) if isinstance(v, float) else v)


def test_loi_de_student():
    from scipy.stats import norm, t

    for nu in (3, 8, 13):
        for x in (-6, -1.3, 0.0, 0.4, 2.2, 9):
            assert stats.t_cdf(x, nu) == pytest.approx(t.cdf(x, nu), abs=1e-10)
    for p in (1e-6, 0.01, 0.3, 0.5, 0.999):
        assert stats.norm_ppf(p) == pytest.approx(norm.ppf(p), abs=1e-7)


@pytest.mark.parametrize("n", [3, 5, 8])
def test_fausses_alertes_maitrisees(n):
    """Même personne, sobre à chaque fois : le seuil « net » (1 %) ne doit pas se déclencher plus de 2,5 %."""
    rng = np.random.default_rng(n)
    base = dict(gainFast=(0.82, 0.05), catchupAmp=(1.65, 0.25), saccLatency=(190, 11), holdDrift=(0.1, 0.35))
    corr = np.linalg.cholesky(np.array([[1, -0.5, 0, 0], [-0.5, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]))

    def draw():
        z = corr @ rng.normal(size=4)
        return {k: m + s * e for (k, (m, s)), e in zip(base.items(), z)}

    lv = [stats.compare([draw() for _ in range(n)], draw())["level"] for _ in range(4000)]
    assert np.mean([v == "net" for v in lv]) < 0.025
    assert np.mean([v != "normal" for v in lv]) < 0.085


def test_fiche_v1_encore_lisible():
    sc = dict(
        schemaVersion=1, sessionId="x", clock=dict(t0Wall=1), recording={},
        syncMarkers=[dict(kind="flash", edge="start", scheduledMs=0, durationMs=200)],
        stimuli=[dict(model=dict(type="smooth_pursuit_h", center=0.5, amplitude=0.4, cycles=1.5, startMs=600, durationMs=6000))],
    )
    st = parse_sidecar(sc)
    assert st.version == 1 and st.phases[0].params["freqHz"] == pytest.approx(0.25)
    assert st.x(np.array([600.0, 1600.0]))[1] == pytest.approx(0.9)


@pytest.mark.parametrize("bad", [dict(schemaVersion=2, stimulus=dict(travelMm=0), phases=[]), dict(schemaVersion=2, stimulus=dict(travelMm=100), phases=[dict(type="zzz", startMs=0)])])
def test_fiche_invalide_refusee(bad):
    with pytest.raises(ValueError):
        parse_sidecar(bad)
