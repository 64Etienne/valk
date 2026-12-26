# Valk

Mesure des mouvements des yeux avec un iPhone, comparés à **ta propre** référence sobre. Le téléphone
affiche un point à suivre et filme ; le serveur mesure le regard image par image et dit si le suivi
s'écarte de ton état normal. Ce n'est pas un éthylotest : aucune alcoolémie n'est estimée.

| Dossier | Rôle |
| --- | --- |
| `apps/mobile` | App iPhone (Expo SDK 58, s'ouvre dans Expo Go) |
| `apps/web` | Serveur : réception, file d'analyse, page de suivi `/debug` |
| `packages/shared` | Protocole du test et format de la fiche, communs au téléphone et au serveur |
| `tools/vision/valk` | Analyse (Python) : œil, synchronisation, métriques, statistiques, simulateur |
| `tools/lab` | Essais : faux téléphone à vérité connue, Monte Carlo, épreuves sur clips réels |

## Installer et lancer

```bash
npm install
tools/vision/setup.sh                 # Python, modèle de visage, tests de la mesure
npm run build -w @valk/web
VALK_DEBUG_KEY=… VALK_PUBLIC_URL=https://… npm run start -w @valk/web
```

`VALK_PUBLIC_URL` doit être en https : la page `/debug?key=…` affiche alors le QR code à scanner dans
l'app. L'adresse et la clé restent dans le trousseau du téléphone ; elles ne s'écrivent jamais dans le dépôt.

Autres réglages : `VALK_DB_PATH`, `VALK_MEDIA_DIR` (défaut `data/`), `VALK_VISION_DIR`, `VALK_PYTHON`.

## Publier l'app

```bash
EXPO_TOKEN=… npm run publier -w @valk/mobile -- "message"
```

## Tester

```bash
npm test                              # serveur et paquet partagé
cd tools/vision && .venv/bin/python -m pytest -q tests
cd tools/lab && ../vision/.venv/bin/python mc_recover.py 40 0.05   # biais et dispersion, à 0,5 g/L simulé
```
