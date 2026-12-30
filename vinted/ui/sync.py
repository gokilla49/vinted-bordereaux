"""Synchronisation des boîtes mail, sans serveur HTTP.

Reprend exactement la logique de `/api/sync` : lecture seule IMAP, un curseur `seen_uids` par
compte, ingestion par boîte, puis un rafraîchissement unique du suivi des colis.
Appelé depuis un fil de travail (QThread) pour ne pas figer la fenêtre.
"""
import email
import imaplib
from datetime import datetime, timedelta
from email import policy
from email.utils import parsedate_to_datetime

from vinted import accounts, tracking, vinted_api
from vinted.mailbox import auth_problem, imap_connect, imap_hint, mailbox_arg
from vinted.sales import ingest
from vinted.storage import db_load, db_save


def _search_uids(data):
    """UIDs d'une réponse UID SEARCH.

    Certains serveurs (iCloud) renvoient ``[None]`` quand aucun mail ne correspond :
    on traite cela comme une liste vide au lieu de planter sur ``None.split()``.
    """
    raw = data[0] if data else b""
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).split()
    if isinstance(raw, str):
        return raw.encode("ascii", "ignore").split()
    return []


# Sujets qui signalent un mail Vinted à importer (bordereau, vente, finalisation).
# « shipping label » : Vinted envoie désormais le bordereau avec ce sujet (anglais).
SEARCH_SUBJECTS = ("Bordereau", "shipping label", "vendu", "transaction")


def search_criteria():
    """Critère IMAP « mails Vinted à importer », volontairement sans SINCE.

    iCloud renvoie zéro résultat dès qu'un SUBJECT est combiné à un SINCE ; la fenêtre
    temporelle est donc appliquée côté client (date du mail) et non côté serveur.
    """
    keys = [f'SUBJECT "{s}"' for s in SEARCH_SUBJECTS]
    expr = keys[0]
    for k in keys[1:]:
        expr = f"(OR {expr} {k})"
    return f'(FROM "vinted" {expr})'


def _mail_datetime(msg):
    """Date du mail en datetime local naïf (ou None si elle est illisible)."""
    try:
        return parsedate_to_datetime(str(msg.get("Date"))).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def sync_all(days=None, with_tracking=True):
    """Synchronise toutes les boîtes actives. Renvoie un résumé lisible + les compteurs."""
    db = db_load()
    accounts.ensure_default_account(db)
    cibles = accounts.active_accounts(db)
    if not cibles:
        return {"ok": False, "message": "Aucune boîte mail : ajoute-en une dans les réglages.",
                "accounts": {}, "labels": 0, "sales": 0, "completed": 0}

    resultats, total_lab, total_sale, total_done = {}, 0, 0, 0
    for acc in cibles:
        aid = acc["id"]
        try:
            cfg = accounts.account_cfg(db, aid)
        except KeyError:
            continue
        if not (cfg["user"] and cfg["password"]):
            resultats[aid] = {"error": "Adresse ou mot de passe manquant."}
            continue
        span = days or cfg["days"]
        since_dt = datetime.now() - timedelta(days=int(span))
        seen = set(acc.get("seen_uids") or [])
        # Fenêtre « Historique » élargie (ou jamais enregistrée) : on relit aussi les mails
        # déjà vus — certains avaient été marqués vus alors qu'ils étaient hors fenêtre.
        prev_days = acc.get("seen_days")
        if prev_days is None or int(span) > int(prev_days):
            seen = set()
        n_lab = n_sale = n_done = 0
        try:
            with imap_connect(cfg) as M:
                M.login(cfg["user"], cfg["password"])
                typ, _ = M.select(mailbox_arg(cfg["folder"]), readonly=True)
                if typ != "OK":
                    resultats[aid] = {"error": f"Dossier « {cfg['folder']} » introuvable."}
                    continue
                typ, data = M.uid("search", None, search_criteria())
                for uid in _search_uids(data):
                    u = uid.decode()
                    if u in seen:
                        continue
                    typ, md = M.uid("fetch", uid, "(BODY.PEEK[])")
                    if typ != "OK" or not md:
                        continue
                    raw_msg = None
                    for item in md:
                        if isinstance(item, tuple) and len(item) >= 2 \
                                and isinstance(item[1], (bytes, bytearray)):
                            raw_msg = bytes(item[1])
                            break
                    if raw_msg is None:
                        continue
                    msg = email.message_from_bytes(raw_msg, policy=policy.default)
                    dt = _mail_datetime(msg)
                    if dt is not None and dt < since_dt:
                        seen.add(u)  # hors fenêtre : marqué vu (relu si la fenêtre s'élargit)
                        continue
                    nl, ns, nc, _ = ingest(msg, db, aid)
                    n_lab, n_sale, n_done = n_lab + nl, n_sale + ns, n_done + nc
                    seen.add(u)
            acc["seen_uids"] = sorted(seen)
            acc["seen_days"] = int(span)
            acc["last_sync"] = datetime.now().isoformat(timespec="minutes")
            acc["last_error"] = None
            resultats[aid] = {"labels": n_lab, "sales": n_sale, "completed": n_done}
            total_lab, total_sale, total_done = (total_lab + n_lab, total_sale + n_sale,
                                                 total_done + n_done)
        except (imaplib.IMAP4.error, OSError, UnicodeError) as e:
            acc["last_error"] = imap_hint(e)
            resultats[aid] = {"error": imap_hint(e), "auth": auth_problem(e)}
        except Exception as e:  # une boîte ne doit jamais faire tomber les autres
            acc["last_error"] = str(e)[:160]
            resultats[aid] = {"error": str(e)[:160]}
        db_save(db)

    # Nouvelle(s) vente(s) détectée(s) par e-mail : demande automatique du bordereau à Vinted
    # (action « Obtenir le bordereau d'envoi »). Vinted envoie ensuite le PDF par e-mail ;
    # la synchro suivante l'importe comme d'habitude.
    vinted_labels = None
    if total_sale > 0:
        try:
            if vinted_api.has_token():
                vinted_labels = vinted_api.request_pending_labels()
        except Exception:
            vinted_labels = None

    suivi = {"checked": 0, "shipped": 0}
    if with_tracking:
        try:
            suivi = tracking.tracking_refresh(db, limit=20)
        except Exception:
            pass
        db_save(db)

    ko = [r["error"] for r in resultats.values() if r.get("error")]
    ok_count = len(resultats) - len(ko)
    message = f"{total_lab} bordereau(x), {total_sale} vente(s), {total_done} finalisation(s)"
    if suivi.get("checked"):
        message += f" · {suivi['checked']} suivi(s) vérifié(s)"
    if vinted_labels and (vinted_labels.get("requested") or vinted_labels.get("failed")):
        message += " · " + str(vinted_labels.get("message") or "")
    if ko:
        message += f" · {ok_count}/{len(resultats)} boîte(s) lue(s) · échec : " + " ; ".join(ko)
    return {"ok": ok_count > 0, "message": message, "accounts": resultats,
            "labels": total_lab, "sales": total_sale, "completed": total_done, "tracking": suivi,
            "vinted_labels": vinted_labels}
