#!/usr/bin/env python3
"""Erreur de latence saccade par saccade, sur captures simulées (sans erreur de synchronisation)."""
import sys

import numpy as np

sys.path.insert(0, "../vision")
from valk import protocol  # noqa: E402
from valk.oculosim import CameraModel, Subject, sample, simulate_eye  # noqa: E402
from valk.pipeline import analyze_signal  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402

E = []
st_count = {}
for seed in range(int(sys.argv[1]) if len(sys.argv) > 1 else 8):
    rng = np.random.default_rng(seed)
    stim = parse_sidecar(protocol.sidecar(protocol.build(seed=seed + 1)))
    tr = simulate_eye(stim, Subject(), 300.0, rng)
    sm = sample(tr, stim, CameraModel(sync_sd_ms=0.0), rng)
    rep = analyze_signal(sm.t_ms, sm.pccr, sm.aperture, sm.head_yaw, stim, 300.0, sm.exposure_ms)
    truth = {round(a): b for a, b in tr.latencies}
    for r in rep["saccades"]["responses"]:
        k = min(truth, key=lambda a: abs(a - r["t"]))
        st_count[r["status"]] = st_count.get(r["status"], 0) + 1
        if r["latencyMs"] is not None and abs(k - r["t"]) < 5:
            E.append((r["latencyMs"] - truth[k], r["target"], r["status"], truth[k]))
e = np.array([x[0] for x in E])
print("statuts", st_count, "| erreur : médiane %.1f ms, robuste ±%.1f ms, |err|>15 : %d / %d" % (
    np.median(e), 1.4826 * np.median(np.abs(e - np.median(e))), (np.abs(e) > 15).sum(), len(e)))
print([(round(a, 1), b, c, round(d)) for a, b, c, d in E if abs(a) > 15][:20])
