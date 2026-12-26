"""Mesure sous-pixel de l'œil, contre des images de synthèse dont on connaît la vérité."""
import numpy as np
import pytest

from valk.eyefit import find_glints, fit_limbus
from valk.eyesim import render_eye


def measure(img, truth, rng, fixed_r=None):
    r0 = truth["r"] * 1.06  # MediaPipe surestime le rayon et se trompe de ~1 px
    f = fit_limbus(img, truth["iris_x"] + rng.normal(0, 1.0), truth["iris_y"] + rng.normal(0, 1.0), r0, fixed_r=fixed_r)
    g = find_glints(img, f["cx"], f["cy"], f["r"]) if f else []
    return f, g


@pytest.mark.parametrize("ppm", [3.8, 5.7])
def test_precision_sous_pixel(ppm):
    rng = np.random.default_rng(0)
    err_l, err_g = [], []
    for i in range(40):
        img, tr = render_eye(ppm, theta_deg=rng.uniform(-12, 12), head_dx_px=rng.uniform(-1, 1), jpeg_q=60, rng=rng)
        f, g = measure(img, tr, rng)
        assert f and g
        err_l.append(f["cx"] - tr["iris_x"])
        best = min(g, key=lambda c: abs(c[0] - tr["glint_x"]))
        err_g.append(best[0] - tr["glint_x"])
    assert abs(np.mean(err_l)) < 0.05 and np.std(err_l) < 0.12  # px
    assert abs(np.mean(err_g)) < 0.05 and np.std(err_g) < 0.12


def test_le_signal_est_proportionnel_a_la_rotation_et_ignore_la_tete():
    rng = np.random.default_rng(1)
    th = np.linspace(-12, 12, 25)
    y = []
    for a in th:
        img, tr = render_eye(5.7, theta_deg=a, head_dx_px=rng.uniform(-3, 3), rng=rng)
        f, g = measure(img, tr, rng)
        y.append((f["cx"] - g[0][0]) / tr["px_per_deg_pccr"])
    k = np.polyfit(th, y, 1)
    assert abs(k[0]) == pytest.approx(1.0, abs=0.03)  # 1° de rotation = 1° mesuré, tête mobile
    assert np.std(np.array(y) - np.polyval(k, th)) < 0.35


def test_bord_sombre_vers_clair():
    """Le limbe est un passage iris sombre -> sclère claire ; l'inverse (cerne, paupière) est ignoré."""
    yy, xx = np.mgrid[0:90, 0:140]
    d = np.hypot(xx - 70, yy - 45)
    img = np.full((90, 140), 150.0)
    img[d < 20] = 45
    img[(d > 30) & (d < 34)] = 60  # anneau sombre extérieur : bord clair -> sombre à 30 px
    f = fit_limbus(img.astype(np.uint8), 71, 44, 21)
    assert f["r"] == pytest.approx(20, abs=0.5)


def test_un_bord_de_paupiere_n_est_pas_un_reflet():
    img = np.full((80, 120), 45, np.uint8)
    img[:24] = 140  # paupière claire étendue
    assert find_glints(img, 60, 40, 20) == []
    img[38:42, 58:62] = 235
    g = find_glints(img, 60, 40, 20)
    assert len(g) == 1 and g[0][0] == pytest.approx(59.5, abs=0.1)
