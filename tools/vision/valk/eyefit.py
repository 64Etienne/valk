"""Mesure fine (sous-pixel) de l'œil dans une vignette en niveaux de gris.

Deux mesures indépendantes, par traitement d'image direct (aucun réseau de neurones, aucun
lissage temporel) :

- `fit_limbus`  : centre de l'iris par ajustement d'un cercle sur le limbe (frontière iris /
  blanc de l'œil), à partir de bords sous-pixel cherchés le long de rayons latéraux
  (les secteurs haut et bas sont masqués par les paupières).
- `find_glints` : reflets cornéens (taches brillantes compactes dans l'iris), barycentre
  pondéré. Plusieurs candidats sont renvoyés ; le choix du reflet de l'écran se fait ensuite
  dans le temps (`valk.gaze.track_glint`).

Le vecteur (centre de l'iris − reflet) est la grandeur de base de l'oculométrie
« pupille – reflet cornéen » (PCCR) : il suit la rotation de l'œil et reste, au premier ordre,
insensible aux translations de la tête.

Références : Merchant, Morrissette & Porterfield 1974 (principe PCCR) ; Guestrin & Eizenman
2006, IEEE TBME 53(6) (théorie générale) ; Li, Winfield & Parkhurst 2005, « Starburst »
(bords le long de rayons + ajustement robuste) ; Kåsa 1976 (ajustement algébrique de cercle).
"""
from __future__ import annotations

import math

import cv2
import numpy as np

# Dérivée lissée d'ordre 1 (5 points), appliquée le long de chaque rayon.
_DERIV = np.array([-1.0, -2.0, 0.0, 2.0, 1.0], np.float32) / 6.0


