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
            var floorShader = Shader.Find("Standard")
                           ?? Shader.Find("Universal Render Pipeline/Lit")
                           ?? Shader.Find("Unlit/Color");
            if (floorRenderer != null && floorShader != null)
            {
                var floorMat = SaveMaterial("AfterglowTestFloor", floorShader, m =>
                {
                    m.color = new Color(0.08f, 0.075f, 0.11f, 1f);
                    if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", 0.25f);
                    if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", 0.72f);
                });
                floorRenderer.sharedMaterial = floorMat;
            }
            var probeGo = new GameObject("Lounge Reflection Probe", typeof(ReflectionProbe));
            probeGo.transform.position = new Vector3(0f, 1.4f, 0.8f);
            var probe = probeGo.GetComponent<ReflectionProbe>();
            probe.mode = UnityEngine.Rendering.ReflectionProbeMode.Realtime;
            probe.refreshMode = UnityEngine.Rendering.ReflectionProbeRefreshMode.OnAwake;
            probe.boxProjection = true;
            probe.size = new Vector3(12f, 6f, 12f);
            probe.intensity = 0.85f;
            var light = new GameObject("Test light", typeof(Light));
            light.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
            var dirLight = light.GetComponent<Light>();
            dirLight.type = LightType.Directional;
            dirLight.intensity = 0.55f;
            dirLight.color = new Color(0.92f, 0.90f, 1.0f, 1f);
            AddLoungeSeating();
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
            UdonSharpEditor.UdonSharpEditorUtility.CopyProxyToUdon(view);
            UdonSharpEditor.UdonSharpEditorUtility.CopyProxyToUdon(sessions[0]);
            if (sessions[0].feedback != null) UdonSharpEditor.UdonSharpEditorUtility.CopyProxyToUdon(sessions[0].feedback);
            EditorUtility.SetDirty(view);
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

    static void AddLoungeSeating()
    {
        var std = Shader.Find("Standard")
               ?? Shader.Find("Universal Render Pipeline/Lit")
               ?? Shader.Find("Unlit/Color");
        Material MakeLoungeMat(string name, Color col, float gloss)
        {
            if (std == null) return null;
            return SaveMaterial(name, std, m =>
            {
                m.color = col;
                if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", gloss);
            });
        }
        var couchMat = MakeLoungeMat("AfterglowCouchFabric", new Color(0.16f, 0.14f, 0.21f, 1f), 0.08f);
        var cushionMat = MakeLoungeMat("AfterglowCouchCushion", new Color(0.21f, 0.18f, 0.27f, 1f), 0.06f);
        var pillowPeachMat = MakeLoungeMat("AfterglowPillowPeach", new Color(0.86f, 0.57f, 0.45f, 1f), 0.08f);
        var pillowCreamMat = MakeLoungeMat("AfterglowPillowCream", new Color(0.84f, 0.80f, 0.76f, 1f), 0.08f);
        var woodMat = MakeLoungeMat("AfterglowWoodDark", new Color(0.13f, 0.09f, 0.07f, 1f), 0.35f);
        var beanbagMat = MakeLoungeMat("AfterglowBeanbagFabric", new Color(0.46f, 0.27f, 0.28f, 1f), 0.05f);
        var rugMat = MakeLoungeMat("AfterglowLoungeRug", new Color(0.13f, 0.11f, 0.17f, 1f), 0.04f);

        var lounge = new GameObject("Afterglow Lounge");

        // Soft warm cinema rug
        var rug = LoungePart(lounge.transform, "Lounge Rug", PrimitiveType.Cube,
            new Vector3(0f, 0.008f, 0.35f), new Vector3(4.8f, 0.016f, 3.2f), Quaternion.identity, rugMat, false);

        // Warm overhead lounge glow
        var glowGo = new GameObject("Lounge Warm Light", typeof(Light));
        glowGo.transform.SetParent(lounge.transform, false);
        glowGo.transform.localPosition = new Vector3(0f, 2.7f, -0.4f);
        var glow = glowGo.GetComponent<Light>();
        glow.type = LightType.Point;
        glow.color = new Color(1.0f, 0.83f, 0.70f, 1f);
        glow.range = 8.5f;
        glow.intensity = 0.75f;

        // Semi-circular lounge viewing ring facing the screen at (0, 1.85, 3.2)
        BuildCouch(lounge.transform, "Main Couch", new Vector3(0f, 0f, -1.65f), 0f,
            couchMat, cushionMat, woodMat, pillowPeachMat, pillowCreamMat);
        BuildCouch(lounge.transform, "Side Couch", new Vector3(-2.45f, 0f, -0.45f), 42f,
            couchMat, cushionMat, woodMat, pillowCreamMat, pillowPeachMat);

        // Big comfy beanbag chair completing the viewing ring on the right
        BuildBeanbag(lounge.transform, "Big Beanbag Chair", new Vector3(2.25f, 0f, -0.45f), -42f, beanbagMat);
    }

    static GameObject LoungePart(Transform parent, string name, PrimitiveType shape,
        Vector3 pos, Vector3 scale, Quaternion rot, Material mat, bool keepCollider = true)
    {
        var go = GameObject.CreatePrimitive(shape);
        go.name = name;
        go.transform.SetParent(parent, false);
        go.transform.localPosition = pos;
        go.transform.localRotation = rot;
        go.transform.localScale = scale;
        var rend = go.GetComponent<Renderer>();
        if (rend != null && mat != null) rend.sharedMaterial = mat;
        if (!keepCollider)
        {
            var col = go.GetComponent<Collider>();
            if (col != null) UnityEngine.Object.DestroyImmediate(col);
        }
        return go;
    }

    static void AddSeatStation(Transform parent, string name, Vector3 seatPos, Vector3 exitPos, Vector3 colliderSize)
    {
        var seat = new GameObject(name);
        seat.transform.SetParent(parent, false);
        seat.transform.localPosition = seatPos;
        var box = seat.AddComponent<BoxCollider>();
        box.isTrigger = true;
        box.size = colliderSize;

        var enter = new GameObject("Enter").transform;
        enter.SetParent(seat.transform, false);
        enter.localPosition = Vector3.zero;
        enter.localRotation = Quaternion.identity;

        var exit = new GameObject("Exit").transform;
        exit.SetParent(seat.transform, false);
        exit.localPosition = exitPos - seatPos;
        exit.localRotation = Quaternion.identity;

        var station = seat.AddComponent<VRCStation>();
        station.stationEnterPlayerLocation = enter;
        station.stationExitPlayerLocation = exit;
        station.canUseStationFromStation = true;
        station.disableStationExit = false;
    }

    static void BuildCouch(Transform parent, string name, Vector3 pos, float yawDeg,
        Material frameMat, Material cushionMat, Material woodMat, Material pillowA, Material pillowB)
    {
        var root = new GameObject(name).transform;
        root.SetParent(parent, false);
        root.localPosition = pos;
        root.localRotation = Quaternion.Euler(0f, yawDeg, 0f);

        // Wooden legs
        float[] lx = { -0.96f, 0.96f };
        float[] lz = { -0.34f, 0.34f };
        for (int i = 0; i < 2; i++)
            for (int j = 0; j < 2; j++)
                LoungePart(root, "Leg", PrimitiveType.Cylinder,
                    new Vector3(lx[i], 0.06f, lz[j]), new Vector3(0.06f, 0.06f, 0.06f), Quaternion.identity, woodMat, false);

        // Base frame & backrest & armrests
        LoungePart(root, "Base", PrimitiveType.Cube, new Vector3(0f, 0.21f, 0f), new Vector3(2.16f, 0.18f, 0.88f), Quaternion.identity, frameMat);
        LoungePart(root, "Backrest", PrimitiveType.Cube, new Vector3(0f, 0.56f, -0.34f), new Vector3(2.16f, 0.56f, 0.20f), Quaternion.Euler(-8f, 0f, 0f), frameMat);
        LoungePart(root, "Arm Left", PrimitiveType.Cube, new Vector3(-0.98f, 0.43f, 0.02f), new Vector3(0.20f, 0.34f, 0.84f), Quaternion.identity, frameMat);
        LoungePart(root, "Arm Right", PrimitiveType.Cube, new Vector3(0.98f, 0.43f, 0.02f), new Vector3(0.20f, 0.34f, 0.84f), Quaternion.identity, frameMat);

        // Two plush seat cushions + two back cushions
        LoungePart(root, "Seat Cushion L", PrimitiveType.Cube, new Vector3(-0.44f, 0.36f, 0.06f), new Vector3(0.84f, 0.14f, 0.68f), Quaternion.identity, cushionMat);
        LoungePart(root, "Seat Cushion R", PrimitiveType.Cube, new Vector3(0.44f, 0.36f, 0.06f), new Vector3(0.84f, 0.14f, 0.68f), Quaternion.identity, cushionMat);
        LoungePart(root, "Back Cushion L", PrimitiveType.Cube, new Vector3(-0.44f, 0.62f, -0.21f), new Vector3(0.82f, 0.36f, 0.14f), Quaternion.Euler(-12f, 0f, 0f), cushionMat, false);
        LoungePart(root, "Back Cushion R", PrimitiveType.Cube, new Vector3(0.44f, 0.62f, -0.21f), new Vector3(0.82f, 0.36f, 0.14f), Quaternion.Euler(-12f, 0f, 0f), cushionMat, false);

        // Throw pillows
        LoungePart(root, "Pillow L", PrimitiveType.Cube, new Vector3(-0.74f, 0.54f, -0.06f), new Vector3(0.30f, 0.30f, 0.11f), Quaternion.Euler(-14f, 22f, 12f), pillowA, false);
        LoungePart(root, "Pillow R", PrimitiveType.Cube, new Vector3(0.74f, 0.54f, -0.06f), new Vector3(0.30f, 0.30f, 0.11f), Quaternion.Euler(-14f, -24f, -10f), pillowB, false);

        // Two interactive VRChat seats
        AddSeatStation(root, "Seat Left", new Vector3(-0.44f, 0.43f, 0.08f), new Vector3(-0.44f, 0.05f, 0.78f), new Vector3(0.76f, 0.24f, 0.62f));
        AddSeatStation(root, "Seat Right", new Vector3(0.44f, 0.43f, 0.08f), new Vector3(0.44f, 0.05f, 0.78f), new Vector3(0.76f, 0.24f, 0.62f));
    }

    static void BuildBeanbag(Transform parent, string name, Vector3 pos, float yawDeg, Material mat)
    {
        var root = new GameObject(name).transform;
        root.SetParent(parent, false);
        root.localPosition = pos;
        root.localRotation = Quaternion.Euler(0f, yawDeg, 0f);

        // Wide slouchy beanbag base + plush back bolster
        LoungePart(root, "Beanbag Body", PrimitiveType.Sphere, new Vector3(0f, 0.28f, 0.02f), new Vector3(1.22f, 0.58f, 1.24f), Quaternion.identity, mat);
        LoungePart(root, "Beanbag Back", PrimitiveType.Sphere, new Vector3(0f, 0.50f, -0.32f), new Vector3(0.96f, 0.68f, 0.64f), Quaternion.Euler(-18f, 0f, 0f), mat, false);

        AddSeatStation(root, "Beanbag Seat", new Vector3(0f, 0.36f, 0.10f), new Vector3(0f, 0.05f, 0.88f), new Vector3(0.95f, 0.34f, 0.90f));
    }
}