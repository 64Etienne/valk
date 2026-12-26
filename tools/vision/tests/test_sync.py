"""Synchronisation : le décalage est retrouvé bien en dessous de la durée d'une image."""
import numpy as np
import pytest

from valk.protocol import build
from valk.sync import Marker, estimate_offset, frame_mid_times

DT = 1000 / 30


def luminance(markers, b, expo, n, rng, noise=0.4, drift=6.0):
    t = np.arange(n) * DT
    y = np.full(n, 120.0) + drift * np.sin(2 * np.pi * t / 20000)
    for m in markers:
        lo, hi = t, t + expo * DT
        cover = np.clip(np.minimum(hi, m.onset_ms + b + m.duration_ms) - np.maximum(lo, m.onset_ms + b), 0, None) / (expo * DT)
        y += m.polarity * 25 * cover
    return t / 1000, y + rng.normal(0, noise, n)


def markers_v2():
    return [Marker(m["scheduledMs"], m["durationMs"], m["polarity"]) for m in build(1)["markers"]]


@pytest.mark.parametrize("expo", [1.0, 0.5, 0.3])
def test_precision(expo):
    rng = np.random.default_rng(2)
    err = []
    for _ in range(12):
        b = 3000 + rng.uniform(0, 100)
        t, y = luminance(markers_v2(), b, expo, 2900, rng)
        s = estimate_offset(t, y, markers_v2())
        assert s.status == "verified"
        # ce qui compte : l'instant attribué au MILIEU d'exposition de chaque image
        mid = frame_mid_times(t, s)[100]
        err.append(mid - (t[100] * 1000 + expo * DT / 2 - b))
    assert np.abs(err).max() < 6.0
    assert np.std(err) < 3.0


def test_un_marqueur_coupe_par_la_fin_de_la_video_reste_utilisable():
    rng = np.random.default_rng(3)
    ms = [Marker(1000, 200), Marker(9000, 200)]
    t, y = luminance(ms, 80, 1.0, 274, rng)  # la vidéo s'arrête pendant le second flash
    s = estimate_offset(t, y, ms)
    assert s.status == "verified" and s.b_ms == pytest.approx(80, abs=6)


def test_sans_flash_visible_la_synchro_est_refusee():
    rng = np.random.default_rng(4)
    t = np.arange(2900) * DT / 1000
    s = estimate_offset(t, 120 + rng.normal(0, 0.5, len(t)), markers_v2())
    assert s.status == "sync_unverified"
