"""Coin shop scan (1.9.1), without any UI: the game's shop items -> what's left, bought and sold out,
the saved scan with its ticks, and the numbers the Shops page shows.

A front end (the Tk page in farm_ui_shop.py today, a WebView page later) only calls:
    load() / save(store)              the saved scan + ticks (shops.json in the app folder)
    shops_view(store, sort, desc)     the shop list in one of SORTS' orders
    shop_view(store, key, show)       one shop's items, with its totals and the goal it adds up to
    toggle_tick(store, key, iname)    tick / untick an item (then save)
    put_shop(store, shop)             a shop just read by shop_scan.ShopScanner
    restock(store)                    refill daily / monthly stock since the scan (2.3)
    rename / hide / tick_everywhere / set_want / buy_plan   (2.3)
Every view is plain dicts and lists (JSON-ready), so the page can be swapped without touching this.
"""
import datetime
import json
import re
import time

import app_config

SCAN_FILE = app_config.APP_DIR / "shops.json"
UNLIMITED = 9_999        # a stock this big is "unlimited" (Summon / Friendship coin shops)
NOT_FOR_SALE = 9_999_999  # the price the game puts on items you can't buy here (Summon Coin shop)
SHOWS = ("not_bought", "sold_out", "daily", "all")
# the shop list's orders (1.9.2): key, label, its natural direction (True: biggest first)
SORTS = (("left", "Coins for all left", True), ("to_farm", "Goal coins", True),
         ("coins", "Coins owned", True), ("share", "Share you can buy", True),
         ("not_bought", "Items not bought", True), ("sold_out", "Items sold out", True),
         ("name", "Name", False), ("read", "Last read", True),
         ("goal", "Goal on this script", True))

PRICE_ICON = "ui_ItemPriceIcon"   # a coin's icon: the same picture in its shop and in Coins Owned
# Each shop's coin by its id, as the game names it in Coins Owned (read 2026-12-14). Wreath and
# Halloween coins are named a year after their shop ("Ouroboros 2021 Wreath" shop takes the
# "Ouroboros 2022 Wreath"), so a saved scan gets the right name without a rescan.
KNOWN_COINS = {
    "IT_EVENT_XMAS_WREATH": "Ouroboros Wreath",
    "IT_EVENT_XMAS_WREATH_2019": "Ouroboros 2020 Wreath",
    "IT_EVENT_XMAS_WREATH_2020": "Ouroboros 2021 Wreath",
    "IT_EVENT_XMAS_WREATH_2021": "Ouroboros 2022 Wreath",
    "IT_EVENT_XMAS_WREATH_2022": "Ouroboros Wreath 2022",
    "IT_EVENT_XMAS_WREATH_2023": "Ouroboros Wreath 2023",
    "IT_EVENT_HALLOWEEN_COIN": "Halloween Coin",
    "IT_EVENT_HALLOWEEN_2019_COIN": "Halloween 2020 Coin",
    "IT_EVENT_HALLOWEEN_2020_COIN": "Halloween 2021 Coin",
    "IT_EVENT_HALLOWEEN_2021_COIN": "Halloween 2022 Coin",
    "IT_EVENT_HALLOWEEN_2022_COIN": "Halloween Coin 2022",
    "IT_EVENT_HALLOWEEN_2023_COIN": "Halloween Coin 2023",
    "IT_EVENT_GUILDFORD_COIN": "Heretic Order Exchange Coin",
    "IT_EVENT_DARTAGNAN_CC_COIN": "Battle Dance Coin",
    "IT_EVENT_VETTEL_COIN": "Scarlet Flame Coin",
    "IT_EVENT_YUDIT_COIN": "Mechanical Coin",
    "IT_EVENT_VEDACOIN": "Veda Coins",
    "IT_EVENT_FRAISE_EVE_CC_COIN": "Letter from Lustburg",
    "IT_EVENT_SPORTS_COIN_2018": "Teona Points",
}
# when an item's stock comes back (the game's day changes at 00:00 GMT): "daily" items each day,
# "monthly" (the game's LIMITED) on the 1st, "once" never, "" (unlimited) has nothing to refill
RESETS = ("daily", "monthly", "once", "")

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
     "coin", "type", "reset", "icon"} - left is None for an unlimited item."""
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
    reset = "" if unlimited else "daily" if f.get("is_reset") else \
        "monthly" if f.get("purchaseType") == "LIMITED" else "once"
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
        "reset": reset,
        "icon": next((p for p in e.get("pics") or [] if str(p).startswith(PRICE_ICON)), ""),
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
    icons = [i.get("icon") for i in items if i.get("icon")]
    key = coin if kind == "coin" and coin else re.sub(r"\W+", "_", (title or kind).lower())
    return {"key": key, "title": title or "?", "coin_id": coin,
            "coin_name": KNOWN_COINS.get(coin) or coin_name(title),
            "icon": max(set(icons), key=icons.count) if icons else "",
            "coins": _int(coins), "kind": kind, "items": items, "read_at": time.time()}


def parse_coin_list(reply):
    """The "Coins Owned" list (shopitems EventShopCoinList) -> [{"name", "owned", "icon"}]. Each
    entry reads "Go to Shop | <name> | <description> | Owned | <n>"; most show the coin's icon."""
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
                icon = next((p for p in e.get("pics") or [] if str(p).startswith(PRICE_ICON)), "")
                out.append({"name": names[0], "owned": owned, "icon": icon})
    return out


