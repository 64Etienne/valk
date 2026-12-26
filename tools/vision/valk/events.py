"""Événements oculaires à 30 images/s : sauts (saccades), clignements, latences.

À 30 images/s une saccade de 1 à 10° (20 à 50 ms) tient dans 1 à 2 images : son profil de vitesse
est inaccessible (Mack, Belfanti & Schwarz 2017 : moins de 50 % de la vitesse de pointe réelle).
On n'utilise donc AUCUN seuil de vitesse. Une saccade est modélisée comme une MARCHE dans la
position, et le mouvement lent (poursuite, dérive) comme une composante lisse commune à tous les
segments. Les deux sont ajustés ensemble par moindres carrés :

    regard(t) = décalage_du_segment(t) + Σ coefficient · base_lisse(t) + bruit

Les coefficients de la base lisse sont alors, par construction, ceux du mouvement DÉSACCADÉ.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CUT_PENALTY = 14.0  # coût d'une marche, en unités de σ² (≈ 3,7 écarts-types)
SKIP_PENALTY = 3.0  # coût d'une image de transition écartée
MIN_SEG = 3  # images par segment
MIN_AMP_DEG = 0.5


@dataclass
class Step:
    k: int  # la marche a lieu entre l'image k et l'image k + 1 + width
    width: int  # images de transition exclues (0, 1, ou plus si des images manquent)
    t: float  # instant (s)
    amp: float  # degrés, signé
    se: float


@dataclass
class PiecewiseFit:
    coef: np.ndarray  # coefficients de la base lisse
    cov: np.ndarray  # leur covariance (bruit blanc)
    steps: list[Step]
    resid: np.ndarray  # résidu (NaN hors des images utilisées)
    sigma: float  # écart-type du bruit image à image
    seg: np.ndarray  # numéro de segment par image (−1 = exclue)
    smooth: np.ndarray  # composante lisse Σ coef·base
    dof: int


def noise_sigma(y: np.ndarray) -> float:
    """Bruit image à image, robuste aux sauts et au mouvement lent : différences secondes (MAD)."""
    d2 = y[2:] - 2 * y[1:-1] + y[:-2]
    d2 = d2[np.isfinite(d2)]
    if len(d2) < 8:
        return float("nan")
    return float(1.4826 * np.median(np.abs(d2 - np.median(d2))) / np.sqrt(6.0))


def _potts(y: np.ndarray, sigma: float) -> list[tuple[int, int]]:
    """Meilleure suite de paliers constants pour y (sans NaN) : optimum GLOBAL par programmation
    dynamique (fonctionnelle de Potts ; Friedrich et al. 2008, Killick et al. 2012). Une image à cheval
    sur la marche peut être écartée. Renvoie [(k, largeur)] : marche entre k et k + 1 + largeur."""
    n = len(y)
    if n < 2 * MIN_SEG:
        return []
    z = (y - np.median(y)) / sigma
    c1 = np.concatenate([[0.0], np.cumsum(z)])
    c2 = np.concatenate([[0.0], np.cumsum(z * z)])
    F = np.full(n + 1, np.inf)  # F[j] : coût optimal des j premières images
    F[0] = -CUT_PENALTY
    prev = np.zeros((n + 1, 2), int)
    for j in range(MIN_SEG, n + 1):
        i = np.arange(0, j - MIN_SEG + 1)  # segment [i, j)
        m = j - i
        cost = (c2[j] - c2[i]) - (c1[j] - c1[i]) ** 2 / m
        a0 = F[i] + cost + CUT_PENALTY
        a1 = np.full(len(i), np.inf)
        a1[1:] = F[i[1:] - 1] + cost[1:] + CUT_PENALTY + SKIP_PENALTY  # image i − 1 écartée
        b0, b1 = int(np.argmin(a0)), int(np.argmin(a1))
        if a0[b0] <= a1[b1]:
            F[j], prev[j] = a0[b0], (i[b0], 0)
        else:
            F[j], prev[j] = a1[b1], (i[b1], 1)
    cuts = []
    j = n
    while j > 0:
        i, w = prev[j]
        if i - w <= 0:
            break
        cuts.append((int(i - w - 1), int(w)))
        j = i - w
    return cuts[::-1]


def _segments(n: int, ok: np.ndarray, cuts: list[tuple[int, int]], gaps: np.ndarray) -> np.ndarray:
    """Numérote les segments : coupures aux marches et aux trous longs (clignements)."""
    seg = np.full(n, -1)
    excl = np.zeros(n, bool)
    start = np.zeros(n, bool)
    for k, w in cuts:
        excl[k + 1 : k + 1 + w] = True
        if k + 1 + w < n:
            start[k + 1 + w] = True
    cur = 0
    for i in range(n):
        if start[i] or gaps[i]:
            cur += 1
        if ok[i] and not excl[i]:
            seg[i] = cur
    # renumérote
    used = np.unique(seg[seg >= 0])
    remap = {s: j for j, s in enumerate(used)}
    return np.array([remap.get(s, -1) for s in seg])


def _solve(y, B, seg, ridge):
    use = seg >= 0
    ns = int(seg.max()) + 1 if use.any() else 0
    nb = B.shape[1]
    A = np.zeros((int(use.sum()), ns + nb))
    A[np.arange(len(A)), seg[use]] = 1.0
    A[:, ns:] = B[use]
    N = A.T @ A + np.diag(np.r_[np.zeros(ns), np.full(nb, ridge)])
    Ni = np.linalg.pinv(N, hermitian=True)
    beta = Ni @ (A.T @ y[use])
    res = np.full(len(y), np.nan)
    res[use] = y[use] - A @ beta
    dof = max(1, int(use.sum()) - ns - nb)
    return beta, Ni, ns, res, dof


def _robust_diff_fit(y: np.ndarray, B: np.ndarray, sigma: float) -> np.ndarray:
    """Coefficients de la base lisse à partir des DIFFÉRENCES d'image à image (vitesse), en rejetant
    les saccades comme valeurs aberrantes. Point de départ sans biais pour la recherche des marches :
    un ajustement de la position, lui, absorberait les saccades de rattrapage dans le gain."""
    lag = 2  # différences sur 2 images : moins sensibles au bruit
    dy = y[lag:] - y[:-lag]
    dB = B[lag:] - B[:-lag]
    ok = np.isfinite(dy) & np.isfinite(dB).all(axis=1)
    if ok.sum() < 5 * B.shape[1]:
        return np.zeros(B.shape[1])
    dy, dB = dy[ok], dB[ok]
    w = np.ones(len(dy))
    beta = np.zeros(B.shape[1])
    for _ in range(25):
        W = dB * w[:, None]
        new = np.linalg.lstsq(W.T @ dB + 1e-12 * np.eye(B.shape[1]), W.T @ dy, rcond=None)[0]
        res = dy - dB @ new
        u = res / (3.0 * sigma * np.sqrt(2.0))
        w = np.where(np.abs(u) < 1, (1 - u * u) ** 2, 0.0)
        if w.sum() < 4 * B.shape[1]:
            break
        if np.allclose(new, beta, rtol=1e-5, atol=1e-7):
            beta = new
            break
        beta = new
    return beta


def fit_piecewise(
    t: np.ndarray, y: np.ndarray, basis: np.ndarray, sigma: float | None = None,
    min_amp: float = MIN_AMP_DEG, max_pass: int = 6,
    fixed_cuts: list[tuple[int, int]] | None = None,
) -> PiecewiseFit:
    """Ajuste mouvement lisse + marches. t en s, y en degrés (NaN = image sans mesure), basis (n, p).

    `fixed_cuts` : marches imposées (déjà détectées sur la moyenne des deux yeux), pour relire un
    seul œil sans refaire la détection sur un signal plus bruité.
    """
    t = np.asarray(t, float)
    y = np.asarray(y, float)
    n = len(y)
    B = np.asarray(basis, float).reshape(n, -1)
    ok = np.isfinite(y) & np.isfinite(B).all(axis=1)
    sigma = noise_sigma(np.where(ok, y, np.nan)) if sigma is None else sigma
    if not np.isfinite(sigma) or sigma <= 0:
        sigma = 0.15
    # un trou de plus de 2 images (clignement) coupe le segment : l'œil a pu bouger pendant
    gaps = np.zeros(n, bool)
    last = None
    for i in range(n):
        if ok[i]:
            if last is not None and i - last > 3:
                gaps[i] = True
            last = i
    cuts: list[tuple[int, int]] = list(fixed_cuts or [])
    ridge = 1e-6
    if fixed_cuts is None:
        # tronçons sans trou, en indices des images mesurées
        chunk_id = np.cumsum(gaps)
        chunks = [np.where(ok & (chunk_id == c))[0] for c in np.unique(chunk_id[ok])] if ok.any() else []
        # Minimisation alternée (marches <-> mouvement lisse) depuis deux départs : la vitesse
        # robuste, et l'ajustement sans aucune marche. On garde la meilleure vraisemblance pénalisée.
        best = None
        one = _segments(n, ok, [], gaps)
        beta0, _, ns0, _, _ = _solve(y, B, one, ridge)
        for start in (_robust_diff_fit(np.where(ok, y, np.nan), B, sigma), beta0[ns0:]):
            smooth = B @ start
            cur: list[tuple[int, int]] = []
            for it in range(max_pass):
                yy = y - smooth
                new: list[tuple[int, int]] = []
                for idx in chunks:
                    for k, w in _potts(yy[idx], sigma):
                        k0 = int(idx[k])
                        new.append((k0, int(idx[k + 1 + w]) - k0 - 1))
                stable = it > 0 and new == cur
                cur = new
                if stable:
                    break
                seg = _segments(n, ok, cur, gaps)
                beta, Ni, ns, res, dof = _solve(y, B, seg, ridge)
                smooth = B @ beta[ns:]
            obj = float(np.nansum(res**2)) / sigma**2 + CUT_PENALTY * len(cur) + SKIP_PENALTY * sum(w > 0 for _, w in cur)
            if best is None or obj < best[0]:
                best = (obj, cur)
        cuts = best[1]
    if fixed_cuts is None:
        # élague : amplitude relue dans le modèle global, la plus petite d'abord
        cuts = _prune(t, y, B, ok, gaps, cuts, sigma, min_amp)
    seg = _segments(n, ok, cuts, gaps)
    beta, Ni, ns, res, dof = _solve(y, B, seg, ridge)
    smooth = B @ beta[ns:]
    steps = _read_steps(t, y - smooth, ok, cuts, seg, beta[:ns], sigma)
    sig = float(np.sqrt(np.nansum(res**2) / dof))
    return PiecewiseFit(beta[ns:], sig**2 * Ni[ns:, ns:], steps, res, sigma, seg, smooth, dof)


def _read_steps(t, yy, ok, cuts, seg, offs, sigma) -> list[Step]:
    out = []
    n = len(t)
    for k, w in cuts:
        a = next((seg[i] for i in range(k, -1, -1) if seg[i] >= 0), -1)
        b = next((seg[i] for i in range(k + 1 + w, n) if seg[i] >= 0), -1)
        if a < 0 or b < 0 or a == b:
            continue
        amp = float(offs[b] - offs[a])
        na, nb = int((seg == a).sum()), int((seg == b).sum())
        se = sigma * np.sqrt(1 / max(1, na) + 1 / max(1, nb))
        tk = 0.5 * (t[k] + t[min(n - 1, k + 1 + w)])
        out.append(Step(k, w, float(tk), amp, float(se)))
    return out


def _prune(t, y, B, ok, gaps, cuts, sigma, min_amp):
    while cuts:
        seg = _segments(len(y), ok, cuts, gaps)
        beta, _, ns, _, _ = _solve(y, B, seg, 1e-6)
        steps = _read_steps(t, y - B @ beta[ns:], ok, cuts, seg, beta[:ns], sigma)
        by_k = {s.k: s for s in steps}
        worst = None
        for k, w in cuts:
            s = by_k.get(k)
            score = 0.0 if s is None else abs(s.amp) / min_amp
            if score < 1.0 and (worst is None or score < worst[0]):
                worst = (score, (k, w))
        if worst is None:
            break
        cuts = [c for c in cuts if c != worst[1]]
    return cuts


# --- clignements -----------------------------------------------------------------------------


@dataclass
class Blink:
    t0: float
    t1: float
    depth: float  # fermeture maximale (0 = ouvert, 1 = fermé)


def blinks(t: np.ndarray, aperture: np.ndarray, thr: float = 0.55) -> tuple[list[Blink], float, float]:
    """Clignements à partir de l'ouverture des paupières (moyenne des deux yeux).

    Renvoie (liste, part du temps yeux fermés à 70 % ou plus, ouverture de référence).
    """
    a = np.nanmean(aperture, axis=1) if aperture.ndim == 2 else aperture
    good = np.isfinite(a)
    if good.sum() < 10:
        return [], float("nan"), float("nan")
    ref = float(np.nanpercentile(a, 80))
    rel = np.where(good, a / ref, np.nan)
    out: list[Blink] = []
    i, n = 0, len(t)
    while i < n:
        if np.isfinite(rel[i]) and rel[i] < thr:
            j = i
            while j + 1 < n and (not np.isfinite(rel[j + 1]) or rel[j + 1] < 0.75):
                j += 1
            i0 = i
            while i0 > 0 and np.isfinite(rel[i0 - 1]) and rel[i0 - 1] < 0.75:
                i0 -= 1
            out.append(Blink(float(t[i0]), float(t[min(n - 1, j + 1)]), float(1 - np.nanmin(rel[i0 : j + 1]))))
            i = j + 1
        i += 1
    perclos = float(np.mean(rel[good] < 0.30))
    return out, perclos, ref


# --- saccades vers une cible qui saute ---------------------------------------------------------


@dataclass
class SaccadeResponse:
    t_target: float  # s
    amp_target: float  # degrés signés
    latency_ms: float  # NaN si pas de réponse mesurable
    amp: float  # amplitude de la première saccade
    gain: float  # amp / amp_target
    final_error: float  # erreur après stabilisation (degrés)
    status: str  # "ok" | "anticipation" | "aucune réponse" | "mesure insuffisante"


def saccade_profile(x: np.ndarray) -> np.ndarray:
    """Profil de position normalisé (0 -> 1) d'une saccade : polynôme à secousse minimale."""
    x = np.clip(x, 0.0, 1.0)
    return x**3 * (10 - 15 * x + 6 * x * x)


