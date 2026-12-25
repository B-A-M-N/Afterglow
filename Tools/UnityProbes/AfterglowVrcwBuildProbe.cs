// DISPOSABLE LOCAL-BUILD PROBE. Test tooling only: it lives in Tools/UnityProbes,
// is copied into a throwaway project under /tmp, and is never part of
// World/Assets/Afterglow or of any user artifact. It never publishes, uploads or
// opens a network socket.
//
// What it does, in one process:
//   1. compiles the UdonSharp programs the release package pairs;
//   2. saves the clean test scene exactly as the menu does;
//   3. seeds the SAVED list with three controlled entries, so a live run never
//      has to paste into a world-space VRCUrlInputField (the third entry is a
//      loopback address the session must refuse);
//   4. applies the SDK's layers and collision matrix;
//   5. builds the .vrcw through the SDK's own builder API;
//   6. reads the built bundle back from disk, checks the saved list is in it,
//      and prints the artifact path for the harness to copy.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;
using UdonSharp;
using UdonSharpEditor;
using VRC.Editor;
using VRC.SDKBase;
using VRC.SDK3.Components;
using VRC.Udon;

public static class AfterglowVrcwBuildProbe
{
    // The whole visible VRChat window is a desktop mirror of these. A 16:9
    // desktop window at 1280x720 matches the launch resolution the harness uses.
    const int Width = 1280;
    const int Height = 720;

    const string Mark = "[AGVrcw]";

    // Test-only control list. The loopback entry must be refused by
    // AfterglowRoomSession.Validate; the other two must play.
    const string MuxUrl = "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8";

    static readonly List<string> Problems = new List<string>();
    static string scenePath;
    static string bundlePath;
    static int entries;

    static void Line(string s)
    {
        Debug.Log(Mark + " " + s);
    }

    static void Problem(string s)
    {
        Problems.Add(s);
        Debug.LogError(Mark + " PROBLEM " + s);
    }

    // The build entry point. Fire-and-forget async: the SDK builder's Build()
    // awaits editor frames, so a synchronous wrapper would deadlock it.
    public static void Run()
    {
        _ = RunAsync();
    }

    static async System.Threading.Tasks.Task RunAsync()
    {
        int code = 1;
        try
        {
            if (EditorUserBuildSettings.activeBuildTarget != BuildTarget.StandaloneWindows64)
                throw new InvalidOperationException(
                    "active build target is " + EditorUserBuildSettings.activeBuildTarget +
                    "; this must be launched with -buildTarget StandaloneWindows64");

            Compile();
            Line("compile      complete");

            AfterglowBuilder.Prepare();
            if (!ProgramsAreCurrent()) throw new InvalidOperationException("a UdonSharp program is not current");
            Line("programs     3 current");

            scenePath = GenerateScene();
            Line("scene        " + scenePath);

            int saved = SeedSavedList();
            Line("saved list   " + saved + " entries");

            ApplySdkLayers();
            Line("layers       applied");

            await System.Threading.Tasks.Task.Yield();
            await System.Threading.Tasks.Task.Yield();

            bundlePath = await BuildWorld();
            Line("built        " + bundlePath);

            AuditBundle();
            if (Problems.Count > 0) throw new InvalidOperationException(string.Join("; ", Problems));

            File.WriteAllText(Path.Combine(Application.dataPath, "..", "vrcw-build-report.txt"),
                Report());
            Line("RESULT       PASS");
            code = 0;
        }
        catch (Exception e)
        {
            Line("RESULT       FAIL  " + e.Message);
            Debug.LogException(e);
        }
        finally
        {
            EditorApplication.Exit(code);
        }
    }

    // ------------------------------------------------------------- compile

    static void Compile()
    {
        if (EditorApplication.isCompiling || EditorApplication.isUpdating)
            throw new InvalidOperationException("the editor was still compiling when the probe started");
        UdonSharp.Compiler.UdonSharpCompilerV1.CompileSync();
        AssetDatabase.Refresh();
        if (UdonSharpProgramAsset.AnyUdonSharpScriptHasError())
            throw new InvalidOperationException("UdonSharp reported compile errors after a forced compile");
    }

