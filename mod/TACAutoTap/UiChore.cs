// 1.3.4: what TACMonkey's chores need beyond a press - every row of a list with its game id,
// scrolling straight to one row, holding a button, setting a slider, typing into a field.
//
//   rows FX FY        -> ok {"list", "h" (sideways list), "pos" (0..1 as `scroll` takes it),
//                        "rows": [{"i" (child index), "id" (what tells the row from the others: a
//                        game id, else "pic:<its own picture>"; "" if nothing sets it apart),
//                        "name" (its object name), "text"}]} - every active row, on screen or not
//   showrow FX FY I   -> scroll the list under the point so its child I is in the middle (or as
//                        near as the list goes): ok <the new position>
//   hold FX FY SECS   -> press what's at the point and keep it down SECS (at most 10) - a long
//                        press, or a + that counts up while held; no click at the end
//   slide FX FY V     -> the slider under the point to V (0..1 of its range): ok <its value>
//   type FX FY "TEXT" -> the text field under the point gets TEXT (a JSON string: non-ASCII as
//                        \uXXXX), as if typed and confirmed: ok
// The row id: the row's own object name when it is one ("quest_ev_get_new_unit_kakera_10(Clone)"
// -> "quest_ev_get_new_unit_kakera_10"), else the first id-like text field ("iname", "...Id") of
// the row's game components, one level into their data.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using BF = Il2CppSystem.Reflection.BindingFlags;

namespace TACAutoTap;

internal static class UiChore
{
    private const BF Fields = BF.Instance | BF.Public | BF.NonPublic;
    private static readonly Regex IdLike = new(@"^[A-Za-z][A-Za-z0-9]*(_[A-Za-z0-9]+)+$");
    private static readonly Regex Generic = new(@"^(item|row|cell|node|entry|element|listitem|\w*item)\d*$",
                                                RegexOptions.IgnoreCase);

    internal static Vector2 At(string fx, string fy) =>
        new(float.Parse(fx, CultureInfo.InvariantCulture) * Screen.width,
            (1f - float.Parse(fy, CultureInfo.InvariantCulture)) * Screen.height);

    private static GameObject HitAt(Vector2 pos)
    {
        var es = EventSystem.current;
        if (es == null) return null;
        var results = new Il2CppSystem.Collections.Generic.List<RaycastResult>();
        es.RaycastAll(new PointerEventData(es) { position = pos }, results);
        return results.Count > 0 ? results[0].gameObject : null;
    }

    private static ScrollRect ListAt(Vector2 pos, out string why)
    {
        why = "";
        var hit = HitAt(pos);
        if (hit == null) { why = "notfound nothing under the point"; return null; }
        var sr = hit.GetComponentInParent<ScrollRect>();
        if (sr == null || sr.content == null) { why = $"notfound no list at {TapRunner.PathOfPublic(hit)}"; return null; }
        return sr;
    }

    // ---------- the row's game id ----------
    // A key that tells this row from the others in its list: its own name when that looks like a
    // game id, else an id in its game data, else one of its pictures (a banner's art) - the
    // first of these that no other row shares. "" when nothing sets it apart (go by its text).
    internal static string RowId(GameObject row)
    {
        if (row == null || row.transform.parent == null) return "";
        return RowIds(row.transform.parent).TryGetValue(row.transform.GetSiblingIndex(), out var id) ? id : "";
    }

    internal static Dictionary<int, string> RowIds(Transform content)
    {
        var rows = new List<(int i, string own, string data, List<string> pics)>();
        var seen = new Dictionary<string, int>();
        void Count(string k) { if (k != "") seen[k] = seen.TryGetValue(k, out var n) ? n + 1 : 1; }
        for (int i = 0; i < content.childCount; i++)
        {
            var child = content.GetChild(i).gameObject;
            if (!child.activeSelf) continue;
            var own = child.name.Replace("(Clone)", "").Trim();
            if (!IdLike.IsMatch(own) || Generic.IsMatch(own)) own = "";
            var data = DataId(child);
            var pics = new List<string>();
            foreach (var img in child.GetComponentsInChildren<Image>())
                if (img != null && img.enabled && img.sprite != null && !pics.Contains("pic:" + img.sprite.name))
                    pics.Add("pic:" + img.sprite.name);
            rows.Add((i, own, data, pics));
            Count("own:" + own); Count("data:" + data);
            foreach (var pic in pics) Count(pic);
        }
        var ids = new Dictionary<int, string>();
        foreach (var r in rows)
        {
            if (r.own != "" && seen["own:" + r.own] == 1) ids[r.i] = r.own;
            else if (r.data != "" && seen["data:" + r.data] == 1) ids[r.i] = r.data;
            else ids[r.i] = r.pics.FirstOrDefault(pic => seen[pic] == 1) ?? "";
        }
        return ids;
    }

