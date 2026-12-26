"""Outils communs du banc d'essai (lecture des .npz, carte temporelle, statistiques robustes)."""
import json
import os

import numpy as np

DATA = os.environ.get("VALK_LAB_DATA", "/home/ubuntu/valk-travail/labdata")
MEDIA = os.environ.get("VALK_LAB_MEDIA", "/home/ubuntu/valk-travail/data/media")

CALIBS = [
    "calib-1782902958336-mr1ye92u-l13a",
    "calib-1782932548835-mr2g0kqa-jxs7",
    "calib-1782946482151-mr2ob1zf-o10l",
    "calib-1782948109142-mr2p9xar-k9i7",
]
PURSUITS = [
    "proto-1782739361090-mqz8zt1d-ud2j",
    "proto-1782741794336-mqzafvme-jo78",
    "proto-1782948127905-mr2paaen-y2rs",
]


def load(name):
    d = np.load(os.path.join(DATA, name + ".npz"), allow_pickle=False)
    sc = json.load(open(os.path.join(MEDIA, name, "sidecar.json")))
    return d, sc


def mad_std(x):
    x = np.asarray(x, float)
    med = np.nanmedian(x)
    return 1.4826 * np.nanmedian(np.abs(x - med))


def detect_flashes(t, y):
    """Réplique de detectFlashes (TS) : fronts montants au-dessus de médiane + max(1.5, 8·MAD)."""
    med = np.median(y)
    th = med + max(1.5, 8 * mad_std(y))
    edges, above = [], False
    for ti, yi in zip(t, y):
        if yi > th and not above:
            edges.append(ti)
            above = True
        elif yi <= th:
            above = False
    return edges, th, med


def time_map(d, sc):
    """Renvoie (a, b) tels que video_ms = a·stim_ms + b, ou None si < 2 flashs."""
    edges, _, _ = detect_flashes(d["t"], d["luma"])
    ms = {m["edge"]: m["scheduledMs"] for m in sc["syncMarkers"]}
    if len(edges) < 2:
        return None
    s0, s1 = ms["start"], ms["end"]
    v0, v1 = edges[0] * 1000, edges[-1] * 1000
    a = (v1 - v0) / (s1 - s0)
    b = v0 - a * s0
    return a, b


def stim_ms(d, sc):
    tm = time_map(d, sc)
    if tm is None:
        return None
    a, b = tm
    return (d["t"] * 1000 - b) / a


def linfit(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    A = np.vstack([x, np.ones_like(x)]).T
    (m, c), *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = m * x + c
    ss_res = np.sum((y - pred) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    return m, c, 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
