#!/usr/bin/env python3
"""Applique la chaîne d'analyse de production aux extractions des clips réels (résumé lisible)."""
import json
import sys

sys.path.insert(0, "../vision")
from common import CALIBS, DATA, MEDIA, PURSUITS  # noqa: E402
from valk.extract import Extraction  # noqa: E402
from valk.pipeline import analyze_extraction  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402

ext = None
for name in sys.argv[1:] or CALIBS + PURSUITS:
    ex = Extraction.load(f"{DATA}/{name}.ex.npz")
    st = parse_sidecar(json.load(open(f"{MEDIA}/{name}/sidecar.json")))
    use_ext = ext if name.startswith("proto-1782948") else None
    rep = analyze_extraction(ex, st, use_ext)
    rep.pop("series", None)
    if name == "calib-1782948109142-mr2p9xar-k9i7":
        ext = rep["calibration"]
    print("==", name[:26], "|", rep["quality"]["status"], "|", [i["message"] for i in rep["quality"]["issues"]])
    print("   signal", rep.get("signal"), "distance", rep.get("distanceMm"), "bruit", rep.get("noiseDeg"), "bino", rep.get("binocularNoiseDeg"),
          "fixation", rep.get("fixationSd"), "synchro ±", rep["sync"]["uncertaintyMs"])
    print("   calib", rep["calibration"])
    for p in rep.get("pursuit", []):
        print("   poursuite", {k: v for k, v in p.items() if k != "saccades"}, [s["amp"] for s in p["saccades"]])
