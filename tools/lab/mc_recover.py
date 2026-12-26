#!/usr/bin/env python3
"""Monte Carlo : la chaîne d'analyse retrouve-t-elle les vraies valeurs ? (biais et dispersion)

usage : mc_recover.py [nombre] [alcoolémie en %] [bruit pccr]
"""
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, "../vision")
from valk import protocol  # noqa: E402
from valk.metrics import target_deg  # noqa: E402
from valk.oculosim import CameraModel, Subject, sample, simulate_eye, with_alcohol  # noqa: E402
from valk.pipeline import analyze_signal, feature_vector  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402

DIST = 300.0


def one(args):
    seed, bac, noise = args
    rng = np.random.default_rng(seed)
    sub = with_alcohol(Subject(), bac)
    stim = parse_sidecar(protocol.sidecar(protocol.build(seed=seed + 1)))
    tr = simulate_eye(stim, sub, DIST, rng)
    sm = sample(tr, stim, CameraModel(noise_r=noise), rng)
    rep = analyze_signal(sm.t_ms, sm.pccr, sm.aperture, sm.head_yaw, stim, DIST, sm.exposure_ms)
    f = feature_vector(rep)
    # vérité
    ph = [p for p in stim.of_kind("pursuit") if p.params["freqHz"] == 0.4][0]
    inside = [a for (t, a) in tr.saccades if ph.t0 + 1000 <= t <= ph.t1 - 50]
    big = [abs(a) for a in inside if abs(a) >= 0.5]
    dur = (ph.t1 - ph.t0 - 1050) / 1000
    lat = [v for _, v in tr.latencies]
    truth = dict(gainFast=sub.gain_fast, gainSlow=sub.gain_slow, phaseFast=sub.phase_ms, catchupRate=len(big) / dur,
                 catchupAmp=float(np.median(big)) if big else np.nan, saccLatency=float(np.median(lat)),
                 saccGain=sub.sacc_gain, holdDrift=sub.hgn_drift, fixationSd=sub.fix_sd,
                 smoothFraction=np.nan)
    err = np.nanstd(np.interp(sm.t_ms, tr.t_ms, tr.eye) - rep["_series"]["gaze"])
    return f, truth, err, rep["noiseDeg"], [c["r2"] for c in rep["calibration"]]


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    bac = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
    noise = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0035
    t0 = time.time()
    with ProcessPoolExecutor(3) as pool:
        res = list(pool.map(one, [(s, bac, noise) for s in range(n)]))
    print(f"n={n} alcoolémie={bac} bruit={noise} | {time.time()-t0:.0f} s | erreur regard {np.mean([r[2] for r in res]):.2f}° "
          f"bruit lu {np.mean([r[3] for r in res]):.3f}° r2 calib {np.median([r[4][0] for r in res]):.4f}")
    for k in res[0][1]:
        est = np.array([r[0].get(k) if r[0].get(k) is not None else np.nan for r in res], float)
        tru = np.array([r[1][k] for r in res], float)
        d = est - tru
        print(f"  {k:15s} vrai {np.nanmean(tru):7.3f} | mesuré {np.nanmean(est):7.3f} | biais {np.nanmean(d):+7.3f} | dispersion {np.nanstd(d):6.3f} | manquants {np.isnan(est).sum()}")
