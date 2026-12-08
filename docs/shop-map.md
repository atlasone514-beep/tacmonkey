# The game's shops, as the TAC Auto Tap mod sees them

This map comes from a navigation-only walk on 2026-12-08, with mod 1.3.1 and the game at 1765x993. Nothing was bought or refreshed. Every shop in the Coin Exchange list was opened, read and closed.

## Getting there

| Step | Tap (path end) | Notes |
|---|---|---|
| Home → Shop | `HomeBG/HomeBGUI/CanvasBoundsPanel/shop/normalshop` | Asks "Convert Zeni items to Zeni?" every time: answer `Btn_Cancel` |
| Shop side menu | `ShopMenu(Clone)/shop_shop` · `shop_limited` · `shop_coin` · `shop_kakera` | Shops · Secret Shop · Coin Exchange Shop · Soul Exchange Shop. The same menu shows on every shop screen. `shop_shop` asks the Zeni question again. |
| Leave | `…/window/Bottom/back` (coin list), `…/window/back` (secret shop) | Goes back to home |

## Screens

**Coin Exchange list**: `EVENT_SRPG_SHOP/…/EventShopWindow`
- `window/ShopListView/list/viewport/content/Node_N` is one entry per shop, 34 on this account (Node_0 to Node_33). The node's text is the coins owned.
- The list recycles about 7 cells. Scroll it with `scroll 0.754 0.536 V`, where V=1 is the top and 0 the bottom.
- `itemsof ShopListView` gives each entry's banner sprite (`Banner_EventShop_083_00`; reprints share `Banner_EventShop_139_01`) and its coin text.
- `window/eventcoinlist` "Coins Owned" opens `EventShopCoinList`. `itemsof EventShopCoinList` gives **every coin in one read**: its in-game name, description and Owned count (34 coins, each with a "Go to Shop" button). Use this to name coins and count them.

**A coin shop**: `EventShopBuyWindowNoupdate(Clone)` (33 of the 34 shops)
- Title text: `inspect 0.25 0.177` → `window/Title/TitleText`, e.g. "Attack on Titan Coin Exchange Shop".
- Coins owned: `inspect 0.2 0.266` → `window/PaidCoin/Text_paid_coin_num` (GameParameter EVENTCOIN_POSSESSION).
- **`itemsof EventShopBuyWindowNoupdate` gives every item in one read, with no scrolling** (73 for AOT, though only 8 cells show on screen). Each item has:
  - `EventShopBuyList.mEventShopItem<iname=IT_TB_KAKUSEI_04, cost_iname=IT_EVENT_AOT_COIN, shopItemType=Item|ConceptCard, purchaseType=LIMITED, saleType=EventCoin, …>`
  - its texts: name, cost, stock left ("MAX 24 個"), "@", amount per buy (×N)
  - a timer text ("3d") when the item is time-limited
- The on-screen cell text via `list` reads `name | cost | stock | @ | amount`.
- Close: `window/btn_close` (`tap 0.926 0.176`). There are `prev`/`next` page buttons, which aren't needed because itemsof reads everything.
- **Never tap an item cell**: it opens `ShopBuyConfirmWindow` (Confirm Exchange), whose `btn_buy` "Exchange" spends coins. Its close is `title/close`.

**Rotating lineup shops**: `ShopBuyWindow(Clone)`
- Used by Multi Coins (the last coin shop, Node_33), Anna's / Maria's / Louise's Shop (`buy_normal` / `buy_tabi` / `buy_kimagure`), and the Soul Exchange "Exchange for Items" (`KakeraShopWindow/window/layout/buy`).
- `mShopItem<iname, saleType=MultiCoin|Gold|PiecePoint, purchaseType=ONCE|LIMITED>`. The cell text has no stock count, only `name | cost | @ | amount`.
- Coins: `window/coin/Text_coin` (SHOP_MAINCOST_AMOUNT).
- **`window/updated` "Update" refreshes the lineup (it may cost gems). A scanner must never press it.** Close: `window/btn_close` (0.955 0.158).

**Secret Shop**: `LIMITED_SRPG_SHOP/…/LimitedShopWindow`
- A list like the coin list (`Node_N`, the text is the time left, e.g. "L5d") → `LimitedShopBuyWindow(Clone)` → `mLimitedShopItem<iname, saleType=Gold, purchaseType=LIMITED>`.
- Each cell reads `name | cost | stock | @ | amount | 5D`.

## Bought vs not bought

