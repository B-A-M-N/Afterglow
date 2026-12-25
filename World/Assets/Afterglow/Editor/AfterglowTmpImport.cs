// AI-assisted Unity editor tool. Uses only assets from this project.
// It generates the receiver explicitly: one input field, one smart Play
// button, one session writer. Nothing is bound to the SDK sample's end-edit path.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using UdonSharp;
using UdonSharpEditor;
using UnityEditor;
using UnityEditor.Events;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.EventSystems;
using TMPro;
using VRC.SDK3.Components;
using VRC.Udon;

public static partial class AfterglowBuilder
{

    const string DmSansRegularPath = "Assets/Afterglow/UI/DMSans-Regular.ttf";
    const string DmSansBoldPath = "Assets/Afterglow/UI/DMSans-Bold.ttf";
    const string DmSansSdfPath = "Assets/Afterglow/UI/DMSans SDF.asset";
    const string DmSansBoldSdfPath = "Assets/Afterglow/UI/DMSans-Bold SDF.asset";

    static TMP_FontAsset FindTmpFont()
    {
        var dm = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(DmSansSdfPath);
        if (dm != null && dm.material != null && dm.atlasTexture != null) return dm;
        foreach (string guid in AssetDatabase.FindAssets("LiberationSans SDF t:TMP_FontAsset"))
        {
            var asset = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(AssetDatabase.GUIDToAssetPath(guid));
            if (asset != null) return asset;
        }
        foreach (string guid in AssetDatabase.FindAssets("t:TMP_FontAsset"))
        {
            var asset = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(AssetDatabase.GUIDToAssetPath(guid));
            if (asset != null) return asset;
        }
        return null;
    }

    static TMP_FontAsset CreateSdfFont(string ttfPath, string assetPath)
    {
        var existing = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(assetPath);
        if (existing != null && existing.material != null && existing.atlasTexture != null) return existing;
        var source = AssetDatabase.LoadAssetAtPath<Font>(ttfPath);
        if (source == null) return null;
        var fontAsset = TMP_FontAsset.CreateFontAsset(
            source, 64, 7, UnityEngine.TextCore.LowLevel.GlyphRenderMode.SDFAA, 1024, 1024,
            AtlasPopulationMode.Dynamic, true);
        if (fontAsset == null) return null;
        fontAsset.name = Path.GetFileNameWithoutExtension(assetPath);
        // Pre-populate ASCII + UI glyphs so offline/batch renders and Quest never
        // wait on dynamic atlas updates for standard cinema UI strings.
        var chars = new System.Text.StringBuilder(128);
        for (int c = 32; c <= 126; c++) chars.Append((char)c);
        chars.Append("·●—…×–");
        fontAsset.TryAddCharacters(chars.ToString());
        if (AssetDatabase.LoadMainAssetAtPath(assetPath) != null)
            AssetDatabase.DeleteAsset(assetPath);
        AssetDatabase.CreateAsset(fontAsset, assetPath);
        if (fontAsset.atlasTexture != null)
        {
            fontAsset.atlasTexture.name = fontAsset.name + " Atlas";
            AssetDatabase.AddObjectToAsset(fontAsset.atlasTexture, fontAsset);
        }
        if (fontAsset.material != null)
        {
            fontAsset.material.name = fontAsset.name + " Material";
            AssetDatabase.AddObjectToAsset(fontAsset.material, fontAsset);
        }
        EditorUtility.SetDirty(fontAsset);
        AssetDatabase.SaveAssets();
        return fontAsset;
    }

    static TMP_FontAsset EnsureDmSansFont()
    {
        var regular = CreateSdfFont(DmSansRegularPath, DmSansSdfPath);
        if (regular == null) return null;
        var bold = CreateSdfFont(DmSansBoldPath, DmSansBoldSdfPath);
        if (bold != null && regular.fontWeightTable != null && regular.fontWeightTable.Length > 7)
        {
            regular.fontWeightTable[7].regularTypeface = bold;
            EditorUtility.SetDirty(regular);
            AssetDatabase.SaveAssets();
        }
        return regular;
    }

