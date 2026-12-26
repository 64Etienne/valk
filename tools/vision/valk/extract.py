"""Extraction des mesures brutes d'un clip : une ligne par image, AUCUN lissage temporel.

Chaîne par image :
1. MediaPipe FaceLandmarker en mode IMAGE (chaque image traitée indépendamment). Le mode
   VIDEO applique un filtre temporel qui retarde le signal de 33 à 67 ms (mesuré sur clips
   réels, cf. tools/lab/smoothing_check.py) : il fausse retards et saccades, on ne l'utilise pas.
2. Vignette de chaque œil prise dans l'image PLEINE résolution, puis mesure sous-pixel
   (`eyefit`) : centre de l'iris par le limbe, reflets cornéens candidats.
3. Ouverture des paupières, pose de la tête, luminance du visage (pour la synchronisation).

Les temps sont les horodatages de présentation réels des images (PTS, lus par ffprobe),
jamais « numéro d'image ÷ cadence ».
"""
from __future__ import annotations

import json
import math
import multiprocessing
import queue
import subprocess
from collections import deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np

from .eyefit import find_glints, fit_limbus

EXTRACT_VERSION = 3
MP_LONG_SIDE = 960  # MediaPipe réduit de toute façon le visage à 256 px : inutile de lui donner plus
MAX_FRAMES = 12_000  # 3 min 20 à 60 images/s : au-delà, ce n'est pas un test Valk
MAX_GLINTS = 4

# Repères MediaPipe (478 points). Œil 0 = à gauche dans l'image, œil 1 = à droite.
EYES = (
    dict(iris=468, corners=(33, 133), lids=(159, 145)),
    dict(iris=473, corners=(362, 263), lids=(386, 374)),
)
FACE_L, FACE_R, FOREHEAD, CHIN = 234, 454, 10, 152


@dataclass
class Extraction:
    """Mesures brutes par image (tableaux numpy de longueur n)."""

    t: np.ndarray  # s, horodatage de présentation
    ok: np.ndarray  # visage détecté
    lb: np.ndarray  # (n, 2, 3) limbe : x, y, r en px pleine résolution
    lb_rms: np.ndarray  # (n, 2) résidu de l'ajustement (px)
    gl: np.ndarray  # (n, 2, MAX_GLINTS, 4) reflets candidats : x, y, force, aire
    mp: np.ndarray  # (n, 2, 3) iris MediaPipe : x, y, diamètre
    mid: np.ndarray  # (n, 2, 2) milieu des coins de l'œil
    aperture: np.ndarray  # (n, 2) ouverture des paupières / diamètre de l'iris
    head: np.ndarray  # (n, 3) lacet, tangage, roulis (degrés)
    face: np.ndarray  # (n, 3) centre x, centre y, largeur du visage (px)
    luma_face: np.ndarray  # (n,) luminance moyenne du visage
    luma_all: np.ndarray  # (n,) luminance moyenne de l'image
    width: int = 0
    height: int = 0
    fps: float = 0.0
    meta: dict = field(default_factory=dict)

    def save(self, path: str) -> None:
        np.savez_compressed(
            path, t=self.t, ok=self.ok, lb=self.lb, lb_rms=self.lb_rms, gl=self.gl, mp=self.mp, mid=self.mid,
            aperture=self.aperture, head=self.head, face=self.face, luma_face=self.luma_face,
            luma_all=self.luma_all, width=self.width, height=self.height, fps=self.fps,
            meta=json.dumps(self.meta),
        )

    @staticmethod
    def load(path: str) -> "Extraction":
        d = np.load(path, allow_pickle=False)
        return Extraction(
            t=d["t"], ok=d["ok"], lb=d["lb"], lb_rms=d["lb_rms"], gl=d["gl"], mp=d["mp"], mid=d["mid"],
            aperture=d["aperture"], head=d["head"], face=d["face"], luma_face=d["luma_face"],
            luma_all=d["luma_all"], width=int(d["width"]), height=int(d["height"]), fps=float(d["fps"]),
            meta=json.loads(str(d["meta"])),
        )


