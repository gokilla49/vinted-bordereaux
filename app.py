#!/usr/bin/env python3
"""Vinted bordereaux + ventes : lit les mails Vinted de ta boîte (IMAP, lecture seule) ou des .eml déposés.

- mails « Bordereau d'envoi Vinted »  -> PDF + article, regroupement et fusion
- mails « Ton article s'est vendu ! » -> prix, date, photo ; tu saisis tes coûts, l'appli calcule bénéfices et stats
- mails « La transaction est finalisée » -> confirment la vente (n° de transaction + montant) : seule une vente
  confirmée entre dans le CA ; sans confirmation après 14 jours, la vente est comptée « annulée »
- suivi de colis : le transporteur est déduit du n° de suivi (Colissimo, Chronopost, Mondial Relay, Vinted Go)
  et son service public est interrogé (sans compte ni clé) pour savoir si le colis est parti ; un bordereau
  peut aussi être marqué « envoyé » à la main. Les deux font passer la commande en « envoyés ».
- la boîte mail se configure depuis l'appli (page Réglages) : adresse, mot de passe, serveur, dossier,
  test de connexion ; les réglages s'appliquent immédiatement, sans redémarrer.
- un bouton « Redémarrer l'application » relance le serveur depuis l'interface.

Tout reste en local (127.0.0.1). Aucune connexion à Vinted.
"""
import argparse
import base64
import csv
import email
import hashlib
import html
import imaplib
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
from pypdf import PdfReader, PdfWriter
from werkzeug.serving import make_server

from vinted.parsing import (USER_FIELDS, body_lines, html_to_lines, msg_dt, norm_key,
                            parse_completed, parse_deadline, parse_label, parse_price, parse_sales)
from vinted.storage import (BASE, CONFIRM_DELAY_DAYS, DATA, ENV_DEFAULTS, LOG_FILE,
                            PDFS, SETTINGS_FILE, STATIC, db_load, db_save, env_int as _env_int)
from vinted.tracking import (CARRIERS, TRACKING_DELIVERED, TRACKING_ERROR, TRACKING_STATE_LABELS, TRACKING_UNKNOWN,
                            carrier_detect, label_carrier, norm_tracking, tracking_age_hours, tracking_check, tracking_shipped, tracking_url)
from vinted import accounts
from vinted.mailbox import (auth_problem, imap_configured, imap_connect, imap_folders, imap_hint, mailbox_arg, settings_load, settings_public, settings_save)
from vinted.autotracking import (AUTO_TRACKING, auto_tracking_config_load, auto_tracking_start, auto_tracking_state_load, ensure_tracking_fresh, tracking_changes)
from vinted.sales import (LAB_CATEGORIES, STATUS_CANCELLED, STATUS_CONFIRMED, STATUS_PENDING, ingest, label_categories,
                        label_dt, sale_label_links, sale_statuses)

APP_VERSION = "3.0"
SERVER_PORT = 5173
SERVER = None  # rempli par main() : sert au redémarrage depuis l'interface
STARTED_AT = datetime.now()
_restart_lock = threading.Lock()
_restarting = [False]

app = Flask(__name__, static_folder=str(STATIC))

# Au démarrage : l'ancienne configuration unique (data/settings.json) devient le compte
# « default », et les bordereaux/ventes existants lui sont rattachés. Sans effet ensuite.
try:
    _boot_db = db_load()
    if accounts.ensure_default_account(_boot_db):
        db_save(_boot_db)
except Exception:
    pass






# ---------- routes ----------
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/ventes")
def ventes_page():
    return send_from_directory(app.static_folder, "ventes.html")


