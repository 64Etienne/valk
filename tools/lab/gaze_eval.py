#!/usr/bin/env python3
"""Évalue, sur les clips réels, la synchronisation et les trois signaux (pccr, limbe, fusionné).

Calibrations : R² et pente de la droite « position de la cible -> signal » sur les 5 fixations.
Poursuites   : R² d'un ajustement sinusoïdal + retard.
Bruit        : demi-différence œil gauche − œil droit, bande rapide (signal − lissage) : bruit de mesure.
"""
import json
import sys

import numpy as np

sys.path.insert(0, "../vision")
from common import CALIBS, DATA, MEDIA, PURSUITS  # noqa: E402
from valk import gaze as G  # noqa: E402
from valk.extract import Extraction  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402
from valk.sync import frame_mid_times, synchronize  # noqa: E402


def fit_line(x, y):
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3:
        return np.nan, np.nan, np.nan
    A = np.vstack([x[ok], np.ones(ok.sum())]).T
    (m, c), *_ = np.linalg.lstsq(A, y[ok], rcond=None)
    res = y[ok] - (m * x[ok] + c)
    ss = ((y[ok] - y[ok].mean()) ** 2).sum()
    return m, c, 1 - (res**2).sum() / ss if ss > 0 else np.nan


def noise_fast(a, b):
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 30:
        return np.nan
    d = (a - b) / 2
    d = d - G.smooth(np.where(ok, d, np.nan), 15, 2)
    d = d[ok]
    return 1.4826 * np.median(np.abs(d - np.median(d)))


for name in sys.argv[1:] or CALIBS + PURSUITS:
    ex = Extraction.load(f"{DATA}/{name}.ex.npz")
    st = parse_sidecar(json.load(open(f"{MEDIA}/{name}/sidecar.json")))
    gz = G.build(ex)
    gl_strength = np.nanmean(np.stack([e.glint_strength for e in gz.eyes]), axis=0) if any(
        np.isfinite(e.glint_strength).any() for e in gz.eyes) else None
    sy = synchronize(ex.t, dict(face=ex.luma_face, all=ex.luma_all, glint=gl_strength), st.markers)
    print(f"{name[:26]} synchro {sy.status} canal={sy.channel} b={sy.b_ms:.1f} ms score={sy.score:.2f} "
          f"contraste={sy.contrast:.0f} expo={sy.exposure_frac} ±{sy.uncertainty_ms:.1f} ms pente libre={sy.free_slope}")
    for e, et in enumerate(gz.eyes):
        print("   œil", e, et.quality)
    ts = frame_mid_times(ex.t, sy)
    x = st.x(ts)
    sigs = dict(
        pccr=[e.pccr[:, 0] for e in gz.eyes], limb=[e.limb for e in gz.eyes]
    )
    for label, (s0, s1) in sigs.items():
        nz = noise_fast(s0, s1)
        out = []
        for s in (s0, s1):
            ph = st.phases[0]
            if ph.kind == "fixation":
                xs, ys = [], []
                for pt in ph.points():
                    m = (ts >= pt["t0"] + 400) & (ts < pt["t1"]) & np.isfinite(s)
                    if m.sum() >= 5:
                        xs.append(pt["x"])
                        ys.append(np.median(s[m]))
                m_, c_, r2 = fit_line(np.array(xs), np.array(ys))
                out.append(f"pente {m_:+.4f} R²={r2:.4f}")
            else:
                m = np.isfinite(x) & np.isfinite(s) & (ts > ph.t0 + 500)
                best = None
                for lag in np.arange(-200, 301, 10.0):
                    xl = st.x(ts - lag)
                    mm = m & np.isfinite(xl)
                    m_, c_, r2 = fit_line(xl[mm], s[mm])
                    if best is None or r2 > best[0]:
                        best = (r2, lag, m_)
                out.append(f"pente {best[2]:+.4f} R²={best[0]:.4f} retard {best[1]:.0f} ms")
        print(f"   {label:5s} bruit binoculaire {nz:.4f} r | œil 0 : {out[0]} | œil 1 : {out[1]}")
