"""Coin shop scan (1.9.1), without any UI: the game's shop items -> what's left, bought and sold out,
the saved scan with its ticks, and the numbers the Shops page shows.

A front end (the Tk page in farm_ui_shop.py today, a WebView page later) only calls:
    load() / save(store)              the saved scan + ticks (shops.json in the app folder)
    shops_view(store, sort, desc)     the shop list in one of SORTS' orders
    shop_view(store, key, show)       one shop's items, with its totals and the goal it adds up to
    toggle_tick(store, key, iname)    tick / untick an item (then save)
    put_shop(store, shop)             a shop just read by shop_scan.ShopScanner
Every view is plain dicts and lists (JSON-ready), so the page can be swapped without touching this.
"""
import json
import re
import time

import app_config

SCAN_FILE = app_config.APP_DIR / "shops.json"
UNLIMITED = 9_999        # a stock this big is "unlimited" (Summon / Friendship coin shops)
NOT_FOR_SALE = 9_999_999  # the price the game puts on items you can't buy here (Summon Coin shop)
SHOWS = ("not_bought", "sold_out", "all")
# the shop list's orders (1.9.2): key, label, its natural direction (True: biggest first)
SORTS = (("left", "Coins for all left", True), ("to_farm", "Coins still to farm", True),
         ("coins", "Coins owned", True), ("share", "Share you can buy", True),
         ("not_bought", "Items not bought", True), ("sold_out", "Items sold out", True),
         ("name", "Name", False), ("read", "Last read", True))

NUM_RE = re.compile(r"^[\d,]+$")
TIMER_RE = re.compile(r"^L?\d+\s*[dhmDHM]$")   # "3d", "L5d": time left on a time-limited item
AMOUNT_RE = re.compile(r"^[x×]\s*([\d,]+)$")


def _int(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).replace(",", "").strip()
    return int(s) if s.lstrip("-").isdigit() else None


# ---------- the game's data -> items ----------
def item_from_entry(e):
    """One `shopitems` entry (mod 1.3.2) -> an item:
    {"iname", "name", "price", "num", "max", "bought", "left", "sold_out", "unlimited", "timer",
     "coin", "type"} - left is None for an unlimited item."""
    f = e.get("fields") or {}
    texts = [str(t).replace(" ", " ").strip() for t in e.get("texts") or []]
    texts = [t for t in texts if t and t not in ("@", "ITEM NAME") and not t.startswith("sys.")]
    name = next((t for t in texts if not NUM_RE.match(t) and not TIMER_RE.match(t)
                 and not AMOUNT_RE.match(t) and not t.upper().startswith("MAX")), None)
    numbers = [_int(t) for t in texts if NUM_RE.match(t)]
    price = _int(f.get("saleValue")) or (numbers[0] if numbers else None)
    mx = _int(f.get("max_num")) or 0
    bought = _int(f.get("bougthnum")) or 0        # (sic) the game's own spelling
    if mx == 0 and f.get("purchaseType") == "ONCE":
        mx = 1                                    # lineup shops: once-only items say 0
    sold_out = bool(f.get("is_soldout"))
    unlimited = not sold_out and (mx == 0 or mx >= UNLIMITED)
    left = None if unlimited else (0 if sold_out else max(mx - bought, 0))
    return {
        "iname": f.get("iname") or name or f"#{e.get('i')}",
        "name": name or f.get("iname") or "?",
        "price": price,
        "num": _int(f.get("num")) or 1,
        "max": None if unlimited else mx,
        "bought": bought,
        "left": left,
        "sold_out": sold_out or left == 0,
        "unlimited": unlimited,
        "timer": next((t for t in texts if TIMER_RE.match(t)), ""),
        "coin": f.get("cost_iname") or f.get("saleType") or "",
        "type": f.get("shopItemType") or "",
    }


def parse_shopitems(reply):
    """The mod's "ok [...]" reply -> items (entries that aren't shop items are dropped)."""
    if not reply or not reply.startswith("ok "):
        raise RuntimeError(f"the shop's items couldn't be read ({(reply or 'no reply')[:60]})")
    try:
        entries = json.loads(reply[3:])
    except ValueError as e:
        raise RuntimeError(f"the shop's items came back unreadable ({e})") from None
    return [item_from_entry(e) for e in entries
            if isinstance(e, dict) and (e.get("fields") or {}).get("iname")]