@app.get("/api/labels")
def api_labels():
    db = db_load()
    labels = label_categories(db)  # déjà triés : catégorie, puis date limite
    photo_by_group = {s["group"]: s["photo"] for s in db["sales"].values() if s.get("photo")}
    groups = {}
    for l in labels:
        g = groups.setdefault(l["group"], {"key": l["group"], "article": l["article"], "labels": [],
                                           "photo": photo_by_group.get(l["group"])})
        g["labels"].append(l)
        l["photo"] = g["photo"]
    # une entrée par catégorie, même vide : la page affiche toujours les quatre sections
    buckets = {key: {"key": key, "title": title, "hint": hint, "labels": []}
               for key, title, hint in LAB_CATEGORIES}
    for l in labels:
        buckets[l["category"]]["labels"].append(l)
    return jsonify({
        "groups": sorted(groups.values(), key=lambda g: (-len(g["labels"]), g["article"].lower())),
        "categories": list(buckets.values()),
        "counts": {key: len(b["labels"]) for key, b in buckets.items()},
        "now": datetime.now().isoformat(),
        "imap_configured": imap_configured(),
        "carriers": [{"key": k, "label": v["label"]} for k, v in CARRIERS.items()],
        "tracking_states": TRACKING_STATE_LABELS,
    })


@app.get("/api/sales")
def api_sales():
    db = db_load()
    links = sale_label_links(db)
    statuses = sale_statuses(db)
    out = []
    for s in db["sales"].values():
        row = dict(s)
        lab = links.get(s["id"])
        row["label_id"] = lab["id"] if lab else None
        row["ship_hours"] = None
        if lab and s["sold_at"]:
            ldt = label_dt(lab)
            if ldt:
                h = (ldt - datetime.fromisoformat(s["sold_at"])).total_seconds() / 3600
                row["ship_hours"] = round(h, 1) if h >= 0 else None
        st = statuses.get(s["id"]) or {}
        row["status"] = st.get("status", STATUS_PENDING)
        row["completed_at"] = st.get("completed_at")
        row["days_since"] = st.get("days_since")
        out.append(row)
    out.sort(key=lambda r: r["sold_at"] or "", reverse=True)
    return jsonify({"sales": out, "imap_configured": imap_configured(),
                    "confirm_delay_days": CONFIRM_DELAY_DAYS,
                    "completed_count": len(db["completed"]),
                    "now": datetime.now().isoformat(timespec="minutes")})


def num_or_none(v):
    if v is None or v == "":
        return None
    x = float(str(v).replace(",", ".").replace("€", "").strip())
    if x < 0 or x > 100000:
        raise ValueError("hors limites")
    return round(x, 2)


@app.patch("/api/sales/<sid>")
def patch_sale(sid):
    db = db_load()
    s = db["sales"].get(sid)
    if not s:
        abort(404)
    body = request.get_json(silent=True) or {}
    try:
        for k in ("cost_purchase", "cost_shipping", "cost_other"):
            if k in body:
                s[k] = num_or_none(body[k])
        if "listed_at" in body:
            v = body["listed_at"] or None
            if v:
                datetime.strptime(v, "%Y-%m-%d")
            s["listed_at"] = v
        if "note" in body:
            s["note"] = str(body["note"] or "")[:200]
    except ValueError:
        return jsonify({"error": "Valeur invalide"}), 400
    db_save(db)
    return jsonify(s)


@app.delete("/api/sales/<sid>")
def delete_sale(sid):
    db = db_load()
    if db["sales"].pop(sid, None) is not None:
        db_save(db)
    return jsonify({"ok": True})


