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

WEB = Path(__file__).resolve().parent.parent / "app" / "web"
SCRIPTS = ["app.js", "editor.js"]   # loaded in this order by index.html, sharing one global scope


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


def names_in(name):
    text = (WEB / name).read_text(encoding="utf-8")
    out = re.findall(r"^(?:const|let|class|function|var)\s+([A-Za-z_$][\w$]*)", text, re.M)
    for extra in re.findall(r"^(?:const|let|var)\s+[^=;]+=[^;]*?,\s*([A-Za-z_$][\w$]*)\s*=", text, re.M):
        out.append(extra)   # const A = {}, B = {}
    return out


def page_names():
    return {n for f in SCRIPTS for n in names_in(f)}


def doubles():
    """A name declared in two of the scripts: the second script fails to load at all."""
    seen, out = {}, []
    for f in SCRIPTS:
        for n in set(names_in(f)):
            if n in seen:
                out.append(f"{n} ({seen[n]} and {f})")
            seen[n] = f
    return out


def main():
    twice = doubles()
    if twice:
        print(f"FAIL: declared in two scripts: {', '.join(twice)}")
        return 1
    clash = sorted(wrapper_names() & page_names())
    if clash:
        print(f"FAIL: the page declares {clash} at the top level; pywebview's reply script declares them too")
        return 1
    print(f"ok: no clash ({len(page_names())} page names checked against {sorted(wrapper_names())})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
