// Optional, local-only scene creation. No account, no publication and no
// command-line VRChat launch. The result is a clean scene: one session writer,
// one receiver, one listener, an empty link field and an empty source list.
using System;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using VRC.SDK3.Components;

public static partial class AfterglowBuilder
{
    // The local test scene names the one relay host the operator approved.
    // The stock scene stays unconfigured on purpose: it must show the visible
    // "no relay" state instead of silently accepting any address. This is a
    // host name, never a credential.
    const string TestCastHost = "view.example";

    [MenuItem(Menu + "9 - Save private relay scene copy")]
    public static void SaveRelayScene()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling) return;
        string host = (Environment.GetEnvironmentVariable("AFTERGLOW_VIEW_HOST") ?? "").Trim().ToLowerInvariant();
        if (Uri.CheckHostName(host) != UriHostNameType.Dns || !host.Contains(".") ||
            host.Contains("example") || host.EndsWith(".invalid") || host.EndsWith(".test") ||
            host.EndsWith(".local") || host.EndsWith(".") || host.EndsWith(".localhost"))
            throw new InvalidOperationException("Set AFTERGLOW_VIEW_HOST to the approved public DNS name before opening Unity.");
        var scene = UnityEngine.SceneManagement.SceneManager.GetActiveScene();
        var sessions = UnityEngine.Object.FindObjectsOfType<AfterglowRoomSession>(true);
        if (sessions.Length != 1 || sessions[0].gameObject.scene != scene || scene.isDirty ||
            !scene.path.StartsWith(Folder + "Afterglow-Clean"))
            throw new InvalidOperationException("Open one saved clean test scene first.");
        string path = AssetDatabase.GenerateUniqueAssetPath(Folder + "Afterglow-Private.unity");
        if (!EditorSceneManager.SaveScene(scene, path, true)) throw new InvalidOperationException("Copy failed.");
        scene = EditorSceneManager.OpenScene(path);
        var room = UnityEngine.Object.FindObjectOfType<AfterglowRoomSession>(true);
        room.castHosts = new [] {host};
        room.deployment = true;
        UdonSharpEditor.UdonSharpEditorUtility.CopyProxyToUdon(room);
        EditorUtility.SetDirty(room);
        EditorSceneManager.MarkSceneDirty(scene);
        if (!EditorSceneManager.SaveScene(scene)) throw new InvalidOperationException("Save failed.");
        Debug.Log("Afterglow private scene saved " + path);
    }

    [MenuItem(Menu + "8 - Create clean test scene")]
    public static void CreateTestScene()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling) return;
        if (!Ready()) { Notice("Use step 1 and compile the UdonSharp programs first."); return; }
        const string worldPath = "Packages/com.vrchat.worlds/Samples/UdonExampleScene/Prefabs/VRCWorld.prefab";
        GameObject world = AssetDatabase.LoadAssetAtPath<GameObject>(worldPath);
        GameObject player = AssetDatabase.LoadAssetAtPath<GameObject>(Prefab);
        if (!world || !world.GetComponent<VRCSceneDescriptor>() || !player)
        { Notice("The SDK sample paths differ. Create the scene manually from the SDK world prefab."); return; }
        if (!Batch && !EditorUtility.DisplayDialog(Title,
            "Create a separate clean test scene with the installed SDK world, a floor and the shared player? " +
            "It contains no third-party package. Save existing edits when prompted. This never builds or publishes.",
            "Create", "Cancel")) return;
        if (!Batch && !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
        // An empty scene. The default-game-object template is an editor asset
        // this project does not need, and creating a scene from it depends on
        // editor template state that a batch run cannot guarantee.
        var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        if (!scene.IsValid()) return;
        try
        {
            var instance = (GameObject)PrefabUtility.InstantiatePrefab(world, scene);
            instance.transform.position = new Vector3(0f, .05f, 0f);
            instance.transform.rotation = Quaternion.identity;
            PrefabUtility.RecordPrefabInstancePropertyModifications(instance.transform);
            var ground = GameObject.CreatePrimitive(PrimitiveType.Cube);
            ground.name = "Test floor";
            ground.transform.localScale = new Vector3(12f, .2f, 12f);
            ground.transform.position = new Vector3(0f, -.1f, 0f);
            var floorRenderer = ground.GetComponent<Renderer>();
            if (floorRenderer != null)
            {
                var floorMat = SaveMaterial("AfterglowTestFloor", Shader.Find("Standard"), m =>
                {
                    m.color = new Color(0.10f, 0.095f, 0.14f, 1f);
                    m.SetFloat("_Glossiness", 0.15f);
                });
                floorRenderer.sharedMaterial = floorMat;
            }
            var light = new GameObject("Test light", typeof(Light));
            light.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
            light.GetComponent<Light>().type = LightType.Directional;
            Selection.activeGameObject = null;
            Create(player);
            var obj = Selection.activeGameObject;
            if (!obj || obj.scene != scene || !obj.GetComponent<AfterglowView>())
                throw new InvalidOperationException("Check the cinema creation error first.");
            var view = obj.GetComponent<AfterglowView>();
            var sessions = obj.GetComponents<AfterglowRoomSession>();
            if (sessions.Length != 1) throw new InvalidOperationException("Expected exactly one session writer.");
            if (view.mediaInput == null) throw new InvalidOperationException("The link field is missing.");
            if (view.session == null) throw new InvalidOperationException("The view is not linked to the session.");
            // The test scene is the one place a cast host is configured. It is
            // a plain host name: no scheme, no credential, no query.
            sessions[0].castHosts = new[] { TestCastHost };
            sessions[0].mediaHosts = new string[0];
            EditorUtility.SetDirty(sessions[0]);
            string file = AssetDatabase.GenerateUniqueAssetPath(Folder + "Afterglow-Clean.unity");
            if (!EditorSceneManager.SaveScene(scene, file)) throw new InvalidOperationException("Save the new scene manually.");
            Selection.activeGameObject = obj;
            Notice("Saved " + file + ". Build & Test for Windows, then run step 4 to check the wiring.");
        }
        catch (Exception error)
        {
            Debug.LogException(error);
            Notice("Test setup stopped. Inspect the new scene before saving. " + error.Message);
        }
    }
}