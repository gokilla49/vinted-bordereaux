"""Fenêtre de l'application, icône de notification et instance unique.

Le serveur Flask reste local (127.0.0.1) et sert uniquement la fenêtre : l'utilisateur ne voit
jamais de navigateur. La fenêtre s'appuie sur WebView2 (moteur Edge fourni par Windows 10/11).

Comportement :
- premier lancement : démarre le serveur puis ouvre la fenêtre ;
- lancement suivant : détecte l'instance déjà active et se contente de rouvrir sa fenêtre ;
- croix de la fenêtre : l'application continue dans la zone de notification (le suivi des colis
  tourne en fond) ; « Quitter » dans le menu arrête tout.
"""
import json
import os
import socket
import sys
import threading
import time
import urllib.request

TITLE = "Bordereaux & Ventes"
PORT_PREF = 5173
WINDOW_SIZE = (1280, 860)
WINDOW_MIN = (980, 640)


def _health(port, timeout=0.7):
    """Renvoie la réponse de /api/health si notre application écoute sur ce port."""
    try:
        url = f"http://127.0.0.1:{port}/api/health"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if data.get("ok") else None
    except Exception:
        return None


def _free_port(pref):
    """Premier port libre à partir de `pref`."""
    for port in range(pref, pref + 12):
        sock = socket.socket()
        try:
            sock.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    raise OSError("aucun port libre entre %d et %d" % (pref, pref + 11))


def _icon_image(size=64):
    """Icône de l'application : le fichier static/icon.png s'il existe, sinon dessinée."""
    from PIL import Image

    from .storage import BASE

    png = BASE / "static" / "icon.png"
    if png.exists():
        try:
            return Image.open(png).convert("RGBA").resize((size, size))
        except Exception:
            pass

    from PIL import ImageDraw, ImageFont

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([1, 1, size - 2, size - 2], radius=size // 4,
                           fill=(9, 105, 84, 255))
    try:
        font = ImageFont.load_default(size=int(size * 0.42))
    except TypeError:  # Pillow ancien : pas de taille paramétrable
        font = ImageFont.load_default()
    text = "B&V"
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    draw.text(((size - (right - left)) / 2 - left, (size - (bottom - top)) / 2 - top),
              text, font=font, fill=(255, 255, 255, 255))
    return img


def _post_tracking_check(port):
    """Demande une vérification des suivis (bouton du menu)."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/tracking/check",
                                     data=b"{}", headers={"Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=120):
            pass
    except Exception:
        pass


def run(make_server, port_pref=PORT_PREF):
    """Ouvre la fenêtre de l'application.

    `make_server(port)` est fourni par app.py : il démarre le serveur Flask et renvoie l'objet
    serveur (threadé). La fonction ne rend la main que lorsque l'utilisateur quitte.
    """
    try:
        import webview
    except Exception as exc:  # pywebview absent : on reste utilisable
        print(f"Fenêtre indisponible ({exc}) : ouverture dans le navigateur.", file=sys.stderr)
        return _fallback_browser(make_server, port_pref)

    # Instance déjà lancée ? On réutilise son serveur au lieu d'en démarrer un second.
    running = _health(port_pref)
    port = port_pref if running else _free_port(port_pref)
    server = None if running else make_server(port)
    if server is not None:
        # Le serveur sert la fenêtre : il doit tourner avant que WebView2 ne charge l'URL.
        threading.Thread(target=server.serve_forever, name="serveur-local", daemon=True).start()
    url = f"http://127.0.0.1:{port}/"

    window = webview.create_window(TITLE, url, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
                                   min_size=WINDOW_MIN, text_select=True)
    state = {"quitting": False, "tray": None, "notified": False}

    def on_closing():
        if state["quitting"]:
            return True
        window.hide()
        if not state["notified"] and state["tray"] is not None:
            state["notified"] = True
            try:
                state["tray"].notify("L'application continue dans la zone de notification.\n"
                                     "Clic droit sur l'icône pour rouvrir ou quitter.", TITLE)
            except Exception:
                pass
        return False

    def quit_app():
        state["quitting"] = True
        tray = state["tray"]
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
        try:
            window.destroy()
        except Exception:
            pass

    window.events.closing += on_closing

    try:
        import pystray

        def show_window():
            try:
                window.show()
                restore = getattr(window, "restore", None)
                if restore:
                    restore()
            except Exception:
                pass

        menu = pystray.Menu(
            pystray.MenuItem("Ouvrir", show_window, default=True),
            pystray.MenuItem("Vérifier les suivis",
                             lambda: threading.Thread(target=_post_tracking_check, args=(port,),
                                                      daemon=True).start()),
            pystray.MenuItem("Quitter", quit_app),
        )
        tray = pystray.Icon("bordereaux", _icon_image(), TITLE, menu)
        state["tray"] = tray
        threading.Thread(target=tray.run, name="icone-zone-notification", daemon=True).start()
    except Exception as exc:
        print(f"Icône de notification indisponible : {exc}", file=sys.stderr)

    smoke = os.environ.get("VINTED_SMOKE_SECONDS")
    if smoke:
        def _auto_close():
            time.sleep(float(smoke))
            quit_app()
        threading.Thread(target=_auto_close, daemon=True).start()

    print(f"{TITLE} : {url}")
    try:
        webview.start()
    finally:
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
    return 0


def _fallback_browser(make_server, port_pref):
    """Repli sans WebView2 : serveur + navigateur par défaut (jamais bloquant)."""
    import webbrowser

    running = _health(port_pref)
    port = port_pref if running else _free_port(port_pref)
    if not running:
        server = make_server(port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    webbrowser.open(f"http://127.0.0.1:{port}/")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0
