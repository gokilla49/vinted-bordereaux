"""Actions sur les bordereaux, appelées directement par l'interface native.

Aucun HTTP : chaque fonction charge la base, la modifie, l'enregistre et renvoie
(ok, message) ou la donnée à réafficher. Ce sont les équivalents directs des anciennes routes.
"""
import email
import io
from datetime import datetime
from email import policy

from pypdf import PdfReader, PdfWriter

from vinted import sales, tracking
from vinted.storage import PDFS, db_load, db_save


def mark_sent(label_id, when=None):
    """Marque un bordereau comme envoyé à la main."""
    db = db_load()
    lab = db["labels"].get(label_id)
    if not lab:
        return False, "Bordereau introuvable."
    moment = (when or "").strip() or datetime.now().isoformat(timespec="minutes")
    try:
        datetime.fromisoformat(moment)
    except ValueError:
        return False, "Date d'envoi invalide."
    lab["manual_sent_at"] = moment
    db_save(db)
    return True, "Marqué comme envoyé."


def unmark_sent(label_id):
    db = db_load()
    lab = db["labels"].get(label_id)
    if not lab:
        return False, "Bordereau introuvable."
    lab.pop("manual_sent_at", None)
    db_save(db)
    return True, "Marquage d'envoi annulé."


def set_tracking(label_id, number=None, carrier=None):
    """Corrige le n° de suivi et/ou force le transporteur (efface l'état du colis)."""
    db = db_load()
    lab = db["labels"].get(label_id)
    if not lab:
        return False, "Bordereau introuvable."
    changed = False
    if number is not None:
        num = tracking.norm_tracking(number)
        if num != tracking.norm_tracking(lab.get("tracking")):
            lab["tracking"] = num
            for k in ("tracking_state", "tracking_at"):
                lab.pop(k, None)
            changed = True
    if carrier is not None:
        carrier = str(carrier or "").strip()
        if carrier and carrier not in tracking.CARRIERS:
            return False, "Transporteur inconnu."
        if carrier != (lab.get("carrier") or ""):
            lab["carrier"] = carrier
            for k in ("tracking_state", "tracking_at"):
                lab.pop(k, None)
            changed = True
    if changed:
        db_save(db)
    return True, "Suivi enregistré." if changed else "Rien à changer."


def delete_sale(sale_id):
    """Retire une vente de la liste (les coûts et le reste sont supprimés avec elle)."""
    db = db_load()
    if db["sales"].pop(sale_id, None) is None:
        return False, "Vente introuvable."
    db_save(db)
    return True, "Vente retirée."


def delete_label(label_id):
    """Retire un bordereau de la liste (et son PDF)."""
    db = db_load()
    lab = db["labels"].pop(label_id, None)
    if not lab:
        return False, "Bordereau introuvable."
    pdf = PDFS / (lab.get("pdf") or "")
    try:
        pdf.unlink(missing_ok=True)
    except OSError:
        pass
    db_save(db)
    return True, "Bordereau retiré."


def check_tracking(label_id):
    """Interroge le transporteur pour un bordereau (appel réseau, quelques secondes)."""
    db = db_load()
    lab = db["labels"].get(label_id)
    if not lab:
        return False, "Bordereau introuvable.", {}
    result = tracking.tracking_check(lab)
    db_save(db)
    ok = result.get("state") not in (tracking.TRACKING_ERROR, tracking.TRACKING_UNKNOWN)
    return ok, result.get("label") or "", result


def merge_pdfs(label_ids):
    """Fusionne les PDF des bordereaux donnés et renvoie les octets (None si rien à faire)."""
    db = db_load()
    writer = PdfWriter()
    count = 0
    for label_id in label_ids:
        lab = db["labels"].get(label_id)
        if not lab:
            continue
        path = PDFS / (lab.get("pdf") or "")
        if not path.exists():
            continue
        for page in PdfReader(str(path)).pages:
            writer.add_page(page)
        count += 1
    if not count:
        return None, 0
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue(), count


