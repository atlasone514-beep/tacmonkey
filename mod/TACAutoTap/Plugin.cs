// TAC Auto Tap - lets farm.py press game buttons without the Windows mouse.
//
// Listens on 127.0.0.1:47613 (this PC only). One command per line, one reply line each:
//   ping          -> "pong <version> <width>x<height>"
//   tap FX FY     -> press what's at that point; FX/FY = fraction of the window (0..1, from the
//                    top-left). Reply "ok <object path>" if a UI element took the press, or
//                    "nohandler <why>" if nothing there handles presses (farm.py then falls back
//                    to its normal touch tap).
//   probe FX FY   -> same lookup, but only reports what's there; presses nothing.
//   list          -> JSON array of every pressable element on screen: its text, path, centre
//                    (x, y as window fractions from the top-left), size, whether a press would
//                    reach it ("top") and whether it's enabled ("on").
//   click TEXT [#N] -> press the element whose text contains TEXT (case-insensitive), N-th
//                    match in reading order. Replies ok / notfound / blocked.
//   items FX FY   -> every entry of the list under the point (even scrolled out of view), with
//                    its game data fields and picture names, entries separated by " ||| ".
//   inspect FX FY -> the same kind of dump for the object under the point and its parents.
//   scroll FX FY V -> move the list under the point to V (0..1).
//   itemsof PART  -> like items, but the list is found by a piece of its path (for lists with
//                    something over them, like a quest's results screen).
//   shopitems PART -> (1.3.2) every item of the shop list whose path contains PART, as "ok [JSON]":
//                    the game's shop item fields with real numbers (bought, max, sold out, price),
//                    plus the entry's visible texts and pictures. Read-only.
//   clicks [N]    -> (1.3.3) the player's own presses after note N, as "ok [JSON]": the button
//                    under the mouse as it went down (path, text, spot) and drags (UiClicks.cs).
//   rowat FX FY   -> (1.3.3) the list row under the point: ok {"list":PATH,"row":ITS TEXT}
//   texts NAME    -> (1.3.3) every visible text under the active object called NAME (a popup's
//                    window), as "ok <JSON string>" joined by " | ": what a popup says.
//   rows FX FY    -> (1.3.4) every row of the list under the point, with its game id and text
//   showrow FX FY I -> (1.3.4) scroll that list so its row I shows
//   hold FX FY S  -> (1.3.4) press and hold what's at the point for S seconds; 1.3.5: letting go
//                    clicks, as a finger does ("ok PATH clicked")
//   slide FX FY V -> (1.3.4) the slider under the point to V (0..1)
//   type FX FY "T" -> (1.3.4) the text field under the point gets the JSON string T
//                    (UiChore.cs has all five)
//   shot [Q]      -> the frame the game just drew, as "ok <w>x<h> <base64 JPEG>" (quality Q,
//                    default 70) - read inside the game, so it works while the window is covered.
// Several programs can be connected at once (up to 8); each command still runs on the game's
// main thread, one per frame step.
// The press is sent through Unity's EventSystem the same way a real touch is: pointer down,
// pointer up, click - on the main thread.
//
// Safety: a web page can make the browser send an HTTP request to 127.0.0.1, and its body would
// arrive here as lines. So the connection is closed at the first line that isn't one of the
// commands above (an HTTP request always starts with "GET/POST ... HTTP/1.1"), before any body
// is read. Lines are also capped in length and must be plain printable ASCII.
using System;
using System.Collections.Concurrent;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using BepInEx;
using BepInEx.Logging;
using BepInEx.Unity.IL2CPP;
using BepInEx.Unity.IL2CPP.Utils.Collections;
using UnityEngine;
using UnityEngine.EventSystems;

namespace TACAutoTap;

[BepInPlugin(Guid, "TAC Auto Tap", Version)]
public class Plugin : BasePlugin
{
    public const string Guid = "tac.autotap";
    public const string Version = "1.3.5";
    public const int Port = 47613;
    private const int MaxLine = 512;
    private static readonly string[] Commands =
        { "ping", "tap", "probe", "list", "click", "items", "inspect", "scroll", "itemsof", "shopitems",
          "shot", "clicks", "texts", "rowat", "rows", "showrow", "hold", "slide", "type" };
    private const int MaxClients = 8;
    private static int _clients;

    internal static ManualLogSource L;
    internal static readonly ConcurrentQueue<Request> Pending = new();

    public override void Load()
    {
        L = Log;
        AddComponent<TapRunner>();
        new Thread(Listen) { IsBackground = true, Name = "TACAutoTap listener" }.Start();
    }

