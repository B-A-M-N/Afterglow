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

    const string Folder = "Assets/Afterglow/";

    const string ViewSource = Folder + "AfterglowView.cs";

    const string ViewProgram = Folder + "AfterglowView.asset";

    const string SessionSource = Folder + "AfterglowRoomSession.cs";

    const string SessionProgram = Folder + "AfterglowRoomSession.asset";

    const string WatchSource = Folder + "AfterglowPlayback.cs";

    const string WatchProgram = Folder + "AfterglowPlayback.asset";

    const string Prefab = "Packages/com.vrchat.worlds/Samples/UdonExampleScene/Prefabs/VideoPlayers/UdonSyncPlayer (AVPro).prefab";

    const string Menu = "Tools/Afterglow/";

    const string Title = "Afterglow";

    // Batch runs log instead of blocking on a modal dialog.
    static bool Batch => Application.isBatchMode;

    static void Notice(string text)
    {
        Debug.Log("[Afterglow] " + text);
        if (!Batch) EditorUtility.DisplayDialog(Title, text, "OK");
    }

    [MenuItem(Menu + "1 - Prepare Udon programs")]
    public static void Prepare()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling) return;
        if (!Pair(ViewSource, ViewProgram, typeof(AfterglowView)) ||
            !Pair(SessionSource, SessionProgram, typeof(AfterglowRoomSession)) ||
            !Pair(WatchSource, WatchProgram, typeof(AfterglowPlayback))) return;
        AssetDatabase.SaveAssets();
        Selection.activeObject = AssetDatabase.LoadAssetAtPath<UdonSharpProgramAsset>(ViewProgram);
        Notice("Three programs are paired. Compile all UdonSharp programs, then use step 2.");
    }

    static bool Pair(string path, string assetPath, Type expected)
    {
        var script = AssetDatabase.LoadAssetAtPath<MonoScript>(path);
        if (script == null || script.GetClass() != expected)
        { Notice("Check the Console and script path " + path); return false; }
        if (AssetDatabase.LoadMainAssetAtPath(assetPath) != null || System.IO.File.Exists(assetPath))
        {
            if (Paired(path, assetPath)) return true;
            Notice("A different asset occupies " + assetPath + ". Nothing was overwritten.");
            return false;
        }
        var program = ScriptableObject.CreateInstance<UdonSharpProgramAsset>();
        program.sourceCsScript = script;
        AssetDatabase.CreateAsset(program, assetPath);
        if (Paired(path, assetPath)) return true;
        Notice("Could not verify " + assetPath + ". Check UdonSharp compilation.");
        return false;
    }

    static bool Paired(string path, string assetPath)
    {
        var program = AssetDatabase.LoadAssetAtPath<UdonSharpProgramAsset>(assetPath);
        return program != null && program.sourceCsScript != null &&
            program.sourceCsScript == AssetDatabase.LoadAssetAtPath<MonoScript>(path);
    }

    static bool Ready()
    {
        return Paired(ViewSource, ViewProgram) && Paired(SessionSource, SessionProgram) &&
               Paired(WatchSource, WatchProgram);
    }

    [MenuItem(Menu + "2 - Add shared AVPro screen")]
    public static void Build()
    {
        var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(Prefab);
        if (prefab == null)
        {
            foreach (string guid in AssetDatabase.FindAssets("UdonSyncPlayer t:Prefab"))
            {
                var path = AssetDatabase.GUIDToAssetPath(guid);
                if (path.EndsWith("/UdonSyncPlayer (AVPro).prefab", StringComparison.OrdinalIgnoreCase))
                { prefab = AssetDatabase.LoadAssetAtPath<GameObject>(path); break; }
            }
        }
        if (prefab == null)
        { Notice("Select the SDK's UdonSyncPlayer (AVPro) prefab in the Project window and use the selected prefab command."); return; }
        Create(prefab);
    }

    [MenuItem(Menu + "Add from selected player prefab")]
    public static void Selected()
    {
        var prefab = Selection.activeObject as GameObject;
        if (prefab == null || !PrefabUtility.IsPartOfPrefabAsset(prefab))
        { Notice("Select a complete video player prefab asset in the Project window."); return; }
        Create(prefab);
    }

    static void Create(GameObject prefab)
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling) return;
        if (!Ready()) { Notice("Run step 1 or pair the UdonSharp programs manually first."); return; }
        TMP_FontAsset font = null;
        try { font = EnsureTmpFontAsset(); }
        catch (Exception error) { Notice("TextMeshPro setup failed. " + error.Message); return; }
        var root = new GameObject("Afterglow - shared cinema");
        try
        {
            var stage = Child(root.transform, "Local stage");
            var mount = Child(stage, "Player mount");
            var player = (GameObject)PrefabUtility.InstantiatePrefab(prefab, mount);
            if (player == null) throw new InvalidOperationException("Could not instantiate player prefab.");
            foreach (var t in player.GetComponentsInChildren<Transform>(true))
            {
                if (!t.gameObject.isStatic) continue;
                GameObjectUtility.SetStaticEditorFlags(t.gameObject, (StaticEditorFlags)0);
                PrefabUtility.RecordPrefabInstancePropertyModifications(t.gameObject);
            }
            foreach (var component in player.GetComponentsInChildren<Component>(true))
            {
                if (component != null && component.GetType().Name == "VRCObjectSync")
                    throw new InvalidOperationException("Use a prefab without synchronized transforms.");
            }
            var video = player.GetComponentInChildren<VRC.SDK3.Video.Components.Base.BaseVRCVideoPlayer>(true);
            if (video == null) throw new InvalidOperationException("The prefab has no video player component.");

            float bottom = Fit(mount, player);

            // The sample's input path is removed only after the geometry that
            // depends on its canvas has been measured. Fit() reads the
            // world-space canvas above; removing it first would change the
            // result.
            StripSample(player);

            var view = root.AddUdonSharpComponent<AfterglowView>();
            if (view == null) throw new InvalidOperationException("Compile the UdonSharp program before building.");
            var session = root.AddUdonSharpComponent<AfterglowRoomSession>();
            if (session == null) throw new InvalidOperationException("Compile the UdonSharp session program before building.");
            // Every button targets the VIEW's backing behaviour. A second, empty
            // UdonBehaviour would accept SendCustomEvent and do nothing, which
            // serialises cleanly and fails only at runtime.
            var udon = UdonSharpEditorUtility.GetBackingUdonBehaviour(view);
            if (udon == null) throw new InvalidOperationException("Missing Udon backing behaviour for the view.");

            view.stage = stage;
            view.speakers = player.GetComponentsInChildren<AudioSource>(true);
            session.player = video;
            view.session = session;
            // A fresh installation starts with an empty, aligned list.
            view.sourceNames = new string[0];
            view.sourceUrls = new VRC.SDKBase.VRCUrl[0];

            // The cinema dock replaces the old seven-button strip, the stacked
            // status bar and the separate Media & Cast launcher. It also owns
            // the single visible room status label.
            MakeDock(view, session, udon, font, stage, bottom);
            MakeSettings(view, udon, font, stage, bottom);
            MakeScreenOverlays(view, font, player);
            MakeControls(view, session, udon, font, stage, player);
            AttachFeedback(view, session, video);
            if (view.idleScreen != null) session.feedback.idleScreen = view.idleScreen;

            // Stationary recovery pill aligned with the dock's home position
            // behind the moving stage: starts inactive at home and is revealed
            // automatically by AfterglowView.PlaceNow() when the screen moves.
            var dock = Panel(root.transform, "Recall station", 260, 56, new Vector3(0f, bottom - .18f, .03f));
            ButtonAt(dock, udon, font, "Recall screen", nameof(AfterglowView.PlaceAfterDelay), 0, 248, 48, ToneNormal, "pin");
            view.recallStation = dock.gameObject;
            dock.gameObject.SetActive(false);
            if (UnityEngine.Object.FindObjectOfType<EventSystem>() == null)
            {
                var events = Child(root.transform, "EventSystem").gameObject;
                events.AddComponent<EventSystem>();
                events.AddComponent<StandaloneInputModule>();
            }
            root.transform.position = new Vector3(0f, 1.85f, 3.2f);
            UdonSharpEditorUtility.CopyProxyToUdon(view);
            UdonSharpEditorUtility.CopyProxyToUdon(session);
            if (session.feedback != null) UdonSharpEditorUtility.CopyProxyToUdon(session.feedback);
            if (view.speakers.Length == 0) Debug.LogWarning("Afterglow found no AudioSources. Check the prefab's own audio controls.", root);
            Undo.RegisterCreatedObjectUndo(root, "Add Afterglow cinema");
            Selection.activeGameObject = root;
            if (SceneView.lastActiveSceneView != null) SceneView.lastActiveSceneView.FrameSelected();
            Debug.Log("Afterglow created with one session writer, one input field, a cinema dock and a Media & Cast drawer.", root);
        }
        catch (Exception error)
        {
            UnityEngine.Object.DestroyImmediate(root);
            Debug.LogException(error);
            Notice("Creation stopped. Check the Unity Console. " + error.Message);
        }
    }

    // The SDK sample prefab ships its own input canvas and its own Udon
    // writer. Both are inherited into the instance, and either one is a
    // competing submission path: the canvas can push a URL to the sample
    // writer's OnURLChanged, and the writer can load a URL on its own.
    // The instance is unpacked and the sample's input path is removed before
    // Afterglow adds anything, so the generated hierarchy has exactly one
    // receiver, one writer and one listener.
    static void StripSample(GameObject player)
    {
        // Unpack first. A removal made on a prefab instance without unpacking
        // would be re-inherited the next time the prefab updates.
        PrefabUtility.UnpackPrefabInstance(player, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);

        var writers = player.GetComponentsInChildren<UdonBehaviour>(true);
        var fields = player.GetComponentsInChildren<VRCUrlInputField>(true);
        var canvases = player.GetComponentsInChildren<Canvas>(true);

        // An unknown layout is refused, not guessed at. The shipped sample has
        // exactly one writer and exactly one URL field; a prefab with a
        // different shape needs review, not a heuristic.
        if (writers.Length != 1)
            throw new InvalidOperationException("Unknown prefab layout: expected one sample writer, found " + writers.Length + ".");
        if (fields.Length != 1)
            throw new InvalidOperationException("Unknown sample layout: expected one URL field, found " + fields.Length + ".");
        if (canvases.Length != 1)
            throw new InvalidOperationException("Unknown sample layout: expected one input canvas, found " + canvases.Length + ".");

        // The canvas that owns the sample's URL field. Everything under it is
        // the sample's input path.
        var sample = fields[0].transform;
        while (sample != null && sample.GetComponent<Canvas>() == null) sample = sample.parent;
        if (sample == null || !sample.IsChildOf(player.transform))
            throw new InvalidOperationException("The sample input canvas is not part of this prefab instance.");

        // Remove the writer, not the object it lives on: the same object
        // carries the AVPro player that Afterglow keeps.
        UnityEngine.Object.DestroyImmediate(writers[0]);
        UnityEngine.Object.DestroyImmediate(sample.gameObject);

        // Nothing that can submit on its own may survive. The AVPro player,
        // the audio routing and the screen materials are untouched.
        if (player.GetComponentsInChildren<UdonBehaviour>(true).Length != 0)
            throw new InvalidOperationException("A sample writer survived removal.");
        if (player.GetComponentsInChildren<VRCUrlInputField>(true).Length != 0)
            throw new InvalidOperationException("The sample URL field survived removal.");
        if (player.GetComponentsInChildren<Canvas>(true).Length != 0)
            throw new InvalidOperationException("The sample input canvas survived removal.");
    }

    // Remove any end-edit or submit listener that would push the field's text
    // to a graph on its own. A deliberate button is the only submission path.
    static void StripAutoSubmit(VRCUrlInputField field)
    {
        foreach (var component in field.GetComponents<MonoBehaviour>())
        {
            if (component == null) continue;
            var data = new SerializedObject(component);
            var iterator = data.GetIterator();
            while (iterator.Next(true))
            {
                if (iterator.name != "m_MethodName" || iterator.propertyType != SerializedPropertyType.String) continue;
                string path = iterator.propertyPath;
                if (path.IndexOf("EndEdit", StringComparison.OrdinalIgnoreCase) < 0 &&
                    path.IndexOf("Submit", StringComparison.OrdinalIgnoreCase) < 0) continue;
                string prefix = path.Substring(0, path.LastIndexOf('.') + 1);
                var state = data.FindProperty(prefix + "m_CallState");
                if (state == null || state.intValue == 0) continue;
                var target = data.FindProperty(prefix + "m_Target");
                var arg = data.FindProperty(prefix + "m_Arguments.m_StringArgument");
                string evt = arg == null ? "" : arg.stringValue;
                if (target != null) target.objectReferenceValue = null;
                if (arg != null) arg.stringValue = "";
                if (state != null) state.intValue = 0;
                data.ApplyModifiedProperties();
                Debug.Log("[Afterglow] Removed an automatic submit listener" +
                          (string.IsNullOrEmpty(evt) ? "" : " (" + evt + ")") +
                          " from " + component.GetType().Name + ".");
            }
        }
    }

    // The receiver's own feedback listener. It reports start, ready, error and
    // end events into the session and writes local diagnostics onto the single
    // shared Room status label (guarded by lastMessage so stale timers never
    // erase newer room messages).
    static void AttachFeedback(AfterglowView view, AfterglowRoomSession session,
                               VRC.SDK3.Video.Components.Base.BaseVRCVideoPlayer video)
    {
        var listener = video.gameObject.AddUdonSharpComponent<AfterglowPlayback>();
        if (!listener) throw new InvalidOperationException("Could not attach the playback listener.");
        listener.status = session.status;
        listener.session = session;
        session.feedback = listener;
        var backing = UdonSharpEditorUtility.GetBackingUdonBehaviour(listener);
        if (!backing) throw new InvalidOperationException("Check UdonSharp program pairing for the feedback listener.");
        SaveLink(listener);
    }

    // ------------------------------------------------------------- plumbing

    static void SaveLink(Component c)
    {
        EditorUtility.SetDirty(c);
        if (PrefabUtility.IsPartOfPrefabInstance(c)) PrefabUtility.RecordPrefabInstancePropertyModifications(c);
    }

    // ------------------------------------------------------------ TMP assets

    // ---------------------------------------------------- sprites and icons

    // Normalize all displayed content to the direction of the player's own input canvas.
    static float Fit(Transform mount, GameObject player)
    {
        var canvases = player.GetComponentsInChildren<Canvas>(true);
        foreach (var canvas in canvases)
        {
            if (canvas.renderMode != RenderMode.WorldSpace) continue;
            mount.rotation = Quaternion.Inverse(canvas.transform.rotation);
            break;
        }
        Bounds bounds = new Bounds();
        bool found = false;
        foreach (var renderer in player.GetComponentsInChildren<MeshRenderer>(true))
        {
            if (renderer.bounds.size.x <= .001f) continue;
            if (!found) bounds = renderer.bounds;
            else bounds.Encapsulate(renderer.bounds);
            found = true;
        }
        Vector3[] corners = new Vector3[4];
        foreach (var canvas in canvases)
        {
            if (canvas.renderMode != RenderMode.WorldSpace) continue;
            ((RectTransform)canvas.transform).GetWorldCorners(corners);
            foreach (var point in corners)
            {
                if (!found) bounds = new Bounds(point, Vector3.zero);
                else bounds.Encapsulate(point);
                found = true;
            }
        }
        if (!found || bounds.size.x < .01f) throw new InvalidOperationException("No usable screen bounds.");
        float factor = 2.38f / bounds.size.x;
        mount.localScale = Vector3.one * factor;
        mount.localPosition = -bounds.center * factor;
        return -bounds.extents.y * factor;
    }
}
