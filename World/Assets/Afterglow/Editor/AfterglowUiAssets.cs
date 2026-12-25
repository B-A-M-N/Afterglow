// AI-assisted Unity editor tool. Uses only assets from this project.
// Authored UI assets (glass shader, idle shader, icon atlas, DM Sans) ship in
// the package under Assets/Afterglow/UI. This file loads them, slices the icon
// atlas into named sprites, and builds the shared materials the controls use.
using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.UI;

public static partial class AfterglowBuilder
{
    const string UiFolder = "Assets/Afterglow/UI";
    const string IconAtlas = UiFolder + "/AfterglowIcons.png";
    const string WhiteSpritePath = UiFolder + "/UIWhite.png";

    // Atlas order: 5 columns x 4 rows of 128 px cells, row 0 on top. This is
    // the table Tools/make_ui_assets.py draws and release.py writes into the
    // package's .meta, so all three agree.
    static readonly string[] IconNames =
    {
        "play", "pause", "stop", "volume", "mute",
        "sun", "expand", "shrink", "pin", "retry",
        "cast", "settings", "close", "search", "prev",
        "next", "home", "hand", "plus", "minus"
    };
    const int IconCell = 128, IconColumns = 5, IconRows = 4;

    static readonly Dictionary<string, Sprite> iconSprites = new Dictionary<string, Sprite>();
    static Sprite whiteSprite;

    static void EnsureUiFolders()
    {
        if (!AssetDatabase.IsValidFolder("Assets/Afterglow")) return; // exists after package import
        if (!AssetDatabase.IsValidFolder(UiFolder))
            AssetDatabase.CreateFolder("Assets/Afterglow", "UI");
    }

    // ---------------------------------------------------------------- sprites

    // A plain white sprite. Image draws a sprite-less rectangle with all UVs at
    // zero, and the glass shader derives its rounded shape from UV 0..1, so
    // every rounded surface carries this sprite.
    static Sprite WhiteSprite()
    {
        if (whiteSprite != null) return whiteSprite;
        EnsureUiFolders();
        whiteSprite = AssetDatabase.LoadAssetAtPath<Sprite>(WhiteSpritePath);
        if (whiteSprite != null) return whiteSprite;
        var tex = new Texture2D(8, 8, TextureFormat.RGBA32, false);
        var pixels = new Color32[64];
        for (int i = 0; i < pixels.Length; i++) pixels[i] = new Color32(255, 255, 255, 255);
        tex.SetPixels32(pixels);
        tex.Apply();
        byte[] png = tex.EncodeToPNG();
        UnityEngine.Object.DestroyImmediate(tex);
        File.WriteAllBytes(WhiteSpritePath, png);
        AssetDatabase.ImportAsset(WhiteSpritePath, ImportAssetOptions.ForceSynchronousImport);
        var imp = (TextureImporter)AssetImporter.GetAtPath(WhiteSpritePath);
        imp.textureType = TextureImporterType.Sprite;
        imp.spriteImportMode = SpriteImportMode.Single;
        imp.mipmapEnabled = false;
        imp.alphaIsTransparency = true;
        imp.npotScale = TextureImporterNPOTScale.None;
        imp.spritePixelsPerUnit = 100f;
        imp.SaveAndReimport();
        whiteSprite = AssetDatabase.LoadAssetAtPath<Sprite>(WhiteSpritePath);
        return whiteSprite;
    }

    // Slices the packaged atlas into the named sprites if the .meta did not
    // already supply them. Idempotent: a sheet carrying every name is left alone.
    static void EnsureIconSheet()
    {
        var have = new HashSet<string>();
        foreach (var asset in AssetDatabase.LoadAllAssetsAtPath(IconAtlas))
        {
            var sprite = asset as Sprite;
            if (sprite != null) have.Add(sprite.name);
        }
        bool ready = have.Count >= IconNames.Length;
        if (ready)
            foreach (string name in IconNames) if (!have.Contains(name)) { ready = false; break; }
        if (ready) return;

        var importer = AssetImporter.GetAtPath(IconAtlas) as TextureImporter;
        if (importer == null)
            throw new InvalidOperationException("AfterglowIcons.png is missing from Assets/Afterglow/UI. Re-import the Afterglow package.");
        importer.textureType = TextureImporterType.Sprite;
        importer.spriteImportMode = SpriteImportMode.Multiple;
        importer.mipmapEnabled = false;
        importer.alphaIsTransparency = true;
        importer.filterMode = FilterMode.Bilinear;
        importer.npotScale = TextureImporterNPOTScale.None;
        importer.maxTextureSize = 1024;
        importer.textureCompression = TextureImporterCompression.CompressedHQ;
#pragma warning disable 0618
        var sheet = new SpriteMetaData[IconNames.Length];
        for (int i = 0; i < IconNames.Length; i++)
        {
            int column = i % IconColumns, row = i / IconColumns;
            sheet[i] = new SpriteMetaData
            {
                name = IconNames[i],
                rect = new Rect(column * IconCell, (IconRows - 1 - row) * IconCell, IconCell, IconCell),
                alignment = (int)SpriteAlignment.Center,
                pivot = new Vector2(.5f, .5f)
            };
        }
        importer.spritesheet = sheet;
#pragma warning restore 0618
        importer.SaveAndReimport();
    }