    private static void Listen()
    {
        TcpListener listener;
        try
        {
            listener = new TcpListener(IPAddress.Loopback, Port);
            listener.Start();
            L.LogInfo($"listening on 127.0.0.1:{Port}");
        }
        catch (Exception e)
        {
            L.LogError($"could not listen on 127.0.0.1:{Port}: {e.Message}");
            return;
        }

        while (true)
        {
            TcpClient accepted;
            try
            {
                accepted = listener.AcceptTcpClient();
            }
            catch (Exception e)
            {
                L.LogDebug($"accept failed: {e.Message}");
                continue;
            }
            // one thread per connection: a slow or silent program no longer holds up the others
            if (Interlocked.Increment(ref _clients) > MaxClients)
            {
                Interlocked.Decrement(ref _clients);
                accepted.Close();
                continue;
            }
            new Thread(() =>
            {
                try { Serve(accepted); }
                finally { Interlocked.Decrement(ref _clients); }
            }) { IsBackground = true, Name = "TACAutoTap client" }.Start();
        }
    }

    private static string OneLine(string reply) =>
        (reply ?? "").Replace("\r\n", " / ").Replace("\n", " / ").Replace("\r", " / ");

    private static void Serve(TcpClient accepted)
    {
        {
            try
            {
                using var client = accepted;
                client.NoDelay = true;
                client.ReceiveTimeout = 5000;
                using var stream = client.GetStream();
                var writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true, NewLine = "\n" };
                string line;
                while ((line = ReadLine(stream)) != null)
                {
                    line = line.Trim();
                    if (!IsCommand(line))
                    {
                        writer.WriteLine("err not a command - closing");
                        L.LogWarning("closed a connection that sent something other than a command " +
                                     "(e.g. a web page trying to reach the mod)");
                        break;
                    }
                    var req = new Request(line);
                    Pending.Enqueue(req);
                    // The game handles it on its next frame (only ~7 fps when the window isn't focused).
                    // One line per reply: a line break in game text (a dialog's second line) becomes " / ".
                    writer.WriteLine(req.Done.Wait(line.StartsWith("hold ") ? 13000 : 3000) ? OneLine(req.Reply) : "err timeout - game busy or paused");
                }
            }
            catch (Exception e)
            {
                L.LogDebug($"connection ended: {e.Message}");
            }
        }
    }

    /// <summary>One line (without the line break), or null at the end of the connection or if
    /// the line is too long or holds anything but printable ASCII.</summary>
    private static string ReadLine(Stream stream)
    {
        var sb = new StringBuilder();
        while (true)
        {
            var b = stream.ReadByte();
            if (b < 0) return sb.Length > 0 ? sb.ToString() : null;
            if (b == '\n') return sb.ToString();
            if (b == '\r') continue;
            if (b < 0x20 || b > 0x7E || sb.Length >= MaxLine) return null;
            sb.Append((char)b);
        }
    }

    private static bool IsCommand(string line)
    {
        if (line.Length == 0 || line.Contains("HTTP/")) return false;
        var space = line.IndexOf(' ');
        var word = space < 0 ? line : line.Substring(0, space);
        return Array.IndexOf(Commands, word) >= 0;
    }
}

internal sealed class Request
{
    public readonly string Line;
    public readonly ManualResetEventSlim Done = new(false);
    public string Reply = "err no reply";
    public Request(string line) => Line = line;
}

public class TapRunner : MonoBehaviour
{
    public TapRunner(IntPtr ptr) : base(ptr) { }

    private void Update()
    {
        Clicks.Poll();   // before any command of this frame: the player's press, as it was
        while (Plugin.Pending.TryDequeue(out var req))
        {
            if (req.Line.StartsWith("shot"))
            {
                // the frame has to be read once it's drawn: at the end of this frame
                StartCoroutine(Shot(req).WrapToIl2Cpp());
                continue;
            }
            if (req.Line.StartsWith("hold "))
            {
                // let go SECS later, frames still running meanwhile
                StartCoroutine(UiChore.Hold(req).WrapToIl2Cpp());
                continue;
            }
            try
            {
                req.Reply = Handle(req.Line);
            }
            catch (Exception e)
            {
                req.Reply = $"err {e.GetType().Name}: {e.Message.Replace('\n', ' ')}";
                Plugin.L.LogWarning($"'{req.Line}' failed: {e}");
            }
            req.Done.Set();
        }
    }

    private System.Collections.IEnumerator Shot(Request req)
    {
        yield return new WaitForEndOfFrame();
        try
        {
            req.Reply = ScreenGrab.Jpeg(req.Line);
        }
        catch (Exception e)
        {
            req.Reply = $"err {e.GetType().Name}: {e.Message.Replace('\n', ' ')}";
            Plugin.L.LogWarning($"'shot' failed: {e}");
        }
        req.Done.Set();
    }

