"""La chaîne d'analyse retrouve les vraies valeurs d'yeux simulés (biais et dispersion bornés)."""
import numpy as np
import pytest

from valk import protocol
from valk.oculosim import CameraModel, Subject, sample, simulate_eye, with_alcohol
from valk.pipeline import analyze_signal, feature_vector
from valk.stimulus import parse_sidecar

DIST = 300.0


def run(seed, sub, **cam):
    rng = np.random.default_rng(seed)
    stim = parse_sidecar(protocol.sidecar(protocol.build(seed=seed + 1)))
    tr = simulate_eye(stim, sub, DIST, rng)
    sm = sample(tr, stim, CameraModel(**cam), rng)
    rep = analyze_signal(sm.t_ms, sm.pccr, sm.aperture, sm.head_yaw, stim, DIST, sm.exposure_ms)
    return stim, tr, rep


@pytest.fixture(scope="module", params=[0.0, 0.06])
def batch(request):
    sub = with_alcohol(Subject(), request.param)
    return sub, [run(s, sub) for s in range(8)]


def test_gain_sans_biais(batch):
    sub, runs = batch
    for key, true in (("gainFast", sub.gain_fast), ("gainSlow", sub.gain_slow)):
        v = np.array([feature_vector(r)[key] for _, _, r in runs])
        assert abs(v.mean() - true) < 0.02
        assert np.abs(v - true).max() < 0.05


def test_saccades_de_rattrapage(batch):
    """Au moins 90 % des saccades ≥ 0,8° retrouvées, presque aucune inventée (clignements exclus : l'œil est fermé)."""
    _, runs = batch
    hits = total = false = 0
    for stim, tr, rep in runs:
        ph = [p for p in stim.of_kind("pursuit") if p.params["freqHz"] == 0.4][0]
        hidden = lambda t: any(b0 - 120 < t < b1 + 120 for b0, b1 in tr.blinks)  # noqa: E731
        true = [(t, a) for t, a in tr.saccades if ph.t0 + 1100 < t < ph.t1 - 150 and abs(a) >= 0.8 and not hidden(t)]
        found = [p for p in rep["pursuit"] if p["freqHz"] == 0.4][0]["saccades"]
        hits += sum(any(abs(f["t"] - t) < 80 and np.sign(f["amp"]) == np.sign(a) for f in found) for t, a in true)
        total += len(true)
        false += sum(not any(abs(f["t"] - t) < 100 for t, _ in tr.saccades) for f in found)
    assert hits >= 0.90 * total
    assert false <= 0.05 * total


def test_latence(batch):
    _, runs = batch
    d = [r["saccades"]["latencyMs"] - np.median([v for _, v in tr.latencies]) for _, tr, r in runs]
    assert abs(np.mean(d)) < 8


def test_derive_du_regard_de_cote():
    sub = with_alcohol(Subject(), 0.08)
    for s in range(3):
        _, _, rep = run(s, sub)
        assert np.mean([h["drift"] for h in rep["hold"]]) == pytest.approx(sub.hgn_drift, abs=0.6)
        assert min(h["eccentricity"] for h in rep["hold"]) > 25
    _, _, sober = run(5, Subject())
    assert abs(np.mean([h["drift"] for h in sober["hold"]])) < 0.4


def test_un_oeil_perdu_ne_cree_pas_de_fausses_saccades():
    rng = np.random.default_rng(9)
    sub = Subject()
    stim = parse_sidecar(protocol.sidecar(protocol.build(seed=4)))
    tr = simulate_eye(stim, sub, DIST, rng)
    sm = sample(tr, stim, CameraModel(), rng)
    full = feature_vector(analyze_signal(sm.t_ms, sm.pccr, sm.aperture, sm.head_yaw, stim, DIST, sm.exposure_ms))
    holed = sm.pccr.copy()
    holed[rng.random(len(holed)) < 0.3, 0] = np.nan
    part = feature_vector(analyze_signal(sm.t_ms, holed, sm.aperture, sm.head_yaw, stim, DIST, sm.exposure_ms))
    assert part["gainFast"] == pytest.approx(full["gainFast"], abs=0.02)
    assert part["catchupRate"] == pytest.approx(full["catchupRate"], abs=0.25)


def test_calibration_ratee_est_signalee():
    """Un signal sans rapport avec la cible ne doit jamais donner de résultat « exploitable »."""
    from valk.pipeline import quality

    rng = np.random.default_rng(1)
    stim = parse_sidecar(protocol.sidecar(protocol.build(seed=1)))
    t = np.arange(0, stim.span_ms()[1], 33.33)
    junk = np.cumsum(rng.normal(0, 0.004, (len(t), 2)), axis=0)
    rep = analyze_signal(t, junk, np.full((len(t), 2), 0.6), np.zeros(len(t)), stim, DIST, 20.0)
    assert not quality(rep, None, None, None)["usable"]


def test_un_oeil_jamais_mesure_ne_prive_pas_l_autre_de_son_reflet():
    from valk.extract import Extraction
    from valk.gaze import build

    n = 120
    rng = np.random.default_rng(0)
    nan = np.full
    c = np.array([[400.0, 300.0], [700.0, 300.0]])
    lb = nan((n, 2, 3), np.nan)
    lb[:, 0] = (c[0, 0], c[0, 1], 30.0)
    lb[:, 0, 0] += rng.normal(0, 0.05, n)
    gl = nan((n, 2, 4, 4), np.nan)
    gl[:, 0, 0] = (c[0, 0] + 2, c[0, 1], 120.0, 12.0)
    ex = Extraction(
        t=np.arange(n) / 30, ok=np.ones(n, bool), lb=lb, lb_rms=np.where(np.isfinite(lb[..., 0]), 0.4, np.nan), gl=gl,
        mp=np.tile(np.concatenate([c, [[60], [60]]], axis=1), (n, 1, 1)), mid=np.tile(c, (n, 1, 1)),
        aperture=np.full((n, 2), 0.7), head=np.zeros((n, 3)), face=np.zeros((n, 3)), luma_face=np.full(n, 100.0),
        luma_all=np.full(n, 100.0), width=1920, height=1080, fps=30.0,
    )
    gz = build(ex)
    assert gz.eyes[0].quality["glintPct"] > 95 and gz.eyes[1].quality["glintPct"] == 0
