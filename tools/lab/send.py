#!/usr/bin/env python3
"""Envoie des captures au serveur comme le fait l'app (multipart), puis suit l'analyse jusqu'au bout.

usage : send.py <url> <clé> <état:sober|test|fatigue> <dossier de capture> [...]
"""
import json
import subprocess
import sys
import time
import urllib.request

url, key, state, dirs = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
ids = []
for d in dirs:
    t0 = time.time()
    side = json.load(open(f"{d}/sidecar.json"))
    out = subprocess.run(
        ["curl", "-sS", "-X", "POST", f"{url}/api/captures", "-H", f"x-valk-debug-key: {key}",
         "-F", f"clip=@{d}/clip.mov;type=video/quicktime", "-F", f"sidecar=<{d}/sidecar.json",
         "--form-string", f"sessionId={side['sessionId']}", "--form-string", 'context={"state":"%s","localHour":10}' % state],
        capture_output=True, text=True, check=True).stdout
    r = json.loads(out)
    assert r.get("ok"), out
    ids.append(r["captureId"])
    print(f"envoyé en {time.time()-t0:.1f} s : {r['captureId']}", flush=True)
for i in ids:
    while True:
        q = urllib.request.Request(f"{url}/api/captures/{i}?detail=1", headers={"x-valk-debug-key": key})
        v = json.load(urllib.request.urlopen(q))
        if v["job"]["status"] in ("done", "failed"):
            break
        time.sleep(3)
    rep = v.get("report") or {}
    print(json.dumps(dict(id=i, job=v["job"]["status"], erreur=v["job"].get("error"), qualite=(v["quality"] or {}).get("status"),
                          raisons=[x["message"] for x in (v["quality"] or {}).get("issues", [])], mesures=rep.get("features"),
                          bruit=rep.get("noiseDeg"), synchro=rep.get("sync", {}).get("uncertaintyMs"), secondes=rep.get("elapsedS"),
                          niveau=(v["deviation"] or {}).get("level"), profil=(v["deviation"] or {}).get("profile"),
                          p=(v["deviation"] or {}).get("p"), reference=v["baseline"]["n"]), ensure_ascii=False), flush=True)