    // Synchronous .unitypackage unpacker: preserves TMP's exact asset/meta GUIDs
    // and never depends on editor tick callbacks in batch mode.
    static void ImportPackageSync(string packagePath)
    {
        var names = new Dictionary<string, string>();
        var assets = new Dictionary<string, byte[]>();
        var metas = new Dictionary<string, byte[]>();
        using (var fs = File.OpenRead(packagePath))
        using (var gz = new GZipStream(fs, CompressionMode.Decompress))
        using (var ms = new MemoryStream())
        {
            gz.CopyTo(ms);
            byte[] data = ms.ToArray();
            int pos = 0;
            while (pos + 512 <= data.Length)
            {
                bool zero = true;
                for (int k = pos; k < pos + 512; k++) if (data[k] != 0) { zero = false; break; }
                if (zero) break;
                string entry = TarString(data, pos, 100);
                char type = (char)data[pos + 156];
                long size = TarOctal(data, pos + 124, 12);
                int body = pos + 512;
                if (size < 0 || body + size > data.Length) break;
                if (type != 'L')
                {
                    int slash = entry.IndexOf('/');
                    if (slash > 0)
                    {
                        string guid = entry.Substring(0, slash);
                        string leaf = entry.Substring(slash + 1);
                        if (leaf == "pathname") names[guid] = System.Text.Encoding.UTF8.GetString(data, body, (int)size);
                        else if (leaf == "asset") { var b = new byte[size]; Buffer.BlockCopy(data, body, b, 0, (int)size); assets[guid] = b; }
                        else if (leaf == "asset.meta") { var b = new byte[size]; Buffer.BlockCopy(data, body, b, 0, (int)size); metas[guid] = b; }
                    }
                }
                pos = body + (int)((size + 511) / 512 * 512);
            }
        }
        string rootFull = Path.GetFullPath("Assets") + Path.DirectorySeparatorChar;
        foreach (var kv in names)
        {
            string s = kv.Value.Replace("\r", "");
            int nl = s.IndexOf('\n');
            if (nl >= 0) s = s.Substring(0, nl);
            s = s.Trim().Replace('\\', '/');
            if (!s.StartsWith("Assets/", StringComparison.Ordinal)) continue;
            string full = Path.GetFullPath(s);
            if (!full.StartsWith(rootFull, StringComparison.Ordinal)) continue;
            string dir = Path.GetDirectoryName(full);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            if (assets.TryGetValue(kv.Key, out byte[] content)) File.WriteAllBytes(full, content);
            if (metas.TryGetValue(kv.Key, out byte[] meta)) File.WriteAllBytes(full + ".meta", meta);
        }
        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
    }

    static string TarString(byte[] data, int offset, int count)
    {
        int n = 0;
        while (n < count && data[offset + n] != 0) n++;
        return System.Text.Encoding.UTF8.GetString(data, offset, n).Trim();
    }

    static long TarOctal(byte[] data, int offset, int count)
    {
        long value = 0;
        for (int i = 0; i < count; i++)
        {
            byte b = data[offset + i];
            if (b < (byte)'0' || b > (byte)'7') continue;
            value = value * 8 + (b - (byte)'0');
        }
        return value;
    }

    static TMP_FontAsset EnsureTmpFontAsset()
    {
        // Ensure TMP Essential Resources (and its SDF shaders) exist first.
        bool hasSettings = AssetDatabase.FindAssets("t:TMP_Settings").Length > 0;
        if (!hasSettings)
        {
            string pkgPath = null;
            try
            {
                var info = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(TMP_Settings).Assembly);
                if (info != null && !string.IsNullOrEmpty(info.resolvedPath))
                    pkgPath = Path.Combine(info.resolvedPath, "Package Resources", "TMP Essential Resources.unitypackage");
            }
            catch (Exception error)
            {
                Debug.LogWarning("[Afterglow] TMP package lookup failed: " + error.Message);
            }
            if (!string.IsNullOrEmpty(pkgPath) && File.Exists(pkgPath))
            {
                Debug.Log("[Afterglow] Importing TMP Essential Resources synchronously.");
                ImportPackageSync(pkgPath);
            }
        }
        var dm = EnsureDmSansFont();
        if (dm != null) return dm;
        var found = FindTmpFont();
        if (found == null)
            throw new InvalidOperationException("TextMeshPro Essential Resources could not be found. Import TMP Essential Resources and rebuild.");
        return found;
    }
}