    static Sprite IconSprite(string kind)
    {
        if (string.IsNullOrEmpty(kind)) return null;
        Sprite cached;
        if (iconSprites.TryGetValue(kind, out cached) && cached != null) return cached;
        EnsureUiFolders();
        EnsureIconSheet();
        foreach (var asset in AssetDatabase.LoadAllAssetsAtPath(IconAtlas))
        {
            var sprite = asset as Sprite;
            if (sprite != null) iconSprites[sprite.name] = sprite;
        }
        if (!iconSprites.TryGetValue(kind, out cached) || cached == null)
            throw new InvalidOperationException("No icon named '" + kind + "' in AfterglowIcons.png.");
        return cached;
    }

    // -------------------------------------------------------------- materials

    // Surface styles. All share Afterglow/UI/Glass; only the parameters differ.
    const int StyleGlass = 0;       // dock, popovers: gradient glass, alpha .86
    const int StyleDrawer = 1;      // theater drawer: smoked obsidian glass, alpha .96
    const int StylePill = 2;        // buttons, fields, sliders: coloured fill, full radius
    const int StyleCard = 3;        // media cards: coloured fill, rounded rectangle

    static readonly Material[] surfaceMaterials = new Material[4];
    static Material idleMaterial;

    static Shader RequireShader(string name)
    {
        var shader = Shader.Find(name);
        if (shader == null)
            throw new InvalidOperationException("Shader '" + name + "' was not found. Re-import the Afterglow package and let Unity finish importing.");
        return shader;
    }

    static Material SaveMaterial(string name, Shader shader, Action<Material> configure)
    {
        EnsureUiFolders();
        string path = UiFolder + "/" + name + ".mat";
        var material = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (material == null)
        {
            material = new Material(shader);
            AssetDatabase.CreateAsset(material, path);
        }
        material.shader = shader;
        configure(material);
        EditorUtility.SetDirty(material);
        return material;
    }

    static Material SurfaceMaterial(int style)
    {
        if (surfaceMaterials[style] != null) return surfaceMaterials[style];
        var shader = RequireShader("Afterglow/UI/Glass");
        Material made;
        switch (style)
        {
            case StyleGlass:
                made = SaveMaterial("AfterglowGlass", shader, m =>
                {
                    m.SetFloat("_Fill", 0f);
                    m.SetFloat("_Radius", 30f);
                    m.SetFloat("_RadiusFrac", 0f);
                    m.SetColor("_TopColor", new Color(0.0941f, 0.0863f, 0.1333f, 0.86f));
                    m.SetColor("_BottomColor", new Color(0.0627f, 0.0588f, 0.0902f, 0.86f));
                    m.SetColor("_RimColor", new Color(1f, 1f, 1f, 0.141f));
                    m.SetFloat("_RimWidth", 1.5f);
                    m.SetFloat("_Specular", 0.10f);
                });
                break;
            case StyleDrawer:
                made = SaveMaterial("AfterglowGlassDrawer", shader, m =>
                {
                    m.SetFloat("_Fill", 0f);
                    m.SetFloat("_Radius", 36f);
                    m.SetFloat("_RadiusFrac", 0f);
                    m.SetColor("_TopColor", new Color(0.0745f, 0.0667f, 0.1059f, 0.96f));
                    m.SetColor("_BottomColor", new Color(0.0471f, 0.0431f, 0.0667f, 0.96f));
                    m.SetColor("_RimColor", new Color(1f, 1f, 1f, 0.16f));
                    m.SetFloat("_RimWidth", 1.5f);
                    m.SetFloat("_Specular", 0.08f);
                });
                break;
            case StylePill:
                made = SaveMaterial("AfterglowPill", shader, m =>
                {
                    m.SetFloat("_Fill", 1f);
                    m.SetFloat("_Radius", 0f);
                    m.SetFloat("_RadiusFrac", 0.5f);
                    m.SetColor("_RimColor", new Color(1f, 1f, 1f, 0.10f));
                    m.SetFloat("_RimWidth", 1.5f);
                    m.SetFloat("_Specular", 0.05f);
                });
                break;
            default:
                made = SaveMaterial("AfterglowCard", shader, m =>
                {
                    m.SetFloat("_Fill", 1f);
                    m.SetFloat("_Radius", 24f);
                    m.SetFloat("_RadiusFrac", 0f);
                    m.SetColor("_RimColor", new Color(1f, 1f, 1f, 0.12f));
                    m.SetFloat("_RimWidth", 1.5f);
                    m.SetFloat("_Specular", 0.05f);
                });
                break;
        }
        AssetDatabase.SaveAssets();
        surfaceMaterials[style] = made;
        return made;
    }

    static Material IdleMaterial()
    {
        if (idleMaterial != null) return idleMaterial;
        idleMaterial = SaveMaterial("AfterglowIdleScreen", RequireShader("Afterglow/IdleScreen"), m => { });
        AssetDatabase.SaveAssets();
        return idleMaterial;
    }

    static Transform Child(Transform parent, string name)
    {
        var t = new GameObject(name).transform;
        t.SetParent(parent, false);
        return t;
    }
}
