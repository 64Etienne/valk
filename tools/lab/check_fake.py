#!/usr/bin/env python3
"""Compare l'analyse d'une fausse capture (fake_capture.py) à sa vérité. usage : check_fake.py <dossier> [...]"""
import json
import sys
import time

import numpy as np

sys.path.insert(0, "../vision")
from valk.pipeline import analyze_clip  # noqa: E402

KEYS = ("gainFast", "gainSlow", "phaseFast", "catchupRate", "catchupAmp", "saccLatency", "saccGain", "holdDrift")


def main():
    for d in sys.argv[1:]:
        sc, tr = json.load(open(f"{d}/sidecar.json")), json.load(open(f"{d}/truth.json"))
        t0 = time.time()
        rep, ex = analyze_clip(f"{d}/clip.mov", sc, "../vision/models/face_landmarker.task", workers=3)
        ex.save(f"{d}/raw.npz")
        json.dump(rep, open(f"{d}/report.json", "w"))
        print(f"== {d.split('/')[-1]}  {rep['quality']['status']} {[i['message'] for i in rep['quality']['issues']]}  analyse {time.time()-t0:.0f} s, rotation {rep['video'].get('rotation')}")
        print("   synchro : erreur %.1f ms (annoncée ± %s)" % (rep["sync"]["bMs"] - tr["b_ms"], rep["sync"]["uncertaintyMs"]),
              "| distance", rep.get("distanceMm"), "vraie", tr["dist"], "| bruit", rep.get("noiseDeg"),
              "| échelle/théorie", [c and c["scaleVsPhysics"] for c in rep["calibration"]], "R²", [c and c["r2"] for c in rep["calibration"]])
        s = rep.get("series")
        if s:
            g = np.array([np.nan if v is None else v for v in s["gaze"]], float)
            e = np.array(tr["eye"][: len(g)])
            err = g[: len(e)] - e
            k = np.array(s["t"])[: len(e)]
            m = np.isfinite(err) & (k > 1200)
            print("   regard : écart médian %+.2f°, dispersion robuste %.2f°, 95 %% des images à moins de %.2f°" % (
                np.median(err[m]), 1.4826 * np.median(np.abs(err[m] - np.median(err[m]))), np.percentile(np.abs(err[m]), 95)))
        for q in KEYS:
            got = rep["features"].get(q)
            if got is not None and tr.get(q) is not None:
                print(f"   {q:12s} vrai {tr[q]:8.3f}  mesuré {got:8.3f}  écart {got - tr[q]:+.3f}")


if __name__ == "__main__":  # requis : l'extraction lance des processus
    main()
