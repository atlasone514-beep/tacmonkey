"""Coin shop scanner (1.9.1): open every shop in Shop > Coin Exchange Shop, read its items with the
mod's `shopitems` (1.3.2: real bought / max / sold-out numbers), close it, next.

Read-only. The only things it presses: the way to the list (Shop, answering Cancel to "Convert
Zeni items?", then Coin Exchange Shop), a shop's banner in the list, the list's scroll, and the
shop window's close (x). Never an item (that opens Confirm Exchange) and never a lineup shop's
Update (that can cost gems). See docs/shop-map.md for the screens.

The numbers and the saved scan are shop_model's; this file only talks to the game.
"""
import re

import gamewin
import shop_model
from genesis_farm import GenesisFarm
from mod_client import Stop

NEEDS_MOD = (1, 3, 2)
LIST_PART = "ShopListView/list/viewport/content/Node_"
LIST_SCROLL = (0.754, 0.536)          # a point on the list, for "scroll"
COIN_WINDOW = "EventShopBuyWindowNoupdate"
LINEUP_WINDOW = "ShopBuyWindow(Clone)"  # Multi Coins (and Anna's / Maria's ... - not scanned)
TITLE_AT = (0.25, 0.177)              # the coin shop window's title text
COINS_BUTTON = "EventShopWindow/window/eventcoinlist"   # "Coins Owned": every coin's real name
COINS_PART = "EventShopCoinList"
COINS_CLOSE = "EventShopCoinList(Clone)/CanvasBoundsPanel/window/btn_close"
CLOSE_END = "/window/btn_close"
NEVER = ("/updated", "btn_buy", "ShopBuyConfirmWindow")   # never pressed, whatever happens


def mod_version(status=None):
    """The running mod's version as a tuple ((0,) when unknown), from its ping reply."""
    parts = (status if status is not None else gamewin.mod_status() or "").split()
    try:
        return tuple(int(x) for x in parts[1].split("."))
    except (IndexError, ValueError):
        return (0,)


def mod_ready(status=None):
    return mod_version(status) >= NEEDS_MOD


