// AI-assisted editor import. Resolves no sites. World URLs are created at
// edit time by a person, and only for media forms this file supports.
using System;
using System.IO;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using VRC.SDKBase;
using VRC.Udon;

public static class AfterglowPlaylist
{
    const int Limit = 256;
    const string Menu = "Tools/Afterglow/";
    const string Title = "Afterglow";

    // Explicit media forms. A list entry must be one of these, or its host must
    // be on the reviewed allowlist. There is no provider denylist to maintain:
    // anything not accepted here is simply not imported.
    static readonly string[] MediaSuffix = { ".mp4", ".m4v", ".webm", ".mov", ".m3u8", ".mpd" };
    static readonly Regex PrivateHost = new Regex(
        @"(^|\.)(localhost|internal|home|onion|test|invalid|lan|local|localdomain)$", RegexOptions.IgnoreCase);
    static readonly Regex PrivateKey = new Regex(
        @"token|signature|authorization|session|cookie|secret|passwd|password|credential|api.?key|^key$|^sig$|^auth$|^jwt$|^expires$|^policy$|^x-amz-|^x-goog-",
        RegexOptions.IgnoreCase);

    static void Message(string s)
    {
        Debug.Log("[Afterglow] " + s);
        if (!Application.isBatchMode) EditorUtility.DisplayDialog(Title, s, "OK");
    }

    static AfterglowView Selected()
    {
        var obj = Selection.activeGameObject;
        if (!obj || !obj.scene.IsValid() || EditorApplication.isPlayingOrWillChangePlaymode)
        { Message("Select the Afterglow root in the scene while outside Play mode."); return null; }
        var view = obj.GetComponent<AfterglowView>();
        if (view == null || view.catalogPanel == null || view.session == null)
        { Message("Select a cinema root built with this package. Rebuild older scenes first."); return null; }
        return view;
    }

