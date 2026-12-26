"""Comparaison d'une séance à la ligne de base SOBRE de la même personne.

Problème : peu de séances de référence (3 à 10), donc un écart-type estimé très incertain. Un
z-score naïf (ancienne version) déclenche beaucoup trop de fausses alertes : avec 3 séances, un
« z > 2 » arrive environ 20 % du temps chez une personne sobre, pas 2,5 %.

Solution, en trois étages :
1. t PRÉDICTIF modéré par grandeur : l'écart-type personnel est mélangé à un a priori tiré de la
   littérature et des simulations (Smyth 2004 : variance modérée), et l'incertitude sur la moyenne
   de référence est comptée (facteur √(1 + 1/n)).
2. Score combiné : moyenne des écarts, orientés « sens de l'alcool », pondérée par l'effet attendu
   (à 0,5 g/L) rapporté à la variabilité, en tenant compte des corrélations entre grandeurs.
3. Seuils : probabilité d'un score au moins aussi grand chez la même personne sobre, vérifiée par
   Monte Carlo (tools/lab/mc_power.py).

Ce n'est pas un éthylomètre : aucune alcoolémie n'est estimée. Portage TypeScript :
apps/web/src/lib/analysis/deviation.ts (vérifié par le même jeu d'essai).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

NU0 = 6.0  # poids de l'a priori, en équivalent-séances


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    unit: str
    direction: int  # +1 : l'alcool augmente la grandeur ; −1 : il la diminue
    effect: float  # variation attendue à 0,05 % (0,5 g/L), relative (rel=True) ou absolue
    rel: bool
    sd0: float  # variabilité a priori d'une séance à l'autre (mesure comprise), rel ou absolue
    source: str


# Grandeurs du score. Effets : Tyson 2021 (par 0,01 %, ×5), Lockemann & Westhofen 1996, Romano 2017.
FEATURES = (
    Feature("gainFast", "Gain de poursuite rapide", "", -1, 0.195, True, 0.065, "Tyson 2021 ; Bargary 2017"),
    Feature("catchupAmp", "Amplitude des rattrapages", "°", +1, 0.40, True, 0.15, "Tyson 2021"),
    Feature("saccLatency", "Temps de réaction des yeux", "ms", +1, 0.0625, True, 0.060, "Lockemann 1996 ; Bargary 2017"),
    Feature("holdDrift", "Dérive du regard de côté", "°/s", +1, 0.8, False, 0.40, "Romano 2017 ; Tharp 1981"),
)

# Corrélation sobre entre écarts orientés (mesurée par simulation, mc_power.py)
CORR = {("gainFast", "catchupAmp"): 0.5}

P_ALERT = 0.01
P_WARN = 0.05
MIN_BASELINE = 3


def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-30
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((a - 1.0 + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / (c if abs(c) > tiny else tiny)
        h *= d * c
        aa = -(a + m) * (a + b + m) * x / ((a + m2) * (a + 1.0 + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / (c if abs(c) > tiny else tiny)
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-12:
            break
    return h


def t_cdf(t: float, nu: float) -> float:
    """Fonction de répartition de la loi de Student (fraction continue de la bêta incomplète)."""
    x = nu / (nu + t * t)
    a, b = nu / 2.0, 0.5
    if x >= 1.0:
        ib = 1.0
    else:
        ln = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
        bt = math.exp(ln)
        ib = bt * _betacf(a, b, x) / a if x < (a + 1.0) / (a + b + 2.0) else 1.0 - bt * _betacf(b, a, 1.0 - x) / b
    p = 0.5 * ib
    return 1.0 - p if t > 0 else p


def norm_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def norm_ppf(p: float) -> float:
    """Quantile normal (Acklam 2003, erreur relative < 1,2e-9)."""
    p = min(max(p, 1e-12), 1 - 1e-12)
    a = (-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02, 1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00)
    b = (-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02, 6.680131188771972e01, -1.328068155288572e01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00, -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -norm_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def compare(baseline: list[dict], current: dict, features: tuple = FEATURES) -> dict:
    """Écart de `current` à la ligne de base. Chaque élément : dict de grandeurs (None = non mesurée)."""
    items, zs, ws, keys = [], [], [], []
    for f in features:
        ref = [float(b[f.key]) for b in baseline if b.get(f.key) is not None]
        x = current.get(f.key)
        n = len(ref)
        if n < MIN_BASELINE or x is None:
            items.append(dict(key=f.key, label=f.label, unit=f.unit, value=x, n=n, z=None))
            continue
        mean = sum(ref) / n
        var = sum((v - mean) ** 2 for v in ref) / (n - 1)
        sd0 = f.sd0 * (abs(mean) if f.rel else 1.0)
        nu = NU0 + n - 1
        s = math.sqrt((NU0 * sd0**2 + (n - 1) * var) / nu)
        t = (float(x) - mean) / (s * math.sqrt(1.0 + 1.0 / n))
        z = f.direction * norm_ppf(t_cdf(t, nu))
        eff = f.effect * (abs(mean) if f.rel else 1.0)
        w = eff / (s * math.sqrt(1.0 + 1.0 / n))
        items.append(dict(key=f.key, label=f.label, unit=f.unit, value=float(x), n=n, mean=mean, sd=s, z=z,
                          change=(float(x) - mean) / abs(mean) if f.rel and mean else float(x) - mean, relative=f.rel, weight=w))
        zs.append(z)
        ws.append(w)
        keys.append(f.key)
    if len(zs) < 2:
        n_ref = min((i["n"] for i in items), default=0)
        return dict(ready=False, reason=f"ligne de base insuffisante ({n_ref}/{MIN_BASELINE} séances sobres)" if n_ref < MIN_BASELINE
                    else "trop peu de grandeurs mesurées", items=items, score=None, p=None, level=None, bacEstimate=None)
    num = sum(w * z for w, z in zip(ws, zs))
    v = 0.0
    for i, a in enumerate(keys):
        for j, b in enumerate(keys):
            rho = 1.0 if i == j else CORR.get((a, b), CORR.get((b, a), 0.0))
            v += ws[i] * ws[j] * rho
    score = num / math.sqrt(v)
    p = 1.0 - norm_cdf(score)
    level = "net" if p < P_ALERT else "leger" if p < P_WARN else "normal"
    # puissance : probabilité de dépasser le seuil net pour un effet « 0,5 g/L »
    shift = sum(w * w for w in ws) / math.sqrt(v)
    return dict(ready=True, items=items, score=score, p=p, level=level, expectedAt05=shift,
                power05=1.0 - norm_cdf(norm_ppf(1 - P_ALERT) - shift), profile=_profile(items, level), bacEstimate=None)


def _profile(items: list[dict], level: str) -> str | None:
    """Alcool ou fatigue ? Signature de Tyson, Flynn-Evans & Stone 2022 : les deux font baisser le gain,
    seul l'alcool agrandit les saccades de rattrapage. Indice, pas un diagnostic."""
    if level == "normal":
        return None
    z = {i["key"]: i["z"] for i in items if i["z"] is not None}
    amp, gain, hold = z.get("catchupAmp"), z.get("gainFast"), z.get("holdDrift")
    if (amp is not None and amp > 1.3) or (hold is not None and hold > 2.0):
        return "alcool"
    if gain is not None and gain > 1.6 and amp is not None and amp < 0.5 and (hold is None or hold < 1.0):
        return "fatigue"
    return "indetermine"