def _sample(img: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Échantillonnage bilinéaire d'une grille (xs, ys en pixels flottants)."""
    return cv2.remap(
        img, xs.astype(np.float32), ys.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )


def find_glints(gray: np.ndarray, cx: float, cy: float, r: float, max_n: int = 3, min_strength: float = 12.0):
    """Reflets cornéens candidats à l'intérieur de l'iris.

    Renvoie une liste (au plus `max_n`) de tuples (x, y, force, aire), triée par force
    décroissante. `force` = crête lissée − fond local (niveaux de gris). Le barycentre
    est pondéré par (intensité − seuil) dans une fenêtre proportionnelle à l'iris.
    """
    h, w = gray.shape
    g = gray.astype(np.float32)
    rr = max(3.0, 0.8 * r)
    x0, x1 = int(max(1, cx - rr)), int(min(w - 2, cx + rr))
    y0, y1 = int(max(1, cy - rr)), int(min(h - 2, cy + rr))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    roi = g[y0 : y1 + 1, x0 : x1 + 1]
    yy, xx = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 <= rr * rr
    if inside.sum() < 9:
        return []
    sm = cv2.GaussianBlur(roi, (0, 0), max(0.6, 0.035 * r))
    work = np.where(inside, sm, -1e9)
    core = int(max(2, round(0.17 * r)))  # demi-côté exclu du fond et effacé entre deux candidats
    half = int(max(3, round(0.30 * r)))  # demi-fenêtre du barycentre (l'écran réfléchi fait ≤ 1,9 mm)
    ring = int(max(5, round(0.42 * r)))
    out = []
    for _ in range(max_n + 3):
        if len(out) >= max_n:
            break
        iy, ix = np.unravel_index(int(np.argmax(work)), work.shape)
        peak = float(work[iy, ix])
        if peak < -1e8:
            break
        px, py = x0 + ix, y0 + iy
        ex = int(1.6 * core)
        work[max(0, iy - ex) : iy + ex + 1, max(0, ix - ex) : ix + ex + 1] = -1e9
        # Fond LOCAL : premier quartile d'une couronne carrée autour du candidat. Un reflet est une
        # tache compacte sur fond sombre ; un bord de paupière ou de sclère (zone claire étendue) a
        # un fond local clair, donc un contraste faible : il est écarté ici.
        xa, xb = max(0, px - ring), min(w - 1, px + ring)
        ya, yb = max(0, py - ring), min(h - 1, py + ring)
        big = g[ya : yb + 1, xa : xb + 1]
        by, bx = np.mgrid[ya : yb + 1, xa : xb + 1]
        far = np.maximum(np.abs(bx - px), np.abs(by - py)) > core
        if far.sum() < 8:
            continue
        bg = float(np.median(big[far]))
        strength = peak - bg
        if strength < min_strength:
            continue
        # Barycentre sur la composante connexe qui contient la crête : un second reflet voisin
        # (fenêtre, lampe) ne tire pas le centre.
        xa, xb = max(0, px - half), min(w - 1, px + half)
        ya, yb = max(0, py - half), min(h - 1, py + half)
        win = g[ya : yb + 1, xa : xb + 1]
        wgt = np.clip(win - (bg + 0.4 * strength), 0, None)
        n_lab, lab = cv2.connectedComponents((wgt > 0).astype(np.uint8), connectivity=4)
        l0 = lab[py - ya, px - xa]
        if l0 == 0:
            continue
        wgt = np.where(lab == l0, wgt, 0.0)
        area = float((wgt > 0).sum())
        if area > (1.2 * half) ** 2 * 2:  # tache trop étendue pour être un reflet cornéen
            continue
        wy, wx = np.mgrid[ya : yb + 1, xa : xb + 1]
        tot = float(wgt.sum())
        out.append((float((wgt * wx).sum() / tot), float((wgt * wy).sum() / tot), strength, area))
    out.sort(key=lambda c: -c[2])
    return out


def _fit_circle(px: np.ndarray, py: np.ndarray, w: np.ndarray):
    """Ajustement algébrique pondéré (Kåsa) d'un cercle : renvoie (cx, cy, R)."""
    A = np.column_stack([2 * px, 2 * py, np.ones_like(px)])
    b = px * px + py * py
    sw = np.sqrt(w)
    sol, *_ = np.linalg.lstsq(A * sw[:, None], b * sw, rcond=None)
    cx, cy, c = sol
    return float(cx), float(cy), math.sqrt(max(1e-9, c + cx * cx + cy * cy))


def _fit_center_fixed_r(
    px: np.ndarray, py: np.ndarray, w: np.ndarray, cx: float, cy: float, R: float, prior_y: float | None, lam: float
):
    """Centre d'un cercle de rayon imposé (Gauss-Newton pondéré, 6 itérations).

    `prior_y`, `lam` : rappel faible vers une ordonnée attendue. Les rayons latéraux contraignent
    bien x mais mal y ; sans rappel, un reflet sur le limbe suffit à faire glisser le cercle.
    """
    for _ in range(6):
        dx, dy = px - cx, py - cy
        d = np.hypot(dx, dy) + 1e-9
        res = d - R
        J = np.column_stack([-dx / d, -dy / d])
        JW = J * w[:, None]
        H = J.T @ JW + 1e-9 * np.eye(2)
        grad = JW.T @ res
        if prior_y is not None:
            H[1, 1] += lam
            grad[1] += lam * (cy - prior_y)
        try:
            step = np.linalg.solve(H, -grad)
        except np.linalg.LinAlgError:
            break
        cx += float(step[0])
        cy += float(step[1])
        if abs(step[0]) + abs(step[1]) < 1e-4:
            break
    return cx, cy


def fit_limbus(
    gray: np.ndarray,
    cx0: float,
    cy0: float,
    r0: float,
    n_rays: int = 64,
    half_sector_deg: float = 38.0,
    fixed_r: float | None = None,
    prior_y: float | None = None,
):
    """Centre de l'iris par ajustement de cercle sur le limbe.

    `cx0, cy0, r0` : estimation initiale en pixels de la vignette (repères MediaPipe).
    Rayons tirés dans deux secteurs latéraux (de −28° à +`half_sector` autour de l'horizontale :
    davantage vers le bas, où la paupière inférieure masque moins). Bord = maximum du gradient
    radial positif (iris sombre -> sclère claire), affiné par interpolation parabolique.
    Ajustement robuste : poids de Tukey sur le résidu radial, 3 passes en repartant du centre trouvé.

    `fixed_r` : si donné, le rayon est imposé (rayon médian du clip) : supprime le couplage
    rayon/centre quand un côté du limbe est moins visible (2ᵉ passe de l'extraction).
    `prior_y` : ordonnée attendue du centre (2ᵉ passe), rappel faible.

    Renvoie dict(cx, cy, r, n, rms) ou None.
    """
    if r0 < 4:
        return None
    sigma = max(0.6, 0.03 * r0)
    g = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), sigma)
    cx, cy, r = float(cx0), float(cy0), float(fixed_r or r0)
    step = 0.25
    angs = np.radians(
        np.concatenate(
            [
                np.linspace(-28.0, half_sector_deg, n_rays // 2),
                np.linspace(180.0 - half_sector_deg, 180.0 + 28.0, n_rays // 2),
            ]
        )
    )
    ca, sa = np.cos(angs)[:, None], np.sin(angs)[:, None]
    out = None
    for _ in range(3):
        r_min, r_max = 0.6 * r, 1.5 * r
        radii = np.arange(r_min, r_max, step, dtype=np.float32)[None, :]
        prof = _sample(g, cx + radii * ca, cy + radii * sa)  # (rayons, positions)
        # filter2D calcule une corrélation : le noyau s'applique tel quel (dérivée positive = sombre -> clair)
        grad = cv2.filter2D(prof, -1, _DERIV[None, :], borderType=cv2.BORDER_REPLICATE)
        grad[:, :2] = 0
        grad[:, -2:] = 0
        idx = np.argmax(grad, axis=1)
        rows = np.arange(grad.shape[0])
        amp = grad[rows, idx]
        ok = (idx > 1) & (idx < grad.shape[1] - 2) & (amp > 1.0)
        if ok.sum() < 12:
            return out
        i = idx[ok]
        rr = rows[ok]
        a, b, c = grad[rr, i - 1], grad[rr, i], grad[rr, i + 1]
        den = a - 2 * b + c
        off = np.where(np.abs(den) > 1e-9, 0.5 * (a - c) / den, 0.0)
        off = np.clip(off, -0.75, 0.75)
        rad = r_min + (i + off) * step
        px = cx + rad * ca[ok, 0]
        py = cy + rad * sa[ok, 0]
        w0 = amp[ok] / amp[ok].max()
        w = w0.copy()
        fcx, fcy, fr = cx, cy, r
        for _ in range(4):
            if fixed_r is None:
                fcx, fcy, fr = _fit_circle(px, py, w)
            else:
                fcx, fcy = _fit_center_fixed_r(px, py, w, fcx, fcy, fixed_r, prior_y, 1.5)
                fr = fixed_r
            res = np.hypot(px - fcx, py - fcy) - fr
            s = 1.4826 * np.median(np.abs(res - np.median(res))) + 0.05
            u = res / (4.685 * s)
            w = w0 * np.where(np.abs(u) < 1, (1 - u * u) ** 2, 0.0)
            if (w > 0).sum() < 10:
                break
        keep = w > 0
        if keep.sum() < 10 or not (0.6 * r0 < fr < 1.6 * r0):
            return out
        if math.hypot(fcx - cx0, fcy - cy0) > 0.8 * r0:
            return out
        res = np.hypot(px - fcx, py - fcy) - fr
        out = dict(cx=fcx, cy=fcy, r=fr, n=int(keep.sum()), rms=float(np.sqrt(np.mean(res[keep] ** 2))))
        cx, cy, r = fcx, fcy, fr
    return out
