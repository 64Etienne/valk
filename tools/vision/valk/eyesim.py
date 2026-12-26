"""Simulateur d'image d'œil avec vérité terrain (pour valider la mesure sous-pixel).

Modèle géométrique standard de l'œil (Guestrin & Eizenman 2006 ; œil schématique de Gullstrand) :
- centre de rotation de l'œil C ;
- centre de l'iris à D_IRIS mm de C le long de l'axe du regard ;
- centre de courbure de la cornée à D_CORNEA mm de C ; le reflet d'une source proche de la
  caméra se forme pratiquement sur la droite caméra–centre de courbure, donc se déplace comme
  ce centre : D_CORNEA·sin(θ).
Une rotation θ déplace donc l'iris de D_IRIS·sin θ et le reflet de D_CORNEA·sin θ ; le vecteur
iris − reflet vaut (D_IRIS − D_CORNEA)·sin θ, indépendant de la translation de la tête.

L'image est rendue en sur-échantillonnage (×SS) puis réduite, floutée (optique), bruitée
(photon + lecture) et éventuellement compressée en JPEG (approximation des artefacts vidéo).
"""
from __future__ import annotations

import math

import cv2
import numpy as np

D_IRIS = 10.2  # mm, centre de rotation -> plan de l'iris (≈ 13,5 − 3,3)
D_CORNEA = 5.6  # mm, centre de rotation -> centre de courbure cornéen (≈ 13,5 − 7,8)
IRIS_R_MM = 5.85  # rayon visible de l'iris (HVID 11,7 mm)
SS = 6


def render_eye(
    px_per_mm: float,
    theta_deg: float = 0.0,
    phi_deg: float = 0.0,
    head_dx_px: float = 0.0,
    head_dy_px: float = 0.0,
    size=(128, 80),
    lid_open: float = 1.0,
    glint: bool = True,
    extra_glints=(),
    iris_level: float = 45.0,
    sclera_level: float = 150.0,
    skin_level: float = 120.0,
    blur_px: float = 0.8,
    noise: float = 2.0,
    jpeg_q: int | None = None,
    rng: np.random.Generator | None = None,
):
    """Rend une vignette d'œil. Renvoie (image uint8, vérité dict en pixels de la vignette)."""
    rng = rng or np.random.default_rng(0)
    W, H = size
    w, h = W * SS, H * SS
    s = px_per_mm * SS  # px sur-échantillonnés par mm
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # centre de rotation projeté (œil au centre de la vignette, + translation de tête)
    ecx = (W / 2 + head_dx_px) * SS
    ecy = (H / 2 + head_dy_px) * SS
    th, ph = math.radians(theta_deg), math.radians(phi_deg)
    icx = ecx + D_IRIS * math.sin(th) * s
    icy = ecy + D_IRIS * math.sin(ph) * s
    gcx = ecx + D_CORNEA * math.sin(th) * s
    gcy = ecy + D_CORNEA * math.sin(ph) * s
    r = IRIS_R_MM * s
    # iris = disque vu en perspective : ellipse de demi-axes r·cos θ (horizontal), r·cos φ (vertical)
    ax, ay = r * math.cos(th), r * math.cos(ph)
    ell = np.sqrt(((xx - icx) / ax) ** 2 + ((yy - icy) / ay) ** 2)

    img = np.full((h, w), skin_level, np.float32)
    img += 10 * np.sin(xx / w * 2.3) + 6 * np.cos(yy / h * 3.1)  # gradient de peau

    # fente palpébrale : deux arcs de parabole (coins à ±15 mm, ouverture ~10 mm × lid_open)
    half_w = 14.5 * s
    u = (xx - ecx) / half_w
    up = ecy - (5.6 * lid_open) * s * (1 - u**2)
    lo = ecy + (4.4 * lid_open) * s * (1 - u**2)
    inside = (np.abs(u) < 1) & (yy > up) & (yy < lo)

    sclera = sclera_level - 25 * np.abs(u) ** 2  # blanc de l'œil plus sombre vers les coins
    eye = sclera.copy()
    # iris : texture radiale + limbe doux (transition ~0,35 mm)
    lim_w = 0.35 * s / r
    t = np.clip((ell - (1 - lim_w)) / lim_w, 0, 1)
    ang = np.arctan2(yy - icy, xx - icx)
    tex = 6 * np.sin(ang * 9 + 1.3) * np.clip(ell, 0, 1) + 4 * np.sin(ang * 23)
    iris_val = iris_level + tex
    pupil = ell < (2.0 / IRIS_R_MM)
    iris_val = np.where(pupil, iris_level - 22, iris_val)
    eye = np.where(ell < 1, iris_val * (1 - t) + sclera * t, eye)
    # ombre de la paupière supérieure et cils
    shade = np.clip((yy - up) / (1.6 * s), 0, 1)
    eye = eye * (0.62 + 0.38 * shade)
    img = np.where(inside, eye, img)
    # bord de paupière (liseré sombre des cils en haut)
    lash = np.exp(-((yy - up) / (0.45 * s)) ** 2) * (np.abs(u) < 1)
    img = img * (1 - 0.55 * lash)

    def add_glint(cx, cy, wmm, hmm, level):
        gw, gh = wmm * s / 2, hmm * s / 2
        m = (np.abs(xx - cx) <= gw) & (np.abs(yy - cy) <= gh)
        img[m & inside] = level

    if glint:
        add_glint(gcx, gcy, 0.55, 1.1, 250.0)
    for dxmm, dymm, wmm, hmm, level in extra_glints:
        add_glint(gcx + dxmm * s, gcy + dymm * s, wmm, hmm, level)

    small = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)
    if blur_px > 0:
        small = cv2.GaussianBlur(small, (0, 0), blur_px)
    if noise > 0:
        small = small + rng.normal(0, 1, small.shape) * np.sqrt(noise**2 + 0.02 * np.clip(small, 0, None))
    out = np.clip(small, 0, 255).astype(np.uint8)
    if jpeg_q is not None:
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, jpeg_q])
        out = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    # conversion vers pixels de vignette (convention : centre du pixel i en i)
    conv = lambda v: (v + 0.5) / SS - 0.5
    truth = dict(
        iris_x=conv(icx), iris_y=conv(icy), glint_x=conv(gcx), glint_y=conv(gcy),
        r=r / SS, px_per_deg_iris=D_IRIS * math.radians(1) * px_per_mm,
        px_per_deg_pccr=(D_IRIS - D_CORNEA) * math.radians(1) * px_per_mm,
    )
    return out, truth
