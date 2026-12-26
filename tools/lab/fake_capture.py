#!/usr/bin/env python3
"""Faux téléphone : fabrique une capture v2 complète (vidéo HEVC 1080p + fiche) à vérité connue.

Une image fixe d'un vrai visage sert de décor ; dans l'ouverture des paupières, les yeux sont
redessinés à chaque image d'après la géométrie réelle : deux yeux à 63 mm l'un de l'autre, caméra au
bout de l'écran (donc jusqu'à 24° de l'axe, iris vu en ellipse), reflet de l'écran calculé sur une
cornée sphérique. S'y ajoutent mouvement de la main, exposition, bruit de capteur, flashs sombres et
compression HEVC. La vidéo passe ensuite par TOUTE la chaîne de production.

usage : fake_capture.py <clip décor> <dossier de sortie> [--seed N] [--bac 0.05] [--short]
Les sorties contiennent un visage : elles restent hors du dépôt.
"""
import argparse
import json
import math
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, "../vision")
from valk import protocol  # noqa: E402
from valk.extract import _make_landmarker  # noqa: E402
from valk.oculosim import Subject, random_subject, session_of, simulate_eye, with_alcohol  # noqa: E402
from valk.stimulus import parse_sidecar  # noqa: E402

W, H, FPS = 1920, 1080, 30.0
FOCAL = 0.80 * W
D_IRIS, D_CORNEA, R_CORNEA, R_IRIS = 10.2, 5.6, 7.8, 5.85  # mm
IPD = 63.0
CAMERA_X = -72.0  # mm : caméra au bout gauche de l'écran (vu par l'utilisateur)
SCREEN_MM = (141.0, 65.0)
SS = 4
LIDS = (
    (33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246),
    (362, 382, 381, 380, 374, 373, 390, 249, 263, 466, 388, 387, 386, 385, 384, 398),
)
IRIS_C = (468, 473)


