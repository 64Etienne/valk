#!/usr/bin/env python3
"""Les saccades détectées sur un clip réel sont-elles vraies ? Test par les deux yeux.

Les yeux bougent ensemble (loi de Hering) ; le bruit de mesure de chaque œil est indépendant. On
détecte les marches sur UN œil, puis on lit leur amplitude sur l'AUTRE, qui n'a pas servi à la
détection : bruit -> 0 en moyenne ; vraie saccade -> même amplitude.
"""
import json
import math
import sys

import numpy as np

sys.path.insert(0, "../vision")
from common import CALIBS, DATA, MEDIA, PURSUITS  # noqa: E402
from valk import gaze as G  # noqa: E402
from valk import metrics as M  # noqa: E402
from valk.events import fit_piecewise  # noqa: E402
from valk.extract import Extraction  # noqa: E402

K = 1.106 * M.K_PCCR * math.pi / 180
rows = []
for name in (CALIBS[2], CALIBS[3], PURSUITS[2]):
    ex = Extraction.load(f"{DATA}/{name}.ex.npz")
    gz = G.build(ex)
    y = np.stack([-e.pccr[:, 0] / K for e in gz.eyes], axis=1)
    y -= np.nanmedian(y, axis=0)
    t = ex.t
    B = np.zeros((len(t), 1))
    for a, b in ((0, 1), (1, 0)):
        f = fit_piecewise(t, y[:, a], B)
        for s in f.steps:
            i0, i1 = max(0, s.k - 3), s.k + 1
            j0, j1 = s.k + 1 + s.width, s.k + 5 + s.width
            other = np.nanmean(y[j0:j1, b]) - np.nanmean(y[i0:i1, b])
            same = np.nanmean(y[j0:j1, a]) - np.nanmean(y[i0:i1, a])
            rows.append((abs(same), other * np.sign(same)))
r = np.array(rows)
for lo, hi in ((0.5, 1.0), (1.0, 2.0), (2.0, 20.0)):
    m = (r[:, 0] >= lo) & (r[:, 0] < hi)
    if m.sum() >= 3:
        x = r[m]
        print(f"marches de {lo} à {hi}° : n={m.sum():3d}  œil détecteur {x[:,0].mean():.2f}°  autre œil {x[:,1].mean():.2f}° "
              f"(± {x[:,1].std()/math.sqrt(m.sum()):.2f})  même sens {100*np.mean(x[:,1]>0):.0f} %")
print("corrélation entre les deux yeux : %.3f" % np.corrcoef(r[:, 0], r[:, 1])[0, 1])
