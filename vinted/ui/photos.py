"""Vignettes produits : téléchargement réseau asynchrone et cache disque dans data/photos/.

Les photos sont des URLs Vinted présentes dans les ventes. Le cache évite de les retélécharger
à chaque rafraîchissement ; hors ligne, la vignette reste simplement un carré neutre.
"""
import hashlib
import urllib.request

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel

from vinted.storage import DATA

PHOTO_DIR = DATA / "photos"
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MAX_BYTES = 6 * 1024 * 1024


def _cache_file(url):
    return PHOTO_DIR / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".img")


class _Download(QRunnable):
    def __init__(self, cache, url, path):
        super().__init__()
        self.cache = cache
        self.url = url
        self.path = path

    def run(self):
        data = b""
        try:
            req = urllib.request.Request(self.url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                data = b""
        except Exception:
            data = b""
        if data:
            try:
                PHOTO_DIR.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(self.path)
            except OSError:
                pass
        pix = QPixmap()
        if data:
            pix.loadFromData(data)
        self.cache.finished(self.url, pix)


class PhotoCache(QObject):
    """Télécharge les photos en tâche de fond et prévient l'interface quand c'est prêt."""

    loaded = Signal(str, QPixmap)

    def __init__(self):
        super().__init__()
        self._pending = set()
        self._failed = set()

    def get(self, url):
        """Renvoie la vignette si elle est en cache, sinon lance le téléchargement (None)."""
        if not url:
            return None
        path = _cache_file(url)
        if path.exists():
            pix = QPixmap(str(path))
            if not pix.isNull():
                return pix
        if url in self._pending or url in self._failed:
            return None
        self._pending.add(url)
        QThreadPool.globalInstance().start(_Download(self, url, path))
        return None

    def finished(self, url, pix):
        # appelé depuis le fil de téléchargement : le signal est mis en file vers l'interface
        self._pending.discard(url)
        if pix.isNull():
            self._failed.add(url)
            return
        self.loaded.emit(url, pix)


_CACHE = None


def photo_cache():
    global _CACHE
    if _CACHE is None:
        _CACHE = PhotoCache()
    return _CACHE


def rounded_pixmap(pix, size, radius=8):
    """Vignette carrée de `size` px, recadrée au centre et aux coins arrondis (rendu 2x)."""
    if pix is None or pix.isNull():
        return None
    scale = 2  # net sur écrans HiDPI
    target = size * scale
    scaled = pix.scaled(target, target, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - target) // 2)
    y = max(0, (scaled.height() - target) // 2)
    cropped = scaled.copy(x, y, target, target)
    out = QPixmap(target, target)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, target, target, radius * scale, radius * scale)
    p.setClipPath(path)
    p.drawPixmap(0, 0, cropped)
    p.end()
    out.setDevicePixelRatio(scale)
    return out


class Thumb(QLabel):
    """Carré arrondi : photo de l'article si disponible (réseau + cache), sinon fond neutre."""

    def __init__(self, url="", size=40, parent=None):
        super().__init__(parent)
        self._url = ""
        self._size = size
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setObjectName("thumb")
        photo_cache().loaded.connect(self._on_loaded)
        self.set_photo(url)

    def set_photo(self, url):
        self._url = url or ""
        pix = photo_cache().get(self._url) if self._url else None
        if pix is not None:
            self._show(pix)

    def _show(self, pix):
        thumb = rounded_pixmap(pix, self._size)
        if thumb is not None:
            self.setPixmap(thumb)

    def _on_loaded(self, url, pix):
        if url and url == self._url:
            self._show(pix)
