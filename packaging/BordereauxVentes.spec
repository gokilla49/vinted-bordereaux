# -*- mode: python ; coding: utf-8 -*-
"""Empaquetage PyInstaller de « Bordereaux & Ventes ».

Construction (depuis la racine du projet) :
    python -m PyInstaller packaging/BordereauxVentes.spec --noconfirm

Résultat : dist/BordereauxVentes/BordereauxVentes.exe (mode « onefolder » : démarrage plus
rapide qu'en onefile). Les données (data/) restent à côté de l'exécutable, jamais dans le
paquet : une mise à jour du programme ne touche pas aux données.
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
APP_NAME = "BordereauxVentes"

datas = [(str(ROOT / "static"), "static")]
binaries = []
hiddenimports = ["webview.platforms.winforms", "pystray._win32"]

for package in ("webview", "pystray", "PIL", "pythonnet", "clr_loader"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    except Exception:
        continue
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "test"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "static" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)
