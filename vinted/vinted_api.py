"""API Vinted : connexion avec un jeton personnel et lecture des informations du compte.

Vinted n'expose pas d'API publique officielle ; son site web utilise une API JSON interne
sous `/api/v2`. Ce module n'en consomme qu'**un seul** point d'entrée, en lecture seule,
pour récupérer les informations du compte connecté :

- `GET /api/v2/users/current` → `{"user": {...}}`

Aucune recherche d'articles, aucun catalogue, aucune messagerie, aucune écriture : le but
est uniquement de relier l'application à son propre compte Vinted (aucun scrap ni bot de
recherche). Le jeton est la valeur du cookie `access_token_web` (un JWT), récupérable dans
le navigateur (outils de développement → Application → Cookies).

Le jeton est conservé chiffré (DPAPI Windows) dans `data/vinted_api/secret`, comme les mots
de passe des boîtes mail : jamais dans la base SQLite, jamais affiché.
"""
import hashlib
import json
import os
import threading
import time

from vinted import secrets
from vinted.storage import data_dir

# Empreinte TLS + en-têtes d'un vrai navigateur Chrome. Sans elle, Cloudflare (devant Vinted)
# répond une page de challenge 403 « Enable JavaScript and cookies » : un client Python nu
# n'atteint jamais l'API. curl_cffi reproduit la poignée de main du navigateur.
try:
    from curl_cffi import requests as curl_requests
except Exception:  # noqa: BLE001 — dépendance absente : message clair au moment de l'appel
    curl_requests = None

# Domaine Vinted par défaut (France) ; surchargeable via VINTED_API_BASE pour les tests ou
# un autre pays (ex. https://www.vinted.de/api/v2).
API_BASE = (os.environ.get("VINTED_API_BASE") or "https://www.vinted.fr/api/v2").rstrip("/")

# ----- protections anti-blocage (le compte Vinted ne doit jamais être pris pour un robot) -----
# Écart minimal entre deux requêtes (secondes). Surchargeable via VINTED_API_MIN_INTERVAL
# (0 pour les tests). Plus la valeur est grande, moins on ressemble à un robot.
DEFAULT_MIN_INTERVAL = 5.0
# Pause appliquée après une réponse 429 (trop de requêtes) ou un blocage anti-bot (403 HTML).
COOLDOWN_429 = 15 * 60
COOLDOWN_BLOCK = 60 * 60
# Durée de validité du cache local du profil (secondes). Surchargeable via
# VINTED_API_CACHE_TTL. Tant qu'il est valide, aucune requête n'est envoyée à Vinted.
DEFAULT_CACHE_TTL = 24 * 3600
# Une seule requête Vinted à la fois (pas de rafale si l'utilisateur clique plusieurs fois).
_LOCK = threading.Lock()


def _min_interval():
    try:
        return max(0.0, float(os.environ.get("VINTED_API_MIN_INTERVAL", DEFAULT_MIN_INTERVAL)))
    except (TypeError, ValueError):
        return DEFAULT_MIN_INTERVAL


def format_duration(seconds):
    """Durée lisible (« 3 min 20 s », « 1 h 5 min »)."""
    seconds = int(max(0, seconds))
    if seconds >= 3600:
        h, m = seconds // 3600, (seconds % 3600) // 60
        return f"{h} h {m} min" if m else f"{h} h"
    if seconds >= 60:
        m, s = seconds // 60, seconds % 60
        return f"{m} min {s} s" if s else f"{m} min"
    return f"{seconds} s"


class VintedApiError(Exception):
    """Échec d'appel à l'API Vinted, avec un message lisible par l'utilisateur.

    `kind` précise la cause : `missing` (pas de jeton), `auth` (jeton refusé), `blocked`
    (protection anti-bot), `network` (joignable) ou `unexpected` (réponse inattendue).
    """

    def __init__(self, message, kind="unexpected"):
        super().__init__(message)
        self.kind = kind


# ---------- stockage du jeton (chiffré DPAPI) ----------
def _token_file():
    folder = data_dir() / "vinted_api"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "secret"


def token_get():
    """Jeton Vinted en clair (chaîne vide s'il n'y en a pas ou s'il est illisible)."""
    try:
        raw = _token_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return secrets.unprotect(raw)