def _words(s):
    stop = {"coin", "coins", "exchange", "shop", "shops", "the", "of"}
    return {w for w in re.findall(r"\w+", (s or "").lower()) if w not in stop}


def name_coins(store, coins):
    """Give each shop its coin's real name from the "Coins Owned" list ("Amestrian Coin" for the
    Fullmetal Alchemist shop). The list has no ids. A coin is matched by its icon (the shop's
    price icon is the same picture, 2.3); else by KNOWN_COINS; else by its owned count (the
    shop window shows the same number) and shared words with the shop's title, then - one shop
    and one coin left over with the same count - by elimination. Shops nothing matches
    keep the name made from their title."""
    if not coins:
        return
    store["coin_list"] = coins
    shops, free = list(store["shops"]), list(coins)
    picks = {}
    for shop in shops:
        hit = next((c for c in free if shop.get("icon") and c.get("icon") == shop["icon"]), None)
        if not hit and shop.get("coin_id") in KNOWN_COINS:
            hit = next((c for c in free if c["name"] == KNOWN_COINS[shop["coin_id"]]), None)
        if hit:
            picks[shop["key"]] = hit["name"]
            free.remove(hit)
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
    for s in d["shops"]:   # a scan saved before 2.3: the right name for a coin we know
        if s.get("coin_id") in KNOWN_COINS:
            s["coin_name"] = KNOWN_COINS[s["coin_id"]]
    restock(d)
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
    want = store.get("want", {}).get(shop["key"])
    if want:
        for n in [n for n in want if n not in names]:
            del want[n]


def toggle_tick(store, key, iname):
    ticks = store["ticks"].setdefault(key, [])
    if iname in ticks:
        ticks.remove(iname)
    else:
        ticks.append(iname)
    return iname in ticks


def find(store, key):
    return next((s for s in store["shops"] if s["key"] == key), None)


# ---------- stock coming back (2.3) ----------
def reset_times(now=None):
    """(the last daily reset, the last monthly reset) as epoch seconds: 00:00 GMT today and on
    the 1st of this month - the game's day changes at 00:00 GMT."""
    d = datetime.datetime.fromtimestamp(now or time.time(), datetime.timezone.utc)
    day = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return day.timestamp(), day.replace(day=1).timestamp()