    private static string DataId(GameObject row)
    {
        try
        {
            foreach (var c in row.GetComponentsInChildren<Component>(true))
            {
                if (c == null) continue;
                var type = c.GetIl2CppType();
                var ns = type.Namespace ?? "";
                if (ns.StartsWith("UnityEngine") || ns.StartsWith("TMPro")) continue;
                var id = IdIn(c.Cast<Il2CppSystem.Object>(), type, 2);
                if (id != "") return id;
            }
        }
        catch
        {
            // a row whose data can't be read this way: no id
        }
        return "";
    }

    private static string IdIn(Il2CppSystem.Object obj, Il2CppSystem.Type type, int depth)
    {
        string second = "";
        for (var t = type; t != null; t = t.BaseType)
        {
            var full = t.FullName ?? "";
            if (full.StartsWith("UnityEngine.") || full == "System.Object") break;
            foreach (var f in t.GetFields(Fields | BF.DeclaredOnly))
            {
                try
                {
                    var ft = f.FieldType;
                    var fname = ft.FullName ?? "";
                    if (fname == "System.String")
                    {
                        var v = f.GetValue(obj)?.ToString() ?? "";
                        if (!IdLike.IsMatch(v)) continue;
                        var n = f.Name.ToLowerInvariant();
                        if (n.Contains("iname") || n.EndsWith("id") || n.Contains("questid")) return v;
                        if (second == "") second = v;
                    }
                    else if (depth > 1 && !ft.IsValueType && !fname.StartsWith("UnityEngine.") &&
                             !fname.StartsWith("System.") && !fname.StartsWith("Il2CppSystem."))
                    {
                        var v = f.GetValue(obj);
                        if (v == null) continue;
                        var inner = IdIn(v, v.GetIl2CppType(), depth - 1);
                        if (inner != "") return inner;
                    }
                }
                catch
                {
                    // unreadable field: skip
                }
            }
        }
        return depth > 1 ? second : "";
    }

    // ---------- rows / showrow ----------
    public static string Rows(Vector2 pos)
    {
        var sr = ListAt(pos, out var why);
        if (sr == null) return why;
        var content = sr.content;
        var sb = new StringBuilder("ok {\"list\":").Append(UiQuery.JsonPublic(TapRunner.PathOfPublic(sr.gameObject)))
            .Append(",\"h\":").Append(sr.vertical ? "false" : "true")
            .Append(",\"pos\":").Append(F(sr.vertical ? sr.verticalNormalizedPosition : sr.horizontalNormalizedPosition))
            .Append(",\"rows\":[");
        var first = true;
        var ids = RowIds(content);
        for (int i = 0; i < content.childCount; i++)
        {
            var child = content.GetChild(i).gameObject;
            if (!child.activeSelf) continue;
            if (!first) sb.Append(',');
            first = false;
            sb.Append("{\"i\":").Append(i)
              .Append(",\"id\":").Append(UiQuery.JsonPublic(ids.TryGetValue(i, out var id) ? id : ""))
              .Append(",\"name\":").Append(UiQuery.JsonPublic(child.name))
              .Append(",\"text\":").Append(UiQuery.JsonPublic(UiQuery.LabelOfPublic(child))).Append('}');
        }
        return sb.Append("]}").ToString();
    }

    public static string ShowRow(Vector2 pos, int index)
    {
        var sr = ListAt(pos, out var why);
        if (sr == null) return why;
        var content = sr.content;
        if (index < 0 || index >= content.childCount) return $"notfound no row {index}";
        var row = content.GetChild(index).GetComponent<RectTransform>();
        var view = sr.viewport != null ? sr.viewport : sr.GetComponent<RectTransform>();
        var cc = new Il2CppStructArray<Vector3>(4);
        var rc = new Il2CppStructArray<Vector3>(4);
        var vc = new Il2CppStructArray<Vector3>(4);
        content.GetWorldCorners(cc);
        row.GetWorldCorners(rc);
        view.GetWorldCorners(vc);
        sr.StopMovement();
        float v;
        if (sr.vertical)
        {
            float top = cc[1].y, height = cc[1].y - cc[0].y, viewH = vc[1].y - vc[0].y;
            var from = top - (rc[0].y + rc[1].y) / 2f;          // the row's middle, down from the top
            var room = height - viewH;
            var f = room <= 0 ? 0f : Mathf.Clamp01((from - viewH / 2f) / room);
            v = 1f - f;
            sr.verticalNormalizedPosition = v;
        }
        else
        {
            float left = cc[0].x, width = cc[2].x - cc[0].x, viewW = vc[2].x - vc[0].x;
            var from = (rc[0].x + rc[2].x) / 2f - left;
            var room = width - viewW;
            v = room <= 0 ? 0f : Mathf.Clamp01((from - viewW / 2f) / room);
            sr.horizontalNormalizedPosition = v;
        }
        return "ok " + F(v);
    }

