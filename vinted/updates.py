"""Mise à jour depuis la dernière release GitHub du dépôt (privé).

Le dépôt étant privé, l'API GitHub n'est lisible qu'avec un jeton : celui de la variable
d'environnement GH_TOKEN / GITHUB_TOKEN, sinon celui de GitHub CLI (`gh auth token`).
Sans jeton ou sans réseau, la fonction ne fait rien et ne lève jamais.

La mise à jour elle-même télécharge l'installeur joint à la release (asset
`BordereauxVentes-Setup-<version>.exe`), vérifie son empreinte SHA-256 quand GitHub la fournit,
puis le lance en mode silencieux (`/SILENT`) : l'installeur remplace le programme et relance
l'application (voir `packaging/installer.iss`, entrée [Run] `skipifnotsilent`).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request

REPO = "gokilla49/vinted-bordereaux"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE = f"https://github.com/{REPO}/releases/latest"

# Paramètres Inno Setup : silencieux (fenêtre de progression seulement), ferme l'application
# encore ouverte, ne redémarre pas Windows et ne pose aucune question.
INSTALLER_ARGS = ("/SILENT", "/CLOSEAPPLICATIONS", "/NORESTART", "/SUPPRESSMSGBOXES", "/SP-")


class UpdateError(Exception):
    """Échec de mise à jour avec un message lisible par l'utilisateur."""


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
    """Dernière release publiée : {tag, version, url, name, published_at, assets} ou None.

    Ne lève jamais. `assets` reprend les fichiers joints (nom, URL API, taille, empreinte).
    """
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
    assets = []
    for asset in data.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        if not name:
            continue
        assets.append({"name": name,
                       "url": asset.get("url") or asset.get("browser_download_url") or "",
                       "browser_url": asset.get("browser_download_url") or "",
                       "size": asset.get("size") or 0,
                       "digest": asset.get("digest") or ""})
    return {"tag": tag, "version": tag.lstrip("vV"), "url": data.get("html_url") or RELEASE_PAGE,
            "name": data.get("name") or tag, "published_at": data.get("published_at"),
            "assets": assets}


def check_for_update(current=None, timeout=6):
    """Renvoie la release si elle est plus récente que `current` (sinon None)."""
    if current is None:
        from vinted import APP_VERSION as current
    rel = latest_release(timeout=timeout)
    if rel and is_newer(rel["tag"], current):
        return rel
    return None


def installer_asset(rel):
    """Installeur Windows joint à la release (dict asset) ou None."""
    assets = [a for a in (rel or {}).get("assets") or []
              if isinstance(a, dict) and str(a.get("name") or "").lower().endswith(".exe")]
    version = str((rel or {}).get("version") or "").strip()
    wanted = f"bordereauxventes-setup-{version}.exe"
    for asset in assets:
        if str(asset.get("name") or "").lower() == wanted:
            return asset
    for asset in assets:
        if "setup" in str(asset.get("name") or "").lower():
            return asset
    return None


def download_dir():
    """Dossier où sont téléchargés les installeurs (hors du dossier de données)."""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "BordereauxVentes", "updates")


class _RedirectHandler(urllib.request.HTTPRedirectHandler):
    """Retire l'en-tête Authorization quand la redirection change d'hôte.

    GitHub renvoie les assets vers un stockage signé (objects.githubusercontent.com) qui refuse
    deux mécanismes d'authentification à la fois : le jeton ne doit pas y être renvoyé.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old_host = urllib.parse.urlsplit(req.full_url).netloc.lower()
            new_host = urllib.parse.urlsplit(newurl).netloc.lower()
            if old_host != new_host:
                for attr in ("headers", "unredirected_hdrs"):
                    values = getattr(new, attr, None)
                    if not values:
                        continue
                    for key in [k for k in values if str(k).lower() == "authorization"]:
                        del values[key]
        return new


def download_update(rel, dest_dir=None, progress=None, token=None, timeout=30):
    """Télécharge l'installeur de la release `rel` et renvoie son chemin.

    `progress(done, total)` est appelé au fil de l'eau (`total` = 0 si inconnu).
    Lève `UpdateError` (message lisible) en cas d'échec ; le fichier partiel est supprimé.
    """
    asset = installer_asset(rel)
    if not asset:
        raise UpdateError("Aucun installeur n'est joint à cette release.")
    name = os.path.basename(str(asset.get("name") or ""))
    if not name.lower().endswith(".exe"):
        raise UpdateError("Le fichier joint à la release n'est pas un installeur.")
    url = str(asset.get("url") or asset.get("browser_url") or "")
    if not url:
        raise UpdateError("L'installeur de la release n'a pas d'adresse de téléchargement.")
    directory = str(dest_dir or download_dir())
    target = os.path.join(directory, name)
    partial = target + ".part"
    tok = token if token is not None else _token()
    headers = {"Accept": "application/octet-stream", "User-Agent": "BordereauxVentes"}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    digest = str(asset.get("digest") or "").strip()
    expected_size = 0
    try:
        expected_size = int(asset.get("size") or 0)
    except (TypeError, ValueError):
        expected_size = 0
    try:
        os.makedirs(directory, exist_ok=True)
        req = urllib.request.Request(url, headers=headers)
        opener = urllib.request.build_opener(_RedirectHandler())
        sha = hashlib.sha256()
        done = 0
        with opener.open(req, timeout=timeout) as resp, open(partial, "wb") as out:
            total = expected_size
            try:
                header_total = int(resp.headers.get("Content-Length") or 0)
                if header_total > 0:
                    total = header_total
            except (AttributeError, TypeError, ValueError):
                total = expected_size
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if (total > 0 and done != total) or (expected_size > 0 and done != expected_size):
            raise UpdateError("Téléchargement incomplet (taille différente de celle annoncée).")
        if digest.lower().startswith("sha256:"):
            expected = digest.split(":", 1)[1].strip().lower()
            if sha.hexdigest().lower() != expected:
                raise UpdateError("Le fichier téléchargé est corrompu (empreinte SHA-256 différente).")
        os.replace(partial, target)
    except UpdateError:
        _remove_quiet(partial)
        raise
    except Exception as exc:
        _remove_quiet(partial)
        raise UpdateError(f"Téléchargement impossible : {exc}") from exc
    return target


def _remove_quiet(path):
    try:
        os.remove(path)
    except OSError:
        pass


def launch_installer(path, args=None):
    """Lance l'installeur en arrière-plan (silencieux par défaut). Renvoie (ok, message)."""
    path = str(path or "")
    if not path or not os.path.isfile(path):
        return False, "L'installeur téléchargé est introuvable."
    command = [path, *(INSTALLER_ARGS if args is None else args)]
    kwargs = dict(stdin=subprocess.DEVNULL, close_fds=True)
    try:
        if os.name == "nt":
            kwargs["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0)
                                       | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(command, **kwargs)
    except OSError as exc:
        return False, f"Lancement de l'installeur impossible : {exc}"
    return True, f"Installation lancée (pid {proc.pid})."