def restock(store, now=None):
    """Refill what the game has refilled since each shop was read, so a new day or month needs
    no rescan: "daily" items after 00:00 GMT, "monthly" ones after the 1st. Lineup shops (Multi
    Coins) change their whole lineup instead, so they're left alone. True when anything changed."""
    now = now or time.time()
    day, month = reset_times(now)
    changed = False
    for s in store["shops"]:
        if s.get("kind", "coin") != "coin":
            continue
        since = s.get("stock_at") or s.get("read_at") or now
        if since >= day:
            continue
        for i in s["items"]:
            due = (i.get("reset") == "daily") or (i.get("reset") == "monthly" and since < month)
            if due and i.get("max") and (i["bought"] or i["sold_out"]):
                i.update(bought=0, left=i["max"], sold_out=False)
        s["stock_at"] = now
        changed = True
    return changed


# ---------- names, hiding, ticks across shops, amounts (2.3) ----------
def short_title(title):
    return re.sub(r"\s*(Coin\s+)?Exchange(\s+Shop)?$|\s+Coin Shops$", "", title or "").strip() or title


def shop_name(store, shop):
    """What the page calls a shop: its own name if one was given, else its title, shortened."""
    return (store.get("names") or {}).get(shop["key"]) or short_title(shop["title"])


def rename(store, key, name):
    """Give a shop its own name; a blank name goes back to the game's title."""
    names = store.setdefault("names", {})
    name = (name or "").strip()[:60]
    if name and find(store, key) and name != short_title(find(store, key)["title"]):
        names[key] = name
    else:
        names.pop(key, None)


def hide(store, key, on=True):
    hidden = store.setdefault("hidden", [])
    if on and key not in hidden:
        hidden.append(key)
    elif not on and key in hidden:
        hidden.remove(key)


def favourite(store, key, on=True):
    """2.7.2: put a shop in the page's Favourites, or take it out."""
    favs = store.setdefault("favs", [])
    if on and find(store, key) and key not in favs:
        favs.append(key)
    elif not on and key in favs:
        favs.remove(key)


def remove(store, key):
    """2.7: take a shop off the page, with its ticks, amounts, name and hidden mark. A scan that
    finds it in the game adds it again."""
    store["shops"] = [s for s in store["shops"] if s["key"] != key]
    for part in ("ticks", "want", "names"):
        store.setdefault(part, {}).pop(key, None)
    hide(store, key, False)
    favourite(store, key, False)


def sold_in(store, iname):
    """The keys of the shops that sell this item (sold out or not)."""
    return [s["key"] for s in store["shops"] if any(i["iname"] == iname for i in s["items"])]


def tick_everywhere(store, iname, on=None):
    """Tick (or untick) an item in every shop that sells it - sold-out ones stay unticked. With
    on=None it ticks it everywhere unless it's already ticked everywhere it can be. Returns on."""
    can = [s["key"] for s in store["shops"]
           if any(i["iname"] == iname and not i["sold_out"] for i in s["items"])]
    if on is None:
        on = not all(iname in store["ticks"].get(k, []) for k in can)
    for k in sold_in(store, iname):
        ticks = store["ticks"].setdefault(k, [])
        if on and k in can and iname not in ticks:
            ticks.append(iname)
        elif not on and iname in ticks:
            ticks.remove(iname)
    return on


def set_want(store, key, iname, n):
    """How many of a ticked item to buy (stop after n); None or more than the stock: all of it."""
    want = store.setdefault("want", {}).setdefault(key, {})
    n = _int(n)
    if n is None or n < 0:
        want.pop(iname, None)
    else:
        want[iname] = n


def want_of(store, key, item):
    """How many of an item the goal and a buy count: its "stop after" amount, never more than
    the stock (an unlimited item: its amount, else nothing)."""
    n = (store.get("want") or {}).get(key, {}).get(item["iname"])
    if item["sold_out"]:
        return 0
    if item["unlimited"]:
        return n or 0
    return item["left"] if n is None else min(n, item["left"])


