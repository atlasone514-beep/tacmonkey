"""The page's top-level names must not clash with pywebview's evaluate_js wrapper.

pywebview answers every Api call by running a script in the page that declares `var value` and
`var keys` at the top level. If app.js has a top-level `const`/`let`/`class` of the same name, that
script fails before it runs, so no Api call ever returns and the window stays blank (2.0.1 and 2.1.0
shipped like that with `const keys`).

Run: python tests/web_globals_test.py
"""
import re
import sys
from pathlib import Path

APP_JS = Path(__file__).resolve().parent.parent / "app" / "web" / "app.js"


def wrapper_names():
    """Names pywebview's evaluate_js wrapper declares with var, read from the installed pywebview."""
    try:
        import inspect
        from webview import window
        src = inspect.getsource(window.Window.evaluate_js)
        found = set(re.findall(r"\bvar\s+([A-Za-z_$][\w$]*)", src))
        if found:
            return found
    except Exception:
        pass
    return {"value", "keys"}


def page_names():
    text = APP_JS.read_text(encoding="utf-8")
    return set(re.findall(r"^(?:const|let|class|function|var)\s+([A-Za-z_$][\w$]*)", text, re.M))


def main():
    clash = sorted(wrapper_names() & page_names())
    if clash:
        print(f"FAIL: app.js declares {clash} at the top level; pywebview's reply script declares them too")
        return 1
    print(f"ok: no clash ({len(page_names())} page names checked against {sorted(wrapper_names())})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