- **The game has the answer.** Every shop item object carries `max_num`, `bougthnum` (sic), `is_soldout`, `num`, `saleValue`, `step` and `discount`.
- **Mod 1.3.1 can't read it.** `UiInspect.FieldValues` prints boxed primitives with `ToString()`, so every int comes out as `1613118144` and every bool as `True`. It needs an unbox per type (`Unbox<int>()` and so on). Also:
  - `Describe` lists pictures and texts from hidden children: `GetComponentsInChildren(true)` with only an `enabled` check. That's why every item lists `ui_Shop_2_soldout`. It should check `activeInHierarchy`.
  - `Add` drops repeated texts, so a stock of 100 next to a price of 100 disappears (Reiner Soul Shard). It should keep repeats.
- **What works without the fix:** in coin shops, "stock left" from the cell text, where 0 = sold out. "Bought" is only known against a full stock: the first scan, or the sheet's Stock column. Lineup shops show no stock at all.
- **With the fix (a mod 1.3.2):** bought = `bougthnum`, left = `max_num - bougthnum`, sold out = `is_soldout`, for every shop type.

## Numbers checked against the TAC Shops sheet

For a shop nothing was bought from, the sum of cost × stock left equals the sheet's "Total" exactly:
- Macross 287,875
- Mei Fang Halloween 171,725
- Celliers 73,950
- Aswald 73,950
- Fraise & Eve 99,700
- Ines 172,675

AOT reads 308,975 against the sheet's 317,775: 2 items there are sold out on this account.

Shops with unlimited items (Summon Coin, Friendship Coin) show a huge "stock". Treat `sys.SHOP_BUY_INFINITE_PURCHASE` or an absurd stock as unlimited.

## Shop ↔ coin ids seen

The coins below are in the Coin Exchange list's order:

| Shop | Coin id |
|---|---|
| Spirit Festival | IT_EVENT_INES_CC_COIN |
| Fullmetal Alchemist | IT_EVENT_FA_COIN |
| Attack on Titan | IT_EVENT_AOT_COIN |
| Macross Frontier | IT_EVENT_MCF_COIN |
| Gintama | IT_EVENT_GT_01_COIN |
| Tokyo Revengers | IT_EVENT_TRS_01_COIN |
| Jujutsu Kaisen | IT_EVENT_JK_01_COIN |
| Halloween Coin 2022 | IT_EVENT_HALLOWEEN_2022_COIN |
| Summon Coin | IT_US_SUMMONS_01 |
| Halloween Coin 2023 | IT_EVENT_HALLOWEEN_2023_COIN |
| Crystal | IT_EVENT_CELLIERS_CC_COIN |
| Eternal Darkness | IT_EVENT_ASUWADO_CC_COIN |
| TAC Coin | IT_EVENT_MISSION_COIN |
| Magic Stone | IT_EVENT_DUNG_COIN |
| Seven Deadly Sins | IT_EVENT_TS_COIN |
| Teona Points | IT_EVENT_SPORTS_COIN_2018 |
| Technique Master | IT_EVENT_RIMA_EVENT_COIN |
| Shayna's Fan | IT_EVENT_INAZUMA_COIN |
| Veda (異層塔) | IT_EVENT_VEDACOIN |
| Armed Dance | IT_EVENT_DARTAGNAN_CC_COIN |
| Black and White Bear | IT_EVENT_GLANZ_CC_COIN |
| EX Coin | IT_US_EXCOIN |
| Scarlet Flame | IT_EVENT_VETTEL_COIN |
| Fierce Battle | IT_EVENT_GEKITOU_G_COIN_TSP_01 |
| Vision | IT_EVENT_TS_SELL_COIN |
| Mechanical | IT_EVENT_YUDIT_COIN |
| Halloween 2019 | IT_EVENT_HALLOWEEN_2019_COIN |
| Halloween 2021 (named so in the list) | IT_EVENT_HALLOWEEN_2020_COIN |
| Halloween 2022 | IT_EVENT_HALLOWEEN_2021_COIN |
| Halloween | IT_EVENT_HALLOWEEN_COIN |
| Heretic Order | IT_EVENT_GUILDFORD_COIN |
| Letter from Lustburg | IT_EVENT_FRAISE_EVE_CC_COIN |
| Friendship | IT_EVENT_FRIEND_COIN |
| Multi Coins | lineup shop (MultiCoin) |

Note the off-by-one in the game's Halloween shop titles: the Halloween 2021 shop sells for the 2020 coin, and the Halloween 2022 shop for the 2021 coin.