def ticked_cost(store, key, shop=None):
    shop = shop or find(store, key)
    ticks = set(store["ticks"].get(key, []))
    return sum(want_of(store, key, i) * i["price"] for i in shop["items"]
               if i["iname"] in ticks and i["price"] is not None and i["price"] < NOT_FOR_SALE)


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
            # 2.8.1: with stock left - also what was bought in part
            "not_bought": sum(1 for i in items if not i["sold_out"]),
            "sold_out": sum(1 for i in items if i["sold_out"]),
            "daily": sum(1 for i in items if i.get("reset") == "daily")}


def scanned_text(store):
    if not store.get("scanned"):
        return "Not scanned yet"
    when = time.strftime("%b %d, %H:%M", time.localtime(store["scanned"]))
    n = len(store["shops"])
    return f"Saved scan from {when} · {n} shop{'s' * (n != 1)}"


def goal_left(goal, shop):
    """What a shop's coin goal still needs: its count less what's owned - the goal's own reading
    when it's newer than the shop's scan, else the coins the scan saw. None: no goal (or no
    number set on it)."""
    if not goal or not goal.get("count"):
        return None
    owned = goal.get("owned")
    if owned is None or (goal.get("seen") or 0) < (shop.get("read_at") or 0):
        owned = shop.get("coins") or 0
    return max(0, int(goal["count"]) - int(owned))


def shops_view(store, sort="left", desc=True, goals=None):
    """[{"key", "title", "name", "coins", "left_total", "to_farm", "items", "not_bought",
    "sold_out", "daily", "share", "read_at", "hidden", "ticked_cost"}]: share = coins owned /
    left_total (0..1, for the little bar); sorted by `sort` (SORTS), biggest first when desc. Ties
    keep the biggest left_total first. goals: the script's item goals ({name: goal}, 2.3.1) ->
    each row's "goal" (its count) and "goal_left" (goal_left); sorted by "goal", shops without
    a goal go last."""
    goals = goals or {}
    out = []
    hidden, favs = set(store.get("hidden") or []), set(store.get("favs") or [])
    for s in store["shops"]:
        tot = shop_totals(s)
        coins = s.get("coins") or 0
        share = min(1.0, coins / tot["left_total"]) if tot["left_total"] else (1.0 if coins else 0)
        out.append({"key": s["key"], "title": s["title"], "name": shop_name(store, s),
                    "coins": s.get("coins"), "share": share,
                    "to_farm": max(0, tot["left_total"] - coins),
                    "read_at": s.get("read_at") or 0, "hidden": s["key"] in hidden,
                    "fav": s["key"] in favs,
                    "ticked_cost": ticked_cost(store, s["key"], s), **tot})
        g = goals.get(s["coin_name"])
        out[-1]["goal"] = (g or {}).get("count") or None
        out[-1]["goal_left"] = goal_left(g, s)
    out.sort(key=lambda r: -r["left_total"])   # the tie-break, kept by the stable sort below
    pick = {"left": lambda r: r["left_total"], "to_farm": lambda r: r["to_farm"],
            "coins": lambda r: r["coins"] or 0, "share": lambda r: r["share"],
            "not_bought": lambda r: r["not_bought"], "sold_out": lambda r: r["sold_out"],
            "name": lambda r: r["name"].lower(), "read": lambda r: r["read_at"],
            "goal": lambda r: r["goal_left"] or 0}
    out = sorted(out, key=pick.get(sort, pick["left"]), reverse=desc)
    if sort == "goal":   # shops with no goal on this script: after the ones with one
        out = [r for r in out if r["goal_left"] is not None] + \
              [r for r in out if r["goal_left"] is None]
    return out


