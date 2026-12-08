"""Suivi de colis : transporteurs, appels aux services publics de suivi, états.

Répond à une seule question : « le colis est-il parti ? ». Aucune clé d'API n'est utilisée :
Colissimo et Chronopost passent par le flux public de laposte.fr, Vinted Go par celui de
vintedgo.com. Mondial Relay n'expose rien de public : lien direct + marquage manuel.

Extrait de app.py (Phase 0) : code déplacé tel quel.
"""
import json
import re
import ssl
import urllib.request
from datetime import datetime, timedelta
from vinted.parsing import norm_key



# ---------- suivi de colis ----------
# Vinted n'envoie aucun mail « colis déposé ». Deux sources suffisent à classer un bordereau
# en « envoyé » sans intervention : le marquage manuel (bouton) et le suivi du transporteur.
# Les n° de suivi de boutiques Vinted France sont de forme connue (Colissimo, Chronopost,
# Mondial Relay, Vinted Go) : on déduit le transporteur du numéro, puis on interroge son
# service public de suivi. Mondial Relay n'expose aucun service public sans compte : pour lui,
# on garde un lien direct et le marquage manuel.
CARRIERS = {
    "colissimo": {"label": "Colissimo / La Poste",
                  "url": "https://www.laposte.fr/outils/suivre-vos-envois?code={n}"},
    "chronopost": {"label": "Chronopost",
                   "url": "https://www.chronopost.fr/tracking-no-cms/suivi-page?listeNumeros={n}&langue=fr"},
    "mondial_relay": {"label": "Mondial Relay",
                      "url": "https://www.mondialrelay.fr/suivi-de-colis?numeroExpedition={n}"},
    "vinted_go": {"label": "Vinted Go",
                  "url": "https://www.vintedgo.com/fr/tracking?trackingNumber={n}"},
    "gls": {"label": "GLS", "url": "https://gls-group.eu/FR/fr/suivi-de-colis?match={n}"},
    "dpd": {"label": "DPD", "url": "https://www.dpd.fr/trace/{n}"},
    "ups": {"label": "UPS", "url": "https://www.ups.com/track?loc=fr_FR&tracknum={n}"},
    "relais_colis": {"label": "Relais Colis", "url": "https://www.relaiscolis.com/suivi?numExpedition={n}"},
    "colis_prive": {"label": "Colis Privé",
                    "url": "https://www.colisprive.fr/moncolis/pages/detailColis.aspx?numColis={n}"},
    "inconnu": {"label": "Transporteur inconnu", "url": ""},
}

# Formes reconnues, de la plus sûre à la plus floue (calibrées sur les bordereaux réels) :
#   Vinted Go    1789990388033737 (16 chiffres commençant par 17/18)
#   Chronopost   XW574972599TS, ZU000088475JF (2 lettres + 9 chiffres + TS/JF/JB)
#   Colissimo    8B00157729977, 8E00019876153 (chiffre + lettre + 11 chiffres)
#   Mondial Relay 74713732 (8 chiffres)
CARRIER_PATTERNS = (
    ("ups", r"^1Z[0-9A-Z]{16}$"),
    ("vinted_go", r"^1[78]\d{14}$"),
    ("chronopost", r"^(?:XW|XU|XR|XT|XY|PZ)\d{9}[A-Z]{2}$"),
    ("chronopost", r"^[A-Z]{2}\d{9}(?:TS|JF|JB)$"),
    ("colissimo", r"^\d[A-Z]\d{11}$"),
    ("colissimo", r"^(?!(?:XW|XU|XR|XT|XY|PZ))[A-Z]{2}\d{9}FR$"),
    ("mondial_relay", r"^\d{8}$"),
    ("dpd", r"^\d{14}$"),
    ("gls", r"^\d{11,12}$"),
)

TRACKING_CREATED = "etiquette"
TRACKING_SHIPPED = "pris_en_charge"
TRACKING_TRANSIT = "en_transit"
TRACKING_DELIVERY = "en_livraison"
TRACKING_PICKUP = "en_point"
TRACKING_DELIVERED = "livre"
TRACKING_UNVERIFIABLE = "non_verifiable"
TRACKING_UNKNOWN = "inconnu"
TRACKING_ERROR = "erreur"