def probe_pts(clip: str) -> list[float]:
    """Horodatages de présentation (s) de chaque image vidéo, via ffprobe. [] si indisponible."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "frame=best_effort_timestamp_time", "-of", "csv=p=0", clip],
            capture_output=True, text=True, timeout=120, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pts = []
    for line in out.splitlines():
        s = line.strip().rstrip(",")
        try:
            pts.append(float(s))
        except ValueError:
            continue
    return pts


def _head_angles(mat: np.ndarray) -> tuple[float, float, float]:
    R = mat[:3, :3]
    n = np.linalg.norm(R[:, 0])
    if n < 1e-9:
        return (math.nan, math.nan, math.nan)
    R = R / n
    yaw = math.degrees(math.atan2(R[0, 2], R[2, 2]))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, -R[1, 2]))))
    roll = math.degrees(math.atan2(R[1, 0], R[1, 1]))
    return yaw, pitch, roll


def _make_landmarker(model_path: str):
    import mediapipe as mp  # import tardif : le reste du paquet s'utilise sans MediaPipe
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    opts = vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=model_path),
        num_faces=1,
        running_mode=vision.RunningMode.IMAGE,
        output_facial_transformation_matrixes=True,
    )
    return mp, vision.FaceLandmarker.create_from_options(opts)


def _measure_frame(mp, lmk, i: int, fr: np.ndarray):
    """Repères MediaPipe + vignettes d'une image. Renvoie (ligne de mesures, liste de vignettes)."""
    H, W = fr.shape[:2]
    gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    scale = MP_LONG_SIDE / max(W, H)
    small = cv2.resize(fr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else fr
    res = lmk.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(small, cv2.COLOR_BGR2RGB)))
    row = dict(ok=False, luma_all=float(gray.mean()))
    crops = []
    if not (res.face_landmarks and len(res.face_landmarks[0]) >= 478):
        return row, crops
    p = res.face_landmarks[0]
    X = np.array([q.x for q in p], np.float64) * W
    Y = np.array([q.y for q in p], np.float64) * H
    row["ok"] = True
    fw = math.hypot(X[FACE_R] - X[FACE_L], Y[FACE_R] - Y[FACE_L])
    row["face"] = ((X[FACE_L] + X[FACE_R]) / 2, (Y[FOREHEAD] + Y[CHIN]) / 2, fw)
    # luminance du visage : rectangle central (joues, nez), éclairé par l'écran
    fh = abs(Y[CHIN] - Y[FOREHEAD])
    x0, x1 = int(max(0, X[FACE_L] + 0.15 * fw)), int(min(W, X[FACE_R] - 0.15 * fw))
    y0, y1 = int(max(0, min(Y[FOREHEAD], Y[CHIN]) + 0.25 * fh)), int(min(H, max(Y[FOREHEAD], Y[CHIN]) - 0.2 * fh))
    row["luma_face"] = float(gray[y0:y1, x0:x1].mean()) if (x1 > x0 + 4 and y1 > y0 + 4) else math.nan
    mats = res.facial_transformation_matrixes
    row["head"] = _head_angles(np.array(mats[0])) if mats else (math.nan,) * 3
    row["eyes"] = []
    for e, spec in enumerate(EYES):
        c = spec["iris"]
        a, b = spec["corners"]
        up, lo = spec["lids"]
        dia = math.hypot(X[c + 1] - X[c + 3], Y[c + 1] - Y[c + 3])
        row["eyes"].append(dict(
            mp=(X[c], Y[c], dia),
            mid=((X[a] + X[b]) / 2, (Y[a] + Y[b]) / 2),
            aperture=math.hypot(X[up] - X[lo], Y[up] - Y[lo]) / max(dia, 1e-6),
        ))
        r0 = dia / 2
        hw, hh = int(round(2.4 * r0)), int(round(1.6 * r0))
        ox = max(0, min(W - 2 * hw - 1, int(round(X[c])) - hw))
        oy = max(0, min(H - 2 * hh - 1, int(round(Y[c])) - hh))
        if r0 >= 4 and W > 2 * hw + 1 and H > 2 * hh + 1:
            crop = gray[oy : oy + 2 * hh + 1, ox : ox + 2 * hw + 1].copy()
            crops.append((i, e, crop, ox, oy, X[c] - ox, Y[c] - oy, r0))
    return row, crops


def rotate_frame(fr: np.ndarray, rotation: int) -> np.ndarray:
    codes = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
    return cv2.rotate(fr, codes[rotation]) if rotation in codes else fr