def shop_view(store, key, show="all"):
    """One shop for the page: {"title", "name", "coins", "coin_name", "totals", "rows",
    "ticked_cost", "to_farm", "hidden"}; rows are items with "rest", "ticked", "want" (how many
    the goal / a buy counts), "elsewhere" (other shops selling it) and "everywhere" (ticked in all
    of them), filtered by show (SHOWS)."""
    shop = find(store, key)
    if not shop:
        return None
    ticked = set(store["ticks"].get(key, []))
    wants = (store.get("want") or {}).get(key, {})
    sellers = {}
    for s in store["shops"]:
        for i in s["items"]:
            sellers.setdefault(i["iname"], []).append((s["key"], i["sold_out"]))
    rows = []
    for i in shop["items"]:
        if show == "not_bought" and i["sold_out"]:   # 2.8.1: bought in part: still some to buy
            continue
        if show == "sold_out" and not i["sold_out"]:
            continue
        if show == "daily" and i.get("reset") != "daily":
            continue
        can = [k for k, out in sellers.get(i["iname"], []) if not out]
        rows.append({**i, "rest": rest_cost(i), "ticked": i["iname"] in ticked,
                     "want": want_of(store, key, i), "capped": i["iname"] in wants,
                     "elsewhere": len(sellers.get(i["iname"], [])) - 1,
                     "everywhere": bool(can) and all(i["iname"] in store["ticks"].get(k, [])
                                                     for k in can)})
    cost = ticked_cost(store, key, shop)
    coins = shop.get("coins") or 0
    return {"key": key, "title": shop["title"], "name": shop_name(store, shop),
            "coins": shop.get("coins"), "kind": shop.get("kind", "coin"),
            "coin_name": shop["coin_name"], "totals": shop_totals(shop), "rows": rows,
            "ticked_cost": cost, "to_farm": max(0, cost - coins), "n_ticked": len(ticked),
            "hidden": key in (store.get("hidden") or [])}


def goals_all(store):
    """Every shop with something ticked: [{"key", "coin_name", "coins", "cost"}] - one item goal
    each (a goal across shops is one per coin)."""
    out = []
    for s in store["shops"]:
        cost = ticked_cost(store, s["key"], s)
        if cost:
            out.append({"key": s["key"], "coin_name": s["coin_name"], "coins": s.get("coins"),
                        "cost": cost})
    return out


def buy_plan(store, key):
    """What a buy in this shop would get, top of the shop first: {"rows": [{"iname", "name",
    "price", "num", "count", "cost", "afford"}], "cost", "coins", "short"}. count is the "stop
    after" amount (want_of); afford is how many of it the coins left after the rows above pay for,
    so short > 0 means the coins run out first."""
    shop = find(store, key)
    if not shop:
        return None
    ticks = set(store["ticks"].get(key, []))
    coins = shop.get("coins") or 0
    rows, left = [], coins
    for i in shop["items"]:
        n = want_of(store, key, i)
        if i["iname"] not in ticks or not n or i["price"] is None or i["price"] >= NOT_FOR_SALE:
            continue
        afford = min(n, left // i["price"]) if i["price"] else n
        left -= afford * i["price"]
        rows.append({"iname": i["iname"], "name": i["name"], "price": i["price"], "num": i["num"],
                     "count": n, "cost": n * i["price"], "afford": afford})
    cost = sum(r["cost"] for r in rows)
    return {"key": key, "name": shop_name(store, shop), "coin_name": shop["coin_name"],
            "rows": rows, "cost": cost, "coins": coins,
            "spend": coins - left, "short": sum(r["count"] - r["afford"] for r in rows)}


def fmt(n):
    return "-" if n is None else f"{n:,}"


__all__ = ["SCAN_FILE", "SHOWS", "SORTS", "NOT_FOR_SALE", "item_from_entry", "parse_shopitems",
           "parse_coin_list", "name_coins", "coin_name", "make_shop",
           "empty", "load", "save", "put_shop", "toggle_tick", "find", "rest_cost",
           "shop_totals", "scanned_text", "shops_view", "shop_view", "fmt", "KNOWN_COINS",
           "restock", "reset_times", "rename", "hide", "shop_name", "short_title", "sold_in",
           "tick_everywhere", "set_want", "want_of", "ticked_cost", "goals_all", "buy_plan",
           "goal_left"]