# états qui prouvent que le colis est parti : la commande passe en « envoyé »
TRACKING_SHIPPED_STATES = {TRACKING_SHIPPED, TRACKING_TRANSIT, TRACKING_DELIVERY,
                           TRACKING_PICKUP, TRACKING_DELIVERED}
TRACKING_STATE_LABELS = {
    TRACKING_CREATED: "étiquette créée",
    TRACKING_SHIPPED: "pris en charge",
    TRACKING_TRANSIT: "en transit",
    TRACKING_DELIVERY: "en cours de livraison",
    TRACKING_PICKUP: "en point de retrait",
    TRACKING_DELIVERED: "livré",
    TRACKING_UNVERIFIABLE: "suivi non vérifiable",
    TRACKING_UNKNOWN: "suivi introuvable",
    TRACKING_ERROR: "suivi indisponible",
}

TRACKING_TIMEOUT = 8
LAPOSTE_API = "https://www.laposte.fr/ssu/sun/back/suivi-unifie/{n}?lang=fr"
VINTEDGO_API = "https://carrier.vintedgo.com/public/v3/tracking_events/{n}"
TRACKING_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")


def norm_tracking(value) -> str:
    """N° de suivi normalisé : majuscules, sans espaces ni tirets."""
    return re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()


def carrier_detect(tracking) -> str:
    """Transporteur déduit du seul numéro de suivi (jamais None : 'inconnu' à défaut)."""
    num = norm_tracking(tracking)
    if not num:
        return "inconnu"
    for code, pattern in CARRIER_PATTERNS:
        if re.match(pattern, num):
            return code
    return "inconnu"


def label_carrier(lab) -> str:
    """Transporteur effectif : celui choisi à la main s'il y en a un, sinon la détection."""
    chosen = str(lab.get("carrier") or "").strip()
    if chosen in CARRIERS:
        return chosen
    return carrier_detect(lab.get("tracking"))


def tracking_url(carrier, tracking) -> str:
    num = norm_tracking(tracking)
    tpl = CARRIERS.get(carrier, {}).get("url") or ""
    return tpl.format(n=urllib.parse.quote(num)) if tpl and num else ""


def tracking_shipped(state) -> bool:
    """Vrai si l'état du suivi prouve que le colis est parti."""
    return bool(state) and state.get("state") in TRACKING_SHIPPED_STATES


