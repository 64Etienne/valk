#!/usr/bin/env python3
"""Planche de contrôle visuel : vignettes d'yeux agrandies avec le cercle MediaPipe (bleu),
le cercle du limbe ajusté (vert) et les reflets candidats (rouge = rang 0, orange = autres).

usage : eye_debug.py <nom du clip> <sortie.png> [images...]
"""
import sys

import cv2
import numpy as np

sys.path.insert(0, "../vision")
from common import DATA, MEDIA  # noqa: E402
from valk.extract import Extraction  # noqa: E402

name, out = sys.argv[1], sys.argv[2]
frames = [int(a) for a in sys.argv[3:]] or [20, 80, 140, 200]
ex = Extraction.load(f"{DATA}/{name}.ex.npz")
cap = cv2.VideoCapture(f"{MEDIA}/{name}/clip.mov")
Z = 8
tiles = []
k = 0
while True:
    ok, fr = cap.read()
    if not ok:
        break
    if k in frames:
        row = []
        for e in (0, 1):
            cx, cy, dia = ex.mp[k, e]
            hw, hh = int(1.6 * dia), int(1.0 * dia)
            x0, y0 = int(cx) - hw, int(cy) - hh
            crop = fr[y0 : y0 + 2 * hh, x0 : x0 + 2 * hw]
            big = cv2.resize(crop, None, fx=Z, fy=Z, interpolation=cv2.INTER_NEAREST)

            def P(x, y):
                return int(round((x - x0 + 0.5) * Z)), int(round((y - y0 + 0.5) * Z))

            cv2.circle(big, P(cx, cy), int(dia / 2 * Z), (255, 120, 0), 1)
            lx, ly, lr = ex.lb[k, e]
            if np.isfinite(lx):
                cv2.circle(big, P(lx, ly), int(lr * Z), (0, 255, 0), 1)
                cv2.drawMarker(big, P(lx, ly), (0, 255, 0), cv2.MARKER_CROSS, 10, 1)
            for j in range(ex.gl.shape[2]):
                gx, gy, s, a = ex.gl[k, e, j]
                if np.isfinite(gx):
                    cv2.circle(big, P(gx, gy), 6, (0, 0, 255) if j == 0 else (0, 165, 255), 1)
            cv2.putText(big, f"img {k} oeil {e} rMP={dia/2:.1f} rL={lr:.1f}", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (255, 255, 255), 1)
            row.append(big)
        h = min(r.shape[0] for r in row)
        w = min(r.shape[1] for r in row)
        tiles.append(np.hstack([r[:h, :w] for r in row]))
    k += 1
h = min(t.shape[0] for t in tiles)
w = min(t.shape[1] for t in tiles)
cv2.imwrite(out, np.vstack([t[:h, :w] for t in tiles]))
print("écrit", out)
