"""Vidéo de contrôle : les deux yeux agrandis, ce que l'analyse y a mesuré, et la courbe du regard.

Cercle vert = bord de l'iris ajusté ; point rouge = reflet de l'écran retenu ; en bas, la cible
(gris) et le regard (violet) sur 4 secondes glissantes. Permet de juger la mesure d'un coup d'œil.
"""
from __future__ import annotations

import subprocess

import cv2
import numpy as np

from . import gaze as G
from .extract import Extraction, rotate_frame

W, EYE_H, PLOT_H = 960, 300, 200


def render(clip: str, ex: Extraction, report: dict, out: str, every: int = 1) -> None:
    gz = G.build(ex)
    ser = report.get("series") or {}
    t = np.array(ser.get("t", []), float)
    gaze = np.array([np.nan if v is None else v for v in ser.get("gaze", [])], float)
    target = np.array([np.nan if v is None else v for v in ser.get("target", [])], float)
    fps = (ex.fps or 30.0) / every
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{EYE_H + PLOT_H}",
         "-r", f"{fps:.4f}", "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", out],
        stdin=subprocess.PIPE,
    )
    cap = cv2.VideoCapture(clip)
    k = -1
    half_w = W // 2
    lim = 14.0
    if np.isfinite(target).any():
        lim = max(4.0, 1.25 * float(np.nanmax(np.abs(target))))
    try:
        while True:
            ok, fr = cap.read()
            k += 1
            if not ok or k >= len(ex.t):
                break
            if k % every:
                continue
            fr = rotate_frame(fr, int(ex.meta.get("rotation", 0)))
            canvas = np.full((EYE_H + PLOT_H, W, 3), 18, np.uint8)
            for e in (0, 1):
                r = gz.eyes[e].r
                cx, cy = ex.mp[k, e, 0], ex.mp[k, e, 1]
                if not np.isfinite(r) or not np.isfinite(cx):
                    continue
                hw = 3.2 * r
                hh = hw * EYE_H / half_w
                z = half_w / (2 * hw)
                M = np.array([[z, 0, half_w / 2 - z * cx], [0, z, EYE_H / 2 - z * cy]], np.float32)
                tile = cv2.warpAffine(fr, M, (half_w, EYE_H), flags=cv2.INTER_LINEAR)
                lx, ly, _ = ex.lb[k, e]
                if np.isfinite(lx) and gz.eyes[e].open_[k]:
                    c = (int(z * (lx - cx) + half_w / 2), int(z * (ly - cy) + EYE_H / 2))
                    cv2.circle(tile, c, int(z * r), (120, 220, 80), 2, cv2.LINE_AA)
                    cv2.circle(tile, c, 3, (120, 220, 80), -1, cv2.LINE_AA)
                gx, gy = gz.eyes[e].glint_xy[k]
                if np.isfinite(gx):
                    cv2.circle(tile, (int(z * (gx - cx) + half_w / 2), int(z * (gy - cy) + EYE_H / 2)), 7, (60, 60, 255), 2, cv2.LINE_AA)
                canvas[:EYE_H, e * half_w : (e + 1) * half_w] = tile
            if len(t) > k:
                now = t[k]
                sel = np.where((t > now - 3000) & (t < now + 1000))[0]
                y0 = EYE_H + PLOT_H / 2

                def pts(v):
                    q = sel[np.isfinite(v[sel])]
                    return np.stack([(t[q] - now + 3000) / 4000 * W, y0 - v[q] / lim * PLOT_H * 0.45], axis=1).astype(np.int32)

                cv2.polylines(canvas, [pts(target)], False, (150, 150, 150), 2, cv2.LINE_AA)
                past = sel[t[sel] <= now]
                q = past[np.isfinite(gaze[past])]
                if len(q):
                    p = np.stack([(t[q] - now + 3000) / 4000 * W, y0 - gaze[q] / lim * PLOT_H * 0.45], axis=1).astype(np.int32)
                    for a in p:
                        cv2.circle(canvas, tuple(int(v) for v in a), 3, (250, 139, 167), -1, cv2.LINE_AA)
                cv2.line(canvas, (int(0.75 * W), EYE_H + 6), (int(0.75 * W), EYE_H + PLOT_H - 6), (70, 70, 80), 1)
            proc.stdin.write(canvas.tobytes())
    finally:
        cap.release()
        proc.stdin.close()
        if proc.wait(timeout=300) != 0:
            raise RuntimeError("ffmpeg a échoué")
