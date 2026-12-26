#!/usr/bin/env python3
"""Lance l'extraction de production sur les clips réels et enregistre les .ex.npz."""
import sys
import time

import numpy as np

sys.path.insert(0, "../vision")
from common import CALIBS, DATA, MEDIA, PURSUITS  # noqa: E402
from valk.extract import extract  # noqa: E402



def main():
    for name in sys.argv[1:] or CALIBS + PURSUITS:
        t0 = time.time()
        ex = extract(f"{MEDIA}/{name}/clip.mov", "../vision/models/face_landmarker.task", workers=3)
        ex.save(f"{DATA}/{name}.ex.npz")
        print(
            name[:26], f"{time.time()-t0:.1f}s", ex.meta,
            "limbe %.0f%%" % (100 * np.mean(np.isfinite(ex.lb[:, :, 0]))),
            "reflet %.0f%%" % (100 * np.mean(np.isfinite(ex.gl[:, :, 0, 0]))),
        )


if __name__ == "__main__":  # requis : l'extraction lance des processus
    main()