    static bool ProgramsAreCurrent()
    {
        foreach (var type in new[] { typeof(AfterglowView), typeof(AfterglowRoomSession), typeof(AfterglowPlayback) })
        {
            var asset = UdonSharpEditorUtility.GetUdonSharpProgramAsset(type);
            if (asset == null) { Problem("no program asset for " + type.Name); continue; }
            if (asset.CompiledVersion != asset.ScriptVersion)
            { Problem(asset.name + " is not compiled from its current source"); continue; }
            var real = asset.GetRealProgram();
            if (real == null || real.ByteCode == null || real.ByteCode.Length == 0)
            { Problem(asset.name + " produced no byte code"); continue; }
        }
        return Problems.Count == 0;
    }

    // --------------------------------------------------------------- scene

    // The release package's own generator, run headless exactly as the menu
    // does. A scene this probe built by hand would not be the shipped one.
    static string GenerateScene()
    {
        foreach (var guid in AssetDatabase.FindAssets("Afterglow-Clean t:Scene"))
        {
            string stale = AssetDatabase.GUIDToAssetPath(guid);
            if (!string.IsNullOrEmpty(stale)) AssetDatabase.DeleteAsset(stale);
        }
        AfterglowBuilder.CreateTestScene();
        string found = AssetDatabase.FindAssets("Afterglow-Clean t:Scene")
            .Select(AssetDatabase.GUIDToAssetPath).FirstOrDefault();
        if (string.IsNullOrEmpty(found)) throw new InvalidOperationException("no scene was saved");
        return found;
    }

    // Put the control list into the scene's saved list and into the source
    // list. The scene is re-saved, so what ships in the bundle is what this
    // wrote. Udon cannot build a VRCUrl from a string at runtime, so the list
    // has to be serialized exactly like this.
    static int SeedSavedList()
    {
        var scene = EditorSceneManager.OpenScene(scenePath);
        var view = UnityEngine.Object.FindObjectOfType<AfterglowView>();
        if (view == null) throw new InvalidOperationException("the scene has no AfterglowView");

        var names = new List<string>();
        var urls = new List<VRCUrl>();

        // 1. A plain MP4. Establishes baseline AVPro decode and audio.
        names.Add("Sintel MP4 (Control)");
        urls.Add(new VRCUrl("https://media.w3.org/2010/05/sintel/trailer.mp4"));
        // 2. An HLS stream. Establishes the manifest path, not just a file.
        names.Add("Mux HLS (Control)");
        urls.Add(new VRCUrl(MuxUrl));
        // 3. A loopback host. Validate() must refuse it; a live run that shows
        //    this card and then refuses it is the negative control.
        names.Add("Rejected Loopback Test");
        urls.Add(new VRCUrl("https://127.0.0.1/blocked.mp4"));

        // An explicit relay, only when the caller supplied one. It is a cast
        // host, so it also has to be on the session's allowlist to validate.
        string relay = (Environment.GetEnvironmentVariable("AG_VRCW_RELAY_URL") ?? "").Trim();
        string relayHost = "";
        if (relay.Length > 0)
        {
            if (!relay.StartsWith("https://")) throw new InvalidOperationException("relay URL must be HTTPS");
            int end = relay.IndexOf('/', 8);
            relayHost = (end < 0 ? relay.Substring(8) : relay.Substring(8, end - 8)).ToLowerInvariant();
            names.Add("Live Relay (Control)");
            urls.Add(new VRCUrl(relay));
        }

        view.sourceNames = names.ToArray();
        view.sourceUrls = urls.ToArray();
        UdonSharpEditorUtility.CopyProxyToUdon(view);

        var session = UnityEngine.Object.FindObjectOfType<AfterglowRoomSession>();
        if (session == null) throw new InvalidOperationException("the scene has no AfterglowRoomSession");
        if (relayHost.Length > 0)
        {
            var hosts = new List<string>();
            if (session.castHosts != null) hosts.AddRange(session.castHosts.Where(h => !string.IsNullOrEmpty(h)));
            if (!hosts.Contains(relayHost)) hosts.Add(relayHost);
            session.castHosts = hosts.ToArray();
            UdonSharpEditorUtility.CopyProxyToUdon(session);
            Line("relay host   " + relayHost);
        }

        EditorUtility.SetDirty(view);
        EditorUtility.SetDirty(session);
        EditorSceneManager.MarkSceneDirty(scene);
        if (!EditorSceneManager.SaveScene(scene, scenePath))
            throw new InvalidOperationException("the seeded scene could not be saved");

        entries = names.Count;
        return names.Count;
    }