class ShopScanner(GenesisFarm):
    """on_shop(shop) is called with each shop as soon as it's read (shop_model.make_shop), and
    on_coins([{"name", "owned"}]) with the "Coins Owned" list once (for the coins' real names)."""

    def __init__(self, log=print, stop=None, status=None, on_shop=None, on_coins=None):
        super().__init__(log=log, stop=stop, status=status)
        self.on_shop = on_shop or (lambda shop: None)
        self.on_coins = on_coins or (lambda coins: None)

    # ---------- the list ----------
    def window(self, els=None):
        """Which shop window is open: "coin", "lineup" or None."""
        paths = " ".join(e["path"] for e in (els if els is not None else self.elements()))
        if COIN_WINDOW in paths:
            return "coin"
        if LINEUP_WINDOW in paths:
            return "lineup"
        return None

    def nodes(self, els=None):
        """The shop banners showing in the list: {index: element}."""
        out = {}
        for e in els if els is not None else self.elements():
            m = re.search(re.escape(LIST_PART) + r"(\d+)$", e["path"])
            if m and e["top"] and e["on"] and 0.2 < e["y"] < 0.85:
                out[int(m.group(1))] = e
        return out

    def scroll(self, v):
        self.send(f"scroll {LIST_SCROLL[0]:.3f} {LIST_SCROLL[1]:.3f} {v:.3f}")
        self.sleep(0.6)

    # ---------- one shop ----------
    def press_safe(self, e, what):
        if any(n in e["path"] for n in NEVER):
            raise RuntimeError(f"refused to press {e['path']} ({what})")
        self.press(e, what)

    def open_shop(self, node):
        if self.window():
            raise RuntimeError("a shop window is already open")
        self.press_safe(node, "shop banner")
        kind = self.wait_for(self.window, 8)
        if not kind:
            raise RuntimeError("its shop window didn't open")
        self.sleep(1.0)   # its items fill in just after it shows
        return kind

    def title(self):
        texts = self.texts(self.inspect(TITLE_AT))
        return next((t for t in texts if t and not t.isdigit()), "")

    def read_open(self, kind, coins_text):
        part = COIN_WINDOW if kind == "coin" else LINEUP_WINDOW
        items = []
        for _ in range(3):
            items = shop_model.parse_shopitems(self.send(f"shopitems {part}", timeout=30))
            if items:
                break
            self.sleep(1.0)
        title = self.title() if kind == "coin" else ""
        return shop_model.make_shop(title or ("Multi Coins" if kind == "lineup" else ""),
                                    coins_text, items, kind)

    def close_shop(self):
        for _ in range(3):
            els = self.elements()
            btn = next((e for e in els if e["top"] and e["on"] and e["path"].endswith(CLOSE_END)
                        and (COIN_WINDOW in e["path"] or LINEUP_WINDOW in e["path"])), None)
            if not btn:
                if not self.window(els):
                    return
                self.sleep(0.5)
                continue
            self.press_safe(btn, "close")
            if self.wait_for(lambda: not self.window(), 6):
                self.sleep(0.4)
                return
        raise RuntimeError("the shop window didn't close")

    def read_coins(self):
        """"Coins Owned" (on the Coin Exchange list): every coin's name and count, then close."""
        btn = self.find(path_end=COINS_BUTTON)
        if not btn:
            return []
        self.press_safe(btn, "Coins Owned")
        if not self.wait_for(lambda: self.find(path_end=COINS_CLOSE), 6):
            return []
        self.sleep(0.8)
        coins = shop_model.parse_coin_list(self.send(f"shopitems {COINS_PART}", timeout=30))
        close = self.find(path_end=COINS_CLOSE)
        if close:
            self.press_safe(close, "close")
            self.wait_for(lambda: not self.find(path_end=COINS_CLOSE), 6)
            self.sleep(0.4)
        return coins

    def read_node(self, idx, node):
        """Open a banner, read its shop and close it again: the shop, or None if it couldn't
        be read."""
        try:
            kind = self.open_shop(node)
            shop = self.read_open(kind, node["text"])
        except RuntimeError as e:
            self.say(f"  Shop {idx + 1}: {e} - skipped", "bad")
            try:
                self.close_shop()
            except RuntimeError:
                pass
            if not self.nodes():       # 2.8: not on the shop list any more: back to it
                self.back_on_track("coin shops")
                self.settled(3.0)
            return None
        self.close_shop()
        shop["slot"] = idx   # its place in the Coin Exchange list (a buy opens it from there)
        tot = shop_model.shop_totals(shop)
        self.log(f"  {shop['title']}: {tot['items']} items, "
                 f"{tot['not_bought']} not bought, {tot['sold_out']} sold out")
        return shop

    # ---------- every shop ----------
    def scan(self):
        """Read every shop in the Coin Exchange list. Returns "Read." / "Stopped."."""
        if not mod_ready():
            raise RuntimeError("the shop scan needs TAC Auto Tap 1.3.2 or newer - close the game "
                               "and run the TACMonkey update")
        try:
            self.status("Shops: going to Coin Exchange")
            self.navigator.go("coin shops")
            self.settled(3.0)
            try:
                coins = self.read_coins()
            except RuntimeError as e:
                coins = []
                self.log(f"  (Coins Owned couldn't be read: {e} - coin names come from the "
                         "shop titles)")
            if coins:
                self.on_coins(coins)
            done, read = set(), 0
            for step in range(41):   # top to bottom; the list recycles ~7 banners
                self.scroll(1 - step / 40)
                for idx, node in sorted(self.nodes().items()):
                    if idx in done:
                        continue
                    done.add(idx)
                    shop = self.read_node(idx, node)
                    if not shop:
                        continue
                    read += 1
                    self.status(f"Shops: {read} read")
                    self.on_shop(shop)
                    self.scroll(1 - step / 40)   # closing can move the list
            self.log(f"Shop scan finished: {read} shop{'s' * (read != 1)} read.")
            return "Read."
        except Stop:
            return "Stopped."


