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

datas = [(str(ROOT / "static"), "static")]  # icônes seulement (icon.ico, icon.png)
binaries = []
hiddenimports = [
    "vinted.ui.main_window",
    "vinted.ui.labels_view",
    "vinted.ui.sales_page",
    "vinted.ui.charts",
    "vinted.ui.photos",
    "vinted.ui.settings_dialog",
    "vinted.ui.tracking_dialog",
    "vinted.ui.sync",
    "vinted.ui.actions",
    "vinted.ui.print_preview",
    "vinted.services",
    "vinted.printing",
    "PySide6.QtPrintSupport",
    "pypdfium2",
]

for package in ("PySide6", "curl_cffi"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    except Exception:
        continue
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Modules Qt inutiles pour une application Widgets : on les exclut pour limiter la taille.
QT_EXCLUDES = [
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuickControls2",
    "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtMultimedia",
    "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtDesigner", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "test"] + QT_EXCLUDES,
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