def find_rotation(clip: str, model_path: str, samples: int = 6) -> int:
    """Rotation (0, 90, 180 ou 270°) à appliquer pour que le visage soit droit.

    iOS oriente la vidéo d'après l'interface ; si le téléphone a été basculé au mauvais moment, le
    visage arrive couché. On essaie quelques images dans chaque sens avant de conclure « pas de visage ».
    """
    mp, lmk = _make_landmarker(model_path)
    cap = cv2.VideoCapture(clip)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    frames = []
    for i in range(min(n, 30 * samples)):
        ok = cap.grab()
        if not ok:
            break
        if i % 30 == 15:
            ok, fr = cap.retrieve()
            if ok:
                k = 640 / max(fr.shape[:2])
                frames.append(cv2.resize(fr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else fr)
    cap.release()
    best = (0, 0)
    try:
        for rot in (0, 90, 270, 180):
            hits = 0
            for fr in frames:
                rgb = cv2.cvtColor(rotate_frame(fr, rot), cv2.COLOR_BGR2RGB)
                res = lmk.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)))
                if res.face_landmarks:
                    p = res.face_landmarks[0]
                    h, w = rgb.shape[:2]
                    dx, dy = (p[263].x - p[33].x) * w, (p[263].y - p[33].y) * h
                    hits += dx > 0 and abs(dy) < dx  # yeux à l'horizontale, dans le bon ordre
            if hits > best[0]:
                best = (hits, rot)
            if rot == 0 and hits >= max(1, len(frames) // 2):
                break
    finally:
        lmk.close()
    return best[1]


def _detect_all(clip: str, model_path: str, max_frames: int, workers: int, progress, rotation: int):
    """Décode le clip et mesure chaque image, `workers` images à la fois (MediaPipe libère le GIL)."""
    cap = cv2.VideoCapture(clip)
    if not cap.isOpened():
        raise RuntimeError(f"clip illisible : {clip}")
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    workers = max(1, workers)
    marks: queue.Queue = queue.Queue()
    pool_lmk = [_make_landmarker(model_path) for _ in range(workers)]
    for item in pool_lmk:
        marks.put(item)

    def job(i, fr):
        mp, lmk = marks.get()
        try:
            return _measure_frame(mp, lmk, i, fr)
        finally:
            marks.put((mp, lmk))

    rows, crops, t_cv = [], [], []
    W = H = 0
    try:
        with ThreadPoolExecutor(workers) as pool:
            pending: deque = deque()
            i = 0
            while i < max_frames:
                ok, fr = cap.read()
                if not ok:
                    break
                t_cv.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0)
                fr = rotate_frame(fr, rotation)
                H, W = fr.shape[:2]
                pending.append(pool.submit(job, i, fr))
                i += 1
                while len(pending) > 2 * workers:  # borne la mémoire
                    row, cr = pending.popleft().result()
                    rows.append(row)
                    crops.extend(cr)
                if progress and total and i % 60 == 0:
                    progress(0.8 * i / total)
            while pending:
                row, cr = pending.popleft().result()
                rows.append(row)
                crops.extend(cr)
    finally:
        cap.release()
        for _mp, lmk in pool_lmk:
            lmk.close()
    return rows, crops, t_cv, W, H, fps


def _fit_part(jobs: list) -> list:
    """Limbe à rayon imposé et reflets, pour une série de vignettes."""
    out = []
    for k, e, crop, ox, oy, cx, cy, r0, rm, off in jobs:
        fit = None
        if rm is not None:
            x0, y0 = cx + off[0], cy + off[1]
            fit = fit_limbus(crop, x0, y0, rm, fixed_r=rm, prior_y=y0)
        gx, gy, gr = (fit["cx"], fit["cy"], fit["r"]) if fit else (cx, cy, r0)
        glints = [(x + ox, y + oy, st, a) for x, y, st, a in find_glints(crop, gx, gy, gr, MAX_GLINTS)]
        out.append((k, e, (fit["cx"] + ox, fit["cy"] + oy, fit["r"]) if fit else None, fit["rms"] if fit else math.nan, glints))
    return out