# ---------- buying (2.3) ----------
# A coin shop's items sit in a grid that scrolls sideways (2 rows, ~3 columns on screen; the
# cells are reused, so a cell is known by its text "name | price | stock | @ | amount"). Tapping a
# cell opens Confirm Purchase: its amount ("1 個") with - / + and a slider, and Purchase. The game
# shows no result popup: the window closes and the stock / coins go down. Read 2026-12-14.
CELL = COIN_WINDOW + "(Clone)/CanvasBoundsPanel/window/layout/viewport/content/item(Clone)"
GRID_AT = (0.510, 0.455)          # a point on the item grid, for "scroll"
CONFIRM = "EventShopBuyConfirmWindow(Clone)/CanvasBoundsPanel/window/"
CONFIRM_ITEM = CONFIRM + "contents/left/item/item"   # its text: the item's name
CONFIRM_CLOSE = CONFIRM + "title/close"
AMOUNT_AT = (0.500, 0.726)        # .../slider_use/num: "1 個"
PLUS_AT, PLUS_END = (0.640, 0.788), "slider_use/select/plus"
MINUS_AT, MINUS_END = (0.355, 0.788), "slider_use/select/minus"
BUY_AT, BUY_END = (0.590, 0.906), "limited_item/btn_buy"
COINS_AT = (0.200, 0.265)         # the shop window's PaidCoin/Text_paid_coin_num


