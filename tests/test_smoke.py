"""Tests de fumée du point d'entrée : version CLI et lancement natif auto-fermé."""
import os
import subprocess
import sys
from pathlib import Path

from vinted import APP_VERSION

ROOT = Path(__file__).resolve().parents[1]


def test_cli_version():
    res = subprocess.run([sys.executable, str(ROOT / "app.py"), "--version"],
                         cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert APP_VERSION in res.stdout


def test_native_smoke(tmp_path):
    env = dict(os.environ)
    env.update({
        "VINTED_DATA": str(tmp_path / "data"),
        "VINTED_SMOKE_SECONDS": "2",
        "VINTED_NO_TRAY": "1",
        "VINTED_NO_UPDATE_CHECK": "1",
        "QT_QPA_PLATFORM": "offscreen",
    })
    res = subprocess.run([sys.executable, str(ROOT / "app.py")], cwd=str(ROOT), env=env,
                         capture_output=True, text=True, timeout=90)
    assert res.returncode == 0, res.stderr
    assert (tmp_path / "data" / "app.log").exists()
