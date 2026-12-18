"""The gem guard: one check before every press, so nothing the farms run can spend gems, coins or
items by mistake (2.0; the step engine's press() goes through it - flow.py).

Hard never: buying, summoning, exchanging, a shop's Update. No step can allow these.
Soft: OK / Confirm / Decide - refused unless the step names that button in its `allow` (the
open-slots Confirm, the Vision Clear Reward's OK ...), since the same words confirm a purchase.
Unlock / Recover / Use are soft too (2.5): they spend an unlock, gems on stamina, or an item.
A recorded chore (chores.py) allows only the exact buttons it was recorded pressing, and reads
the popup first: one that mentions gems is refused even then (2.5.2: Zeni, coins, items and
stamina may be spent by a chore - the player said so; gems never).

The one thing that buys on purpose - the Shops page's Buy ticked (2.3, shop_scan.ShopBuyer) -
stays outside the engine with its own checks (the setting, the item's name, the amount, a
probe before each press), so nothing here ever needs a way round the hard list.
"""
import re

# last part of the path (lowercase) containing one of these, or a path holding one of the parts
HARD_ENDS = ("buy", "purchase", "summon", "gacha", "exchange", "updated")
HARD_PARTS = ("ShopBuyConfirmWindow", "ExchangeConfirm", "GachaConfirm")
HARD_TEXTS = {"buy", "purchase", "summon", "exchange", "update", "購入", "交換", "召喚", "ガチャ",
              "更新"}
SOFT_TEXTS = {"ok", "ｏｋ", "confirm", "decide", "yes", "決定", "はい", "unlock", "recover", "use",
              "解放", "回復", "使用"}
SOFT_END = re.compile(r"(^|[_\-])(ok|decide|confirm|yes|unlock|recover|use)([_\-]|$)")


def clean(t):
    return re.sub(r"\s+", " ", str(t or "").replace("\xa0", " ")).strip()


def hard(e):
    """Why `e` could spend something (Buy, Summon, Exchange, Update ...), or None. Only a chore
    step the player allowed by hand (2.6) may press one, and never on a popup about gems."""
    path = str(e.get("path") or "")
    end = path.rsplit("/", 1)[-1].lower()
    text = clean(e.get("text")).lower()
    if any(h in end for h in HARD_ENDS) or any(p in path for p in HARD_PARTS):
        return f"'{end}' could spend something"
    if text in HARD_TEXTS:
        return f"its text '{clean(e.get('text'))}' could spend something"
    return None


def refuse(e, allow=(), spend_ok=False):
    """Why `e` (an element of the mod's list) must not be pressed, or None if it may be.
    spend_ok: a Buy-type button the player allowed for this one step (chores, 2.6)."""
    path = str(e.get("path") or "")
    end = path.rsplit("/", 1)[-1].lower()
    text = clean(e.get("text")).lower()
    why = hard(e)
    if why and not spend_ok:
        return why
    if why:
        return None
    if SOFT_END.search(end) or text in SOFT_TEXTS:
        if not any(path.endswith(a) or clean(e.get("text")) == a for a in allow):
            return f"'{clean(e.get('text')) or end}' confirms something this step didn't expect"
    return None


# what a popup says when pressing its OK costs something (chores.py reads it with "texts")
PRICE_WORDS = re.compile(r"\bgems?\b|\bprice\b|\bcost|\bspend|\bconsume|\bpurchase|\bbuy\b|"
                         r"\bzeni\b|\bcoins?\b|ジェム|幻晶石|消費|購入|価格|ゼニー", re.I)


GEM_WORDS = re.compile(r"\bgems?\b|ジェム|幻晶石", re.I)
# a picture's name that may be the gem icon (names join words with _, so no \b here)
GEM_PICS = re.compile(r"gem|jewel|幻晶", re.I)


def gem_picture(pics):
    """The gem-like picture name in a list of picture names (an inspect reply), or ""."""
    m = GEM_PICS.search(str(pics or ""))
    return m.group(0) if m else ""


def spends_gems(texts):
    """The word in a popup's text that says it's about gems, or "" (what a chore refuses)."""
    m = GEM_WORDS.search(clean(texts))
    return m.group(0) if m else ""


def costs_something(texts):
    """The words in a popup's text that say pressing its OK spends something, or ""."""
    m = PRICE_WORDS.search(clean(texts))
    return m.group(0) if m else ""


def refuse_probe(reply):
    """Why a tap at a spot must not happen, from the mod's probe of that spot (the objects under
    it, as one text), or None."""
    low = str(reply or "").lower()
    for h in ("btn_buy", "purchase", "summon", "gacha", "/updated", "shopbuyconfirmwindow"):
        if h in low:
            return f"'{h}' is under that spot"
    return None
