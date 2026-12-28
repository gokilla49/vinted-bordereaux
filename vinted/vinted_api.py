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
import json
import os
import urllib.error
import urllib.request

from vinted import secrets
from vinted.storage import data_dir

# Domaine Vinted par défaut (France) ; surchargeable via VINTED_API_BASE pour les tests ou
# un autre pays (ex. https://www.vinted.de/api/v2).
API_BASE = (os.environ.get("VINTED_API_BASE") or "https://www.vinted.fr/api/v2").rstrip("/")

# En-têtes d'un vrai navigateur : une requête isolée et ponctuelle, jamais de rafale.
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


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
        return
    path.write_text(secrets.protect(token), encoding="utf-8")


def has_token():
    return bool(token_get())


# ---------- appel API ----------
def _http_error(exc):
    """Traduit une HTTPError en VintedApiError lisible."""
    code = getattr(exc, "code", 0)
    if code == 429:
        return VintedApiError("Vinted limite les requêtes : réessaie dans quelques minutes.",
                              kind="blocked")
    if code in (401, 403):
        return VintedApiError("Jeton Vinted refusé (expiré, invalide ou protégé par Vinted).",
                              kind="auth")
    return VintedApiError(f"Vinted a répondu une erreur ({code}).", kind="unexpected")


def fetch_current_user(token=None, base=None, timeout=15):
    """Récupère les informations du compte connecté. Lève `VintedApiError` en cas d'échec.

    Renvoie un dictionnaire normalisé (voir `normalize_user`). N'effectue qu'une seule
    requête ; aucune recherche d'article.
    """
    tok = (token if token is not None else token_get()).strip()
    if not tok:
        raise VintedApiError("Aucun jeton Vinted enregistré.", kind="missing")
    url = (base or API_BASE).rstrip("/") + "/users/current"
    # Deux façons de s'authentifier ; on essaie d'abord le cookie du navigateur, puis
    # l'en-tête Bearer (jeton de l'application mobile). La première qui passe gagne.
    strategies = (
        {"Cookie": f"access_token_web={tok}"},
        {"Authorization": f"Bearer {tok}"},
    )
    for headers in strategies:
        headers = dict(headers)
        headers["User-Agent"] = USER_AGENT
        headers["Accept"] = "application/json"
        headers["Accept-Language"] = "fr-FR,fr;q=0.9"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                continue  # essaie l'autre méthode d'authentification
            raise _http_error(exc)
        except urllib.error.URLError as exc:
            raise VintedApiError(f"Impossible de joindre Vinted ({exc.reason}).",
                                 kind="network")
        except Exception as exc:  # noqa: BLE001 — on traduit tout en message lisible
            raise VintedApiError(f"Connexion à Vinted impossible : {exc}", kind="network")
        return normalize_user(data)
    raise VintedApiError("Jeton Vinted refusé (expiré ou invalide).", kind="auth")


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