def backdrop(clip: str, model: str, dist: float, frame_no: int = 45):
    """Décor paysage à l'échelle voulue, contours des paupières et centre des yeux (px)."""
    cap = cv2.VideoCapture(clip)
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
    ok, fr = cap.read()
    cap.release()
    mp, lmk = _make_landmarker(model)

    def landmarks(img):
        res = lmk.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        p = res.face_landmarks[0]
        return np.array([[q.x * img.shape[1], q.y * img.shape[0]] for q in p])

    L = landmarks(fr)
    r_px = np.mean([np.hypot(*(L[c + 1] - L[c + 3])) / 2 for c in IRIS_C]) * 0.94  # biais connu de MediaPipe
    scale = (FOCAL / dist) / (r_px / R_IRIS)
    c = L[list(IRIS_C)].mean(axis=0)
    # le visage est centré sur l'écran, donc décalé par rapport à la caméra (image non miroir)
    cx = W / 2 + CAMERA_X * FOCAL / dist
    M = np.array([[scale, 0, cx - scale * c[0]], [0, scale, 0.46 * H - scale * c[1]]], np.float32)
    img = cv2.warpAffine(fr, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    mask = cv2.warpAffine(np.full(fr.shape[:2], 255, np.uint8), M, (W, H))
    blur = cv2.GaussianBlur(img, (0, 0), 40)
    soft = cv2.GaussianBlur(cv2.erode(mask, np.ones((61, 61))), (0, 0), 18)[..., None] / 255.0
    img = (img * soft + blur * (1 - soft)).astype(np.uint8)
    L2 = landmarks(img)
    lmk.close()
    return img, [L2[list(ix)] for ix in LIDS], [L2[i] for i in IRIS_C]


def eye_angles(x_gaze: float, x_eye: float, dist: float):
    """Angles vus d'un œil (rad) : regard, reflet et lumière, relativement à la direction de la caméra."""
    cam = math.atan2(CAMERA_X - x_eye, dist)
    return math.atan2(x_gaze - x_eye, dist) - cam, math.atan2(0.0 - x_eye, dist) - cam


def draw_eye(base: np.ndarray, lid: np.ndarray, centre: np.ndarray, th: float, light: float, kappa: float, ppm: float,
             glint: float, closed: float, skin: np.ndarray) -> None:
    """Redessine un œil dans l'image (en place)."""
    x0, y0 = np.floor(lid.min(axis=0) - 6).astype(int)
    x1, y1 = np.ceil(lid.max(axis=0) + 6).astype(int)
    w, h = x1 - x0, y1 - y0
    yy, xx = np.mgrid[0 : h * SS, 0 : w * SS].astype(np.float32)
    px, py = (xx + 0.5) / SS - 0.5 + x0, (yy + 0.5) / SS - 0.5 + y0
    poly = np.zeros((h * SS, w * SS), np.uint8)
    cv2.fillPoly(poly, [np.round(((lid - [x0, y0]) + 0.5) * SS).astype(np.int32)], 255)
    # sclère : claire au centre, plus sombre vers les coins et sous la paupière
    mid = lid.mean(axis=0)
    half = (lid.max(axis=0) - lid.min(axis=0)) / 2
    shade = 1 - 0.30 * np.clip(np.abs(px - mid[0]) / half[0], 0, 1) ** 2 - 0.22 * np.clip((mid[1] - py) / half[1], 0, 1)
    col = np.stack([158 * shade, 164 * shade, 178 * shade], axis=2)
    # iris : l'image n'est pas miroir, la droite de l'utilisateur est à gauche
    a = th + kappa
    ix = centre[0] - ppm * D_IRIS * math.sin(a)
    iy = centre[1]
    rx, ry = ppm * R_IRIS * math.cos(a), ppm * R_IRIS
    rho = np.sqrt(((px - ix) / rx) ** 2 + ((py - iy) / ry) ** 2)
    edge = np.clip((1 - rho) * ppm * R_IRIS / 1.4 + 0.5, 0, 1)[..., None]  # limbe flou sur ~0,25 mm
    ang = np.arctan2(py - iy, px - ix)
    tex = 1 + 0.10 * np.sin(17 * ang) * np.clip(rho * 1.4 - 0.4, 0, 1)
    iris = np.stack([34 * tex, 46 * tex, 66 * tex], axis=2)
    pupil = np.clip((0.42 - rho) * ppm * R_IRIS + 0.5, 0, 1)[..., None]
    iris = iris * (1 - pupil) + np.array([14, 14, 16]) * pupil
    col = col * (1 - edge) + iris * edge
    # reflet de l'écran : centre de courbure de la cornée + R·sin(demi-angle vers la lumière)
    gx = centre[0] - ppm * (D_CORNEA * math.sin(a) + R_CORNEA * math.sin(light / 2))
    gy = iy - 0.4 * ppm
    gw, gh = (ppm * R_CORNEA / 2 * s / DIST for s in SCREEN_MM)
    inside = np.clip((gw / 2 - np.abs(px - gx)) + 0.5, 0, 1) * np.clip((gh / 2 - np.abs(py - gy)) + 0.5, 0, 1)
    col = col + inside[..., None] * glint * np.array([215, 212, 205])
    if closed > 0:
        top = lid[:, 1].min()
        cover = np.clip((top + closed * 1.05 * 2 * half[1] - py) * 0.8 + 0.5, 0, 1)[..., None]
        col = col * (1 - cover) + skin * cover
    alpha = cv2.GaussianBlur(poly, (0, 0), 0.9 * SS).astype(np.float32)[..., None] / 255.0
    back = cv2.resize(base[y0:y1, x0:x1], (w * SS, h * SS), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    out = cv2.resize(np.clip(back * (1 - alpha) + col.astype(np.float32) * alpha, 0, 255), (w, h), interpolation=cv2.INTER_AREA)
    base[y0:y1, x0:x1] = cv2.GaussianBlur(out, (0, 0), 0.7).astype(np.uint8)


DIST = 300.0


def main() -> None:
    global DIST
    p = argparse.ArgumentParser()
    p.add_argument("clip")
    p.add_argument("out")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--person", type=int, default=-1, help="numéro de personne (même numéro = même personne)")
    p.add_argument("--bac", type=float, default=0.0, help="alcoolémie en % (0,05 = 0,5 g/L)")
    p.add_argument("--short", action="store_true", help="sans le regard de côté")
    p.add_argument("--codec", default="hevc", choices=["hevc", "h264"], help="h264 : bien plus rapide à fabriquer")
    p.add_argument("--dist", type=float, default=300.0)
    p.add_argument("--rotate", type=int, default=0, help="enregistre la vidéo tournée (90, 180, 270)")
    a = p.parse_args()
    DIST = a.dist
    os.makedirs(a.out, exist_ok=True)
    rng = np.random.default_rng(1000 + a.seed)
    who = Subject() if a.person < 0 else random_subject(np.random.default_rng(777 + a.person))
    sub = with_alcohol(session_of(who, rng), a.bac)
    # horloge du téléphone quelconque ; la vidéo commence 3,2 s avant le premier flash
    t0 = float(rng.uniform(1e5, 9e5))
    sc = protocol.sidecar(protocol.build(seed=int(rng.integers(1, 2**31 - 2)), hold=not a.short), session_id=f"fake-{a.seed}", t0=t0)
    stim = parse_sidecar(sc)
    tr = simulate_eye(stim, sub, DIST, rng)
    img, lids, centres = backdrop(a.clip, "../vision/models/face_landmarker.task", DIST)
    ppm = FOCAL / DIST
    # l'œil gauche dans l'image est l'œil DROIT de l'utilisateur
    x_eye = (IPD / 2, -IPD / 2)
    kappa = (math.radians(4.0), math.radians(-4.0))
    # position du centre de rotation : telle que l'iris soit à sa place dans le décor en regardant le milieu
    rest = [eye_angles(0.0, x_eye[e], DIST)[0] + kappa[e] for e in (0, 1)]
    rot_c = [np.array([centres[e][0] + ppm * D_IRIS * math.sin(rest[e]), centres[e][1]]) for e in (0, 1)]
    skins = [img[int(l[:, 1].min()) - 14, int(l[:, 0].mean())].astype(np.float32) for l in lids]

    lead = 3200.0 + float(rng.uniform(0, 33.3))
    dt = 1000.0 / FPS
    n = int((lead + tr.t_ms[-1] - tr.t_ms[0] + 700) / dt)
    expo = 0.55 * dt
    out = os.path.join(a.out, "clip.mov")
    size = (H, W) if a.rotate in (90, 270) else (W, H)
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", "30", "-i", "-",
         *(["-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error:keyint=30", "-tag:v", "hvc1"]
           if a.codec == "hevc" else ["-c:v", "libx264", "-preset", "superfast", "-g", "30"]), "-b:v", "8M",
         "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    sway = np.zeros(2)
    truth = []
    noise_bank = [rng.normal(0, 2.2, (H, W, 1)).astype(np.float32) for _ in range(6)]
    for k in range(n):
        ts = tr.t_ms[0] + k * dt - lead  # début d'exposition, horloge du téléphone
        q = ts + (np.arange(6) + 0.5) / 6 * expo
        e = float(np.interp(q, tr.t_ms, tr.eye).mean())
        truth.append(e)
        dark = float(np.mean([any(m.onset_ms <= u < m.onset_ms + m.duration_ms for m in stim.markers) for u in q]))
        closed = 0.0
        for b0, b1 in tr.blinks:
            mid, half = (b0 + b1) / 2, (b1 - b0) / 2 + 15
            closed = max(closed, min(1.0, max(0.0, 1.3 * (1 - abs(ts + expo / 2 - mid) / half))))
        fr = img.copy()
        x_gaze = DIST * math.tan(math.radians(e))
        for j in (0, 1):
            th, light = eye_angles(x_gaze, x_eye[j], DIST)
            draw_eye(fr, lids[j], rot_c[j], th, light, kappa[j], ppm, 1.0 - 0.96 * dark, closed, skins[j])
        # main qui tremble : translation lente de toute l'image, sous le pixel
        sway = 0.985 * sway + rng.normal(0, 0.22, 2)
        fr = cv2.warpAffine(fr, np.array([[1, 0, sway[0]], [0, 1, sway[1]]], np.float32), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        f = fr.astype(np.float32) * (1 - 0.26 * dark) + noise_bank[k % 6][:, :: (1 if k % 2 else -1)]
        fr = np.clip(f, 0, 255).astype(np.uint8)
        if a.rotate:
            fr = cv2.rotate(fr, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[a.rotate])
        enc.stdin.write(fr.tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise SystemExit("ffmpeg a échoué")
    json.dump(sc, open(os.path.join(a.out, "sidecar.json"), "w"))
    fast = [x for x in stim.of_kind("pursuit") if x.params["freqHz"] == 0.4][0]
    amps = [abs(v) for t, v in tr.saccades if fast.t0 + 1000 < t < fast.t1 and abs(v) >= 0.5]
    json.dump(dict(bac=a.bac, dist=DIST, b_ms=float(lead - tr.t_ms[0]), gainFast=sub.gain_fast, gainSlow=sub.gain_slow,
                   phaseFast=sub.phase_ms, catchupAmp=float(np.median(amps)) if amps else None, catchupRate=len(amps) / 14.0,
                   saccLatency=float(np.median([v for _, v in tr.latencies])), saccGain=sub.sacc_gain, holdDrift=sub.hgn_drift,
                   blinks=len(tr.blinks), eye=truth),
              open(os.path.join(a.out, "truth.json"), "w"))
    print(out, f"{n} images, {os.path.getsize(out)/1e6:.0f} Mo")


if __name__ == "__main__":
    main()