def coin_name(title):
    """"Attack on Titan Coin Exchange Shop" -> "Attack on Titan Coin" (what a goal is named)."""
    name = re.sub(r"\s*Exchange\s+Shop$", "", title or "", flags=re.I).strip()
    if name and "coin" not in name.lower():
        name += " Coin"
    return name


def make_shop(title, coins, items, kind="coin"):
    """A read shop: its key is the coin it sells for (shop titles repeat across reprints)."""
    ids = [i["coin"] for i in items if i["coin"]]
    coin = max(set(ids), key=ids.count) if ids else ""
    key = coin if kind == "coin" and coin else re.sub(r"\W+", "_", (title or kind).lower())
    return {"key": key, "title": title or "?", "coin_id": coin, "coin_name": coin_name(title),
            "coins": _int(coins), "kind": kind, "items": items, "read_at": time.time()}


def parse_coin_list(reply):
    """The "Coins Owned" list (shopitems EventShopCoinList) -> [{"name", "owned"}]. Each entry
    reads "Go to Shop | <name> | <description> | Owned | <n>"."""
    if not reply or not reply.startswith("ok "):
        return []
    try:
        entries = json.loads(reply[3:])
    except ValueError:
        return []
    out = []
    for e in entries:
        texts = [str(t).replace(" ", " ").strip() for t in e.get("texts") or []]
        if "Owned" in texts and texts.index("Owned") + 1 < len(texts):
            owned = _int(texts[texts.index("Owned") + 1])
            names = [t for t in texts if t not in ("Go to Shop", "Owned") and _int(t) is None]
            if names and owned is not None:
                out.append({"name": names[0], "owned": owned})
    return out


def _words(s):
    stop = {"coin", "coins", "exchange", "shop", "shops", "the", "of"}
    return {w for w in re.findall(r"\w+", (s or "").lower()) if w not in stop}


def name_coins(store, coins):
    """Give each shop its coin's real name from the "Coins Owned" list ("Amestrian Coin" for the
    Fullmetal Alchemist shop). The list has no ids, so a coin is matched by its owned count (the
    shop window shows the same number) and shared words with the shop's title, then - one shop
    and one coin left over with the same count - by elimination. Shops nothing matches
    keep the name made from their title."""
    if not coins:
        return
    store["coin_list"] = coins
    shops, free = list(store["shops"]), list(coins)
    picks = {}
    for rule in ("count+words", "count-unique"):
        for shop in shops:
            if shop["key"] in picks:
                continue
            same = [c for c in free if c["owned"] == shop.get("coins")]
            if rule == "count+words":
                scored = sorted(((len(_words(c["name"]) & _words(shop["title"])), i)
                                 for i, c in enumerate(same)), reverse=True)
                hit = same[scored[0][1]] if scored and scored[0][0] > 0 else None
            else:   # what's left: one coin and one shop with that count
                others = [x for x in shops if x["key"] not in picks and x is not shop
                          and x.get("coins") == shop.get("coins")]
                hit = same[0] if len(same) == 1 and not others else None
            if hit:
                picks[shop["key"]] = hit["name"]
                free.remove(hit)
    for shop in shops:
        if shop["key"] in picks:
            shop["coin_name"] = picks[shop["key"]]


# ---------- the saved scan ----------
def empty():
    return {"v": 1, "scanned": None, "shops": [], "ticks": {}}


