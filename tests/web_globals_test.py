"""The page's top-level names must not clash with pywebview's evaluate_js wrapper.

pywebview answers every Api call by running a script in the page that declares `var value` and
`var keys` at the top level. If app.js has a top-level `const`/`let`/`class` of the same name, that
script fails before it runs, so no Api call ever returns and the window stays blank (2.0.1 and 2.1.0
shipped like that with `const keys`).

Run: python tests/web_globals_test.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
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


def edge():
    for root in ("ProgramFiles(x86)", "ProgramFiles"):
        f = Path(os.environ.get(root, "")) / "Microsoft/Edge/Application/msedge.exe"
        if f.exists():
            return f
    return None


def broken(sources):
    """[what's wrong] with the scripts' syntax, read by Edge without a window (2.8.1: a comment in
    the middle of a line cut the rest off, and the whole window stayed blank). None: no Edge."""
    exe = edge()
    if not exe:
        return None
    page = """<meta charset="utf-8"><pre id="r"></pre><script>
const src = @@, bad = [];
for (const [name, code] of Object.entries(src)) try { new Function(code); } catch (e) { bad.push(name + ": " + e); }
document.getElementById("r").textContent = "CHECKED " + Object.keys(src).length + "|" + bad.join("; ") + "|";
</script>""".replace("@@", json.dumps(sources).replace("</", "<\\/"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        f = Path(d) / "check.html"
        f.write_text(page, encoding="utf-8")
        r = subprocess.run([str(exe), "--headless", "--disable-gpu", "--no-first-run",
                            f"--user-data-dir={d}/profile", "--dump-dom", f.as_uri()],
                           capture_output=True, timeout=60)
    m = re.search(r"CHECKED (\d+)\|(.*?)\|</pre>", r.stdout.decode("utf-8", "replace"), re.S)
    if not m or int(m.group(1)) != len(sources):
        return ["Edge didn't answer: " + r.stderr.decode("utf-8", "replace")[-200:]]
    return [m.group(2)] if m.group(2) else []


def main():
    sources = {f: (WEB / f).read_text(encoding="utf-8") for f in SCRIPTS}
    wrong = broken(sources)
    if wrong:
        print(f"FAIL: the page's code doesn't load: {'; '.join(wrong)}")
        return 1
    if wrong is not None and not broken({"x.js": "const a = 1; if (a) { // cut off }"}):
        print("FAIL: the check doesn't see a broken script")
        return 1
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