def saccade_duration_ms(amp_deg: float) -> float:
    """Durée d'une saccade selon son amplitude : 2,2 ms/° + 21 ms (Carpenter 1988)."""
    return 2.2 * abs(amp_deg) + 21.0


def fit_saccade(
    t_s: np.ndarray, g: np.ndarray, t0: float, x0: float, x1: float, sigma: float, expo_ms: float,
    t_next: float | None = None,
) -> SaccadeResponse:
    """Latence et amplitude de la première saccade après un saut de cible à t0 (x0 -> x1, degrés).

    Ajuste [niveau avant, amplitude, instant de départ] au profil d'une saccade INTÉGRÉ sur
    l'exposition de chaque image : l'image « à cheval » sur la saccade donne l'instant de départ
    avec une précision bien meilleure que la durée d'une image.
    """
    amp_t = x1 - x0
    resp = SaccadeResponse(t0, amp_t, float("nan"), float("nan"), float("nan"), float("nan"), "mesure insuffisante")
    tau = (t_s - t0) * 1000.0
    end = min(620.0, ((t_next - t0) * 1000.0 - 20.0) if t_next else 620.0)
    pre = (tau >= -260) & (tau <= 60) & np.isfinite(g)
    post = (tau > 60) & (tau <= end) & np.isfinite(g)
    if pre.sum() < 4 or post.sum() < 9:
        return resp
    m = (tau >= -260) & (tau <= end) & np.isfinite(g)
    tm, gm = tau[m], g[m]
    sub = np.linspace(-0.5, 0.5, 5) * expo_ms
    best = None
    dur = saccade_duration_ms(amp_t)
    # fenêtre d'ajustement : jusqu'à 110 ms après l'arrivée (avant une éventuelle saccade corrective)
    for on in np.arange(-60.0, 520.0, 4.0):
        w = tm <= on + dur + 110.0
        if (tm[w] > on + dur).sum() < 2 or (tm[w] < on).sum() < 3:
            continue
        p = saccade_profile((tm[w][:, None] + sub[None, :] - on) / dur).mean(axis=1)
        # poids égaux ; les images après la fenêtre comptent comme « non expliquées » au niveau de la médiane
        A = np.column_stack([np.ones(w.sum()), p])
        N = A.T @ A
        det = N[0, 0] * N[1, 1] - N[0, 1] ** 2
        if det < 1e-9:
            continue
        beta = np.linalg.solve(N, A.T @ gm[w])
        r = gm[w] - A @ beta
        gain = abs(beta[1]) * np.sqrt(det / N[0, 0]) / max(sigma, 1e-6)  # rapport signal/bruit de la marche
        crit = gain**2 - float((r * r).sum()) / max(sigma, 1e-6) ** 2
        if best is None or crit > best[0]:
            best = (crit, on, beta, gain)
    if best is None:
        return resp
    # affinage à 0,5 ms près
    _, on0, _, _ = best
    for on in np.arange(on0 - 6, on0 + 6.01, 0.5):
        w = tm <= on0 + dur + 110.0
        p = saccade_profile((tm[w][:, None] + sub[None, :] - on) / dur).mean(axis=1)
        A = np.column_stack([np.ones(w.sum()), p])
        beta, *_ = np.linalg.lstsq(A, gm[w], rcond=None)
        r = gm[w] - A @ beta
        rss = float((r * r).sum())
        if on == on0 - 6 or rss < fine[0]:
            fine = (rss, on, beta)
    _, on, beta = fine
    amp = float(beta[1])
    # images manquantes (clignement) autour du départ : l'instant n'est pas observable
    before, after = tm[tm <= on + 0.3 * dur], tm[tm > on + 0.3 * dur]
    if len(before) < 3 or len(after) < 2 or after[0] - before[-1] > 75.0:
        return resp
    final = g[(tau > end - 180) & (tau <= end) & np.isfinite(g)]
    resp.final_error = float(np.median(final) - x1) if len(final) >= 3 else float("nan")
    if abs(amp) < max(0.25 * abs(amp_t), 4 * sigma) or np.sign(amp) != np.sign(amp_t):
        resp.status = "aucune réponse"
        return resp
    resp.latency_ms, resp.amp, resp.gain = float(on), amp, float(amp / amp_t)
    resp.status = "anticipation" if on < 80.0 else "ok"
    return resp
