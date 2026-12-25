// Stage 2: run the builder exactly as the menu would, save the scene, then
// read the saved file back from disk and audit it.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class AfterglowGenerateProbe
{
    static readonly StringBuilder Report = new StringBuilder();

    static void Line(string s)
    {
        Report.AppendLine(s);
        Debug.Log("[AfterglowGenerate] " + s);
    }

    public static void Run()
    {
        int code = 1;
        try
        {
            Compile();
            AfterglowBuilder.Prepare();
            Line("prepare      done");

            int programs = ValidatePrograms();
            Line("programs=" + programs);
            if (programs != 3) throw new InvalidOperationException("only " + programs + " of 3 programs compiled");

            var script = AssetDatabase.LoadAssetAtPath<MonoScript>("Assets/Afterglow/AfterglowRoomSession.cs");
            if (script == null || script.GetClass() == null)
                throw new InvalidOperationException("AfterglowRoomSession.cs did not import");
            Line("room session " + script.GetClass().Name);

            // A stale scene from an earlier run would be found by the reopen probe
            // instead of the one just built, so every copy is removed first.
            foreach (var guid in AssetDatabase.FindAssets("Afterglow-Clean t:Scene"))
            {
                string stale = AssetDatabase.GUIDToAssetPath(guid);
                if (!string.IsNullOrEmpty(stale)) AssetDatabase.DeleteAsset(stale);
            }

            AfterglowBuilder.CreateTestScene();
            Line("scene        generated");

            string scene = AssetDatabase.FindAssets("Afterglow-Clean t:Scene")
                .Select(AssetDatabase.GUIDToAssetPath).FirstOrDefault();
            if (string.IsNullOrEmpty(scene))
                throw new InvalidOperationException("no scene was saved");

            string yaml = File.ReadAllText(scene);
            Line("scene path   " + scene);
            Line("scene bytes  " + yaml.Length);

            // Unity serializes a MonoBehaviour by script GUID, not by class
            // name. m_Name only carries GameObject names, so counting class
            // names would always read zero.
            string viewGuid = AssetDatabase.AssetPathToGUID("Assets/Afterglow/AfterglowView.cs");
            string sessionGuid = AssetDatabase.AssetPathToGUID("Assets/Afterglow/AfterglowRoomSession.cs");
            string listenerGuid = AssetDatabase.AssetPathToGUID("Assets/Afterglow/AfterglowPlayback.cs");
            Line("view guid    " + viewGuid);
            Line("session guid " + sessionGuid);

            int sessions = Count(yaml, "guid: " + sessionGuid);
            int views = Count(yaml, "guid: " + viewGuid);
            int listeners = Count(yaml, "guid: " + listenerGuid);
            int eventSystems = Count(yaml, "m_Name: EventSystem");
            int canvases = Count(yaml, "--- !u!223 ");
            int urlField = Count(yaml, "m_Name: Viewing link");
            int smartPlay = Count(yaml, "m_Name: Play\n");
            int legacyPlay = Count(yaml, "m_Name: PlayDirect");
            int watchCast = Count(yaml, "m_Name: WatchCast");
            int stopRoom = Count(yaml, "m_Name: StopRoom");
            int retry = Count(yaml, "m_Name: Retry");
            int autoSubmit = Count(yaml, "OnURLChanged");
            int testFeed = Count(yaml, "roomTestFeed");
            int testView = Count(yaml, "AG_TEST_VIEW");

            Line("session      " + sessions);
            Line("view         " + views);
            Line("listener     " + listeners);
            Line("eventsystem  " + eventSystems);
            Line("canvas       " + canvases);
            Line("input field  " + urlField);
            Line("buttons      Play=" + smartPlay + " legacyPlay=" + legacyPlay + " WatchCast=" + watchCast +
                 " StopRoom=" + stopRoom + " Retry=" + retry);
            Line("auto-submit  " + autoSubmit);
            Line("roomTestFeed " + testFeed);
            Line("AG_TEST_VIEW " + testView);

            var urls = System.Text.RegularExpressions.Regex.Matches(yaml, "https?://[^\\s\"'<>]+")
                .Cast<System.Text.RegularExpressions.Match>().Select(m => m.Value).Distinct().ToArray();
            // The count, never the value. A link in a scene may be a bearer URL.
            Line("embedded url " + urls.Length);

            var problems = new System.Collections.Generic.List<string>();
            if (sessions != 1) problems.Add("session writer count " + sessions);
            if (views != 1) problems.Add("view count " + views);
            if (listeners != 1) problems.Add("listener count " + listeners);
            if (eventSystems != 1) problems.Add("EventSystem count " + eventSystems);
            if (canvases < 1) problems.Add("no canvas");
            if (urlField != 1) problems.Add("link field count " + urlField);
            if (smartPlay != 1) problems.Add("smart Play button count " + smartPlay);
            if (legacyPlay != 0) problems.Add("legacy PlayDirect button still present: " + legacyPlay);
            if (watchCast != 0) problems.Add("separate WatchCast button still present: " + watchCast);
            if (stopRoom != 1) problems.Add("StopRoom button count " + stopRoom);
            if (retry != 1) problems.Add("Retry button count " + retry + " (expected 1: Settings popover)");
            if (autoSubmit != 0) problems.Add("OnURLChanged auto-submit present");
            if (testFeed != 0) problems.Add("roomTestFeed present");
            if (testView != 0) problems.Add("AG_TEST_VIEW present");
            if (urls.Length != 0) problems.Add("embedded URL(s): " + urls[0]);

            // Read the live scene state too, for the things YAML cannot show.
            var roots = EditorSceneManager.GetActiveScene().GetRootGameObjects();
            var viewRoot = roots.FirstOrDefault(g => g.GetComponent<AfterglowView>() != null);
            if (viewRoot == null) problems.Add("no AfterglowView root");
            else
            {
                var view = viewRoot.GetComponent<AfterglowView>();
                var live = viewRoot.GetComponents<AfterglowRoomSession>();
                Line("live sessions " + live.Length);
                if (live.Length != 1) problems.Add("live session components " + live.Length);
                if (view.mediaInput == null) problems.Add("mediaInput null");
                else
                {
                    string v = view.mediaInput.GetUrl() == null ? "" : view.mediaInput.GetUrl().Get();
                    Line("link value   " + (string.IsNullOrEmpty(v) ? "empty" : v));
                    if (!string.IsNullOrEmpty(v)) problems.Add("link field not empty");
                }
                if (view.session == null) problems.Add("view.session null");
                if (view.sourceUrls == null || view.sourceUrls.Length != 0) problems.Add("source list not empty");
                if (view.sourceNames == null || view.sourceNames.Length != 0) problems.Add("source names not empty");
            }

            problems.AddRange(LayoutProblems());

            if (problems.Count > 0)
                throw new InvalidOperationException("audit failed: " + string.Join("; ", problems));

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
            File.WriteAllText(Path.Combine(Application.dataPath, "..", "generate-report.txt"), Report.ToString());
            EditorApplication.Exit(code);
        }
    }

    // The validator lives in the package, in AfterglowLayout, so the
    // in-editor check and this probe cannot drift apart. This only reports
    // what it finds; a second copy of the logic would be a second thing to fix.
    static List<string> LayoutProblems()
    {
        int checkedControls;
        var found = Afterglow.Editor.AfterglowLayout.Problems(out checkedControls);
        Line("layout       " + checkedControls + " controls checked, " + found.Count + " problems");
        return found.Select(p => "layout: " + p).ToList();
    }

    static int Count(string haystack, string needle)
    {
        int n = 0, i = 0;
        while ((i = haystack.IndexOf(needle, i, StringComparison.Ordinal)) >= 0) { n++; i += needle.Length; }
        return n;
    }

    // A forced, fresh compile, then a check that it actually completed. If the
    // completion or error status cannot be established, this fails.
    static void Compile()
    {
        if (EditorApplication.isCompiling || EditorApplication.isUpdating)
            throw new InvalidOperationException("the editor was still compiling when the probe started");
        UdonSharp.Compiler.UdonSharpCompilerV1.CompileSync();
        AssetDatabase.Refresh();
        if (UdonSharp.UdonSharpProgramAsset.AnyUdonSharpScriptHasError())
            throw new InvalidOperationException("UdonSharp reported compile errors after a forced compile");
        Line("compile      complete");
    }

    // Executable program data for the three behaviours, not just an asset.
    static int ValidatePrograms()
    {
        int count = 0;
        foreach (var type in new[] { typeof(AfterglowView), typeof(AfterglowRoomSession), typeof(AfterglowPlayback) })
        {
            var asset = UdonSharpEditor.UdonSharpEditorUtility.GetUdonSharpProgramAsset(type);
            if (asset == null) { Line("PROBLEM      no program asset for " + type.Name); continue; }
            if (asset.CompiledVersion != asset.ScriptVersion)
            { Line("PROBLEM      " + asset.name + " is not compiled from its current source"); continue; }
            var real = asset.GetRealProgram();
            if (real == null || real.ByteCode == null || real.ByteCode.Length == 0)
            { Line("PROBLEM      " + asset.name + " produced no byte code"); continue; }
            count++;
        }
        return count;
    }
}