@app.get("/api/export.csv")
def export_csv():
    db = db_load()
    links = sale_label_links(db)
    statuses = sale_statuses(db)
    labels_fr = {STATUS_CONFIRMED: "Finalisée", STATUS_PENDING: "En attente", STATUS_CANCELLED: "Annulée"}
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Date de vente", "Article", "Prix", "Coût d'achat", "Livraison", "Autres frais",
                "Bénéfice", "Mise en vente", "Bordereau récupéré", "Statut", "Finalisée le", "Note"])
    fmt = lambda x: "" if x is None else f"{x:.2f}".replace(".", ",")
    for s in sorted(db["sales"].values(), key=lambda s: s["sold_at"] or ""):
        costs = sum(s.get(k) or 0 for k in ("cost_purchase", "cost_shipping", "cost_other"))
        st = statuses.get(s["id"]) or {}
        w.writerow([(s["sold_at"] or "")[:16].replace("T", " "), s["article"], fmt(s["price"]),
                    fmt(s["cost_purchase"]), fmt(s["cost_shipping"]), fmt(s["cost_other"]),
                    fmt(s["price"] - costs), s["listed_at"] or "", "oui" if s["id"] in links else "non",
                    labels_fr.get(st.get("status"), ""), (st.get("completed_at") or "")[:16].replace("T", " "),
                    s.get("note") or ""])
    return Response(("﻿" + buf.getvalue()).encode("utf-8"), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=ventes-vinted.csv"})


@app.post("/api/upload")
def api_upload():
    """Dépose manuelle de fichiers .eml (alternative à IMAP)."""
    db = db_load()
    labels = sales = completed = skipped = 0
    for f in request.files.getlist("files"):
        msg = email.message_from_bytes(f.read(), policy=policy.default)
        nl, ns, nc, ok = ingest(msg, db)
        labels, sales, completed = labels + nl, sales + ns, completed + nc
        skipped += 0 if ok else 1
    db_save(db)
    return jsonify({"labels": labels, "sales": sales, "completed": completed, "skipped": skipped})


@app.post("/api/sync")
def api_sync():
    """Synchronise **toutes les boîtes actives** et rafraîchit le suivi une seule fois à la fin.

    Une boîte en erreur (mot de passe expiré, serveur muet) n'empêche pas les autres de
    synchroniser : son message est renvoyé sur sa propre ligne.
    """
    db = db_load()
    accounts.ensure_default_account(db)
    targets = accounts.active_accounts(db)
    if not targets:
        return jsonify({"error": "Aucune boîte mail active : ajoute-en une dans les réglages.",
                        "needs_setup": True}), 400

    results, labels, sales, completed = {}, 0, 0, 0
    for acc in targets:
        aid = acc["id"]
        try:
            cfg = accounts.account_cfg(db, aid)
        except KeyError:
            continue
        if not (cfg["user"] and cfg["password"]):
            results[aid] = {"error": "Adresse ou mot de passe manquant.", "needs_setup": True}
            continue
        try:
            days = max(1, min(3650, int(request.args.get("days", cfg["days"]))))
        except (TypeError, ValueError):
            days = cfg["days"]
        seen = set(acc.get("seen_uids") or [])
        n_lab = n_sale = n_done = 0
        try:
            with imap_connect(cfg) as M:
                M.login(cfg["user"], cfg["password"])
                typ, _ = M.select(mailbox_arg(cfg["folder"]), readonly=True)
                if typ != "OK":
                    results[aid] = {"error": f"Dossier « {cfg['folder']} » introuvable sur ce serveur."}
                    continue
                since = datetime.fromordinal(datetime.now().toordinal() - days).strftime("%d-%b-%Y")
                crit = (f'(FROM "vinted" SINCE {since} (OR SUBJECT "Bordereau" '
                        f'(OR SUBJECT "vendu" SUBJECT "transaction")))')
                typ, data = M.uid("search", None, crit)
                for uid in (data[0] if data else b"").split():
                    u = uid.decode()
                    if u in seen:
                        continue
                    typ, md = M.uid("fetch", uid, "(BODY.PEEK[])")
                    if typ != "OK" or not md or not md[0]:
                        continue
                    msg = email.message_from_bytes(md[0][1], policy=policy.default)
                    nl, ns, nc, _ = ingest(msg, db, aid)
                    n_lab, n_sale, n_done = n_lab + nl, n_sale + ns, n_done + nc
                    seen.add(u)
            acc["seen_uids"] = sorted(seen)
            acc["last_sync"] = datetime.now().isoformat(timespec="minutes")
            acc["last_error"] = None
            results[aid] = {"labels": n_lab, "sales": n_sale, "completed": n_done}
            labels, sales, completed = labels + n_lab, sales + n_sale, completed + n_done
        except (imaplib.IMAP4.error, OSError, UnicodeError) as e:
            hint = imap_hint(e)
            acc["last_error"] = hint
            results[aid] = {"error": hint, "needs_setup": auth_problem(e)}
        except Exception as e:  # une boîte ne doit jamais faire tomber les autres
            acc["last_error"] = str(e)[:160]
            results[aid] = {"error": str(e)[:160]}
        db_save(db)

    # après les boîtes mail, on rafraîchit le suivi une seule fois pour l'ensemble
    tracking = {"checked": 0, "shipped": 0, "errors": []}
    if request.args.get("tracking", "1") != "0":
        try:
            tracking = tracking_refresh(db, limit=20)
        except Exception as e:  # le suivi ne doit jamais faire échouer la synchro des mails
            tracking = {"checked": 0, "shipped": 0, "errors": [{"id": None, "error": str(e)[:160]}]}
    db_save(db)
    ok = any("error" not in r for r in results.values())
    return jsonify({"labels": labels, "sales": sales, "completed": completed,
                    "tracking": tracking, "accounts": results,
                    "all_failed": not ok})


@app.get("/pdf/<lid>")
def get_pdf(lid):
    p = PDFS / f"{re.sub(r'[^0-9A-Za-z_-]', '', lid)}.pdf"
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="application/pdf")


