// "shopitems PART" for TAC Auto Tap (1.3.2): every item of a shop list, read from the game's own
// shop item objects, as one JSON array. Read-only: it presses nothing and changes nothing.
//
// The older "itemsof" dump stays exactly as it was (the farm's readers depend on its text). It
// can't show these numbers: it prints boxed Il2Cpp values with ToString(), so every int reads
// 1613118144. Here each field is unboxed by its type, so bought / max / sold out come out right.
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Il2CppInterop.Runtime;
using UnityEngine;
using UnityEngine.UI;
using BF = Il2CppSystem.Reflection.BindingFlags;

namespace TACAutoTap;

internal static class UiShop
{
    private const BF Fields = BF.Instance | BF.Public | BF.NonPublic | BF.DeclaredOnly;
    private const int MostFields = 60;

    /// The list (ScrollRect) whose path contains PART: one JSON object per active entry,
    /// {"i", "kind", "comp", "fields": {...}, "texts": [...], "pics": [...]}.
    public static string ShopItems(string part)
    {
        foreach (var o in Object.FindObjectsOfType(Il2CppType.Of<ScrollRect>()))
        {
            var sr = o.TryCast<ScrollRect>();
            if (sr == null || !sr.isActiveAndEnabled || sr.content == null) continue;
            if (TapRunner.PathOfPublic(sr.content.gameObject).Contains(part) ||
                TapRunner.PathOfPublic(sr.gameObject).Contains(part))
                return "ok " + List(sr.content);
        }
        return $"notfound no list matching {part}";
    }

    private static string List(Transform content)
    {
        var sb = new StringBuilder("[");
        var first = true;
        for (int i = 0; i < content.childCount; i++)
        {
            var child = content.GetChild(i).gameObject;
            if (!child.activeSelf) continue;
            if (!first) sb.Append(',');
            first = false;
            Entry(sb, child, i);
        }
        return sb.Append(']').ToString();
    }

    private static void Entry(StringBuilder sb, GameObject go, int i)
    {
        // the shop item: the first component holding a field whose type ends in "ShopItem"
        // (EventShopBuyList.mEventShopItem, ShopBuyList.mShopItem, LimitedShopBuyList.mLimitedShopItem)
        Il2CppSystem.Object item = null;
        string comp = "", kind = "";
        foreach (var c in go.GetComponentsInChildren<Component>(true))
        {
            if (c == null) continue;
            var type = c.GetIl2CppType();
            var ns = type.Namespace ?? "";
            if (ns.StartsWith("UnityEngine") || ns.StartsWith("TMPro")) continue;
            for (var t = type; t != null && item == null; t = t.BaseType)
            {
                var full = t.FullName ?? "";
                if (full.StartsWith("UnityEngine.") || full == "System.Object") break;
                foreach (var f in t.GetFields(Fields))
                {
                    try
                    {
                        if (!(f.FieldType.Name ?? "").EndsWith("ShopItem")) continue;
                        var v = f.GetValue(c.Cast<Il2CppSystem.Object>());
                        if (v == null) continue;
                        item = v;
                        comp = type.Name;
                        kind = v.GetIl2CppType().Name;
                        break;
                    }
                    catch
                    {
                        // a field that can't be read this way: try the next
                    }
                }
            }
            if (item != null) break;
        }

        sb.Append("{\"i\":").Append(i)
          .Append(",\"kind\":").Append(Json(kind))
          .Append(",\"comp\":").Append(Json(comp))
          .Append(",\"fields\":{");
        if (item != null) Values(sb, item, item.GetIl2CppType(), "", 2);
        sb.Append("},\"texts\":[");
        // only what's visible (active objects, enabled texts), in order, repeats kept:
        // a price of 100 next to a stock of 100 is two texts
        var firstText = true;
        foreach (var txt in go.GetComponentsInChildren<Text>(false))
        {
            if (txt == null || !txt.enabled || string.IsNullOrWhiteSpace(txt.text)) continue;
            if (!firstText) sb.Append(',');
            firstText = false;
            sb.Append(Json(txt.text.Replace('\n', ' ').Trim()));
        }
        sb.Append("],\"pics\":[");
        var pics = new List<string>();
        foreach (var img in go.GetComponentsInChildren<Image>(false))
            if (img != null && img.enabled && img.sprite != null && !pics.Contains(img.sprite.name))
                pics.Add(img.sprite.name);
        sb.Append(string.Join(",", pics.ConvertAll(Json))).Append("]}");
    }

    /// The object's simple fields (numbers, true/false, enums, strings) as JSON members, through
    /// its base types; one level into plain data objects, named "outer.inner".
    private static int Values(StringBuilder sb, Il2CppSystem.Object obj, Il2CppSystem.Type type,
                              string prefix, int depth, int count = 0)
    {
        for (var t = type; t != null && count < MostFields; t = t.BaseType)
        {
            var full = t.FullName ?? "";
            if (full.StartsWith("UnityEngine.") || full == "System.Object") break;
            foreach (var f in t.GetFields(Fields))
            {
                if (count >= MostFields) break;
                try
                {
                    var ft = f.FieldType;
                    var fname = ft.FullName ?? "";
                    var v = f.GetValue(obj);
                    if (v == null) continue;
                    var value = Value(v, ft, fname);
                    if (value != null)
                    {
                        if (count > 0) sb.Append(',');
                        sb.Append(Json(prefix + f.Name)).Append(':').Append(value);
                        count++;
                    }
                    else if (depth > 1 && !ft.IsValueType && !fname.StartsWith("UnityEngine.")
                             && !fname.StartsWith("System.") && !fname.StartsWith("Il2CppSystem."))
                    {
                        count = Values(sb, v, v.GetIl2CppType(), prefix + f.Name + ".", depth - 1, count);
                    }
                }
                catch
                {
                    // some fields can't be read this way - skip them
                }
            }
        }
        return count;
    }

    /// One field's value as JSON, or null when it isn't a simple value.
    private static string Value(Il2CppSystem.Object v, Il2CppSystem.Type ft, string fname)
    {
        var inv = CultureInfo.InvariantCulture;
        switch (fname)
        {
            case "System.Int32": return v.Unbox<int>().ToString(inv);
            case "System.Int64": return v.Unbox<long>().ToString(inv);
            case "System.Int16": return v.Unbox<short>().ToString(inv);
            case "System.UInt32": return v.Unbox<uint>().ToString(inv);
            case "System.UInt16": return v.Unbox<ushort>().ToString(inv);
            case "System.Byte": return v.Unbox<byte>().ToString(inv);
            case "System.SByte": return v.Unbox<sbyte>().ToString(inv);
            case "System.Boolean": return v.Unbox<bool>() ? "true" : "false";
            case "System.Single":
            {
                var x = v.Unbox<float>();
                return float.IsFinite(x) ? x.ToString("R", inv) : "null";
            }
            case "System.Double":
            {
                var x = v.Unbox<double>();
                return double.IsFinite(x) ? x.ToString("R", inv) : "null";
            }
            case "System.String": return Json(v.ToString());
        }
        return ft.IsEnum ? Json(v.ToString()) : null;
    }

    private static string Json(string s)
    {
        var sb = new StringBuilder("\"");
        foreach (var c in s ?? "")
        {
            switch (c)
            {
                case '"': sb.Append("\\\""); break;
                case '\\': sb.Append("\\\\"); break;
                default:
                    sb.Append(c < 0x20 ? ' ' : c);
                    break;
            }
        }
        return sb.Append('"').ToString();
    }
}
