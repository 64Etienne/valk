#!/usr/bin/env bash
# Installe l'environnement Python de l'analyse (idempotent). Prérequis : uv et ffmpeg.
set -euo pipefail
cd "$(dirname "$0")"
MODEL_URL="https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
MODEL_SHA256="64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"

command -v ffmpeg >/dev/null || { echo "ffmpeg est requis" >&2; exit 1; }
[ -d .venv ] || uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt

mkdir -p models
if [ ! -f models/face_landmarker.task ]; then
  curl -fsSL -o models/face_landmarker.task.tmp "$MODEL_URL"
  mv models/face_landmarker.task.tmp models/face_landmarker.task
fi
echo "$MODEL_SHA256  models/face_landmarker.task" | sha256sum -c - || { echo "modèle inattendu" >&2; exit 1; }
.venv/bin/python -m pytest -q tests