@app.get("/merge")
def merge():
    ids = [i for i in request.args.get("ids", "").split(",") if i]
    db = db_load()
    w = PdfWriter()
    n = 0
    for i in ids:
        l = db["labels"].get(i)
        if not l:
            continue
        for page in PdfReader(PDFS / l["pdf"]).pages:
            w.add_page(page)
        n += 1
    if not n:
        abort(404)
    buf = io.BytesIO()
    w.write(buf)
    buf.seek(0)
    return send_file(buf, mimetype="application/pdf", download_name="bordereaux-fusionnes.pdf")


@app.delete("/api/labels/<lid>")
def delete_label(lid):
    db = db_load()
    l = db["labels"].pop(lid, None)
    if l:
        (PDFS / l["pdf"]).unlink(missing_ok=True)
        db_save(db)
    return jsonify({"ok": True})


# ---------- suivi de colis : marquage manuel et vérification ----------
def label_public(lab, db=None):
    """Vue d'un bordereau pour le navigateur (mêmes champs que /api/labels)."""
    db = db or db_load()
    row = next((r for r in label_categories(db) if r["id"] == lab["id"]), None)
    return row or dict(lab)


@app.post("/api/labels/<lid>/sent")
def mark_label_sent(lid):
    """Marque à la main un bordereau comme envoyé (en attendant ou sans suivi)."""
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    body = request.get_json(silent=True) or {}
    when = str(body.get("sent_at") or "").strip() or datetime.now().isoformat(timespec="minutes")
    try:
        datetime.fromisoformat(when)
    except ValueError:
        return jsonify({"error": "Date d'envoi invalide."}), 400
    lab["manual_sent_at"] = when
    db_save(db)
    return jsonify({"ok": True, "label": label_public(lab, db)})


@app.delete("/api/labels/<lid>/sent")
def unmark_label_sent(lid):
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    lab.pop("manual_sent_at", None)
    db_save(db)
    return jsonify({"ok": True, "label": label_public(lab, db)})