    static void ApplySdkLayers()
    {
        if (!UpdateLayers.AreLayersSetup()) UpdateLayers.SetupEditorLayers();
        if (!UpdateLayers.IsCollisionLayerMatrixSetup()) UpdateLayers.SetupCollisionLayerMatrix();
        if (!UpdateLayers.AreLayersSetup() || !UpdateLayers.IsCollisionLayerMatrixSetup())
            throw new InvalidOperationException("the SDK refused to set up layers or the collision matrix");
    }

    // --------------------------------------------------------------- build

    static async System.Threading.Tasks.Task<string> BuildWorld()
    {
        var panel = EditorWindow.GetWindow<VRCSdkControlPanel>();
        if (panel == null) throw new InvalidOperationException("the SDK control panel could not be opened");
        if (!VRCSdkControlPanel.TryGetBuilder<VRC.SDK3.Editor.IVRCSdkWorldBuilderApi>(out var builder) || builder == null)
            throw new InvalidOperationException("no world builder is registered");
        var concrete = builder as VRC.SDK3.Editor.VRCSdkControlPanelWorldBuilder;
        if (concrete == null) throw new InvalidOperationException("unexpected world builder type " + builder.GetType().Name);
        if (!concrete.IsValidBuilder(out string reason))
            throw new InvalidOperationException("the builder is not valid: " + reason);

        Line("building     StandaloneWindows64");
        string path = await builder.Build();
        if (string.IsNullOrEmpty(path)) throw new InvalidOperationException("the builder returned no path");
        if (!File.Exists(path)) throw new InvalidOperationException("no bundle at " + path);
        if (new FileInfo(path).Length == 0) throw new InvalidOperationException("the bundle is empty");
        return path;
    }

    // Read the bundle back and prove the saved list is inside it. A build that
    // reports success while the seeded list was dropped is a silent failure:
    // the world loads, the panel opens, the grid is empty.
    static void AuditBundle()
    {
        byte[] bytes = File.ReadAllBytes(bundlePath);
        Line("bundle bytes " + bytes.Length);
        if (bytes.Length < 1024) Problem("the bundle is implausibly small");

        // Asset bundles store the serialized scene, so the literal URLs are
        // present as UTF-8. Search the raw bytes rather than trusting the
        // build exit status.
        string haystack = System.Text.Encoding.UTF8.GetString(bytes);
        string[] required =
        {
            "media.w3.org/2010/05/sintel/trailer.mp4",
            MuxUrl,
            "https://127.0.0.1/blocked.mp4",
            "Sintel MP4 (Control)",
            "Rejected Loopback Test",
        };
        foreach (string needle in required)
            if (haystack.IndexOf(needle, StringComparison.Ordinal) < 0)
                Problem("the bundle does not contain " + needle);

        // The build target's platform tag is part of the bundle name; a
        // Windows bundle built for the wrong target will not load here.
        string name = Path.GetFileName(bundlePath);
        Line("bundle name  " + name);
        if (!name.StartsWith("scene-standalonewindows64-", StringComparison.OrdinalIgnoreCase))
            Problem("unexpected bundle name " + name);
    }

    static string Report()
    {
        var lines = new List<string>
        {
            "scene  " + scenePath,
            "bundle " + bundlePath,
            "entries " + entries,
        };
        lines.AddRange(Problems.Select(p => "problem  " + p));
        lines.Add("result " + (Problems.Count == 0 ? "PASS" : "FAIL"));
        return string.Join("\n", lines) + "\n";
    }
}
