// Editor-only add-ons for an existing Afterglow cinema. No network calls during installation.
using System;
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine.UI;
using UdonSharp;
using UdonSharpEditor;
using VRC.SDK3.Components;
using VRC.SDKBase;
using VRC.Udon;

public static partial class AfterglowBuilder
{
    const string MediaPath = "Packages/gay.arti.mediaui/Runtime/MediaUI.prefab";
    const string MovieRoot = "Afterglow VRMovie";
    const string NyaRoot = "Afterglow MediaUI";

    static AfterglowView CurrentCinema()
    {
        var obj = Selection.activeGameObject;
        if (!obj || !obj.scene.IsValid() || EditorApplication.isPlayingOrWillChangePlaymode)
        { Notice("Select the cinema root in the Hierarchy outside Play mode."); return null; }
        var view = obj.GetComponent<AfterglowView>();
        if (view == null || view.stage == null || view.catalogPanel == null || view.mediaInput == null ||
            view.mediaGraph == null || string.IsNullOrEmpty(view.submitEvent) || obj.GetComponents<UdonBehaviour>().Length != 1)
        { Notice("Check the Afterglow root and the submit connection using step 4. The root needs one backing behaviour."); return null; }
        return view;
    }

    [MenuItem(Menu + "5 - Add experimental VRMovie panel")]
    public static void InstallMovies() { AddPanel(false); }

    [MenuItem(Menu + "6 - Add optional MediaUI browser")]
    public static void InstallNya() { AddPanel(true); }

    static void AddPanel(bool nya)
    {
        var view = CurrentCinema();
        if (view == null) return;
        var stage = view.stage;
        string name = nya ? NyaRoot : MovieRoot;
        if (stage.Find(name) || (!nya && view.moviePanel))
        { Notice("This panel already exists on the selected cinema."); return; }
        GameObject prefab = null;
        if (nya)
        {
            prefab = AssetDatabase.LoadAssetAtPath<GameObject>(MediaPath);
            if (!prefab)
            {
                foreach (var guid in AssetDatabase.FindAssets("MediaUI t:Prefab"))
                {
                    string path = AssetDatabase.GUIDToAssetPath(guid);
                    if (path.StartsWith("Packages/gay.arti.mediaui/") && path.EndsWith("/MediaUI.prefab"))
                    { prefab = AssetDatabase.LoadAssetAtPath<GameObject>(path); break; }
                }
            }
            if (!prefab)
            { Notice("Install ArtificialVR's optional MediaUI 0.8.0 VPM package first. See MOVIES.md for instructions and licensing."); return; }
            if (!Batch && !EditorUtility.DisplayDialog(Title, "Connect the external MediaUI prefab for Nya Media? Keep the creator credits and review its noncommercial share-alike terms. The provider is independent of VRMovie.", "Connect", "Cancel")) return;
        }
        else if (!Batch && !EditorUtility.DisplayDialog(Title,"Add the unofficial VRMovie prototype? Live service compatibility is unknown. Searches and selections contact vr-m.net. The SDK shares the selected playback URL with the room. Use a private test scene.", "Add to scene","Cancel")) return;

        var font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
        if (!font) { Notice("Unity's LegacyRuntime font is missing."); return; }
        var backing = view.GetComponent<UdonBehaviour>();
        Undo.IncrementCurrentGroup();
        int group = Undo.GetCurrentGroup();
        Undo.SetCurrentGroupName("Connect " + name);
        try
        {
            var root = Child(stage, name);
            Undo.RegisterCreatedObjectUndo(root.gameObject, "Add provider");
            Undo.RegisterCompleteObjectUndo(new UnityEngine.Object[] { view, backing }, "Connect provider");
            if (nya) SetupNya(view,backing,root,prefab,font);
            else SetupMovies(view,backing,root,font);
            SaveLink(view);
            SaveLink(backing);
            EditorSceneManager.MarkSceneDirty(stage.gameObject.scene);
            Undo.CollapseUndoOperations(group);
            Selection.activeGameObject = view.gameObject;
            Notice("Added " + name + ". Check placement in Scene view. Run step 7 and Build & Test before publishing.");
        }
        catch (Exception ex)
        {
            Undo.RevertAllDownToGroup(group);
            Debug.LogException(ex);
            Notice("Provider setup could not finish. " + ex.Message);
        }
    }