@app.patch("/api/labels/<lid>")
def patch_label(lid):
    """Modifie le n° de suivi ou force le transporteur (bordereau incomplet)."""
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    body = request.get_json(silent=True) or {}
    if "tracking" in body:
        num = norm_tracking(body.get("tracking"))
        if num != norm_tracking(lab.get("tracking")):
            lab["tracking"] = num
            for k in ("tracking_state", "tracking_at"):
                lab.pop(k, None)
    if "carrier" in body:
        carrier = str(body.get("carrier") or "").strip()
        if carrier and carrier not in CARRIERS:
            return jsonify({"error": "Transporteur inconnu."}), 400
        lab["carrier"] = carrier
        for k in ("tracking_state", "tracking_at"):
            lab.pop(k, None)
    db_save(db)
    return jsonify({"ok": True, "label": label_public(lab, db),
                    "carrier_detected": carrier_detect(lab.get("tracking"))})


@app.post("/api/labels/<lid>/tracking")
def check_label_tracking(lid):
    """Interroge le transporteur pour un seul bordereau."""
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    result = tracking_check(lab)
    db_save(db)
    return jsonify({"ok": result.get("state") not in (TRACKING_ERROR, TRACKING_UNKNOWN),
                    "tracking": result, "shipped": tracking_shipped(result),
                    "label": label_public(lab, db)})


@app.post("/api/tracking/check")
def api_tracking_check():
    """Vérifie le suivi de tous les bordereaux utiles (ou d'une sélection)."""
    body = request.get_json(silent=True) or {}
    ids = body.get("ids") or None
    if ids is not None and not isinstance(ids, list):
        return jsonify({"error": "Liste de bordereaux invalide."}), 400
    try:
        limit = max(1, min(200, int(body.get("limit") or 60)))
    except (TypeError, ValueError):
        limit = 60
    db = db_load()
    summary = tracking_refresh(db, ids=ids, limit=limit, min_age_hours=0)
    db_save(db)
    rows = label_categories(db)
    summary["counts"] = {key: sum(1 for r in rows if r["category"] == key) for key, _, _ in LAB_CATEGORIES}
    return jsonify(summary)


# ---------- API réglages / état / redémarrage ----------
@app.get("/api/settings")
def api_settings():
    return jsonify(settings_public())