def _tracking_get(url, timeout=TRACKING_TIMEOUT):
    """GET minimal pour les services de suivi publics.

    laposte.fr présente une chaîne de certificats que Python refuse (OpenSSL) alors que les
    navigateurs l'acceptent : on retente sans vérification pour ces pages publiques
    (aucune donnée personnelle, aucun identifiant transmis).
    """
    req = urllib.request.Request(url, headers={
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": url.split("?", 1)[0],
        "User-Agent": TRACKING_UA,
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.URLError as e:
        if "certificate" not in str(e).lower():
            raise
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return json.loads(r.read().decode("utf-8", "replace"))


def _state_from_fr(text) -> str:
    """Traduit un libellé de suivi français en état normalisé."""
    t = norm_key(text)
    if "livraison effectuee" in t or re.search(r"\blivre\b", t) or "remis au destinataire" in t:
        return TRACKING_DELIVERED
    if "point de retrait" in t or "disponible" in t or "mis a disposition" in t:
        return TRACKING_PICKUP
    if "en cours de livraison" in t:
        return TRACKING_DELIVERY
    if "en traitement" in t or re.search(r"\btri\b", t) or "transit" in t or "achemin" in t:
        return TRACKING_TRANSIT
    if "pris en charge" in t or "depose" in t:
        return TRACKING_SHIPPED
    if "prepar" in t or "bientot" in t or "etiquette" in t:
        return TRACKING_CREATED
    return TRACKING_UNKNOWN


def _result(state, label, date, provider, product="", events=None, final=False):
    return {"state": state, "label": label or "", "date": date, "provider": provider,
            "product": product, "events": events or [], "final": bool(final)}


def laposte_tracking(tracking):
    """Suivi La Poste (Colissimo et Chronopost) : flux public sans clé utilisé par laposte.fr."""
    num = norm_tracking(tracking)
    data = _tracking_get(LAPOSTE_API.format(n=urllib.parse.quote(num)))
    if not isinstance(data, list) or not data:
        return _result(TRACKING_UNKNOWN, "", None, "laposte")
    entry = next((x for x in data if isinstance(x, dict)
                  and norm_tracking((x.get("shipment") or {}).get("idShip")) == num), None)
    if not entry:
        entry = data[0] if isinstance(data[0], dict) else None
    if not entry:
        return _result(TRACKING_UNKNOWN, "", None, "laposte")
    ship = entry.get("shipment") or {}
    events = [e for e in (ship.get("event") or []) if isinstance(e, dict)]
    if not events:
        return _result(TRACKING_CREATED, "Étiquette créée", ship.get("entryDate"), "laposte",
                       product=ship.get("product", ""), final=bool(ship.get("isFinal")))
    # les événements arrivent du plus récent au plus ancien
    latest = events[0]
    label = str(latest.get("label") or "").strip()
    state = _state_from_fr(label)
    if state == TRACKING_UNKNOWN and ship.get("isFinal"):
        state = TRACKING_DELIVERED
    return _result(state, label, latest.get("date"), "laposte",
                   product=ship.get("product", ""),
                   events=[{"date": e.get("date"), "label": e.get("label")} for e in events[:8]],
                   final=bool(ship.get("isFinal")))


VINTEDGO_STATES = {
    "created": TRACKING_CREATED,
    "shipped": TRACKING_SHIPPED,
    "in_transit": TRACKING_TRANSIT,
    "ready_for_pickup": TRACKING_PICKUP,
    "delivered": TRACKING_DELIVERED,
}


def vintedgo_tracking(tracking):
    """Suivi Vinted Go : flux public appelé par vintedgo.com/tracking."""
    num = norm_tracking(tracking)
    data = _tracking_get(VINTEDGO_API.format(n=urllib.parse.quote(num)))
    events = [e for e in ((data or {}).get("tracking_events") or []) if isinstance(e, dict)]
    if not events:
        return _result(TRACKING_UNKNOWN, "", None, "vintedgo")
    latest = events[0]  # du plus récent au plus ancien
    state = VINTEDGO_STATES.get(str(latest.get("group") or "").lower(), TRACKING_UNKNOWN)
    return _result(state, str(latest.get("message") or ""), latest.get("timestamp"), "vintedgo",
                   events=[{"date": e.get("timestamp"), "label": e.get("message")} for e in events[:8]],
                   final=state == TRACKING_DELIVERED)


# seuls ces transporteurs ont un flux public exploitable sans compte
TRACKING_PROVIDERS = {
    "colissimo": laposte_tracking,
    "chronopost": laposte_tracking,
    "colis_prive": laposte_tracking,
    "vinted_go": vintedgo_tracking,
}


def tracking_check(lab, now=None):
    """Interroge le transporteur pour un bordereau et mémorise le résultat dans le bordereau."""
    now = now or datetime.now()
    num = norm_tracking(lab.get("tracking"))
    carrier = label_carrier(lab)
    checked_at = now.isoformat(timespec="minutes")
    if not num:
        result = _result(TRACKING_UNVERIFIABLE, "Aucun n° de suivi", None, "")
    elif carrier not in TRACKING_PROVIDERS:
        result = _result(TRACKING_UNVERIFIABLE,
                         f"{CARRIERS[carrier]['label']} : pas de suivi public sans compte", None, "")
    else:
        try:
            result = TRACKING_PROVIDERS[carrier](num)
        except urllib.error.HTTPError as e:
            unknown = e.code in (400, 404)
            result = _result(TRACKING_UNKNOWN if unknown else TRACKING_ERROR,
                             "Numéro inconnu du transporteur" if unknown else str(e)[:160], None, carrier)
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            result = _result(TRACKING_ERROR, str(e)[:160], None, carrier)
    result["carrier"] = carrier
    result["checked_at"] = checked_at
    lab["tracking_state"] = result
    lab["tracking_at"] = checked_at
    return result


def tracking_age_hours(lab, now=None):
    """Heures depuis la dernière vérification du suivi (None si jamais vérifié)."""
    now = now or datetime.now()
    raw = lab.get("tracking_at")
    if not raw:
        return None
    try:
        return (now - datetime.fromisoformat(raw)).total_seconds() / 3600
    except ValueError:
        return None
