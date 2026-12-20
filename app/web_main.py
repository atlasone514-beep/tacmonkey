"""TACMonkey 2.0: the WebView2 window (pywebview) over app/web, with api.Api as its Python side.

TACMonkey.exe (farm_ui.pyw) opens this window unless:
  - it was started with --classic (Settings > Open the old window), or
  - "Start in the old window" is on (ui_settings "classic_window"), or
  - this PC can't show it: no pywebview, or no Microsoft Edge WebView2 Runtime.
Then the 1.9 Tk window opens instead, on the same folder and settings.
"""
import json
import sys
import winreg

import app_config

WEB = app_config.RES_DIR / "web" / "index.html"
# Microsoft Edge WebView2 Runtime's id under EdgeUpdate\Clients (machine-wide or per-user)
WEBVIEW2 = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def webview2_version():
    """The installed WebView2 Runtime's version ("120.0...") or None."""
    keys = [(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2}"),
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2}")]
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                v = str(winreg.QueryValueEx(k, "pv")[0])
                if v and v != "0.0.0.0":
                    return v
        except OSError:
            continue
    return None


def classic_wanted():
    if "--classic" in sys.argv:
        return True
    try:
        s = json.loads((app_config.APP_DIR / "ui_settings.json").read_text(encoding="utf-8"))
        return bool(s.get("classic_window"))
    except (OSError, ValueError, AttributeError):
        return False


def old_window_failed(e):
    """The old window crashed while opening: say so, and turn "Start in the old window" off, or
    TACMonkey could never open again."""
    import ctypes
    more = ""
    try:
        f = app_config.APP_DIR / "ui_settings.json"
        s = json.loads(f.read_text(encoding="utf-8"))
        if s.get("classic_window"):
            s["classic_window"] = False
            f.write_text(json.dumps(s, indent=2), encoding="utf-8")
            more = " \"Start in the old window\" is now off, so TACMonkey opens the new window."
    except (OSError, ValueError, AttributeError):
        pass
    ctypes.windll.user32.MessageBoxW(
        0, f"The old window couldn't open: {e!r}\n\nThe details are in errors.log in "
           f"{app_config.APP_DIR}.{more}", "TACMonkey", 0x10)


def can_run():
    """(True, "") if the 2.0 window should open, else (False, why)."""
    if classic_wanted():
        return False, ""
    try:
        import webview  # noqa: F401
    except Exception as e:
        return False, f"pywebview didn't load ({e!r})"
    if not webview2_version():
        return False, "the Microsoft Edge WebView2 Runtime isn't installed on this PC"
    return True, ""


def free_port(first=42001):
    """The port the window's page is served on. pywebview always takes 42001, so a second
    TACMonkey (another version, or one run from source) showed the FIRST one's page files with its
    own Python behind them (seen 2026-12-13): 42001 when it's free, else any free port."""
    import socket
    for port in (first, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", port))
                return sock.getsockname()[1]
        except OSError:
            continue
    return None


def main():
    import webview

    import api as api_mod
    api = api_mod.Api()
    s = api._s
    geo = s.get("web_window") if isinstance(s.get("web_window"), dict) else {}
    window = webview.create_window(
        f"TACMonkey {app_config.VERSION}", url=str(WEB), js_api=api,
        width=int(geo.get("w") or 1280), height=int(geo.get("h") or 800),
        x=geo.get("x"), y=geo.get("y"), min_size=(900, 600),
        background_color="#07070a", on_top=s.flag("on_top"), text_select=True)
    api._window = window

    def closing():
        try:
            s["web_window"] = {"w": window.width, "h": window.height, "x": window.x, "y": window.y}
            s.save()
        except Exception:
            pass
        api._runner.halt()   # a farm left running would keep tapping with no window to stop it
        return True

    window.events.closing += closing
    # Windows takes the window's icon from the exe (installed) or python; pywebview's icon= wants
    # an .ico there and crashes on a .png
    webview.start(gui="edgechromium", private_mode=False, http_port=free_port(),
                  storage_path=str(app_config.APP_DIR / "webview"))
    api._after_close()