    static void SaveLink(Component c)
    {
        EditorUtility.SetDirty(c);
        if (PrefabUtility.IsPartOfPrefabInstance(c)) PrefabUtility.RecordPrefabInstancePropertyModifications(c);
    }

    static void SetupMovies(AfterglowView view, UdonBehaviour target, Transform root, Font font)
    {
        var existing = view.stage.Find("Source menu");
        Vector3 origin = existing ? existing.localPosition : new Vector3(1.44f,-.85f,-.09f);
        var tab = Panel(root, "Movies button",228,100,origin + Vector3.up*.23f);
        ButtonAt(tab,target,font,"Movies",nameof(AfterglowView.ToggleMovies),0,220,true);
        var menu = Panel(root,"VRMovie search",1080,782,new Vector3(0,0,-.23f));
        view.moviePanel = menu.gameObject;
        StyleBrowser(menu, font, "VRMovie  /  Test", -335, 339, 300, -239, 86);
        Option(menu,target,font,"Test GitHub",nameof(AfterglowView.CheckConnection),-42,339,246);
        view.controlUrl = new VRCUrl("https://vrchat.github.io/packages/index.json");
        Option(menu,target,font,"Reset",nameof(AfterglowView.ResetMovieSearch),225,339,175);
        Option(menu,target,font,"Close",nameof(AfterglowView.ToggleMovies),421,339,178);
        var inputBox = Rect(menu,"VRMovie search address",-112,798,70);
        inputBox.anchoredPosition = new Vector2(-112,255);
        var image = inputBox.gameObject.AddComponent<Image>();
        image.color = new Color32(12,11,16,255);
        var field = inputBox.gameObject.AddComponent<VRCUrlInputField>();
        field.targetGraphic = image;
        field.navigation = new Navigation { mode = Navigation.Mode.None };
        field.textComponent = Caption(inputBox,font,"",0,0,767,64,26);
        field.characterLimit = 256;
        view.movieQuery = field;
        view.moviePrefix = new VRCUrl("https://vr-m.net/0/s?q=");
        Option(menu,target,font,"Search",nameof(AfterglowView.SearchMovies),410,255,200,true);
        string[] keys = { nameof(AfterglowView.MovieOne),nameof(AfterglowView.MovieTwo),
            nameof(AfterglowView.MovieThree),nameof(AfterglowView.MovieFour),nameof(AfterglowView.MovieFive) };
        view.movieRows = new Text[5];
        for (int i=0;i<5;i++)
        {
            var row = Option(menu,target,font,"",keys[i],0,169-i*81,1020);
            row.alignment = TextAnchor.MiddleLeft;
            view.movieRows[i] = row;
        }
        view.movieStatus = Caption(menu,font,"",0,-239,988,86,28);
        view.movieStatus.resizeTextForBestFit = true;
        view.movieStatus.resizeTextMinSize = 16;
        view.movieStatus.resizeTextMaxSize = 28;
        view.moviePage = Caption(menu,font,"",-206,-330,201,66,28);
        view.moviePage.alignment = TextAnchor.MiddleCenter;
        Option(menu,target,font,"Prev",nameof(AfterglowView.MoviesPrevious),-421,-330,171);
        Option(menu,target,font,"Next",nameof(AfterglowView.MoviesNext),8,-330,171);
        view.moviePlayLabel = Option(menu,target,font,"Check title",nameof(AfterglowView.ConfirmMovie),316,-330,385,true);
        // The SDK only accepts VRCUrls supplied at edit time or entered by a person.
        // These local constants never initiate requests. Only use the returned result's ID.
        view.movieSelections = new VRCUrl[50];
        for (int i = 0; i < view.movieSelections.Length; i++)
            view.movieSelections[i] = new VRCUrl("https://vr-m.net/0/l/" + i);
        view.moviePlayback = new VRCUrl[10000];
        for (int i = 0; i < view.moviePlayback.Length; i++)
            view.moviePlayback[i] = new VRCUrl("https://vr-m.net/p/" + i + ".m3u8");
        menu.gameObject.SetActive(false);
    }