def token_set(token):
    """Enregistre le jeton (chiffré DPAPI quand possible). Un jeton vide le supprime."""
    token = str(token or "").strip()
    path = _token_file()
    if not token:
        try:
            path.unlink()
        except OSError:
            pass
        cache_clear()
        return
    path.write_text(secrets.protect(token), encoding="utf-8")


def has_token():
    return bool(token_get())


# ---------- cache local du profil (data/vinted_api/cache.json) ----------
# Le profil n'est récupéré à nouveau que s'il n'est pas déjà en cache (ou trop ancien).
# Le fichier ne contient que le profil normalisé et l'empreinte SHA-256 du jeton (jamais le
# jeton lui-même). Il vit dans `data/`, donc conservé aux mises à jour et réinstallations.
def _cache_file():
    return _token_file().with_name("cache.json")


def _cache_ttl():
    try:
        return max(0.0, float(os.environ.get("VINTED_API_CACHE_TTL", DEFAULT_CACHE_TTL)))
    except (TypeError, ValueError):
        return float(DEFAULT_CACHE_TTL)


def _token_fingerprint(token):
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def _read_cache():
    try:
        data = json.loads(_cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def cache_age():
    """Âge du profil en cache (secondes), ou None s'il n'y en a pas."""
    try:
        saved = float(_read_cache().get("saved_at") or 0)
    except (TypeError, ValueError):
        saved = 0.0
    return max(0.0, time.time() - saved) if saved else None


def cache_get(token=None):
    """Profil en cache s'il correspond au jeton et respecte le TTL, sinon None."""
    tok = (token if token is not None else token_get()).strip()
    if not tok:
        return None
    cache = _read_cache()
    if cache.get("fingerprint") != _token_fingerprint(tok):
        return None
    try:
        saved = float(cache.get("saved_at") or 0)
    except (TypeError, ValueError):
        return None
    if saved <= 0 or (time.time() - saved) > _cache_ttl():
        return None
    user = cache.get("user")
    return user if isinstance(user, dict) else None


def cache_save(user, token=None):
    """Enregistre le profil (jamais le jeton : seulement son empreinte SHA-256)."""
    tok = (token if token is not None else token_get()).strip()
    if not tok or not isinstance(user, dict):
        return
    try:
        _cache_file().write_text(json.dumps(
            {"fingerprint": _token_fingerprint(tok), "saved_at": time.time(), "user": user},
            ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def cache_clear():
    try:
        _cache_file().unlink()
    except OSError:
        pass


# ---------- état anti-blocage : dernière requête + heure de reprise ----------
# Fichier `data/vinted_api/state.json` : uniquement des horodatages, jamais le jeton.
def _state_file():
    return _token_file().with_name("state.json")


def _load_state():
    try:
        state = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _save_state(state):
    try:
        _state_file().write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def cooldown_remaining(now=None):
    """Secondes restantes de pause anti-blocage (0 si la voie est libre)."""
    try:
        until = float(_load_state().get("blocked_until") or 0)
    except (TypeError, ValueError):
        until = 0.0
    now = time.time() if now is None else now
    return max(0.0, until - now)


def _start_cooldown(seconds):
    state = _load_state()
    state["blocked_until"] = time.time() + max(0.0, float(seconds))
    _save_state(state)


def _mark_success(now=None):
    """Une réussite efface une pause expirée ; la trace de la dernière requête reste."""
    now = time.time() if now is None else now
    state = _load_state()
    try:
        until = float(state.get("blocked_until") or 0)
    except (TypeError, ValueError):
        until = 0.0
    if until <= now:
        state.pop("blocked_until", None)
    state["last_success_at"] = now
    _save_state(state)


def _before_request():
    """Respecte l'écart minimal entre requêtes puis note l'heure du départ."""
    interval = _min_interval()
    if interval > 0:
        try:
            last = float(_load_state().get("last_request_at") or 0)
        except (TypeError, ValueError):
            last = 0.0
        wait = interval - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
    state = _load_state()
    state["last_request_at"] = time.time()
    _save_state(state)


def _redact(text, token):
    """Retire le jeton d'un message d'erreur (jamais de fuite dans le journal)."""
    text = str(text)
    if token:
        text = text.replace(token, "***")
    return text


def _retry_after(headers, default):
    try:
        value = headers.get("Retry-After") if headers else None
    except Exception:
        value = None
    if value:
        try:
            return max(1.0, min(float(value), 7 * 86400))
        except (TypeError, ValueError):
            pass
    return float(default)


def _classify_http_error(code, headers, text):
    """(message, kind, pause_en_secondes) pour une réponse HTTP Vinted non 200.

    Un 403 avec une page HTML ressemble à une protection anti-bot : on applique une pause.
    Un 403 avec un corps JSON est une réponse d'API ordinaire (jeton refusé) : pas de pause.
    """
    code = int(code or 0)
    text = text or ""
    ctype = ""
    try:
        ctype = (headers.get("Content-Type") or headers.get("content-type") or "").lower()
    except Exception:
        ctype = ""
    lowered = text.lower()
    looks_json = "json" in ctype or text.lstrip().startswith("{")
    if code == 429:
        return ("Vinted limite les requêtes : réessaie dans quelques minutes.",
                "blocked", _retry_after(headers, COOLDOWN_429))
    if code == 403:
        if looks_json and "datadome" not in lowered and "captcha" not in lowered:
            return ("Jeton Vinted refusé ou action non autorisée.", "auth", 0)
        return ("Vinted a bloqué la requête (protection anti-bot) : réessaie plus tard.",
                "blocked", _retry_after(headers, COOLDOWN_BLOCK))
    if code == 401:
        return ("Jeton Vinted refusé (expiré ou invalide).", "auth", 0)
    return (f"Vinted a répondu une erreur ({code}).", "unexpected", 0)


# ---------- appel API ----------
def _http_get(url, headers, timeout):
    """GET avec une empreinte Chrome (TLS + en-têtes) via curl_cffi.

    C'est elle qui franchit le challenge Cloudflare de Vinted ; un urllib nu reçoit une page
    HTML 403. Lève `VintedApiError` si la dépendance manque.
    """
    if curl_requests is None:
        raise VintedApiError("Le module curl_cffi est absent : réinstalle l'application.",
                             kind="network")
    return curl_requests.get(url, impersonate="chrome", timeout=timeout, headers=headers)


def fetch_current_user(token=None, base=None, timeout=15, force=False, use_cache=True):
    """Récupère les informations du compte connecté. Lève `VintedApiError` en cas d'échec.

    Renvoie d'abord le profil en cache s'il existe pour ce jeton et n'a pas dépassé le TTL
    (aucune requête dans ce cas). Sinon une seule requête, munie du jeton en en-tête
    `Authorization: Bearer` (le cookie `access_token_web`, lui, déclenche le challenge
    Cloudflare), espacée des précédentes et bloquée pendant une pause anti-blocage.
    `force=True` ignore le cache ; `use_cache=False` le désactive pour cet appel.
    Aucune recherche d'article, aucun retry automatique sur 429/403.
    """
    tok = (token if token is not None else token_get()).strip()
    if not tok:
        raise VintedApiError("Aucun jeton Vinted enregistré.", kind="missing")
    if use_cache and not force:
        cached = cache_get(tok)
        if cached is not None:
            return cached
    url = (base or API_BASE).rstrip("/") + "/users/current"
    headers = {"Accept": "application/json", "Accept-Language": "fr-FR,fr;q=0.9",
               "Authorization": f"Bearer {tok}"}
    with _LOCK:
        remaining = cooldown_remaining()
        if remaining > 0:
            raise VintedApiError(
                "Vinted a temporairement limité les requêtes : réessaie dans "
                f"{format_duration(remaining)}.", kind="cooldown")
        _before_request()
        try:
            resp = _http_get(url, headers, timeout)
        except VintedApiError:
            raise
        except Exception as exc:  # noqa: BLE001 — on traduit tout en message lisible
            raise VintedApiError(_redact(f"Impossible de joindre Vinted ({exc}).", tok),
                                 kind="network")
        code = int(getattr(resp, "status_code", 0) or 0)
        resp_headers = getattr(resp, "headers", None) or {}
        text = getattr(resp, "text", "") or ""
        if code == 200:
            try:
                data = json.loads(text)
            except ValueError:
                raise VintedApiError("Réponse Vinted illisible.", kind="unexpected")
            user = normalize_user(data)
            cache_save(user, tok)
            _mark_success()
            return user
        message, kind, cooldown = _classify_http_error(code, resp_headers, text)
        if cooldown > 0:
            _start_cooldown(cooldown)
        raise VintedApiError(_redact(message, tok), kind=kind)


# ---------- normalisation ----------
def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _photo_url(photo):
    """URL de la photo principale d'un objet `photo` Vinted (dict) ou d'une chaîne."""
    if isinstance(photo, str) and photo:
        return photo
    if isinstance(photo, dict):
        for key in ("full_size_url", "highres_url", "url"):
            if photo.get(key):
                return str(photo[key])
        thumbs = photo.get("thumbnails")
        if isinstance(thumbs, list):
            for thumb in thumbs:
                if isinstance(thumb, dict) and thumb.get("url"):
                    return str(thumb["url"])
    return ""


def _country(user):
    c = user.get("country")
    if isinstance(c, dict):
        return c.get("title") or c.get("iso_code") or ""
    if isinstance(c, str) and c:
        return c
    return str(user.get("country_title") or "")


def _verified(user):
    v = user.get("verified")
    if isinstance(v, dict):
        return any(bool(x) for x in v.values())
    if isinstance(v, bool):
        return v
    flags = ("phone_verified", "email_verified", "is_phone_verified", "is_email_verified",
             "phone_verification", "email_verification")
    return any(bool(user.get(k)) for k in flags)


def normalize_user(data):
    """Réduit la réponse de `/api/v2/users/current` à un dictionnaire stable et lisible.

    Accepte soit `{"user": {...}}` (forme du web) soit le profil directement. Toute clé
    absente est remplacée par une valeur neutre : la fonction ne lève jamais.
    """
    if not isinstance(data, dict):
        return {}
    user = data.get("user")
    if not isinstance(user, dict):
        user = data if isinstance(data.get("id"), (int, str)) else {}

    def pick(*keys, default=""):
        for k in keys:
            if user.get(k) not in (None, ""):
                return user[k]
        return default

    reputation = user.get("feedback_reputation")
    rating = None
    if isinstance(reputation, (int, float)):
        rating = round(float(reputation) * 5.0, 2)

    return {
        "id": _as_int(user.get("id")),
        "login": str(pick("login", "username") or ""),
        "name": str(pick("name", "business_name") or ""),
        "country": _country(user),
        "city": str(pick("city", "city_title") or ""),
        "rating": rating,
        "feedback_count": _as_int(pick("feedback_count") or 0),
        "positive_feedback_count": _as_int(pick("positive_feedback_count") or 0),
        "followers": _as_int(pick("followers_count", "followers") or 0),
        "following": _as_int(pick("following_count", "following") or 0),
        "items": _as_int(pick("items_count") or 0),
        "avatar_url": _photo_url(user.get("photo")),
        "verified": _verified(user),
        "professional": bool(user.get("is_professional") or user.get("business")),
        "joined": str(user.get("created_at") or ""),
    }


def account_summary(user):
    """Résumé lisible du compte (pour l'affichage), à partir d'un dict `normalize_user`."""
    if not isinstance(user, dict) or not user.get("login"):
        return None
    parts = []
    rating = user.get("rating")
    if rating is not None:
        rating_str = f"{float(rating):.2f}".rstrip("0").rstrip(".").replace(".", ",")
        parts.append(f"note {rating_str}/5")
    if user.get("feedback_count"):
        parts.append(f"{user['feedback_count']} avis")
    if user.get("followers"):
        parts.append(f"{user['followers']} abonnés")
    if user.get("items"):
        parts.append(f"{user['items']} articles")
    location = " · ".join(x for x in (user.get("city"), user.get("country")) if x)
    badges = []
    if user.get("verified"):
        badges.append("compte vérifié")
    if user.get("professional"):
        badges.append("professionnel")
    return {
        "title": user.get("name") or user["login"],
        "login": user["login"],
        "details": ", ".join(parts) if parts else "",
        "location": location,
        "badges": ", ".join(badges) if badges else "",
    }
