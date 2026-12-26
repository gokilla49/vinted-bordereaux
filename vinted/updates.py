"""Recherche de mise à jour : dernière release GitHub du dépôt (privé).

Le dépôt étant privé, l'API GitHub n'est lisible qu'avec un jeton : celui de la variable
d'environnement GH_TOKEN / GITHUB_TOKEN, sinon celui de GitHub CLI (`gh auth token`).
Sans jeton ou sans réseau, la fonction ne fait rien et ne lève jamais.
"""
import json
import os
import re
import shutil
import subprocess
import urllib.request

REPO = "gokilla49/vinted-bordereaux"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE = f"https://github.com/{REPO}/releases/latest"


def parse_version(text):
    """« v3.3 » ou « 3.3.1 » → (3, 3) / (3, 3, 1). Renvoie () si illisible."""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", str(text or ""))
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer(latest, current):
    """Vrai si la version `latest` est strictement plus récente que `current`."""
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    a += (0,) * (n - len(a))
    b += (0,) * (n - len(b))
    return a > b


def _token():
    """Jeton GitHub : variable d'environnement, sinon celui de GitHub CLI (jamais journalisé)."""
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        tok = (os.environ.get(key) or "").strip()
        if tok:
            return tok
    gh = shutil.which("gh")
    if not gh and os.name == "nt":
        for cand in (r"C:\Program Files\GitHub CLI\gh.exe",
                     os.path.expandvars(r"%LOCALAPPDATA%\Programs\GitHub CLI\gh.exe")):
            if os.path.exists(cand):
                gh = cand
                break
    if not gh:
        return ""
    try:
        kwargs = dict(capture_output=True, text=True, timeout=4, encoding="utf-8", errors="ignore")
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run([gh, "auth", "token"], **kwargs)
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def latest_release(timeout=6, token=None):
    """Dernière release publiée : {tag, version, url, name, published_at} ou None (jamais d'exception)."""
    tok = token if token is not None else _token()
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "BordereauxVentes"}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        req = urllib.request.Request(API_URL, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    return {"tag": tag, "version": tag.lstrip("vV"), "url": data.get("html_url") or RELEASE_PAGE,
            "name": data.get("name") or tag, "published_at": data.get("published_at")}


def check_for_update(current=None, timeout=6):
    """Renvoie la release si elle est plus récente que `current` (sinon None)."""
    if current is None:
        from vinted import APP_VERSION as current
    rel = latest_release(timeout=timeout)
    if rel and is_newer(rel["tag"], current):
        return rel
    return None