    static bool MediaUISearchPatched()
    {
        string root = System.IO.Path.GetDirectoryName(Application.dataPath);
        string path = System.IO.Path.Combine(root, "Packages/gay.arti.mediaui/Runtime/Scripts/NyaResultsManager.cs");
        if (!System.IO.File.Exists(path)) return false;
        string text = System.IO.File.ReadAllText(path);
        if (text.Contains("?input=")) return false;
        // Strict: exactly the three expected definitions, correct host, category
        // path, ?q= parameter and empty initial value. Unrelated ?q= occurrences,
        // decorative text, duplicates, mixed states and extra definitions fail.
        var re = new System.Text.RegularExpressions.Regex(
            "private\\s+VRCUrl\\s+(searchURL_(movies|tv|anime))\\s*=\\s*new\\s+VRCUrl\\(\"https://vrc\\.nya\\.llc/v1/(mov|tv|anime)/search\\?q=\"\\);");
        var matches = re.Matches(text);
        if (matches.Count != 3) return false;
        var expected = new System.Collections.Generic.Dictionary<string, string> {
            { "searchURL_movies", "mov" }, { "searchURL_tv", "tv" }, { "searchURL_anime", "anime" }
        };
        var seen = new System.Collections.Generic.HashSet<string>();
        foreach (System.Text.RegularExpressions.Match m in matches)
        {
            string name = m.Groups[1].Value, cat = m.Groups[3].Value;
            if (!expected.ContainsKey(name) || expected[name] != cat) return false;
            if (!seen.Add(name)) return false;
        }
        if (seen.Count != 3) return false;
        var all = System.Text.RegularExpressions.Regex.Matches(text, "private\\s+VRCUrl\\s+searchURL_\\w+\\s*=");
        return all.Count == 3;
    }

    static void SetupNya(AfterglowView view, UdonBehaviour target, Transform root, GameObject prefab, Font font)
    {
        var instance = (GameObject)PrefabUtility.InstantiatePrefab(prefab,root);
        instance.transform.localPosition = new Vector3(-2.55f,0,-.1f);
        PrefabUtility.RecordPrefabInstancePropertyModifications(instance.transform);
        UdonSharpBehaviour manager = null;
        foreach (var candidate in instance.GetComponentsInChildren<UdonSharpBehaviour>(true))
        {
            if (candidate != null && candidate.GetType().FullName == "Arti.NyaResultsManager")
            {
                if (manager != null) throw new InvalidOperationException("Found multiple MediaUI result managers.");
                manager = candidate;
            }
        }
        if (manager == null) throw new InvalidOperationException("MediaUI 0.8.0 results manager not found. Confirm its Udon programs compiled.");
        var data = new SerializedObject(manager);
        var controller = data.FindProperty("VideoPlayerUIController");
        var input = data.FindProperty("UrlInputField");
        if (controller == null || input == null) throw new InvalidOperationException("Unexpected MediaUI version. Check field names.");
        controller.objectReferenceValue = target;
        input.objectReferenceValue = view.mediaInput;
        data.ApplyModifiedProperties();
        // MediaUI 0.8.0 hardcodes its search URLs as private, non-serialized
        // fields with ?input=, but the live Nya API expects ?q=: ?input= returns
        // {"message":"Internal Error"} while ?q= returns results. The top lists
        // work either way. The scene cannot patch a non-serialized field, so the
        // package source has to be patched once; report it clearly instead of
        // silently installing a browser whose search cannot work.
        if (!MediaUISearchPatched())
            Notice("MediaUI installed. Its search URLs still use ?input=; the live Nya API expects ?q=. Run Tools/patch-mediaui.py (or the MOVIES.md one-liner) and reimport. The Movies/TV/Anime top lists work without the patch.");
        SaveLink(manager);
        var managerBacking = UdonSharpEditorUtility.GetBackingUdonBehaviour(manager);
        if (!managerBacking) throw new InvalidOperationException("MediaUI backing behaviour missing.");
        SaveLink(managerBacking);
        view.acceptMediaUI = true;
        var info = Rect(root,"Player feedback",0,1030,62);
        info.localPosition = new Vector3(0,.94f,-.18f);
        info.localScale = Vector3.one*.002f;
        info.gameObject.AddComponent<Canvas>().renderMode = RenderMode.WorldSpace;
        view.providerNotice = Caption(info,font,"",0,0,1024,62,29);
        view.providerNotice.alignment = TextAnchor.MiddleCenter;
    }