def load(path=None):
    try:
        d = json.loads((path or SCAN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    if not isinstance(d, dict) or not isinstance(d.get("shops"), list):
        return empty()
    d.setdefault("ticks", {})
    return d


def save(store, path=None):
    p = path or SCAN_FILE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def put_shop(store, shop):
    """Add or replace a shop (same key) and stamp the scan's time. Ticks on items that are
    gone from the shop are dropped."""
    store["shops"] = [s for s in store["shops"] if s["key"] != shop["key"]] + [shop]
    store["scanned"] = time.time()
    if store.get("coin_list"):
        name_coins(store, store["coin_list"])
    names = {i["iname"] for i in shop["items"]}
    if shop["key"] in store["ticks"]:
        store["ticks"][shop["key"]] = [n for n in store["ticks"][shop["key"]] if n in names]


def toggle_tick(store, key, iname):
    ticks = store["ticks"].setdefault(key, [])
    if iname in ticks:
        ticks.remove(iname)
    else:
        ticks.append(iname)
    return iname in ticks


def find(store, key):
    return next((s for s in store["shops"] if s["key"] == key), None)


# ---------- views ----------
def rest_cost(item):
    """Coins to buy all that's left of an item (None when unlimited or the price is unknown)."""
    if item["unlimited"] or item["price"] is None or item["left"] is None or \
            item["price"] >= NOT_FOR_SALE:
        return None
    return item["price"] * item["left"]


def shop_totals(shop):
    items = shop["items"]
    return {"items": len(items),
            "left_total": sum(rest_cost(i) or 0 for i in items),
            "not_bought": sum(1 for i in items if not i["bought"] and not i["sold_out"]),
            "sold_out": sum(1 for i in items if i["sold_out"])}


def scanned_text(store):
    if not store.get("scanned"):
        return "Not scanned yet"
    when = time.strftime("%b %d, %H:%M", time.localtime(store["scanned"]))
    n = len(store["shops"])
    return f"Saved scan from {when} · {n} shop{'s' * (n != 1)}"


def shops_view(store, sort="left", desc=True):
    """[{"key", "title", "coins", "left_total", "to_farm", "items", "not_bought", "sold_out",
    "share", "read_at"}]: share = coins owned / left_total (0..1, for the little bar); sorted by
    `sort` (SORTS), biggest first when desc. Ties keep the biggest left_total first."""
    out = []
    for s in store["shops"]:
        tot = shop_totals(s)
        coins = s.get("coins") or 0
        share = min(1.0, coins / tot["left_total"]) if tot["left_total"] else (1.0 if coins else 0)
        out.append({"key": s["key"], "title": s["title"], "coins": s.get("coins"),
                    "share": share, "to_farm": max(0, tot["left_total"] - coins),
                    "read_at": s.get("read_at") or 0, **tot})
    out.sort(key=lambda r: -r["left_total"])   # the tie-break, kept by the stable sort below
    pick = {"left": lambda r: r["left_total"], "to_farm": lambda r: r["to_farm"],
            "coins": lambda r: r["coins"] or 0, "share": lambda r: r["share"],
            "not_bought": lambda r: r["not_bought"], "sold_out": lambda r: r["sold_out"],
            "name": lambda r: r["title"].lower(), "read": lambda r: r["read_at"]}
    return sorted(out, key=pick.get(sort, pick["left"]), reverse=desc)


def shop_view(store, key, show="all"):
    """One shop for the page: {"title", "coins", "coin_name", "totals", "rows", "ticked_cost",
    "to_farm"}; rows are items with "rest" and "ticked", filtered by show (SHOWS)."""
    shop = find(store, key)
    if not shop:
        return None
    ticked = set(store["ticks"].get(key, []))
    rows = []
    for i in shop["items"]:
        if show == "not_bought" and (i["bought"] or i["sold_out"]):
            continue
        if show == "sold_out" and not i["sold_out"]:
            continue
        rows.append({**i, "rest": rest_cost(i), "ticked": i["iname"] in ticked})
    cost = sum(rest_cost(i) or 0 for i in shop["items"] if i["iname"] in ticked
               and not i["sold_out"])
    coins = shop.get("coins") or 0
    return {"key": key, "title": shop["title"], "coins": shop.get("coins"),
            "coin_name": shop["coin_name"], "totals": shop_totals(shop), "rows": rows,
            "ticked_cost": cost, "to_farm": max(0, cost - coins), "n_ticked": len(ticked)}


def fmt(n):
    return "-" if n is None else f"{n:,}"


__all__ = ["SCAN_FILE", "SHOWS", "SORTS", "NOT_FOR_SALE", "item_from_entry", "parse_shopitems",
           "parse_coin_list", "name_coins", "coin_name", "make_shop",
           "empty", "load", "save", "put_shop", "toggle_tick", "find", "rest_cost",
           "shop_totals", "scanned_text", "shops_view", "shop_view", "fmt"]
