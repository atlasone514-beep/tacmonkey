"""Grey-text check (1.9): every grey (MUTED) label in the window's code stays short.

Reads the app's source without running it: each call with color=MUTED whose text is written in
the call (a string, or strings joined by +) is one grey label. It fails when one is over
MAX_WORDS words, and lists each file's grey prose. The Dev page (class DevPage) is left out:
only the developer sees it. Run: python tools/subtext_check.py  (exit code 1 = too long)

Rules behind it (from the 1.9 cut): the label says it; warnings show when true (in the log);
empty states teach once; one line next to the control at most; no restating; detail lives in
the README.
"""
import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
MAX_WORDS = 12
FILES = ["farm_ui.pyw", "farm_ui_box.py", "farm_ui_daily.py", "farm_ui_genesis.py",
         "farm_ui_goal.py", "farm_ui_log.py", "farm_ui_update.py", "farm_ui_shop.py",
         "customizer.py"]


def text_of(node):
    """The literal text of a string argument (joined pieces, f-string literal parts), or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = text_of(node.left), text_of(node.right)
        return a + b if a is not None and b is not None else None
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "t" and len(node.args) > 1:
        return text_of(node.args[1])
    return None


def calls(tree):
    """Every call in the file, outside the Dev page's class (only the developer sees it)."""
    for top in tree.body:
        if isinstance(top, ast.ClassDef) and top.name.startswith("Dev"):
            continue
        yield from ast.walk(top)


def grey_labels(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in calls(tree):
        if not isinstance(node, ast.Call):
            continue
        grey = any(k.arg in ("color", "fg") and getattr(k.value, "id", None) == "MUTED"
                   for k in node.keywords)
        if not grey:
            continue
        texts = [text_of(a) for a in node.args[1:3]] + [text_of(k.value) for k in node.keywords
                                                        if k.arg == "text"]
        text = next((x for x in texts if x and x.strip()), None)
        if text:
            yield node.lineno, " ".join(text.split())


def main():
    bad, total = [], 0
    for name in FILES:
        path = APP / name
        if not path.exists():
            continue
        words = 0
        for line, text in grey_labels(path):
            n = len(text.split())
            words += n
            if n > MAX_WORDS:
                bad.append(f"{name}:{line}: {n} words - {text[:90]}")
        total += words
        print(f"{name}: {words} grey words")
    print(f"total: {total} grey words in labels written in the code")
    if bad:
        print(f"\nGrey labels over {MAX_WORDS} words:", *bad, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
