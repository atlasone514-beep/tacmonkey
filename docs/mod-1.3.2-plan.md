# Mod 1.3.2 plan: read what's bought in the game's shops

**Goal.** For every shop item, read:
- how many have been bought;
- how many are left;
- whether it's sold out;
- the price;

straight from the game's own item object. This works for coin shops, lineup shops (Multi Coins, Anna's / Maria's / Louise's, Soul exchange) and the Secret Shop. See docs/shop-map.md for where these screens are.

## Why 1.3.1 can't

Each shop cell has a component (`EventShopBuyList`, `ShopBuyList`, `LimitedShopBuyList`) holding the item:
- `mEventShopItem`, `mShopItem` or `mLimitedShopItem`;
- with fields `max_num`, `bougthnum` (the game's spelling), `is_soldout`, `num`, `saleValue`, `step`, `discount`, `start`, `end`, `iname`, `cost_iname`, `saleType`, `purchaseType`, `shopItemType`.

`UiInspect.FieldValues` reads those fields but turns the boxed value into text with `ToString()`. On Il2CppInterop that prints the box, not the number. So every int shows as `1613118144` and every bool as `True`. Enums and strings already come out right (`saleType=EventCoin`, `iname=TS_AOT_01`).

Two smaller problems in the same reader:
- **Hidden pictures and texts are listed.** `GetComponentsInChildren(true)` only checks `enabled`, so every cell lists `ui_Shop_2_soldout`.
- **Repeats are dropped.** `Add` skips a text already seen, so a stock of 100 next to a price of 100 disappears.

## The change: one new command, the old ones untouched

The farm's parsers read the current output of `itemsof`, `items`, `inspect` and `list`, and depend on its exact text and order:
- results-screen drops (`item_goal.parse_drops`);
- quest loot (`parse_loot`);
- the Genesis map;
- event scans.

Changing those outputs risks breaking farming. So 1.3.2 **adds** a command and leaves them as they are:

```
shopitems PART      (PART = a piece of the shop list's path, like itemsof)
-> ok [{"i":0,"kind":"EventShopItem","iname":"TS_AOT_01","coin":"IT_EVENT_AOT_COIN",
        "name":"Victorious Crimson Arrow","price":300,"num":1,"max":24,"bought":0,
        "soldout":false,"purchase":"LIMITED","sale":"EventCoin","type":"ConceptCard",
        "step":0,"discount":0,"end":0,"texts":["Victorious Crimson Arrow","300","24","@","1"]}, ...]
```

**Where it goes:** `UiInspect.ShopItems(part)`, wired in `Plugin.Handle`. About 80 lines:
1. **Find the list.** Find the ScrollRect whose path contains PART, the same way `ItemsOf` does.
2. **Find each cell's item.** For each active child of the list, take the first component that has a field whose type name ends in `ShopItem`.
3. **Read the fields with a typed reader.** `Value(Il2CppSystem.Object v, Il2CppSystem.Type t)`:
   - `System.Int32` → `v.Unbox<int>()`, and the same for Int64, Int16, Byte, Single, Double and Boolean;
   - enums and strings → `ToString()`, as now;
   - anything else → skipped.
4. **Read the visible texts.** Only from objects with `activeInHierarchy`, in hierarchy order, keeping repeats. "name" is the first visible text that isn't the ITEM NAME placeholder.
5. **Return JSON** with the same escaping as `UiQuery.Json`. The reply is one line; a 134-item shop is about 40 KB, which fits.

Read-only: no taps, no state changes. `Version` → "1.3.2" in Plugin.cs.

**Left out on purpose:** fixing `FieldValues` itself for `itemsof`. It would turn the garbage numbers into real ones, but it also drops every field that is 0/False, which changes the text the farm's parsers read. That can come later, with the parsers retested.

## Things to confirm in the game (read-only)

| Question | How |
|---|---|
| Is `max` the total and `bought` the count bought (left = max − bought), or is `max` already "left"? | AOT: Victorious Crimson Arrow shows MAX 24. Compare it with max/bought. Unicorn of Wrath shows sold out. |
| Which field is the price shown: `saleValue`, or a cost list? | AOT prices 300 / 5000 / 7500 on screen |
| Step pricing: Reiner Soul Shard appears twice (100 for 5, then 200 for 100) | Read both entries' step and max |
| Lineup shops: `purchase=ONCE` with `bought` 0/1 or `soldout` | Multi Coins, Anna's: buy nothing, just compare with the screen |
| Unlimited items (Summon / Friendship coin) | max = 0 or a huge number → "unlimited" |
| Time-limited items | `end` as a timestamp vs the "3d" shown |

## App side (with the shop scanner)

- **Versions:** `app_config.MOD_VERSION = "1.3.2"`. release/build.py already checks that it matches Plugin.cs.
- **Fallback:** the scanner sends `shopitems` when `ping` says 1.3.2 or later. Otherwise it falls back to what 1.3.1 gives (the stock left from the cell text, 0 = sold out), and the Bought column shows "–".
- **Releasing:** the release manifest's `mod_version` changes, so the update asks people to close the game once (the 1.8.3 rule). Setup puts the new TACAutoTap.dll in `BepInEx\plugins`. BepInEx itself is unchanged.

## Testing

1. **Build** with the game's bundled SDK: `DOTNET=…\TAC Auto Mod\tools\dotnet-sdk-8.0.428\dotnet.exe`, `dotnet build mod/TACAutoTap -c Release -p:Game=D:\Games\TagatameLauncher\TagatameRebuild`.
2. **Install by hand, with your OK.** Close the game, keep `TACAutoTap.dll` 1.3.1 as `.bak`, copy the new one into `BepInEx\plugins`, then start the game.
3. **Shops:** Coin Exchange → AOT → `shopitems EventShopBuyWindowNoupdate`. Check 5 items and the sold-out ones against the screen, then Multi Coins, Anna's and a Secret Shop.
4. **Nothing else changed:**
   - `ping`, `list`, `click`;
   - `itemsof droplist` on a results screen (item goals);
   - an event scan;
   - the Genesis map read;
   - the 1.9 logic checks.
5. **If anything's off,** put the 1.3.1 dll back. That's one file.

The steps that touch the game folder or need the game closed come with a heads-up first.