class ShopBuyer(ShopScanner):
    """Buys a shop's ticked items (shop_model.buy_plan rows: name, price, count) - the only part
    of TACMonkey that spends coins. Before every press it checks what's under the point (probe):
    the item's name in Confirm Purchase, the amount, then Purchase - anything else, it stops.
    on_shop(shop) gets the shop as it reads after buying."""

    def __init__(self, log=print, stop=None, status=None, on_shop=None, dry=False):
        super().__init__(log=log, stop=stop, status=status, on_shop=on_shop)
        self.dry = dry   # everything but Purchase: the amount is set, then the window closed

    # ---------- getting to the shop ----------
    def open_by_title(self, shop):
        """Open the shop from the Coin Exchange list: its saved place first, then any banner
        showing its coin count, then every banner (each opened and its title read)."""
        tried, coins = set(), str(shop.get("coins") or "")
        passes = (["slot"] if shop.get("slot") is not None else []) + ["coins", "any"]
        for want in passes:
            for step in range(41):
                self.scroll(1 - step / 40)
                for idx, node in sorted(self.nodes().items()):
                    if idx in tried or (want == "slot" and idx != shop["slot"]) or \
                            (want == "coins" and node["text"].replace(",", "").strip() != coins):
                        continue
                    tried.add(idx)
                    self.open_shop(node)
                    if self.title() == shop["title"]:
                        return True
                    self.close_shop()
                    self.scroll(1 - step / 40)
                if want == "slot" and shop["slot"] in tried:
                    break
        return False

    def cell(self, name, price):
        """The on-screen cell of an item: scroll the grid until it shows. (element, stock)"""
        head = f"{name} | {price} |"

        def look():
            for e in self.elements():
                if e["path"].endswith(CELL) and e["top"] and e["on"] and 0.08 < e["x"] < 0.92 \
                        and e["text"].replace("\xa0", " ").startswith(head):
                    return e
            return None
        for step in range(41):
            self.send(f"scroll {GRID_AT[0]:.3f} {GRID_AT[1]:.3f} {step / 40:.3f}")
            self.sleep(0.35)
            e = look()
            if e:
                self.sleep(0.3)
                e = look() or e
                parts = [x.strip() for x in e["text"].split("|")]
                stock = int(parts[2].replace(",", "")) if len(parts) > 2 and \
                    parts[2].replace(",", "").isdigit() else None
                return e, stock
        return None, None

    # ---------- Confirm Purchase ----------
    def under(self, at, end):
        """True when the point holds the element whose path ends with `end` (nothing pressed)."""
        r = self.probe(at) or ""
        return r.startswith("ok ") and r.replace(" (probe only)", "").rstrip().endswith(end)

    def press_at(self, at, end, what):
        if not self.under(at, end):
            raise RuntimeError(f"{what} isn't where it should be - nothing bought from here on")
        r = self.tap(at)
        if r.startswith("ok ") and "late" not in r and not r.rstrip().endswith(end):
            raise RuntimeError(f"pressed {r[3:]} instead of {what}")

    def amount(self):
        nums = [t for t in self.texts(self.inspect(AMOUNT_AT)) if t.replace(",", "").isdigit()]
        return int(nums[0].replace(",", "")) if nums else None

    def set_amount(self, n):
        """Press + / - until the amount reads n (the game stops at what the coins and stock
        allow). The amount it ends on."""
        cur = self.amount()
        for _ in range(n * 2 + 6):
            if cur is None or cur == n:
                break
            if cur < n:
                self.press_at(PLUS_AT, PLUS_END, "+")
            else:
                self.press_at(MINUS_AT, MINUS_END, "-")
            self.sleep(0.15)
            now = self.amount()
            if now == cur and cur < n:   # + does nothing more: that's the most it allows
                break
            cur = now
        return cur

    def confirm_open(self):
        return self.find(path_end=CONFIRM_CLOSE)

    def coins_now(self):
        nums = [t for t in self.texts(self.inspect(COINS_AT)) if t.replace(",", "").isdigit()]
        return int(nums[0].replace(",", "")) if nums else None

    def buy_one(self, row, coins):
        """Buy one ticked item: as many as asked, the stock and the coins allow. Coins spent."""
        name, price = row["name"], row["price"]
        e, stock = self.cell(name, price)
        if not e:
            self.say(f"  {name}: not found in the shop - skipped", "bad")
            return 0
        n = row["count"]
        if stock is not None and stock < 9_999:
            n = min(n, stock)
        if price:
            n = min(n, coins // price)
        if n <= 0:
            self.say(f"  {name}: {'sold out' if stock == 0 else 'not enough coins'} - skipped",
                     "bad")
            return 0
        self.press(e, name)
        if not self.wait_for(self.confirm_open, 6):
            raise RuntimeError(f"Confirm Purchase didn't open for {name}")
        self.settled(2.0)
        shown = self.find(path_end=CONFIRM_ITEM, usable=False)
        if not shown or shown["text"].replace("\xa0", " ").strip() != name:
            self.close_confirm()
            raise RuntimeError(f"Confirm Purchase shows {shown and shown['text']!r}, not {name}")
        got = self.set_amount(n)
        if not got:
            self.close_confirm()
            raise RuntimeError(f"couldn't read the amount for {name}")
        if got > n:
            self.close_confirm()
            raise RuntimeError(f"the amount for {name} went past {n}")
        if self.dry:
            if not self.under(BUY_AT, BUY_END):
                raise RuntimeError("Purchase isn't where it should be")
            self.log(f"  (dry run) would buy {name} x{got} for {got * price:,} coins")
            self.close_confirm()
            return 0
        self.press_at(BUY_AT, BUY_END, "Purchase")
        if not self.wait_for(lambda: not self.confirm_open(), 8):
            raise RuntimeError(f"Confirm Purchase didn't close after buying {name}")
        self.sleep(0.6)
        spent = got * price
        self.log(f"  Bought {name} x{got}" + (f" ({got * row['num']} pcs)" if row["num"] > 1 else "")
                 + f" for {spent:,} coins" + (f" - {row['count'] - got} short" if got < row["count"] else ""))
        return spent

    def close_confirm(self):
        btn = self.confirm_open()
        if btn:
            self.press(btn, "close")
            self.wait_for(lambda: not self.confirm_open(), 5)

    # ---------- the whole buy ----------
    def buy(self, shop, rows):
        """Buy rows (top of the shop first) in this saved shop. Returns why it ended."""
        if not mod_ready():
            raise RuntimeError("buying needs TAC Auto Tap 1.3.2 or newer")
        try:
            self.status(f"Shops: going to {shop['title']}")
            self.navigator.go("coin shops")
            self.settled(3.0)
            if not self.open_by_title(shop):
                raise RuntimeError(f"{shop['title']} isn't in the Coin Exchange list")
            coins = self.coins_now()
            if coins is None:
                coins = shop.get("coins") or 0
            spent, bought = 0, 0
            try:
                for row in rows:
                    self.status(f"Shops: buying {row['name']}")
                    got = self.buy_one(row, coins - spent)
                    spent += got
                    bought += bool(got)
            finally:
                try:   # what the shop says now, bought or stopped
                    fresh = self.read_open("coin", str(self.coins_now() or coins - spent))
                    fresh["slot"] = shop.get("slot")
                    self.on_shop(fresh)
                except (RuntimeError, Stop):
                    pass
            self.close_shop()
            self.log(f"Shop buy finished: {bought} item{'s' * (bought != 1)} bought "
                     f"for {spent:,} coins.")
            return "Bought." if bought else "Nothing bought."
        except Stop:   # Stop means stop: the screen is left as it is
            return "Stopped."


__all__ = ["ShopScanner", "ShopBuyer", "mod_ready", "mod_version", "NEEDS_MOD"]