@app.post("/api/settings")
def api_settings_save():
    body = request.get_json(silent=True)
    if body is None:
        if request.content_length:
            return jsonify({"error": "Requête illisible (JSON invalide)."}), 400
        body = {}
    try:
        cfg = settings_save(body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(settings_public(cfg))


@app.delete("/api/settings")
def api_settings_clear():
    """Oublie la configuration enregistrée dans l'appli (retour aux valeurs de .env, s'il existe)."""
    SETTINGS_FILE.unlink(missing_ok=True)
    return jsonify(settings_public())


@app.post("/api/settings/test")
def api_settings_test():
    """Teste la connexion sans forcément enregistrer (les champs saisis priment)."""
    body = request.get_json(silent=True)
    if body is None:
        if request.content_length:
            return jsonify({"ok": False, "error": "Requête illisible (JSON invalide)."}), 400
        body = {}
    cfg = settings_load()
    for k in ("host", "user", "folder"):
        if str(body.get(k) or "").strip():
            cfg[k] = str(body[k]).strip()
    if str(body.get("password") or ""):
        cfg["password"] = str(body["password"])
    if str(body.get("port") or "").strip():
        try:
            cfg["port"] = max(1, min(65535, int(body["port"])))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Port invalide."}), 400
    if not cfg["user"] or not cfg["password"]:
        return jsonify({"ok": False, "error": "Renseigne ton adresse e-mail et ton mot de passe."}), 400
    try:
        with imap_connect(cfg, timeout=20) as M:
            M.login(cfg["user"], cfg["password"])
            folders = imap_folders(M)
    except (imaplib.IMAP4.error, OSError, UnicodeError) as e:
        return jsonify({"ok": False, "error": imap_hint(e)}), 400
    return jsonify({
        "ok": True,
        "folders": folders,
        "folder": cfg["folder"],
        "folder_exists": cfg["folder"].upper() == "INBOX" or cfg["folder"] in folders,
        "user": cfg["user"],
        "host": cfg["host"],
    })




# ---------- boîtes mail (une ou plusieurs) ----------
@app.get("/api/accounts")
def api_accounts():
    db = db_load()
    if accounts.ensure_default_account(db):
        db_save(db)
    return jsonify({"accounts": [accounts.public_account(a) for a in accounts.list_accounts(db)],
                    "count": len(accounts.list_accounts(db))})


@app.post("/api/accounts")
def api_account_add():
    body = request.get_json(silent=True) or {}
    db = db_load()
    accounts.ensure_default_account(db)
    try:
        acc = accounts.upsert_account(db, body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    db_save(db)
    return jsonify({"ok": True, "account": accounts.public_account(acc)}), 201


@app.patch("/api/accounts/<aid>")
def api_account_update(aid):
    body = request.get_json(silent=True) or {}
    db = db_load()
    if not accounts.get_account(db, aid):
        abort(404)
    try:
        acc = accounts.upsert_account(db, body, account=aid)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    db_save(db)
    return jsonify({"ok": True, "account": accounts.public_account(acc)})


@app.delete("/api/accounts/<aid>")
def api_account_delete(aid):
    db = db_load()
    if not accounts.get_account(db, aid):
        abort(404)
    accounts.remove_account(db, aid)
    db_save(db)
    return jsonify({"ok": True})


@app.post("/api/accounts/<aid>/test")
def api_account_test(aid):
    """Teste la connexion d'une boîte et renvoie ses dossiers (sans rien modifier)."""
    db = db_load()
    body = request.get_json(silent=True) or {}
    if not accounts.get_account(db, aid):
        abort(404)
    cfg = accounts.account_cfg(db, aid)
    for k in ("host", "user", "folder"):
        if body.get(k):
            cfg[k] = str(body[k]).strip()
    if body.get("password"):
        cfg["password"] = str(body["password"])
    if body.get("port"):
        cfg["port"] = int(body["port"])
    if not (cfg["user"] and cfg["password"]):
        return jsonify({"error": "Adresse et mot de passe nécessaires pour tester."}), 400
    try:
        with imap_connect(cfg, timeout=30) as M:
            M.login(cfg["user"], cfg["password"])
            folders = imap_folders(M)
    except (imaplib.IMAP4.error, OSError, UnicodeError) as e:
        return jsonify({"error": imap_hint(e), "auth": auth_problem(e)}), 400
    return jsonify({"ok": True, "folders": folders,
                    "folder": cfg["folder"] if cfg["folder"] in folders else (folders[0] if folders else "INBOX")})


@app.get("/favicon.ico")
def favicon():
    """Icône de l'onglet / de la fenêtre (évite un 404 dans les journaux)."""
    ico = STATIC / "icon.ico"
    if ico.exists():
        return send_file(ico, mimetype="image/x-icon")
    return Response(status=204)


@app.get("/api/health")
def api_health():
    return jsonify({
        "ok": True,
        "version": APP_VERSION,
        "pid": os.getpid(),
        "port": SERVER_PORT,
        "started_at": STARTED_AT.isoformat(timespec="seconds"),
        "uptime_s": int((datetime.now() - STARTED_AT).total_seconds()),
        "can_restart": SERVER is not None,
        "auto_tracking": {
            "enabled": AUTO_TRACKING["enabled"],
            "interval_min": AUTO_TRACKING["interval_min"],
            "last_check": AUTO_TRACKING["last_check"],
            "last_error": AUTO_TRACKING["last_error"],
            "changes": tracking_changes(AUTO_TRACKING["last_result"]),
        },
    })


def _port_free(host, port, timeout=30.0):
    """Attend que plus personne n'écoute sur le port (l'ancien processus doit être parti)."""
    end = time.time() + timeout
    while time.time() < end:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.4)
        try:
            if s.connect_ex((host, port)) != 0:
                return True
        finally:
            s.close()
        time.sleep(0.25)
    return False


def _graceful_exit(delay=0.0):
    """Ferme le serveur proprement puis quitte, pour laisser la place au nouveau processus."""
    if delay:
        time.sleep(delay)
    try:
        SERVER.shutdown()
    except Exception:
        pass
    os._exit(0)


@app.post("/api/restart")
def api_restart():
    """Relance l'appli depuis l'interface (utile après une mise à jour du code)."""
    if SERVER is None:
        return jsonify({"error": "Redémarrage disponible seulement quand l'appli tourne sur son propre serveur."}), 400
    with _restart_lock:
        if _restarting[0]:
            return jsonify({"error": "Redémarrage déjà en cours."}), 409
        _restarting[0] = True
    env = dict(os.environ, VINTED_RESTART_CHILD="1", PORT=str(SERVER_PORT), PYTHONUNBUFFERED="1")
    kwargs = dict(cwd=str(BASE), env=env, stdin=subprocess.DEVNULL, close_fds=True)
    # Exécutable empaqueté (Phase 2) : on relance l'exe lui-même ; en développement : le script.
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve())]
    try:
        log = open(LOG_FILE, "ab", buffering=0)
        kwargs.update(stdout=log, stderr=log)
        if os.name == "nt":
            kwargs["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0)
                                       | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kwargs)
    except OSError as e:
        _restarting[0] = False
        return jsonify({"error": f"Lancement du nouveau processus impossible : {e}"}), 500
    threading.Thread(target=_graceful_exit, args=(0.4,), daemon=True).start()
    return jsonify({"ok": True, "pid": proc.pid, "port": SERVER_PORT})


