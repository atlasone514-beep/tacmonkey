"""Unknown popups (1.9.2): a window on top that no farm knows, found when a farm is stuck.

find(els) picks it out of the mod's list (a cloned object named like a window - "...Window",
"Win_...", "...Popup", "...Dialog", "...Message" - that isn't a known screen or popup), and
handle() saves a screenshot and its buttons' texts in the popups folder (once per popup a session)
and presses its Close, Later, Cancel or Back - never anything else. With no such button the caller
pauses and says so. Known dialogs of the menu map (a notice's OK, a question's Cancel ...) are
answered the same way, since a stuck farm may be sitting under one.

UI-free: the farms pass their own press(element) and log(text, tag).
"""
import base64
import json
import re
import time

import app_config
import stats
import way_back

POPUP_DIR = app_config.APP_DIR / "popups"
WORDS = ("Window", "Win_", "Popup", "Dialog", "Message")
SAFE_ENDS = ("/btn_close", "/Btn_Close", "/close", "/btn_cancel", "/Btn_Cancel", "/btn_later",
             "/btn_back", "/back", "/Back")
SAFE_TEXTS = ("Close", "Cancel", "Later", "View Later", "Back", "閉じる", "とじる", "キャンセル",
              "あとで", "後で", "戻る")
# never pressed, whatever else matches (spending, buying, summoning): button names, texts
NEVER_ENDS = ("buy", "summon", "gacha", "decide", "exchange", "purchase", "ok")
NEVER_TEXTS = ("Buy", "Summon", "Exchange", "Purchase", "Confirm", "OK", "決定", "購入", "交換")
seen = set()   # popups already saved this session


def clean(t):
    return re.sub(r"\s+", " ", str(t or "").replace("\xa0", " ")).strip()


def root_of(path):
    """The popup object a path belongs to: its first cloned part named like a window, or None."""
    for part in path.split("/"):
        if part.endswith("(Clone)") and any(w in part for w in WORDS):
            return part
    return None


def known_markers():
    """Markers of every screen, dialog and popup the farms know (they're never "unknown")."""
    import gamewin
    import navigator
    screens, dialogs = navigator.load_map()
    out = {s["marker"] for s in screens.values() if s.get("marker")}
    out |= {d["marker"] for d in dialogs.values() if d.get("marker")}
    out |= {obj for _, obj, _, _ in gamewin.KNOWN_POPUPS}
    out |= {"GenesisQuestConfirm", "QuestDetail", "BattleResult", "EventShopBuyWindowNoupdate",
            "ShopBuyWindow", "ChatWindow"}   # ChatWindow: the chat line along the bottom
    return out


def safe_button(els, root=None):
    """The popup's Close / Later / Cancel / Back (on top, pressable), or None."""
    def never(e):
        end = e["path"].split("/")[-1].lower()
        return any(n in end for n in NEVER_ENDS) or clean(e.get("text")) in NEVER_TEXTS
    usable = [e for e in els if e.get("top") and e.get("on") and (not root or root in e["path"])
              and not never(e)]
    return (next((e for e in usable if e["path"].endswith(SAFE_ENDS)), None)
            or next((e for e in usable if clean(e.get("text")) in SAFE_TEXTS), None))


def find(els, known=None):
    """{"root", "buttons": [(text, path end)], "texts": [...], "safe": element or None} of an
    unknown popup on top, or None."""
    known = known_markers() if known is None else known
    roots = {}
    for e in els:
        if not (e.get("top") and e.get("on")):
            continue
        r = root_of(e["path"])
        if r and not any(k in e["path"] for k in known):
            roots.setdefault(r, []).append(e)
    if not roots:
        return None
    root = max(roots, key=lambda r: len(roots[r]))   # the one with the most buttons on top
    mine = [e for e in els if root in e["path"]]
    return {"root": root,
            "buttons": [(clean(e.get("text")), e["path"].split("/")[-1]) for e in roots[root]],
            "texts": [t for t in dict.fromkeys(clean(e.get("text")) for e in mine) if t],
            "safe": safe_button(els, root)}


def known_dialog(els):
    """(name, safe button) of a known dialog of the menu map on top, or None."""
    import navigator
    _, dialogs = navigator.load_map()
    for name, d in dialogs.items():
        if any(d["marker"] in e["path"] for e in els if e.get("top")):
            btn = next((e for e in els if e.get("top") and e.get("on")
                        and e["path"].endswith(d["safe"])), None)
            return name, btn
    return None


def save(info, shot=None):
    """Screenshot (shot(): jpeg bytes or None) + buttons of a popup, in the popups folder.
    Returns the base path saved (without extension), or None if it couldn't be."""
    try:
        POPUP_DIR.mkdir(exist_ok=True)
        name = re.sub(r"\W+", "_", info["root"].replace("(Clone)", "")).strip("_")[:40]
        base = POPUP_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}_{name}"
        data = {k: v for k, v in info.items() if k != "safe"}
        data["safe"] = info["safe"]["path"] if info.get("safe") else None
        base.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
        jpg = shot() if shot else None
        if jpg:
            base.with_suffix(".jpg").write_bytes(jpg)
        return base
    except OSError:
        return None


def mod_shot():
    """The game's picture as jpeg bytes, through the mod ("shot"), or None."""
    import gamewin
    reply = gamewin.mod_send("shot 70", timeout=6.0)
    if not reply or not reply.startswith("ok "):
        return None
    try:
        return base64.b64decode(reply.split(" ", 2)[2])
    except (IndexError, ValueError):
        return None


def handle(els, press, log, shot=mod_shot, known=None):
    """For a stuck farm: answer a known dialog, or deal with an unknown popup. Returns
    "dialog" / "closed" (something was pressed), "unknown" (an unknown popup with no safe
    button: the caller pauses), or None (no popup)."""
    d = known_dialog(els)
    if d and d[1]:
        log(f"  {d[0]} was showing - {clean(d[1].get('text')) or d[1]['path'].split('/')[-1]}")
        press(d[1])
        return "dialog"
    ok = way_back.message_ok(els)      # 2.8: a message with only an OK: nothing to choose
    if ok:
        says = way_back.message_text(ok)
        log(f"  The game says \"{says}\" - OK" if says else "  A message with only an OK - closed it")
        press(ok)
        return "closed"
    info = find(els, known)
    if not info:
        return None
    if info["root"] not in seen:
        seen.add(info["root"])
        stats.event("popup", popup=info["root"].replace("(Clone)", ""), known=False)
        base = save(info, shot)
        texts = ", ".join(t for t in info["texts"][:8]) or "no text"
        log(f"  Unknown popup {info['root'].replace('(Clone)', '')}: {texts}"
            + (f" - saved in the popups folder ({base.name})" if base else ""), "warn")
    if info["safe"]:
        what = clean(info["safe"].get("text")) or info["safe"]["path"].split("/")[-1]
        log(f"  Closed it: {what}")
        press(info["safe"])
        return "closed"
    return "unknown"


__all__ = ["find", "handle", "save", "safe_button", "known_dialog", "known_markers",
           "POPUP_DIR"]