def extract(clip: str, model_path: str, max_frames: int = MAX_FRAMES, workers: int = 1, progress=None) -> Extraction:
    """Extrait les mesures brutes d'un clip. Deux passes de limbe : rayon libre puis rayon imposé.

    `progress` : fonction appelée avec l'avancement (0 à 1)."""
    cv2.setNumThreads(1)  # le parallélisme se fait par image, pas dans chaque opération
    rotation = find_rotation(clip, model_path)
    rows, crops, t_cv, W, H, fps = _detect_all(clip, model_path, max_frames, workers, progress, rotation)
    n = len(rows)
    if n == 0:
        raise RuntimeError("aucune image décodée")

    pts = probe_pts(clip)
    t = np.array(pts if len(pts) == n else t_cv, np.float64)

    ex = Extraction(
        t=t,
        ok=np.array([r["ok"] for r in rows]),
        lb=np.full((n, 2, 3), np.nan),
        lb_rms=np.full((n, 2), np.nan),
        gl=np.full((n, 2, MAX_GLINTS, 4), np.nan),
        mp=np.full((n, 2, 3), np.nan),
        mid=np.full((n, 2, 2), np.nan),
        aperture=np.full((n, 2), np.nan),
        head=np.full((n, 3), np.nan),
        face=np.full((n, 3), np.nan),
        luma_face=np.full(n, np.nan),
        luma_all=np.array([r["luma_all"] for r in rows]),
        width=W,
        height=H,
        fps=fps,
    )
    for k, r in enumerate(rows):
        if not r["ok"]:
            continue
        ex.head[k] = r["head"]
        ex.face[k] = r["face"]
        ex.luma_face[k] = r["luma_face"]
        for e, eye in enumerate(r["eyes"]):
            ex.mp[k, e] = eye["mp"]
            ex.mid[k, e] = eye["mid"]
            ex.aperture[k, e] = eye["aperture"]

    # Passe 1 : limbe à rayon libre -> rayon médian par œil (constante anatomique du clip) et
    # décalage médian entre le repère MediaPipe et le vrai centre (biais systématique du modèle).
    # Un échantillon d'images suffit pour ces deux constantes.
    first = {}
    every = max(1, len(rows) // 400)
    for (k, e, crop, ox, oy, cx, cy, r0) in crops:
        first[(k, e)] = fit_limbus(crop, cx, cy, r0) if k % every == 0 else None
    r_med, off = [], []
    for e in (0, 1):
        good = [(first[(k, ee)], cx, cy) for (k, ee, _c, _x, _y, cx, cy, _r) in crops if ee == e and first[(k, ee)]]
        if len(good) >= 5:
            rms = np.array([f["rms"] / f["r"] for f, _, _ in good])
            best = [g for g, q in zip(good, rms) if q <= np.median(rms)]  # la meilleure moitié des images
            r_med.append(float(np.median([f["r"] for f, _, _ in best])))
            off.append((float(np.median([f["cx"] - x for f, x, _ in best])), float(np.median([f["cy"] - y for f, _, y in best]))))
        else:
            r_med.append(None)
            off.append((0.0, 0.0))
    if progress:
        progress(0.85)
    # Passe 2 : rayon imposé, départ = repère MediaPipe corrigé de son biais ; puis reflets.
    # Calcul pur Python/numpy : réparti sur des processus (les fils se gêneraient mutuellement).
    jobs = [(k, e, crop, ox, oy, cx, cy, r0, r_med[e], off[e]) for (k, e, crop, ox, oy, cx, cy, r0) in crops]
    if workers > 1 and len(jobs) > 600:
        size = 200
        parts = [jobs[i : i + size] for i in range(0, len(jobs), size)]
        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
            fitted = []
            for i, part in enumerate(pool.map(_fit_part, parts)):
                fitted.extend(part)
                if progress:
                    progress(0.85 + 0.13 * (i + 1) / len(parts))
    else:
        fitted = _fit_part(jobs)
    for k, e, lb, rms, glints in fitted:
        if lb is not None:
            ex.lb[k, e] = lb
            ex.lb_rms[k, e] = rms
        for j, g in enumerate(glints):
            ex.gl[k, e, j] = g

    try:
        import mediapipe

        mpv = mediapipe.__version__
    except Exception:  # pragma: no cover
        mpv = "?"
    dt = np.diff(t) if n > 1 else np.array([0.0])
    ex.meta = dict(
        extractVersion=EXTRACT_VERSION,
        mediapipe=mpv,
        frames=n,
        rotation=rotation,
        facePct=round(100.0 * float(ex.ok.mean()), 2),
        ptsSource="ffprobe" if len(pts) == n else "opencv",
        frameIntervalMs=dict(
            median=round(float(np.median(dt)) * 1000, 3),
            min=round(float(dt.min()) * 1000, 3),
            max=round(float(dt.max()) * 1000, 3),
        ),
        irisRadiusPx=[r_med[0], r_med[1]],
    )
    return ex