    // ---------- hold ----------
    internal static IEnumerator Hold(Request req)
    {
        var p = req.Line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        GameObject pressed = null;
        PointerEventData ped = null;
        try
        {
            if (p.Length < 4) throw new ArgumentException("usage: hold FX FY SECS");
            var pos = At(p[1], p[2]);
            var es = EventSystem.current;
            if (es == null) { req.Reply = "nohandler no EventSystem"; req.Done.Set(); yield break; }
            ped = new PointerEventData(es) { position = pos, pressPosition = pos, button = PointerEventData.InputButton.Left };
            var results = new Il2CppSystem.Collections.Generic.List<RaycastResult>();
            es.RaycastAll(ped, results);
            if (results.Count == 0) { req.Reply = "nohandler nothing under the point"; req.Done.Set(); yield break; }
            ped.pointerCurrentRaycast = results[0];
            ped.pointerPressRaycast = results[0];
            pressed = ExecuteEvents.ExecuteHierarchy(results[0].gameObject, ped, ExecuteEvents.pointerDownHandler);
            // 1.3.5: a button that only takes clicks is pressed too (as Unity's input module does)
            if (pressed == null) pressed = ExecuteEvents.GetEventHandler<IPointerClickHandler>(results[0].gameObject);
            if (pressed == null) { req.Reply = $"nohandler {TapRunner.PathOfPublic(results[0].gameObject)} takes no presses"; req.Done.Set(); yield break; }
            ped.pointerPress = pressed;
            ped.rawPointerPress = results[0].gameObject;
            ped.eligibleForClick = true;
        }
        catch (Exception e)
        {
            req.Reply = $"err {e.GetType().Name}: {e.Message}";
            req.Done.Set();
            yield break;
        }
        var secs = Mathf.Clamp(float.Parse(p[3], CultureInfo.InvariantCulture), 0.05f, 10f);
        yield return new WaitForSecondsRealtime(secs);
        try
        {
            ExecuteEvents.Execute(pressed, ped, ExecuteEvents.pointerUpHandler);
            // 1.3.5: letting go clicks, as a finger does (Unity's input module: up, then a click
            // when the click handler under the finger is still the one pressed). A Confirm held
            // for 0.7 s while recording never went through without it.
            var clicked = false;
            var now = new Il2CppSystem.Collections.Generic.List<RaycastResult>();
            EventSystem.current?.RaycastAll(ped, now);
            if (now.Count > 0 && ped.eligibleForClick)
            {
                var click = ExecuteEvents.GetEventHandler<IPointerClickHandler>(now[0].gameObject);
                if (click != null && click.Pointer == pressed.Pointer)
                {
                    ped.clickCount = 1;
                    ped.clickTime = Time.unscaledTime;
                    ExecuteEvents.Execute(click, ped, ExecuteEvents.pointerClickHandler);
                    clicked = true;
                }
            }
            req.Reply = $"ok {TapRunner.PathOfPublic(pressed)}" + (clicked ? " clicked" : "");
        }
        catch (Exception e)
        {
            req.Reply = $"err {e.GetType().Name}: {e.Message}";
        }
        req.Done.Set();
    }

    // ---------- slide / type ----------
    public static string Slide(Vector2 pos, float v)
    {
        var hit = HitAt(pos);
        if (hit == null) return "notfound nothing under the point";
        var s = hit.GetComponentInParent<Slider>();
        if (s == null) return $"notfound no slider at {TapRunner.PathOfPublic(hit)}";
        if (!s.interactable) return "blocked the slider is off";
        s.normalizedValue = Mathf.Clamp01(v);
        return "ok " + F(s.value);
    }

    public static string Type(Vector2 pos, string json)
    {
        var hit = HitAt(pos);
        if (hit == null) return "notfound nothing under the point";
        var text = Unjson(json);
        if (text == null) return "err the text must be a JSON string";
        var f = hit.GetComponentInParent<InputField>();
        if (f != null)
        {
            if (!f.interactable) return "blocked the field is off";
            f.text = text;
            f.onEndEdit?.Invoke(text);
            return "ok";
        }
        var t = hit.GetComponentInParent<TMPro.TMP_InputField>();
        if (t != null)
        {
            if (!t.interactable) return "blocked the field is off";
            t.text = text;
            t.onEndEdit?.Invoke(text);
            return "ok";
        }
        return $"notfound no text field at {TapRunner.PathOfPublic(hit)}";
    }

    // a JSON string ("..." with \" \\ \n \uXXXX) -> its text, or null
    internal static string Unjson(string s)
    {
        s = (s ?? "").Trim();
        if (s.Length < 2 || s[0] != '"' || s[^1] != '"') return null;
        var sb = new StringBuilder();
        for (int i = 1; i < s.Length - 1; i++)
        {
            var c = s[i];
            if (c != '\\') { sb.Append(c); continue; }
            if (++i >= s.Length - 1) return null;
            switch (s[i])
            {
                case 'n': sb.Append('\n'); break;
                case 't': sb.Append('\t'); break;
                case 'u':
                    if (i + 4 >= s.Length - 1 + 1) return null;
                    sb.Append((char)Convert.ToInt32(s.Substring(i + 1, 4), 16));
                    i += 4;
                    break;
                default: sb.Append(s[i]); break;
            }
        }
        return sb.Length > 200 ? sb.ToString(0, 200) : sb.ToString();
    }

    internal static string F(float v) => v.ToString("0.0000", CultureInfo.InvariantCulture);
}
