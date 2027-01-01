"""API Vinted : jeton personnel, compte, transactions et bordereau d'envoi.

Vinted n'expose pas d'API publique officielle ; son site web utilise une API JSON interne
sous `/api/v2` et une API d'expédition sur `api.vinted.fr` (`escrow-order-fulfilment`).
Ce module s'en sert uniquement pour le compte connecté :

- `GET /api/v2/users/current` → profil (normalisé) ;
- `GET /api/v2/transactions/<id>` et `GET /api/v2/shipments/<id>/label_options` → vente,
  expédition et options de bordereau (lecture) ;
- `POST https://api.vinted.fr/escrow-order-fulfilment/app/v1/escrow_orders/<transaction>/shipment/order`
  → action « Obtenir le bordereau d'envoi » (bordereau généré puis envoyé par e-mail) ;
  `GET /api/v2/shipments/<id>/label_url` lit ensuite l'URL du bordereau, quand elle est prête ;
- messagerie `api.<domaine>/messaging/main` (lecture) pour repérer les commandes à expédier.

Aucune recherche d'articles, aucun catalogue, aucun scrap ni bot. Le jeton est la valeur du
cookie `access_token_web` (un JWT), récupérable dans le navigateur (outils de développement
→ Application → Cookies).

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

# API d'expédition « escrow-order-fulfilment » (actions vendeur : commander le bordereau,
# marquer envoyé…). Elle vit sur api.vinted.fr, hors du préfixe /api/v2 du site web ;
# surchargeable via VINTED_ESCROW_API_BASE pour les tests.
ESCROW_API_BASE = (os.environ.get("VINTED_ESCROW_API_BASE") or "https://api.vinted.fr").rstrip("/")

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


def _http_post(url, headers, timeout, payload):
    """POST JSON avec une empreinte Chrome (TLS + en-têtes) via curl_cffi."""
    if curl_requests is None:
        raise VintedApiError("Le module curl_cffi est absent : réinstalle l'application.",
                             kind="network")
    return curl_requests.post(url, impersonate="chrome", timeout=timeout, headers=headers,
                              json=payload)


def _api_json_request(method, url, token=None, timeout=15, payload=None):
    """Requête JSON authentifiée (Bearer, empreinte Chrome) avec toutes les protections.

    Retourne le JSON décodé ({} pour un POST accepté dont Vinted renvoie un corps vide) ;
    lève `VintedApiError`. Une requête à la fois, espacée des précédentes, bloquée pendant
    une pause anti-blocage. Aucun retry sur 429/403.
    """
    tok = (token if token is not None else token_get()).strip()
    if not tok:
        raise VintedApiError("Aucun jeton Vinted enregistré.", kind="missing")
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
            if method == "POST":
                resp = _http_post(url, headers, timeout, payload)
            else:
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
            if not text.strip() and method == "POST":
                # Plusieurs actions Vinted (dont la commande du bordereau) répondent
                # « 200 OK » avec un corps vide : c'est un succès.
                _mark_success()
                return {}
            try:
                data = json.loads(text)
            except ValueError:
                raise VintedApiError("Réponse Vinted illisible.", kind="unexpected")
            _mark_success()
            return data
        message, kind, cooldown = _classify_http_error(code, resp_headers, text)
        if cooldown > 0:
            _start_cooldown(cooldown)
        raise VintedApiError(_redact(message, tok), kind=kind)


def _api_json_get(url, token=None, timeout=15):
    """GET JSON authentifié (Bearer, empreinte Chrome) avec toutes les protections."""
    return _api_json_request("GET", url, token, timeout)


def _api_json_post(url, payload, token=None, timeout=15):
    """POST JSON authentifié (Bearer, empreinte Chrome) avec toutes les protections."""
    return _api_json_request("POST", url, token, timeout, payload)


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
    data = _api_json_get(url, tok, timeout)
    user = normalize_user(data)
    cache_save(user, tok)
    return user


# ---------- bordereaux d'envoi (action « Obtenir le bordereau d'envoi ») ----------
DEFAULT_LABEL_RETRY = 12 * 3600


def _messaging_base():
    """Base de la messagerie Vinted (api.vinted.fr/messaging/main), surchargeable."""
    override = os.environ.get("VINTED_MESSAGING_BASE")
    if override:
        return override.rstrip("/")
    domain = API_BASE.split("//", 1)[-1].split("/", 1)[0]
    if domain.startswith("www."):
        domain = domain[4:]
    return f"https://api.{domain}/messaging/main"


def _label_requests_file():
    return _token_file().with_name("label_requests.json")


def _load_label_requests():
    try:
        data = json.loads(_label_requests_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"requests": {}}
    if not isinstance(data, dict) or not isinstance(data.get("requests"), dict):
        return {"requests": {}}
    return data


def _save_label_requests(state):
    try:
        _label_requests_file().write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _find_key(obj, key):
    """Première valeur non vide de la clé `key` dans un JSON imbriqué (dict/list)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and v not in (None, ""):
                return v
            found = _find_key(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_key(item, key)
            if found is not None:
                return found
    return None


def fetch_transaction(transaction_id, token=None, timeout=15):
    """Lit une transaction vendeur : état, expédition, suivi. Lève `VintedApiError`."""
    tok = (token if token is not None else token_get()).strip()
    tid = str(transaction_id or "").strip()
    if not tid.isdigit():
        raise VintedApiError("Numéro de transaction Vinted invalide.", kind="invalid")
    data = _api_json_get(f"{API_BASE}/transactions/{tid}", tok, timeout)
    tr = data.get("transaction") if isinstance(data, dict) else None
    if not isinstance(tr, dict):
        raise VintedApiError("Transaction Vinted introuvable.", kind="not_found")
    sh = tr.get("shipment") if isinstance(tr.get("shipment"), dict) else {}
    return {
        "id": tid,
        "status": tr.get("status"),
        "status_title": tr.get("status_title") or "",
        "user_side": tr.get("user_side") or "",
        "title": tr.get("title") or tr.get("item_title") or "",
        "shipment_id": str(sh.get("id") or ""),
        "shipment_status": sh.get("status"),
        "shipment_status_title": sh.get("status_title") or "",
        "tracking": str(sh.get("tracking_code") or sh.get("tracking_number") or ""),
        "label_type": sh.get("label_type") or sh.get("label_format") or "",
    }


def fetch_label_options(shipment_id, token=None, timeout=15):
    """Options du bordereau pour une expédition (types, dépôts, téléphone…).

    `GET /api/v2/shipments/<id>/label_options` → dictionnaire `label_options` :
    `drop_offs` (types `point`/`home`, options `parcel_shop`/`locker`… avec leurs
    `label_types`), `sender`, `receiver`, `carrier`, `shipping_order_id`…
    Lève `VintedApiError` en cas d'échec.
    """
    tok = (token if token is not None else token_get()).strip()
    sid = str(shipment_id or "").strip()
    if not sid.isdigit():
        raise VintedApiError("Numéro d'expédition Vinted invalide.", kind="invalid")
    data = _api_json_get(f"{API_BASE}/shipments/{sid}/label_options", tok, timeout)
    options = data.get("label_options") if isinstance(data, dict) else None
    if not isinstance(options, dict):
        raise VintedApiError("Options de bordereau Vinted illisibles.", kind="unexpected")
    return options


def _label_order_payload(options, label_type=None):
    """Corps du POST « commander le bordereau », calqué sur la modale du site Vinted.

    Relevé dans le frontend Vinted : la requête est un **POST**
    `escrow-order-fulfilment/app/v1/escrow_orders/<transaction>/shipment/order` avec
    `{pick_up_date, drop_off_type, reusable_package_selected, label_type}`. Le site envoie
    `drop_off_type: null` quand un seul mode de dépôt est proposé (cas Mondial Relay),
    `"point"` quand plusieurs modes existent et que le point relais est choisi ; il omet
    `pick_up_date` et `reusable_package_selected` quand ils ne s'appliquent pas.
    `GET .../label_url` ne sert qu'à lire l'URL d'un bordereau déjà généré.

    L'appli ne sait récupérer qu'un bordereau **imprimable** (PDF envoyé par e-mail). Si le
    transporteur n'en propose pas, ou si un choix (date de collecte, mode d'envoi) est
    nécessaire, on lève une erreur claire sans rien commander.
    """
    drop_offs = [d for d in (options.get("drop_offs") or []) if isinstance(d, dict)]
    if not drop_offs:
        raise VintedApiError("Aucune option d'envoi proposée par Vinted pour cette expédition.",
                             kind="no_label")
    if len(drop_offs) == 1:
        chosen = drop_offs[0]
        drop_off_type = None
    else:
        chosen = next((d for d in drop_offs if d.get("type") == "point"), None)
        if chosen is None:
            raise VintedApiError(
                "Ce transporteur propose plusieurs modes d'envoi : choisis-en un sur Vinted.",
                kind="needs_choice")
        drop_off_type = "point"
    option_list = [o for o in (chosen.get("options") or []) if isinstance(o, dict)]
    label_types = sorted({str(t) for o in option_list for t in (o.get("label_types") or []) if t})
    wanted = str(label_type or "printable").strip().lower()
    if wanted not in label_types:
        if label_type is not None:
            raise VintedApiError(
                f"Type de bordereau « {label_type} » indisponible pour ce transporteur.",
                kind="no_label")
        raise VintedApiError(
            "Ce transporteur ne propose pas de bordereau imprimable (types proposés : "
            + ", ".join(label_types) + "). Ouvre Vinted pour le générer.",
            kind="no_label")
    if any(o.get("requires_pickup_date") or o.get("requires_pickup_time") for o in option_list):
        raise VintedApiError(
            "Ce mode d'envoi demande de choisir une date de collecte : ouvre Vinted pour "
            "obtenir le bordereau.", kind="needs_choice")
    payload = {"drop_off_type": drop_off_type, "label_type": wanted}
    if any(o.get("free_reusable_packaging_available") for o in option_list):
        # Le site demande alors « mon emballage » ou « emballage réutilisable » : on prend
        # l'emballage personnel par défaut, sans changer le comportement du transporteur.
        payload["reusable_package_selected"] = False
    return payload


def request_shipping_label(transaction_id, token=None, timeout=15, label_type=None):
    """Équivalent du bouton « Obtenir le bordereau d'envoi » de Vinted.

    Vinted **génère** le bordereau via un POST sur l'API escrow
    (`.../shipment/order`), puis l'envoie par e-mail et le met à disposition dans
    `GET .../label_url` (l'ancien code appelait ce seul GET, en lecture, ce qui ne
    déclenchait rien). C'est le flux e-mail existant qui récupère ensuite le PDF.
    Renvoie {transaction_id, shipment_id, label_url, tracking, status,
    shipment_status_title}. `label_url` peut rester vide si Vinted n'a pas encore fini
    de préparer le bordereau : l'e-mail arrive malgré tout.
    """
    tok = (token if token is not None else token_get()).strip()
    tr = fetch_transaction(transaction_id, tok, timeout)
    tid = tr["id"]
    sid = tr.get("shipment_id") or ""
    if not sid.isdigit():
        raise VintedApiError("Aucune expédition associée à cette transaction.", kind="no_label")
    options = fetch_label_options(sid, tok, timeout)
    payload = _label_order_payload(options, label_type)
    _api_json_post(
        f"{ESCROW_API_BASE}/escrow-order-fulfilment/app/v1/escrow_orders/{tid}/shipment/order",
        payload, tok, timeout)
    # Lire l'URL du bordereau (le POST ne renvoie qu'un 200 vide) ; quelques essais, la
    # génération pouvant prendre quelques secondes. Une lecture ratée ne remet pas en
    # cause la commande acceptée.
    label_url = ""
    for attempt in range(3):
        try:
            data = _api_json_get(f"{API_BASE}/shipments/{sid}/label_url", tok, timeout)
        except VintedApiError:
            break
        label_url = (data.get("label_url") if isinstance(data, dict) else None) or ""
        if label_url:
            break
        if attempt < 2:
            time.sleep(2)
    status = tr.get("shipment_status")
    status_title = tr.get("shipment_status_title") or ""
    tracking = tr.get("tracking") or ""
    try:
        after = fetch_transaction(tid, tok, timeout)
        status = after.get("shipment_status")
        status_title = after.get("shipment_status_title") or ""
        tracking = after.get("tracking") or tracking
    except VintedApiError:
        pass
    return {"transaction_id": tid, "shipment_id": sid, "label_url": label_url or None,
            "tracking": tracking, "status": status, "shipment_status_title": status_title}


def find_orders_to_ship(token=None, timeout=15, limit=10):
    """N° de transaction des commandes vendeur « à expédier » (messagerie Vinted)."""
    tok = (token if token is not None else token_get()).strip()
    base = _messaging_base()
    data = _api_json_get(f"{base}/inbox?filter=orders_todo", tok, timeout)
    conversations = data.get("conversations") if isinstance(data, dict) else None
    order_ids = []
    for conv in (conversations or [])[:max(0, int(limit))]:
        if not isinstance(conv, dict) or not conv.get("id"):
            continue
        if conv.get("conversation_type") not in (None, "order"):
            continue
        detail = _api_json_get(f"{base}/conversations/{conv['id']}", tok, timeout)
        oid = _find_key(detail, "order_id")
        if oid and str(oid) not in order_ids:
            order_ids.append(str(oid))
    return order_ids


def request_pending_labels(token=None, timeout=15, limit=5, retry_after=None):
    """Demande le bordereau des commandes à expédier, sans doublon.

    Vinted envoie ensuite chaque bordereau par e-mail. Une transaction déjà demandée n'est
    pas redemandée avant `retry_after` (12 h par défaut). Renvoie un résumé :
    {"ok", "requested", "skipped", "failed", "orders", "message"}.
    """
    tok = (token if token is not None else token_get()).strip()
    if not tok:
        return {"ok": False, "requested": 0, "skipped": 0, "failed": 0, "orders": [],
                "message": "Aucun jeton Vinted enregistré."}
    if retry_after is None:
        retry_after = DEFAULT_LABEL_RETRY
    state = _load_label_requests()
    requests = state.get("requests") or {}
    now = time.time()
    try:
        order_ids = find_orders_to_ship(tok, timeout, limit=limit + 5)
    except VintedApiError as exc:
        return {"ok": False, "requested": 0, "skipped": 0, "failed": 0, "orders": [],
                "message": str(exc), "kind": exc.kind}
    requested = skipped = failed = 0
    orders = []
    for tid in order_ids:
        if requested + failed >= limit:
            break
        prev = requests.get(tid)
        if isinstance(prev, dict):
            try:
                if now - float(prev.get("at") or 0) < retry_after:
                    skipped += 1
                    continue
            except (TypeError, ValueError):
                pass
        try:
            res = request_shipping_label(tid, tok, timeout)
        except VintedApiError as exc:
            failed += 1
            orders.append({"transaction_id": tid, "error": str(exc), "kind": exc.kind})
            if exc.kind in ("missing", "auth", "blocked", "cooldown"):
                break
            continue
        requested += 1
        requests[tid] = {"at": time.time(), "shipment_id": res["shipment_id"],
                         "label_url": res.get("label_url"), "tracking": res.get("tracking") or ""}
        orders.append(res)
    if len(requests) > 300:
        recent = sorted(requests.items(), key=lambda kv: float((kv[1] or {}).get("at") or 0),
                        reverse=True)[:300]
        requests = dict(recent)
    state["requests"] = requests
    _save_label_requests(state)
    parts = []
    if requested:
        parts.append(f"{requested} bordereau(x) demandé(s) à Vinted (ils arrivent par e-mail)")
    if skipped:
        parts.append(f"{skipped} déjà demandé(s)")
    if failed:
        parts.append(f"{failed} échec(s)")
    return {"ok": requested > 0 or skipped > 0, "requested": requested, "skipped": skipped,
            "failed": failed, "orders": orders,
            "message": " · ".join(parts) or "Aucune commande à expédier."}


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