    // Syntax plus form policy. This cannot prove where a redirect will go.
    public static bool PublicUrl(string line, string[] reviewed, out Uri uri)
    {
        uri = null;
        if (line == null || line.Length > 2048 || line.IndexOfAny(new[] { '|', '\\' }) >= 0 ||
            Regex.IsMatch(line, @"[\x00-\x20]") ||
            !Uri.TryCreate(line, UriKind.Absolute, out uri) || uri.Scheme != "https" ||
            !uri.IsDefaultPort || uri.HostNameType != UriHostNameType.Dns || !uri.Host.Contains(".") ||
            uri.UserInfo.Length != 0 || uri.Fragment.Length != 0 || uri.AbsolutePath.Length <= 1)
            return false;
        string host = uri.Host.TrimEnd('.').ToLowerInvariant();
        if (PrivateHost.IsMatch(host)) return false;
        bool numeric = true;
        foreach (char c in host)
        {
            if (c == '.') continue;
            if (c >= '0' && c <= '9') continue;
            numeric = false;
            break;
        }
        if (numeric) return false;
        foreach (var part in uri.Query.TrimStart('?').Split('&'))
        {
            if (part.Length == 0) continue;
            if (PrivateKey.IsMatch(Uri.UnescapeDataString(part.Split('=')[0]))) return false;
        }
        if (uri.AbsolutePath.EndsWith(".m3u", StringComparison.OrdinalIgnoreCase)) return false;
        foreach (string suffix in MediaSuffix)
            if (uri.AbsolutePath.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)) return true;
        if (reviewed != null)
            foreach (string allowed in reviewed)
                if (!string.IsNullOrEmpty(allowed) && string.Equals(allowed, host, StringComparison.OrdinalIgnoreCase))
                    return true;
        return false;
    }

    static void Parse(string raw, string[] reviewed, List<string> names, List<VRCUrl> urls, SortedSet<string> domains)
    {
        if (Regex.IsMatch(raw, @"^\s*#EXT-X-", RegexOptions.Multiline | RegexOptions.IgnoreCase))
            throw new FormatException("For HLS use the public .m3u8 stream address. Do not import the individual segments.");
        var seen = new HashSet<string>(StringComparer.Ordinal);
        string title = "";
        bool skip = false;
        using (var reader = new StringReader(raw))
        {
            string line;
            while ((line = reader.ReadLine()) != null)
            {
                line = line.Trim();
                if (line.Length == 0) continue;
                if (line.StartsWith("#EXTINF:", StringComparison.OrdinalIgnoreCase))
                {
                    int comma = line.IndexOf(',');
                    title = comma < 0 ? "" : line.Substring(comma + 1).Trim();
                    skip = false;
                    continue;
                }
                if (line.StartsWith("#"))
                {
                    if (Regex.IsMatch(line, "^#(EXTVLCOPT|KODIPROP|EXTHTTP|EXTGRP:XXX)", RegexOptions.IgnoreCase)) skip = true;
                    continue;
                }
                Uri uri;
                if (!skip && PublicUrl(line, reviewed, out uri) && seen.Add(uri.AbsoluteUri))
                {
                    if (urls.Count == Limit) throw new FormatException("Choose a smaller set first. A world list holds up to 256 unique links.");
                    string clean = Regex.Replace(title, @"[\p{C}<>]", " ").Trim();
                    if (clean.Length == 0) clean = uri.Host;
                    names.Add(clean.Length > 72 ? clean.Substring(0, 72) : clean);
                    urls.Add(new VRCUrl(uri.AbsoluteUri));
                    domains.Add(uri.Host);
                }
                title = "";
                skip = false;
            }
        }
        if (urls.Count == 0) throw new FormatException("The list has no eligible HTTPS links in a supported media form.");
    }

    [MenuItem(Menu + "3 - Import external list on selected cinema")]
    public static void Import()
    {
        var view = Selected();
        if (view == null) return;
        string path = EditorUtility.OpenFilePanel("Choose a reviewed M3U list", "", "");
        if (string.IsNullOrEmpty(path)) return;
        var names = new List<string>();
        var urls = new List<VRCUrl>();
        var domains = new SortedSet<string>();
        try
        {
            if (new FileInfo(path).Length > 4194304) throw new FormatException("The playlist exceeds 4 MiB.");
            Parse(File.ReadAllText(path), null, names, urls, domains);
        }
        catch (Exception ex) { Message("List unchanged. " + ex.Message); return; }
        // An empty import never replaces a list the user already has.
        if (urls.Count == 0) { Message("List unchanged. Nothing eligible was found."); return; }
        string hosts = string.Join(", ", domains);
        if (hosts.Length > 320) hosts = hosts.Substring(0, 317) + "...";
        if (!EditorUtility.DisplayDialog(Title, "Replace the current list with " + urls.Count +
            " links? Every viewer can read these URLs. Review all entries before publishing.\n\n" + hosts, "Replace list", "Cancel")) return;
        var backing = view.gameObject.GetComponent<UdonBehaviour>();
        if (backing == null) { Message("Missing backing Udon behaviour."); return; }
        Undo.RegisterCompleteObjectUndo(new UnityEngine.Object[] { view, backing }, "Replace Afterglow links");
        view.sourceNames = names.ToArray();
        view.sourceUrls = urls.ToArray();
        EditorUtility.SetDirty(view);
        EditorUtility.SetDirty(backing);
        if (PrefabUtility.IsPartOfPrefabInstance(view)) PrefabUtility.RecordPrefabInstancePropertyModifications(view);
        if (PrefabUtility.IsPartOfPrefabInstance(backing)) PrefabUtility.RecordPrefabInstancePropertyModifications(backing);
        EditorSceneManager.MarkSceneDirty(view.gameObject.scene);
        Debug.Log("Afterglow imported " + urls.Count + " links. Hosts to check for public instances\n" + string.Join("\n", domains), view);
    }

    [MenuItem(Menu + "4 - Check selected cinema")]
    public static void Check()
    {
        var view = Selected();
        if (view == null) return;
        if (!view.stage || !view.mediaInput || view.session == null)
        { Message("Missing stage, link field or room session. Rebuild this cinema from the current package."); return; }
        if (!view.sourceFilter || !view.sourcePage || !view.sourceStatus || view.sourceRows == null ||
            view.sourceRows.Length != 4 || Array.Exists(view.sourceRows, row => row == null))
        { Message("Incomplete source panel. Rebuild it from the current package."); return; }
        if (view.sourceNames == null || view.sourceUrls == null || view.sourceNames.Length != view.sourceUrls.Length ||
            view.sourceUrls.Length > Limit)
        { Message("Source and title arrays must match, with 0 to 256 items."); return; }
        for (int i = 0; i < view.sourceUrls.Length; i++)
        {
            Uri uri;
            if (string.IsNullOrWhiteSpace(view.sourceNames[i]) || view.sourceUrls[i] == null ||
                !PublicUrl(view.sourceUrls[i].Get(), null, out uri))
            { Message("Review link and title at index " + i); return; }
        }
        int checkedControls;
        var layout = Afterglow.Editor.AfterglowLayout.Problems(out checkedControls);
        if (layout.Count > 0)
        {
            // A layout that overlaps is unusable in a headset even though every
            // link in it is valid. Say which controls collide, not just that
            // something is wrong.
            Message("Layout: " + layout.Count + " problem(s) across " + checkedControls + " controls.\n" +
                    string.Join("\n", layout.ToArray()));
            return;
        }
        string state = view.sourceUrls.Length == 0
            ? "The list is empty. That is a valid fresh installation."
            : "Wiring present for " + view.sourceUrls.Length + " sources.";
        Message(state + " Layout sound across " + checkedControls + " controls. " +
                "Use Build & Test to verify actual playback and synchronization.");
    }
}