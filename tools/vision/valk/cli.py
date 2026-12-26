"""Ligne de commande de l'analyse, appelée par le serveur.

    python -m valk.cli analyze --clip clip.mov --sidecar sidecar.json --model models/face_landmarker.task \
        --out report.json [--external calibration.json] [--overlay overlay.mp4] [--raw raw.npz] [--workers 3]

Avancement sur la sortie standard, une ligne « PROGRESS 0.42 » à la fois ; erreurs sur la sortie
d'erreur, code de retour non nul en cas d'échec.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time


def _progress(x: float) -> None:
    print(f"PROGRESS {min(1.0, max(0.0, x)):.3f}", flush=True)


def _write_json(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, allow_nan=False)
    os.replace(tmp, path)


def analyze(a: argparse.Namespace) -> int:
    from .pipeline import analyze_clip

    t0 = time.time()
    with open(a.sidecar, encoding="utf-8") as f:
        sidecar = json.load(f)
    external = None
    if a.external:
        with open(a.external, encoding="utf-8") as f:
            external = json.load(f)
    report, ex = analyze_clip(a.clip, sidecar, a.model, external, workers=a.workers, progress=lambda x: _progress(0.95 * x))
    report["elapsedS"] = round(time.time() - t0, 1)
    if a.raw:
        ex.save(a.raw)
    _write_json(a.out, report)
    _progress(0.97)
    print("REPORT", flush=True)  # le rapport est lisible : le serveur peut l'afficher
    if a.overlay:
        from .overlay import render

        try:
            render(a.clip, ex, report, a.overlay)
        except Exception as e:  # la vidéo de contrôle est un plus, jamais bloquante
            print(f"vidéo de contrôle non produite : {e}", file=sys.stderr)
    _progress(1.0)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="valk")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("analyze")
    s.add_argument("--clip", required=True)
    s.add_argument("--sidecar", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--external")
    s.add_argument("--overlay")
    s.add_argument("--raw")
    s.add_argument("--workers", type=int, default=max(1, min(3, (os.cpu_count() or 2) - 1)))
    s.set_defaults(func=analyze)
    a = p.parse_args(argv)
    try:
        return a.func(a)
    except (ValueError, KeyError, RuntimeError, OSError) as e:
        print(f"ERREUR {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # sortie directe : MediaPipe lève une exception sans gravité dans ses destructeurs
    os._exit(code)