def make_app_server(port):
    """Démarre le serveur Flask sur `port` et lance le suivi automatique des colis.

    Renvoie l'objet serveur (non démarré : à l'appelant de faire serve_forever() ou de le
    lancer dans un fil). Utilisé par la fenêtre (vinted/desktop.py) et par le mode sans interface.
    """
    global SERVER, SERVER_PORT
    host = "127.0.0.1"
    SERVER_PORT = max(1, min(65535, int(port)))
    os.environ["PORT"] = str(SERVER_PORT)
    if os.environ.get("VINTED_RESTART_CHILD") == "1" and not _port_free(host, SERVER_PORT):
        raise OSError(f"le port {SERVER_PORT} est toujours occupé")
    SERVER = make_server(host, SERVER_PORT, app, threaded=True)
    # suivi des colis sans navigateur : un passage au démarrage, puis toutes les « interval_min »
    auto_tracking_config_load()
    auto_tracking_state_load()
    auto_tracking_start()
    threading.Thread(target=ensure_tracking_fresh, daemon=True).start()
    return SERVER


def main(argv=None):
    """Point d'entrée : ouvre la fenêtre de l'application (ou sert en mode sans interface)."""
    parser = argparse.ArgumentParser(description="Bordereaux & Ventes")
    parser.add_argument("--port", type=int, default=_env_int("PORT", 5173),
                        help="port d'écoute (défaut : 5173)")
    parser.add_argument("--no-gui", action="store_true",
                        help="serveur seul, sans fenêtre (tests, usage serveur)")
    parser.add_argument("--ui", choices=("web", "native"), default=os.environ.get("VINTED_UI", "native"),
                        help="interface : native Qt (défaut) ou fenêtre web (ancienne interface)")
    args = parser.parse_args(argv)
    port = max(1, min(65535, args.port))

    if args.ui == "native":
        # Interface native : aucun serveur HTTP, la fenêtre lit la base directement.
        from vinted.ui.main_window import run as run_native
        return run_native()

    if args.no_gui or os.environ.get("VINTED_NO_GUI") == "1":
        server = make_app_server(port)
        print(f"Vinted prêt : http://127.0.0.1:{port}  (Ctrl+C pour arrêter)")
        print(f"Réglages et journal : {DATA}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0

    from vinted import desktop
    return desktop.run(make_app_server, port)


if __name__ == "__main__":
    sys.exit(main())
