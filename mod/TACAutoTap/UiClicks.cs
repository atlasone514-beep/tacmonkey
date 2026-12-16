using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace TACAutoTap;

// 1.3.3: notes the player's own presses, for TACMonkey's chore recorder.
//
// What was pressed comes from the game's own input module (its pointer data for the mouse: what
// its raycast hit as the button went down, and the object that took the press), so it is exactly
// what the game saw. Looking at the spot again ourselves is NOT the same: the game reacts to the
// press in that frame, and a button it hides then leaves whatever was behind it (on the title,
// Menu gave the background picture). Read in the frame of the press, or the next one if this
// runs before the input module.
//
// The mod's own taps go straight to the EventSystem, not through Input, so they are never noted.
//
//   clicks [N] -> "ok [JSON]": the notes after number N (all kept ones without N), oldest first.
//   A press:  {"n", "kind":"down", "frame", "t", "x", "y",
//              "path"  - the object that took the press, named as `list` and `tap` name it
//                        (so playback finds it again); "" if nothing there takes presses,
//              "full"  - the same, with every parent (path keeps the last 7 names),
//              "text"  - its visible text (often "" - most buttons are icons),
//              "pic"   - its picture's name (the icon), "list" / "row" - the scroll list it is in
//                        and the text of the list entry holding it ("" when not in a list)}
//   A drag:   {"n", "kind":"drag", "frame", "t", "x", "y" (where it was let go), "fx", "fy"
//              (where it started), "list" - the list it moved (a scroll), or ""}
//   A drag always comes after the press it started with (same spot, the note before it): the
//   recorder reads the two as one scroll, not a press.
internal static class Clicks
{
    private const int Keep = 64;
    private static readonly List<KeyValuePair<int, string>> Notes = new();
    private static int _seq;
    private static bool _down, _failed;
    private static int _pending;   // frames left to read the input module's view of the press
    private static Vector2 _downAt;
    private static string _dragList = "";

    internal static void Poll()
    {
        if (_failed) return;
        try
        {
            if (_pending > 0 && Pressed(_pending == 1)) _pending = 0;
            else if (_pending > 0) _pending--;
            if (Input.GetMouseButtonDown(0)) Down(Input.mousePosition);
            if (_down && Input.GetMouseButtonUp(0)) Up(Input.mousePosition);
        }
        catch (Exception e)
        {
            _failed = true;   // (no legacy input in this build of the game): say so once, stop trying
            Plugin.L.LogWarning($"clicks: can't read the mouse ({e.GetType().Name}: {e.Message})");
        }
    }

    internal static string Since(int after)
    {
        var sb = new StringBuilder("ok [");
        var first = true;
        lock (Notes)
            foreach (var kv in Notes)
            {
                if (kv.Key <= after) continue;
                if (!first) sb.Append(',');
                sb.Append(kv.Value);
                first = false;
            }
        return sb.Append(']').ToString();
    }

    private static void Down(Vector2 pos)
    {
        _down = true;
        _downAt = pos;
        _dragList = "";
        _pending = 2;
        if (Pressed(false)) _pending = 0;
    }

    // The input module's record of this press, as a note. False if it hasn't seen it yet (and
    // `last` is false); with `last`, notes what it can (our own look at the spot, if the module
    // never saw it).
    private static bool Pressed(bool last)
    {
        GameObject hit = null, took = null;
        var es = EventSystem.current;
        var mod = es == null ? null : es.currentInputModule?.TryCast<PointerInputModule>();
        // same spot as this press, and (unless this is the last try) still held: a record left by
        // an earlier press at the same spot is let go by now
        if (mod != null && mod.GetLastPointerEventData(-1) is { } d && d.pressPosition == _downAt &&
            (last || d.eligibleForClick || d.pointerPress != null))
        {
            hit = d.pointerPressRaycast.gameObject;
            took = d.pointerPress != null ? d.pointerPress : d.lastPress;
            if (took != null && hit != null && !hit.transform.IsChildOf(took.transform)) took = null;
        }
        else if (!last)
            return false;
        else
            hit = LookAt(_downAt);
        if (took == null && hit != null)
            took = ExecuteEvents.GetEventHandler<IPointerClickHandler>(hit) ??
                   ExecuteEvents.GetEventHandler<IPointerDownHandler>(hit);

        string list = "", row = "";
        var at = took != null ? took : hit;
        var sr = at != null ? at.GetComponentInParent<ScrollRect>() : null;
        if (sr != null && sr.content != null)
        {
            list = TapRunner.PathOfPublic(sr.gameObject);
            var t = at.transform;
            while (t != null && t.parent != null && t.parent != sr.content.transform) t = t.parent;
            if (t != null && t.parent == sr.content.transform) row = UiQuery.LabelOfPublic(t.gameObject);
        }
        if (hit != null)
        {
            var drag = ExecuteEvents.GetEventHandler<IDragHandler>(hit);
            if (drag != null) _dragList = TapRunner.PathOfPublic(drag);
        }
        Add("down", _downAt,
            $",\"path\":{J(took != null ? TapRunner.PathOfPublic(took) : "")}" +
            $",\"full\":{J(took != null ? FullPath(took) : "")}" +
            $",\"text\":{J(took != null ? UiQuery.LabelOfPublic(took) : "")}" +
            $",\"pic\":{J(took != null ? PicOf(took) : "")},\"list\":{J(list)},\"row\":{J(row)}");
        return true;
    }

    private static void Up(Vector2 pos)
    {
        _down = false;
        if (Vector2.Distance(pos, _downAt) < 0.02f * Screen.height) return;
        Add("drag", pos, $",\"list\":{J(_dragList)},\"fx\":{F(_downAt.x / Screen.width)}," +
                         $"\"fy\":{F(1f - _downAt.y / Screen.height)}");
    }

    private static GameObject LookAt(Vector2 pos)
    {
        var es = EventSystem.current;
        if (es == null) return null;
        var ped = new PointerEventData(es) { position = pos, pressPosition = pos };
        var results = new Il2CppSystem.Collections.Generic.List<RaycastResult>();
        es.RaycastAll(ped, results);
        return results.Count > 0 ? results[0].gameObject : null;
    }

    private static string FullPath(GameObject go)
    {
        var path = go.name;
        for (var t = go.transform.parent; t != null; t = t.parent) path = t.name + "/" + path;
        return path.Replace(' ', '_');
    }

    // the button's own picture, else the first one inside it (an icon button's icon)
    private static string PicOf(GameObject go)
    {
        var own = go.GetComponent<Image>();
        if (own != null && own.enabled && own.sprite != null) return own.sprite.name;
        foreach (var img in go.GetComponentsInChildren<Image>())
            if (img != null && img.enabled && img.sprite != null) return img.sprite.name;
        return "";
    }

    private static void Add(string kind, Vector2 pos, string rest)
    {
        // x / y as window fractions from the top-left, like every other command
        var n = ++_seq;
        var json = $"{{\"n\":{n},\"kind\":\"{kind}\",\"frame\":{Time.frameCount}," +
                   $"\"t\":{F(Time.realtimeSinceStartup)},\"x\":{F(pos.x / Screen.width)}," +
                   $"\"y\":{F(1f - pos.y / Screen.height)}{rest}}}";
        lock (Notes)
        {
            Notes.Add(new KeyValuePair<int, string>(n, json));
            if (Notes.Count > Keep) Notes.RemoveAt(0);
        }
    }

    private static string J(string s) => UiQuery.JsonPublic(s);
    private static string F(float v) => v.ToString("0.0000", CultureInfo.InvariantCulture);
}
