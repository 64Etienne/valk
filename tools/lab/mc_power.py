#!/usr/bin/env python3
"""Monte Carlo de bout en bout (signal -> métriques -> décision) : fausses alertes et détections.

1. `mc_power.py simuler [sujets] [bruit]` : simule des personnes, chacune avec 11 séances sobres et des
   séances alcoolisées, et enregistre les grandeurs mesurées par la chaîne de PRODUCTION.
2. `mc_power.py evaluer` : applique `valk.stats.compare` et compte.
"""
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, "../vision")
from common import DATA  # noqa: E402
from valk import protocol, stats  # noqa: E402
from valk.oculosim import CameraModel, random_subject, sample, session_of, simulate_eye, with_alcohol  # noqa: E402
from valk.pipeline import analyze_signal, feature_vector  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402

OUT = f"{DATA}/mc_power.json"
N_SOBER = 11
BACS = (0.02, 0.03, 0.05, 0.08)
N_REP = 2


def person(args):
    seed, noise = args
    rng = np.random.default_rng(10_000 + seed)
    who = random_subject(rng)
    rows = []
    for bac, rep in [(0.0, i) for i in range(N_SOBER)] + [(b, i) for b in BACS for i in range(N_REP)]:
        sub = with_alcohol(session_of(who, rng), bac)
        dist = float(rng.normal(300, 15))
        stim = parse_sidecar(protocol.sidecar(protocol.build(seed=int(rng.integers(1, 2**31 - 2)))))
        tr = simulate_eye(stim, sub, dist, rng)
        sm = sample(tr, stim, CameraModel(noise_r=noise, k_sd=0.012), rng)
        # la distance n'est connue qu'à ±2 % (taille de l'iris)
        r = analyze_signal(sm.t_ms, sm.pccr, sm.aperture, sm.head_yaw, stim, dist * rng.normal(1, 0.02), sm.exposure_ms)
        rows.append(dict(subject=seed, bac=bac, rep=rep, f=feature_vector(r) if r.get("ok") else {}))
    return rows


def simulate(n, noise):
    t0 = time.time()
    with ProcessPoolExecutor(3) as pool:
        rows = [r for rs in pool.map(person, [(s, noise) for s in range(n)]) for r in rs]
    json.dump(dict(noise=noise, rows=rows), open(OUT, "w"))
    print(f"{len(rows)} séances simulées en {time.time()-t0:.0f} s")


def evaluate():
    d = json.load(open(OUT))
    rows = d["rows"]
    subs = sorted({r["subject"] for r in rows})
    print("bruit", d["noise"], "personnes", len(subs))
    # variabilité et corrélations sobres
    keys = [f.key for f in stats.FEATURES]
    dev = []
    for s in subs:
        m = np.array([[r["f"].get(k) if r["f"].get(k) is not None else np.nan for k in keys] for r in rows if r["subject"] == s and r["bac"] == 0], float)
        mu = np.nanmean(m, axis=0)
        x = m - mu
        for j, f in enumerate(stats.FEATURES):
            if f.rel:
                x[:, j] /= abs(mu[j])
            x[:, j] *= f.direction
        dev.append(x * np.sqrt(N_SOBER / (N_SOBER - 1)))
    dev = np.concatenate(dev)
    print("écart-type d'une séance à l'autre :", {k: round(float(np.nanstd(dev[:, j])), 3) for j, k in enumerate(keys)})
    ok = np.isfinite(dev).all(axis=1)
    print("corrélations (écarts orientés) :\n", np.round(np.corrcoef(dev[ok].T), 2))
    sourced = tuple(f for f in stats.FEATURES if f.key != "holdDrift")
    for name, feats in (("effets publiés seulement (sans la dérive du regard de côté)", sourced), ("toutes les grandeurs", stats.FEATURES)):
        print("==", name)
        table(rows, subs, feats)


def table(rows, subs, feats):
    for nb in (3, 5, 8):
        line = []
        for bac in (0.0,) + BACS:
            warn = net = tot = 0
            prof = {}
            for s in subs:
                sober = [r["f"] for r in rows if r["subject"] == s and r["bac"] == 0]
                tests = sober[8:] if bac == 0 else [r["f"] for r in rows if r["subject"] == s and r["bac"] == bac]
                splits = [sober[i : i + nb] for i in range(0, 8 - nb + 1, max(1, nb))]
                for ref in splits:
                    for t in tests:
                        res = stats.compare(ref, t, feats)
                        if not res["ready"]:
                            continue
                        tot += 1
                        warn += res["p"] < stats.P_WARN
                        net += res["p"] < stats.P_ALERT
                        if res["level"] == "net":
                            prof[res["profile"]] = prof.get(res["profile"], 0) + 1
            line.append(f"{bac*10:.1f} g/L : léger+ {100*warn/tot:4.0f} %, net {100*net/tot:4.0f} % (n={tot}) {prof if bac else ''}")
        print(f"ligne de base {nb} séances\n   " + "\n   ".join(line))


if __name__ == "__main__":
    if sys.argv[1] == "simuler":
        simulate(int(sys.argv[2]) if len(sys.argv) > 2 else 60, float(sys.argv[3]) if len(sys.argv) > 3 else 0.0035)
    evaluate()