    [MenuItem(Menu + "7 - Verify movie panel wiring")]
    public static void CheckMovies()
    {
        var view = CurrentCinema();
        if (view == null) return;
        string report = "";
        if (view.playerFeedback == null)
            report += "No local player feedback. Use step 9 on an existing SDK cinema.\n";
        else
        {
            var monitor = view.mediaGraph.GetComponent<AfterglowPlayback>();
            if (!monitor || !monitor.status || UdonSharpEditorUtility.GetBackingUdonBehaviour(monitor) != view.playerFeedback ||
                view.mediaGraph == view.playerFeedback)
            { Notice("Feedback listener or label missing on the SDK player. Check the two separate Udon behaviours."); return; }
            report += "Local player event listener and status label connected.\n";
        }
        if (view.moviePanel != null)
        {
            if (view.controlUrl == null || view.controlUrl.Get() != "https://vrchat.github.io/packages/index.json")
                report += "Older panel lacks Test GitHub. Use a fresh test scene for the control.\n";
            if (!view.movieQuery || view.movieQuery == view.mediaInput || !view.moviePage || !view.movieStatus ||
                !view.moviePlayLabel || view.movieRows == null || view.movieRows.Length != 5 ||
                Array.Exists(view.movieRows, x => x == null) || view.moviePrefix == null ||
                view.moviePrefix.Get() != "https://vr-m.net/0/s?q=" || view.movieSelections == null ||
                view.movieSelections.Length != 50 || view.moviePlayback == null || view.moviePlayback.Length != 10000)
            { Notice("Check VRMovie UI and URL tables. Save, reopen and confirm the Udon program serialized all fields."); return; }
            for (int i = 0; i < 50; i++)
                if (view.movieSelections[i] == null || view.movieSelections[i].Get() != "https://vr-m.net/0/l/" + i)
                { Notice("VRMovie selection table mismatch."); return; }
            for (int i = 0; i < 10000; i++)
                if (view.moviePlayback[i] == null || view.moviePlayback[i].Get() != "https://vr-m.net/p/" + i + ".m3u8")
                { Notice("VRMovie playback table mismatch."); return; }
            report += "VRMovie references and local address tables present.\n";
        }
        if (view.acceptMediaUI)
        {
            var root = view.stage.Find(NyaRoot);
            bool linked = false;
            if (root)
            {
                foreach (var manager in root.GetComponentsInChildren<UdonSharpBehaviour>(true))
                {
                    if (!manager || manager.GetType().FullName != "Arti.NyaResultsManager") continue;
                    var data = new SerializedObject(manager);
                    var c = data.FindProperty("VideoPlayerUIController");
                    var u = data.FindProperty("UrlInputField");
                    linked = c != null && u != null && c.objectReferenceValue == view.GetComponent<UdonBehaviour>() &&
                             u.objectReferenceValue == view.mediaInput;
                }
            }
            if (!linked) { Notice("MediaUI links missing. Check MOVIES.md."); return; }
            if (!MediaUISearchPatched()) { Notice("MediaUI search URLs still use ?input=. The live Nya API expects ?q=. Run Tools/patch-mediaui.py and reimport."); return; }
            report += "MediaUI controller and URL field match. Search URLs use ?q=.\n";
        }
        Notice(report == "" ? "No provider panels installed." : report + "Run a private two-client test. No service was contacted.");
    }
}
