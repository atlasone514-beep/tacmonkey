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
            self.close_shop()
            return None
        self.close_shop()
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


__all__ = ["ShopScanner", "mod_ready", "mod_version", "NEEDS_MOD"]
