"""Tests of the Shops page's numbers (2.3, shop_model): coins matched to their shop by icon (a
wreath shop takes next year's wreath), daily / monthly restock without a rescan, the shop's own
name and hiding it, ticking an item in every shop, "stop after" amounts and the buy plan. No game.

    python tests/shop_test.py
"""
import datetime
import json
import os
import pathlib
import sys
import tempfile
import traceback

os.environ["TACMONKEY_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))

import shop_model as m  # noqa: E402
import shop_scan  # noqa: E402

UTC = datetime.timezone.utc


def entry(iname, name, price, mx, bought=0, coin="IT_EVENT_X", icon="ui_ItemPriceIcon_2_event1",
          ptype="LIMITED", daily=False, soldout=False):
    return {"fields": {"iname": iname, "cost_iname": coin, "saleValue": price, "max_num": mx,
                       "bougthnum": bought, "purchaseType": ptype, "is_reset": daily,
                       "is_soldout": soldout, "num": 1},
            "texts": [name, str(price), str(mx), "@", "1"],
            "pics": ["ui_Shop_listbase", icon]}


def shop(title, coin, icon, coins, *items):
    return m.make_shop(title, str(coins), [m.item_from_entry(e) for e in items])


def ts(y, mo, d, h=12):
    return datetime.datetime(y, mo, d, h, tzinfo=UTC).timestamp()


def t_wreath_coin_by_icon():
    st = m.empty()
    m.put_shop(st, shop("Ouroboros 2021 Wreath Exchange Shop", "", "", 0,
                        entry("A", "Apple", 5, 3, coin="IT_EVENT_NEW_WREATH", icon="ui_ItemPriceIcon_4_event54")))
    assert st["shops"][0]["coin_name"] == "Ouroboros 2021 Wreath Coin"   # the title's guess
    m.name_coins(st, [{"name": "Ouroboros 2021 Wreath", "owned": 0, "icon": "ui_ItemPriceIcon_3_event44"},
                      {"name": "Ouroboros 2022 Wreath", "owned": 0, "icon": "ui_ItemPriceIcon_4_event54"}])
    assert st["shops"][0]["coin_name"] == "Ouroboros 2022 Wreath", st["shops"][0]["coin_name"]


def t_known_coin_without_rescan():
    st = m.empty()
    s = shop("Ouroboros 2021 Wreath Exchange Shop", "", "", 0, entry("A", "Apple", 5, 3, coin="IT_EVENT_XMAS_WREATH_2021"))
    assert s["coin_name"] == "Ouroboros 2022 Wreath"
    s["coin_name"] = "Ouroboros 2021 Wreath Coin"   # as a 2.2.1 scan saved it
    m.put_shop(st, s)
    p = pathlib.Path(tempfile.mkdtemp()) / "shops.json"
    m.save(st, p)
    assert m.load(p)["shops"][0]["coin_name"] == "Ouroboros 2022 Wreath"


def t_reset_kinds():
    d = m.item_from_entry(entry("D", "Drops", 1, 5, daily=True))
    mo = m.item_from_entry(entry("M", "Monthly", 1, 5))
    o = m.item_from_entry(entry("O", "Once", 1, 1, ptype="ONCE"))
    u = m.item_from_entry(entry("U", "Unlimited", 1, 99999))
    assert (d["reset"], mo["reset"], o["reset"], u["reset"]) == ("daily", "monthly", "once", ""), \
        (d["reset"], mo["reset"], o["reset"], u["reset"])
    assert d["icon"] == "ui_ItemPriceIcon_2_event1"


def _bought_store(read_at):
    st = m.empty()
    s = shop("Harvest Coin Exchange Shop", "", "", 100,
             entry("D", "Drops", 1, 5, bought=5, daily=True),
             entry("M", "Monthly", 2, 4, bought=1),
             entry("O", "Once", 3, 1, bought=1, ptype="ONCE"))
    s["read_at"] = read_at
    m.put_shop(st, s)
    return st


def t_restock_daily_and_monthly():
    st = _bought_store(ts(2026, 12, 14, 10))
    assert not m.restock(st, ts(2026, 12, 14, 23))   # same game day: nothing
    assert m.restock(st, ts(2026, 12, 15, 1))        # a new day: daily items only
    it = {i["iname"]: i for i in st["shops"][0]["items"]}
    assert (it["D"]["left"], it["D"]["sold_out"]) == (5, False), it["D"]
    assert it["M"]["left"] == 3 and it["O"]["sold_out"], (it["M"], it["O"])
    assert m.restock(st, ts(2027, 1, 1, 0) + 60)      # the 1st: monthly too, once never
    it = {i["iname"]: i for i in st["shops"][0]["items"]}
    assert it["M"]["left"] == 4 and it["M"]["bought"] == 0, it["M"]
    assert it["O"]["sold_out"]


def t_restock_month_skipped_over():
    st = _bought_store(ts(2026, 11, 20))
    m.restock(st, ts(2026, 12, 3))
    it = {i["iname"]: i for i in st["shops"][0]["items"]}
    assert it["M"]["left"] == 4 and it["D"]["left"] == 5 and it["O"]["sold_out"]


def t_rename_hide_and_sort():
    st = m.empty()
    m.put_shop(st, shop("Attack on Titan Coin Exchange Shop", "", "", 5, entry("A", "Apple", 5, 3, coin="AOT")))
    m.put_shop(st, shop("Gintama Coin Exchange Shop", "", "", 5, entry("B", "Bread", 1, 3, coin="GT")))
    assert [r["name"] for r in m.shops_view(st, "name", False)] == ["Attack on Titan", "Gintama"]
    m.rename(st, "GT", "A Gin")
    assert [r["name"] for r in m.shops_view(st, "name", False)] == ["A Gin", "Attack on Titan"]
    m.rename(st, "GT", "  ")
    assert m.shop_view(st, "GT")["name"] == "Gintama"
    m.hide(st, "AOT")
    assert [r["hidden"] for r in m.shops_view(st, "name", False)] == [True, False]
    m.hide(st, "AOT", False)
    assert not st["hidden"]


def t_bought_in_part_is_not_bought():
    """2.8.1 (Asha): 5 of 30 bought showed only under All."""
    st = m.empty()
    m.put_shop(st, shop("Shop", "", "", 20, entry("A", "Apple", 5, 30, coin="C"),
                        entry("B", "Bread", 5, 3, coin="C"),
                        entry("D", "Dates", 5, 3, coin="C", soldout=True)))
    part = next(i for i in st["shops"][0]["items"] if i["iname"] == "A")
    part["bought"] = 5
    names = lambda show: [r["name"] for r in m.shop_view(st, "C", show)["rows"]]
    assert names("not_bought") == ["Apple", "Bread"] and names("sold_out") == ["Dates"]
    assert m.shops_view(st)[0]["not_bought"] == 2


def t_tick_everywhere():
    st = m.empty()
    m.put_shop(st, shop("One", "", "", 5, entry("APPLE", "Apple", 5, 3, coin="C1")))
    m.put_shop(st, shop("Two", "", "", 5, entry("APPLE", "Apple", 2, 3, coin="C2")))
    m.put_shop(st, shop("Three", "", "", 5, entry("APPLE", "Apple", 2, 3, coin="C3", soldout=True)))
    v = m.shop_view(st, "C1")["rows"][0]
    assert v["elsewhere"] == 2 and not v["everywhere"]
    assert m.tick_everywhere(st, "APPLE") is True
    assert st["ticks"] == {"C1": ["APPLE"], "C2": ["APPLE"], "C3": []}, st["ticks"]
    assert m.shop_view(st, "C2")["rows"][0]["everywhere"]
    assert [g["key"] for g in m.goals_all(st)] == ["C1", "C2"]
    assert m.tick_everywhere(st, "APPLE") is False
    assert not any(st["ticks"].values())


def t_amounts_and_buy_plan():
    st = m.empty()
    m.put_shop(st, shop("Shop", "", "", 20, entry("A", "Apple", 5, 3, coin="C"),
                        entry("B", "Bread", 4, 5, coin="C"), entry("Z", "Zinc", 1, 2, coin="C")))
    m.toggle_tick(st, "C", "A")
    m.toggle_tick(st, "C", "B")
    assert m.shop_view(st, "C")["ticked_cost"] == 15 + 20
    m.set_want(st, "C", "B", 2)      # stop after 2 breads
    v = m.shop_view(st, "C")
    assert v["ticked_cost"] == 15 + 8 and v["to_farm"] == 3, v
    m.set_want(st, "C", "B", 50)     # more than the stock: the stock
    assert m.shop_view(st, "C")["ticked_cost"] == 15 + 20
    m.set_want(st, "C", "B", 2)
    p = m.buy_plan(st, "C")
    assert [(r["iname"], r["count"], r["afford"]) for r in p["rows"]] == [("A", 3, 3), ("B", 2, 1)], p
    assert p["short"] == 1 and p["spend"] == 19 and p["cost"] == 23, p
    m.set_want(st, "C", "B", None)
    assert m.buy_plan(st, "C")["rows"][1]["count"] == 5


def t_old_scan_still_loads():
    old = {"v": 1, "scanned": 1, "ticks": {"K": ["A"]}, "shops": [
        {"key": "K", "title": "Old Coin Exchange Shop", "coin_id": "K", "coin_name": "Old Coin",
         "coins": 3, "kind": "coin", "read_at": 1, "items": [
             {"iname": "A", "name": "Apple", "price": 1, "num": 1, "max": 3, "bought": 1, "left": 2,
              "sold_out": False, "unlimited": False, "timer": "", "coin": "K", "type": "Item"}]}]}
    p = pathlib.Path(tempfile.mkdtemp()) / "shops.json"
    p.write_text(json.dumps(old), encoding="utf-8")
    st = m.load(p)
    assert st["shops"][0]["items"][0]["left"] == 2   # no reset kind known: left as it was
    v = m.shop_view(st, "K")
    assert v["ticked_cost"] == 2 and v["name"] == "Old" and m.shops_view(st)[0]["daily"] == 0


def t_goal_sort():
    st = m.empty()
    for key, coins in (("A", 100), ("B", 50), ("C", 10)):
        sh = shop(f"{key} Coin Exchange Shop", "", "", coins, entry("I" + key, "Item", 5, 3, coin=key))
        sh["read_at"] = 1000
        m.put_shop(st, sh)
    goals = {"A Coin": {"count": 500, "owned": 300, "seen": 2000},   # read after the scan: 200 left
             "C Coin": {"count": 40, "owned": 99, "seen": 10}}       # older than the scan: 40 - 10
    rows = m.shops_view(st, "goal", True, goals)
    assert [(r["key"], r["goal_left"]) for r in rows] == [("A", 200), ("C", 30), ("B", None)], rows
    rows = m.shops_view(st, "goal", False, goals)
    assert [r["key"] for r in rows] == ["C", "A", "B"]   # no goal stays last either way
    assert m.goal_left({"count": 5, "owned": 9, "seen": 2000}, st["shops"][0]) == 0
    assert m.goal_left({"count": 0}, st["shops"][0]) is None


# ---------- buying, on a fake shop window ----------
class FakeShop(shop_scan.ShopBuyer):
    """The coin shop window and its Confirm Purchase, as the mod shows them (2026-12-14)."""

    def __init__(self, items, coins, wrong_name=False, moved_buy=False):
        super().__init__(log=self.note)
        self.items = {n: dict(price=p, stock=st) for n, p, st in items}
        self.coins, self.open, self.amt, self.bought, self.lines = coins, None, 1, [], []
        self.wrong_name, self.moved_buy = wrong_name, moved_buy

    def note(self, m, tag=None):
        self.lines.append(m)

    def sleep(self, s):
        if self.stop.is_set():
            raise shop_scan.Stop()

    def settled(self, timeout=4.0, hold=0.3):
        return self.elements()

    def cells(self):
        return [{"path": "X/" + shop_scan.CELL, "x": 0.2 + 0.1 * k, "y": 0.455, "top": not self.open,
                 "on": True, "text": f"{n} | {it['price']} | {it['stock']} | @ | 1"}
                for k, (n, it) in enumerate(self.items.items())]

    def elements(self, usable=False):
        els = self.cells()
        if self.open:
            els += [{"path": "U/" + shop_scan.CONFIRM_CLOSE, "x": 0.666, "y": 0.144, "top": True, "on": True, "text": ""},
                    {"path": "U/" + shop_scan.CONFIRM_ITEM, "x": 0.5, "y": 0.593, "top": False, "on": True,
                     "text": "Something Else" if self.wrong_name else self.open}]
        return els

    def cap(self):
        it = self.items[self.open]
        return max(1, min(it["stock"], self.coins // it["price"]))

    def send(self, cmd, timeout=8.0):
        if self.stop.is_set():
            raise shop_scan.Stop()
        return "ok"

    def probe(self, p):
        p = tuple(p)
        if p == shop_scan.PLUS_AT:
            return "ok contents/left/item/content/" + shop_scan.PLUS_END + " (probe only)"
        if p == shop_scan.MINUS_AT:
            return "ok contents/left/item/content/" + shop_scan.MINUS_END + " (probe only)"
        if p == shop_scan.BUY_AT and not self.moved_buy:
            return "ok window/contents/left/item/content/" + shop_scan.BUY_END + " (probe only)"
        return "ok somewhere/else (probe only)"

    def inspect(self, p):
        if tuple(p) == shop_scan.AMOUNT_AT:
            return f"ok ||| slider_use/num :: x pics=[ui_Dialog_inline_bk, text:{self.amt}, text:個]"
        if tuple(p) == shop_scan.COINS_AT:
            return f"ok ||| PaidCoin/Text_paid_coin_num :: x pics=[text:{self.coins}]"
        return "ok"

    def tap(self, p):
        p = tuple(p)
        if not self.open:
            cell = next(e for e in self.cells() if (e["x"], e["y"]) == p)
            self.open, self.amt = cell["text"].split(" | ")[0], 1
            return "ok item(Clone)"
        if p == (0.666, 0.144):
            self.open = None
            return "ok title/close"
        if p == shop_scan.PLUS_AT:
            self.amt = min(self.amt + 1, self.cap())
            return "ok " + shop_scan.PLUS_END
        if p == shop_scan.MINUS_AT:
            self.amt = max(1, self.amt - 1)
            return "ok " + shop_scan.MINUS_END
        if p == shop_scan.BUY_AT:
            it = self.items[self.open]
            it["stock"] -= self.amt
            self.coins -= self.amt * it["price"]
            self.bought.append((self.open, self.amt))
            self.open = None
            return "ok " + shop_scan.BUY_END
        raise AssertionError(f"tapped {p}")


def row(name, price, count, num=1):
    return {"name": name, "price": price, "count": count, "num": num}


def t_buy_amounts_stock_and_coins():
    g = FakeShop([("Apple", 50, 30), ("Bread", 100, 2), ("Cake", 1000, 9)], coins=1500)
    assert g.buy_one(row("Apple", 50, 3), g.coins) == 150     # stop after 3
    assert g.buy_one(row("Bread", 100, 5), g.coins) == 200    # only 2 in stock
    assert g.buy_one(row("Cake", 1000, 9), g.coins) == 1000   # coins for 1
    assert g.bought == [("Apple", 3), ("Bread", 2), ("Cake", 1)], g.bought
    assert g.coins == 150 and g.buy_one(row("Cake", 1000, 1), g.coins) == 0
    assert any("Cake x1" in x and "8 short" in x for x in g.lines), g.lines


def t_buy_refuses_wrong_item():
    g = FakeShop([("Apple", 50, 30)], coins=500, wrong_name=True)
    try:
        g.buy_one(row("Apple", 50, 1), g.coins)
        raise AssertionError("bought the wrong item")
    except RuntimeError as e:
        assert "not Apple" in str(e), e
    assert not g.bought and not g.open   # closed again, nothing bought


def t_buy_refuses_when_purchase_moved():
    g = FakeShop([("Apple", 50, 30)], coins=500, moved_buy=True)
    try:
        g.buy_one(row("Apple", 50, 2), g.coins)
        raise AssertionError("pressed something that isn't Purchase")
    except RuntimeError as e:
        assert "Purchase isn't where" in str(e), e
    assert not g.bought


def t_buy_item_not_in_shop():
    g = FakeShop([("Apple", 50, 30)], coins=500)
    assert g.buy_one(row("Pear", 50, 1), g.coins) == 0 and not g.bought
    assert any("not found" in x for x in g.lines)


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("t_")]
    bad = 0
    for n, f in tests:
        try:
            f()
            print("ok  ", n)
        except Exception:
            bad += 1
            print("FAIL", n)
            traceback.print_exc()
    print(f"{len(tests) - bad}/{len(tests)} passed")
    sys.exit(1 if bad else 0)
