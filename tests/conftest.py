"""Configuration pytest : données isolées dans un dossier temporaire, interface hors écran.

`VINTED_DATA` est positionné AVANT tout import de `vinted.*` (storage calcule ses chemins à
l'import) : les tests ne touchent jamais au vrai dossier `data/` du projet.
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_SESSION = Path(tempfile.mkdtemp(prefix="vinted_tests_"))
atexit.register(shutil.rmtree, _SESSION, True)
os.environ["VINTED_DATA"] = str(_SESSION / "data")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["VINTED_THEME"] = "light"
os.environ["VINTED_NO_UPDATE_CHECK"] = "1"
if os.name == "nt" and Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")


@pytest.fixture(scope="session")
def qapp():
    """Une seule QApplication pour toute la session (plateforme Qt « offscreen »)."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    # QSettings en INI dans le dossier temporaire : les tests ne touchent pas au registre
    # Windows (refusé dans certains environnements) et restent isolés d'un test à l'autre.
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(_SESSION / "settings"))
    app = QApplication.instance() or QApplication([])
    app.setOrganizationName("BordereauxVentes")
    app.setApplicationName("Bordereaux & Ventes")
    yield app


def _wipe_data_dir(storage):
    """Supprime le dossier data/ ; sous Windows un verrou passager (antivirus, indexeur) peut
    faire échouer rmtree en silence : on réessaie puis on vide la base elle-même en dernier
    recours pour garantir des données neuves d'un test à l'autre."""
    for _ in range(20):
        shutil.rmtree(storage.DATA, ignore_errors=True)
        if not storage.DATA.exists():
            return
        time.sleep(0.05)
    db_file = getattr(storage, "DB_FILE", None)
    if db_file is not None and Path(db_file).exists():
        try:
            with closing(sqlite3.connect(str(db_file), timeout=5)) as conn:
                for table in ("records", "meta"):
                    try:
                        conn.execute(f"DELETE FROM {table}")
                    except sqlite3.Error:
                        pass
                conn.commit()
        except sqlite3.Error:
            pass
    for leftover in storage.DATA.rglob("*"):
        if leftover.is_file():
            try:
                leftover.unlink()
            except OSError:
                pass


@pytest.fixture(autouse=True)
def clean_data(qapp):
    """Pour chaque test : dossier data/ neuf, réglages et états remis à zéro."""
    from PySide6.QtCore import QSettings

    from vinted import autosync, autotracking, storage
    from vinted.ui import photos

    _wipe_data_dir(storage)
    storage.DATA.mkdir(parents=True, exist_ok=True)
    autotracking.AUTO_TRACKING.update({"enabled": True, "interval_min": 60, "last_check": None,
                                       "last_result": None, "last_error": None})
    autosync.AUTO_SYNC.update({"enabled": False, "interval_min": 60, "last_check": None,
                               "last_result": None, "last_error": None})
    photos._CACHE = None
    QSettings().clear()
    qapp.processEvents()
    yield
    qapp.processEvents()
    QSettings().clear()
    _wipe_data_dir(storage)