def launch_new_instance():
    """Relance l'application dans un nouveau processus détaché (journal dans data/app.log).

    Appelée après la fermeture de la boucle d'événements : l'ancienne instance a libéré ses
    ressources (instance unique, base) avant que la nouvelle ne démarre.
    """
    import os
    import subprocess
    import sys

    from vinted.storage import BASE, LOG_FILE

    env = dict(os.environ, PYTHONUNBUFFERED="1")
    env.pop("VINTED_SMOKE_SECONDS", None)
    env.pop("VINTED_RESTART_CHILD", None)
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
    else:
        cmd = [sys.executable, str(BASE / "app.py")]
    kwargs = dict(cwd=str(BASE), env=env, stdin=subprocess.DEVNULL, close_fds=True)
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
        return False, f"Relance impossible : {e}"
    return True, f"Nouvelle instance lancée (pid {proc.pid})."


def import_eml(paths, account=None):
    """Importe des fichiers .eml déposés (alternative à la synchronisation IMAP)."""
    from vinted.accounts import DEFAULT_ID
    from vinted.storage import db_load as _load, db_save as _save

    db = _load()
    target = account or next(iter(db.get("accounts") or {}), DEFAULT_ID)
    labels = sales_count = completed = skipped = 0
    for path in paths:
        try:
            raw = open(path, "rb").read()
        except OSError:
            skipped += 1
            continue
        msg = email.message_from_bytes(raw, policy=policy.default)
        nl, ns, nc, ok = sales.ingest(msg, db, target)
        labels, sales_count, completed = labels + nl, sales_count + ns, completed + nc
        skipped += 0 if ok else 1
    _save(db)
    return True, (f"{labels} bordereau(x), {sales_count} vente(s), "
                  f"{completed} finalisation(s)" + (f", {skipped} ignoré(s)" if skipped else ""))


def _label_print_jobs(label_ids):
    """Couples (chemin du PDF, nom de l'article) des bordereaux + nombre de bordereaux ignorés."""
    db = db_load()
    jobs = []
    ignored = 0
    for label_id in label_ids or []:
        lab = db["labels"].get(label_id)
        if not lab or not lab.get("pdf"):
            ignored += 1
            continue
        path = PDFS / lab["pdf"]
        if not path.is_file():
            ignored += 1
            continue
        jobs.append((str(path), lab.get("article") or ""))
    return jobs, ignored


PREVIEW_DPI = 300


def preview_labels(label_ids, watermark=True, dpi=PREVIEW_DPI):
    """Images 10 × 15 cm de ce qui serait imprimé (après recadrage, rotation et filigrane).

    Mêmes transformations que `print_labels`, rendues à plus basse résolution pour l'affichage
    dans l'aperçu avant impression. Renvoie (ok, message, liste de QImage).
    """
    jobs, ignored = _label_print_jobs(label_ids)
    if not jobs:
        return False, "Aucun PDF à imprimer pour cette sélection.", []
    from vinted import printing

    images, failed = printing.render_labels(jobs, watermark=watermark, dpi=dpi)
    if not images:
        return False, "Aucun PDF de bordereau lisible dans la sélection.", []
    ignored += failed
    suffix = f" {ignored} bordereau(x) sans PDF lisible ignoré(s)." if ignored else ""
    return True, f"{len(images)} page(s) prête(s) à imprimer.{suffix}", images


def print_labels(label_ids, printer_name="", watermark=True, output_path=None):
    """Imprime les bordereaux donnés (10 × 15 cm, un par page) avec le nom de l'article en filigrane.

    `printer_name` vide = imprimante d'étiquettes détectée automatiquement (ou le défaut Windows).
    `output_path` écrit le résultat dans un PDF au lieu d'imprimer (tests, vérification).
    Renvoie (ok, message, nombre de pages envoyées).
    """
    jobs, ignored = _label_print_jobs(label_ids)
    if not jobs:
        return False, "Aucun PDF à imprimer pour cette sélection.", 0
    from vinted import printing

    ok, message, pages = printing.print_labels(jobs, printer_name=printer_name,
                                               watermark=watermark, output_path=output_path)
    if ok and ignored:
        message += f" {ignored} bordereau(x) sans PDF ignoré(s)."
    return ok, message, pages