    private static string Handle(string line)
    {
        var p = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        if (p.Length == 0) return "err empty command";
        switch (p[0])
        {
            case "ping":
                return $"pong {Plugin.Version} {Screen.width}x{Screen.height}";
            case "tap":
            case "probe":
                if (p.Length < 3) return "err usage: tap FX FY";
                var fx = float.Parse(p[1], CultureInfo.InvariantCulture);
                var fy = float.Parse(p[2], CultureInfo.InvariantCulture);
                // Unity screen coordinates start at the bottom-left
                var pos = new Vector2(fx * Screen.width, (1f - fy) * Screen.height);
                return Press(pos, p[0] == "tap");
            case "list":
                return UiQuery.ListJson();
            case "items":
            case "inspect":
            case "scroll":
            case "rowat":
            {
                if (p.Length < 3) return $"err usage: {p[0]} FX FY" + (p[0] == "scroll" ? " V" : "");
                var at = new Vector2(float.Parse(p[1], CultureInfo.InvariantCulture) * Screen.width,
                                     (1f - float.Parse(p[2], CultureInfo.InvariantCulture)) * Screen.height);
                if (p[0] == "items") return UiInspect.Items(at);
                if (p[0] == "inspect") return UiInspect.Inspect(at);
                if (p[0] == "rowat") return UiInspect.RowAt(at);
                if (p.Length < 4) return "err usage: scroll FX FY V";
                return UiInspect.Scroll(at, float.Parse(p[3], CultureInfo.InvariantCulture));
            }
            case "rows":
            case "showrow":
            case "slide":
            case "type":
            {
                if (p.Length < 3) return $"err usage: {p[0]} FX FY ...";
                var at = UiChore.At(p[1], p[2]);
                if (p[0] == "rows") return UiChore.Rows(at);
                if (p.Length < 4) return $"err usage: {p[0]} FX FY " + (p[0] == "showrow" ? "I" : p[0] == "slide" ? "V" : "\"TEXT\"");
                if (p[0] == "showrow") return UiChore.ShowRow(at, int.Parse(p[3], CultureInfo.InvariantCulture));
                if (p[0] == "slide") return UiChore.Slide(at, float.Parse(p[3], CultureInfo.InvariantCulture));
                var rest = line.Substring(line.IndexOf('"') < 0 ? line.Length : line.IndexOf('"'));
                return UiChore.Type(at, rest);
            }
            case "itemsof":
                if (p.Length < 2) return "err usage: itemsof PART-OF-THE-LIST'S-PATH";
                return UiInspect.ItemsOf(line.Substring(line.IndexOf(' ') + 1).Trim());
            case "shopitems":
                if (p.Length < 2) return "err usage: shopitems PART-OF-THE-LIST'S-PATH";
                return UiShop.ShopItems(line.Substring(line.IndexOf(' ') + 1).Trim());
            case "texts":
                if (p.Length < 2) return "err usage: texts OBJECT-NAME";
                return UiQuery.TextsOf(line.Substring(line.IndexOf(' ') + 1).Trim());
            case "clicks":
                return Clicks.Since(p.Length > 1 && int.TryParse(p[1], out var after) ? after : 0);
            case "click":
                if (p.Length < 2) return "err usage: click <text on the button> [#N]";
                return UiQuery.Click(line.Substring(line.IndexOf(' ') + 1), Press);
            default:
                return "err unknown command";
        }
    }

    private static string Press(Vector2 pos, bool press)
    {
        var es = EventSystem.current;
        if (es == null) return "nohandler no EventSystem";

        var ped = new PointerEventData(es)
        {
            position = pos,
            pressPosition = pos,
            button = PointerEventData.InputButton.Left,
        };
        var results = new Il2CppSystem.Collections.Generic.List<RaycastResult>();
        es.RaycastAll(ped, results);
        if (results.Count == 0) return "nohandler nothing under the point";

        var hit = results[0];
        var target = hit.gameObject;
        ped.pointerCurrentRaycast = hit;
        ped.pointerPressRaycast = hit;

        var downHandler = ExecuteEvents.GetEventHandler<IPointerDownHandler>(target);
        var clickHandler = ExecuteEvents.GetEventHandler<IPointerClickHandler>(target);
        var handler = downHandler != null ? downHandler : clickHandler;
        if (handler == null) return $"nohandler {PathOf(target)} takes no presses";
        if (!press) return $"ok {PathOf(handler)} (probe only)";

        // Same order as Unity's input module: down, up, click
        var pressed = ExecuteEvents.ExecuteHierarchy(target, ped, ExecuteEvents.pointerDownHandler);
        if (pressed == null) pressed = clickHandler;
        ped.pointerPress = pressed;
        ped.rawPointerPress = target;
        ped.eligibleForClick = true;
        ped.clickCount = 1;
        ped.clickTime = Time.unscaledTime;
        ExecuteEvents.Execute(pressed, ped, ExecuteEvents.pointerUpHandler);
        if (clickHandler != null && pressed != null && clickHandler.Pointer == pressed.Pointer)
            ExecuteEvents.Execute(clickHandler, ped, ExecuteEvents.pointerClickHandler);
        return $"ok {PathOf(pressed)}";
    }

    internal static string PathOfPublic(GameObject go) => PathOf(go);

    private static string PathOf(GameObject go)
    {
        if (go == null) return "(none)";
        var path = go.name;
        var t = go.transform.parent;
        for (int i = 0; t != null && i < 6; i++, t = t.parent) path = t.name + "/" + path;
        return path.Replace(' ', '_');
    }
}
