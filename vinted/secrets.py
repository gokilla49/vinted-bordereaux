"""Chiffrement des mots de passe des boîtes mail (DPAPI Windows).

Sur Windows, les secrets sont chiffrés avec l'API DPAPI (`CryptProtectData`) : seul le compte
Windows qui les a écrits, sur cette machine, peut les relire. Sur les autres systèmes (ou si
DPAPI échoue), on retombe sur l'écriture en clair d'avant.

Format du fichier secret : `dpapi:` suivi du blob DPAPI en base64. Un texte sans ce préfixe
est un ancien secret en clair, toujours lisible (migration automatique au démarrage).
"""
import base64
import os

PREFIX = "dpapi:"


class _Blob:
    pass


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):  # noqa: F811 (remplace le marqueur ci-dessus sous Windows)
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob), ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_Blob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_Blob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    def _call(data, protect=True):
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _Blob()
        if protect:
            ok = _crypt32.CryptProtectData(ctypes.byref(blob_in), "BordereauxVentes", None,
                                           None, None, 0, ctypes.byref(blob_out))
        else:
            ok = _crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                             ctypes.byref(blob_out))
        if not ok:
            return None
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)
else:
    def _call(data, protect=True):
        return None


def is_encrypted(text):
    return str(text or "").startswith(PREFIX)


def _forced_plain():
    """VINTED_PLAIN_SECRETS=1 : stockage en clair volontaire (données partagées entre PC)."""
    return (os.environ.get("VINTED_PLAIN_SECRETS") or "").strip().lower() in ("1", "true", "oui", "yes")


def encryption_enabled():
    return os.name == "nt" and not _forced_plain()


def protect(password):
    """Texte à écrire dans le fichier secret : chiffré DPAPI si possible, sinon en clair."""
    password = str(password)
    if encryption_enabled():
        blob = _call(password.encode("utf-8"), protect=True)
        if blob:
            return PREFIX + base64.b64encode(blob).decode("ascii")
    return password


def unprotect(text):
    """Mot de passe en clair. Un texte sans préfixe `dpapi:` est un ancien secret en clair."""
    text = str(text or "")
    if not is_encrypted(text):
        return text
    if os.name != "nt":
        return ""
    try:
        blob = base64.b64decode(text[len(PREFIX):].encode("ascii"))
    except (ValueError, TypeError):
        return ""
    raw = _call(blob, protect=False)
    if not raw:
        return ""  # blob illisible (autre compte Windows / autre PC) : mot de passe à ressaisir
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""
