// Stage 3: open the SAVED scene in a new process, prove the UdonSharp
// programs compiled from their current source, and read the serialized state
// back. A reference that was wired in memory but did not serialise shows up
// here and nowhere else. A program asset that merely exists does not.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.UI;
using UdonSharp;
using UdonSharpEditor;
using VRC.SDK3.Components;
using VRC.Udon;

public static class AfterglowReopenProbe
{
    static readonly StringBuilder Report = new StringBuilder();
    static readonly List<string> Problems = new List<string>();
    static int programs;

    static void Line(string s)
    {
        Report.AppendLine(s);
        Debug.Log("[AfterglowReopen] " + s);
    }

    static void Problem(string s)
    {
        Problems.Add(s);
        Line("PROBLEM      " + s);
    }

    public static void Run()
    {
        int code = 1;
        try
        {
            Compile();

            string scene = AssetDatabase.FindAssets("Afterglow-Clean t:Scene")
                .Select(AssetDatabase.GUIDToAssetPath).FirstOrDefault();
            if (string.IsNullOrEmpty(scene))
                throw new InvalidOperationException("no saved scene to reopen");
            Line("opening      " + scene);

            var loaded = EditorSceneManager.OpenScene(scene, OpenSceneMode.Single);
            if (!loaded.IsValid()) throw new InvalidOperationException("scene did not open");

            var roots = loaded.GetRootGameObjects();
            var viewRoot = roots.FirstOrDefault(g => g.GetComponent<AfterglowView>() != null);
            if (viewRoot == null) throw new InvalidOperationException("no AfterglowView root after reopen");

            var view = viewRoot.GetComponent<AfterglowView>();
            // Inactive children included: a control that was disabled and left
            // wired is still a control.
            var all = viewRoot.GetComponentsInChildren<Component>(true)
                .Where(c => c != null).ToArray();

            var sessions = all.OfType<AfterglowRoomSession>().ToArray();
            var listeners = all.OfType<AfterglowPlayback>().ToArray();
            var fields = all.OfType<VRCUrlInputField>().ToArray();
            var behaviours = all.OfType<UdonBehaviour>().ToArray();

            Line("root         " + viewRoot.name);
            Line("session      " + sessions.Length);
            Line("listener     " + listeners.Length);
            Line("url field    " + fields.Length);
            Line("udon         " + behaviours.Length);

            if (sessions.Length != 1) Problem("room writer count " + sessions.Length);
            if (listeners.Length != 1) Problem("playback listener count " + listeners.Length);
            if (fields.Length != 1) Problem("URL field count " + fields.Length);
            if (viewRoot.GetComponents<AfterglowView>().Length != 1) Problem("view count");

            // Every Udon behaviour below the root must be one of ours. An
            // inherited sample writer is a competing submission path.
            foreach (var udon in behaviours)
            {
                var proxy = UdonSharpEditorUtility.GetProxyBehaviour(udon);
                if (proxy is AfterglowView || proxy is AfterglowRoomSession || proxy is AfterglowPlayback)
                    continue;
                Problem("an unexpected Udon behaviour is attached: " + udon.gameObject.name);
            }

            foreach (var component in all)
            {
                string name = component.GetType().Name;
                if (name == "VRCObjectSync") Problem("a synchronized transform is attached");
                if (name.IndexOf("UdonSyncPlayer", StringComparison.OrdinalIgnoreCase) >= 0)
                    Problem("the SDK sample writer is still attached");
            }

            // Executable program data, not just a program asset.
            foreach (var udon in behaviours) ValidateProgram(udon);
            Line("programs=3" + (programs == 3 ? "" : "  (validated " + programs + ")"));
            if (programs != 3) Problem("only " + programs + " of 3 programs produced executable data");

            if (sessions.Length == 1)
            {
                var s = sessions[0];
                Line("session.player   " + (s.player != null));
                Line("session.feedback " + (s.feedback != null));
                Line("session.status   " + (s.status != null));
                Line("session.revision " + s.revision);
                Line("session.mode     " + s.mode);
                Line("session.hostId   " + s.hostPlayerId);
                Line("session.castHosts " + (s.castHosts == null ? "null" : s.castHosts.Length.ToString()));
                if (s.player == null) Problem("session.player lost on serialise");
                if (s.feedback == null) Problem("session.feedback lost on serialise");
                if (s.revision != 0) Problem("revision not initial " + s.revision);
                if (s.mode != AfterglowRoomSession.Idle) Problem("mode not Idle");
                if (s.hostPlayerId != -1) Problem("host id not -1");
                if (s.castHosts == null || s.castHosts.Length == 0)
                    Problem("the test scene has no approved cast host");
                for (int i = 0; s.castHosts != null && i < s.castHosts.Length; i++)
                {
                    string host = s.castHosts[i] ?? "";
                    if (host.Length == 0 || host.IndexOf('/') >= 0 || host.IndexOf(':') >= 0 ||
                        host.IndexOf('@') >= 0 || host.IndexOf('?') >= 0)
                        Problem("cast host is not a bare host name");
                }
            }

            Line("view.session     " + (view.session != null));
            Line("view.mediaInput  " + (view.mediaInput != null));
            Line("view.catalogPanel " + (view.catalogPanel != null));
            if (view.session == null) Problem("view.session lost on serialise");
            if (view.mediaInput == null) Problem("view.mediaInput lost on serialise");
            if (view.catalogPanel == null) Problem("view.catalogPanel lost on serialise");
            Line("hostOnlyControls " + (view.hostOnlyControls == null ? "null" : view.hostOnlyControls.Length.ToString()));
            if (view.hostOnlyControls == null || view.hostOnlyControls.Length < 7)
                Problem("host-only control list missing or incomplete");
            if (view.hostOnlyControls != null)
                foreach (var g in view.hostOnlyControls)
                    if (g == null || !g.activeSelf)
                        Problem("host-only control saved inactive or null: " + (g == null ? "null" : g.name));
            if (view.guestBanner == null || view.guestBanner.activeSelf)
                Problem("guestBanner missing or saved active instead of inactive");
            if (view.idleScreen == null) Problem("idleScreen missing");
            if (view.dimmer == null) Problem("dimmer missing");
            if (view.seekSlider == null || view.volumeSlider == null || view.brightnessSlider == null)
                Problem("cinema dock sliders missing");
            if (view.settingsPanel == null || view.settingsPanel.activeSelf)
                Problem("settingsPanel missing or saved active");
            if (view.session != null &&
                (view.session.feedback == null || view.session.feedback.status != view.session.status))
                Problem("playback feedback listener not wired to shared Room status label");
            if (view.session != null && view.session.feedback != null && view.session.feedback.idleScreen != view.idleScreen)
                Problem("playback feedback listener not wired to idleScreen");

            if (view.mediaInput != null)
            {
                string url = view.mediaInput.GetUrl() == null ? "" : view.mediaInput.GetUrl().Get();
                Line("link field       " + (string.IsNullOrEmpty(url) ? "empty" : "NOT EMPTY"));
                if (!string.IsNullOrEmpty(url)) Problem("link field not empty after reopen");
                CheckAutoSubmit(view.mediaInput);
            }

            var viewBacking = UdonSharpEditorUtility.GetBackingUdonBehaviour(view);
            var viewMethods = new HashSet<string>(
                typeof(AfterglowView).GetMethods().Select(m => m.Name));
            int buttons = 0, bound = 0;
            foreach (var button in all.OfType<Button>())
            {
                int n = button.onClick.GetPersistentEventCount();
                if (n == 0) continue;
                buttons++;
                bool ok = n == 1;
                if (ok)
                {
                    var target = button.onClick.GetPersistentTarget(0) as UdonBehaviour;
                    string method = button.onClick.GetPersistentMethodName(0);
                    // For UdonBehaviour.SendCustomEvent the custom event name lives
                    // in m_Arguments.m_StringArgument, not GetPersistentMethodName.
                    string eventName = "";
                    var so = new SerializedObject(button);
                    var calls = so.FindProperty("m_OnClick.m_PersistentCalls.m_Calls");
                    if (calls == null)
                        calls = so.FindProperty("onClick.m_PersistentCalls.m_Calls");
                    if (calls != null && calls.isArray && calls.arraySize == 1)
                    {
                        var argProp = calls.GetArrayElementAtIndex(0)
                            .FindPropertyRelative("m_Arguments.m_StringArgument");
                        if (argProp != null) eventName = argProp.stringValue;
                    }
                    ok = target != null && target == viewBacking &&
                         method == "SendCustomEvent" && !string.IsNullOrEmpty(eventName) &&
                         viewMethods.Contains(eventName);
                }
                if (ok)
                {
                    var bg = button.targetGraphic as UnityEngine.UI.Image;
                    var tmpLabels = button.GetComponentsInChildren<TMPro.TextMeshProUGUI>(true);
                    if (bg == null || bg.sprite == null || bg.material == null ||
                        tmpLabels.Length < 1 || tmpLabels[0].font == null)
                    {
                        ok = false;
                        Problem("button " + button.gameObject.name + " lost glass material, sprite or TMP font");
                    }
                    if (ok && !LabelAndIconClear(button))
                    {
                        ok = false;
                        Problem("button " + button.gameObject.name + " label overlaps icon or leaves button bounds");
                    }
                }
                Line("button   " + button.gameObject.name + "  listeners=" + n +
                     (ok ? "" : "   PROBLEM"));
                if (ok) bound++; else Problem("button " + button.gameObject.name + " is not bound to the view");
            }
            Line("buttons          " + bound + "/" + buttons);
            if (bound < 4) Problem("expected at least 4 bound buttons, found " + bound);

            if (Problems.Count > 0)
                throw new InvalidOperationException("reopen audit failed: " + string.Join("; ", Problems));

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
            File.WriteAllText(Path.Combine(Application.dataPath, "..", "reopen-report.txt"), Report.ToString());
            EditorApplication.Exit(code);
        }
    }

    // A forced, fresh compile, then a check that it actually completed. If the
    // completion or error status cannot be established, this fails.
    static void Compile()
    {
        if (EditorApplication.isCompiling || EditorApplication.isUpdating)
            throw new InvalidOperationException("the editor was still compiling when the probe started");
        UdonSharp.Compiler.UdonSharpCompilerV1.CompileSync();
        AssetDatabase.Refresh();
        if (UdonSharpProgramAsset.AnyUdonSharpScriptHasError())
            throw new InvalidOperationException("UdonSharp reported compile errors after a forced compile");
        Line("compile      complete");
    }

    static void ValidateProgram(UdonBehaviour udon)
    {
        string name = udon.gameObject.name;
        try
        {
            var asset = UdonSharpEditorUtility.GetUdonSharpProgramAsset(udon);
            if (asset == null) { Problem("no UdonSharp program asset on " + name); return; }
            if (asset.sourceCsScript == null) { Problem("program " + asset.name + " has no source script"); return; }
            if (asset.CompiledVersion != asset.ScriptVersion)
            { Problem("program " + asset.name + " is not compiled from its current source"); return; }
            var real = asset.GetRealProgram();
            if (real == null) { Problem("program " + asset.name + " has no executable program"); return; }
            if (real.ByteCode == null || real.ByteCode.Length == 0)
            { Problem("program " + asset.name + " produced no byte code"); return; }
            if (real.EntryPoints == null) { Problem("program " + asset.name + " has no entry points"); return; }
            if (udon.HasError)
            { Problem("behaviour " + name + " has an Udon error: " + udon.LastErrorReason); return; }
            programs++;
            Line("program      " + name + "  " + asset.name + "  bytes=" + real.ByteCode.Length);
        }
        catch (Exception e)
        {
            Problem("program " + name + " could not be validated: " + e.Message);
        }
    }

    // The link field must not auto-submit. A listener that pushes the field's
    // text to a graph on end-edit is a second submission path.
    static void CheckAutoSubmit(VRCUrlInputField field)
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
                if (state != null && state.intValue != 0)
                    Problem("the link field still auto-submits on " + component.GetType().Name);
            }
        }
    }

    static Rect LocalBox(RectTransform space, RectTransform t)
    {
        var corners = new Vector3[4];
        t.GetWorldCorners(corners);
        float minX = float.MaxValue, maxX = float.MinValue, minY = float.MaxValue, maxY = float.MinValue;
        foreach (var c in corners)
        {
            Vector3 p = space.InverseTransformPoint(c);
            minX = Mathf.Min(minX, p.x); maxX = Mathf.Max(maxX, p.x);
            minY = Mathf.Min(minY, p.y); maxY = Mathf.Max(maxY, p.y);
        }
        return new Rect(minX, minY, maxX - minX, maxY - minY);
    }

    static bool LabelAndIconClear(Button button)
    {
        var btnRect = button.transform as RectTransform;
        if (btnRect == null) return false;
        // Media cards have a 16:9 Thumbnail + Title + Host layout, not a single Label.
        if (button.transform.Find("Thumbnail") != null) return true;
        var label = button.transform.Find("Label") as RectTransform;
        if (label == null) return false;
        Rect outer = btnRect.rect;
        var tmp = label.GetComponent<TMPro.TextMeshProUGUI>();
        bool hasText = tmp != null && !string.IsNullOrEmpty(tmp.text);
        var icon = button.transform.Find("Icon") as RectTransform;
        if (icon != null)
        {
            Rect i = LocalBox(btnRect, icon);
            if (i.xMin < outer.xMin - 1f || i.xMax > outer.xMax + 1f ||
                i.yMin < outer.yMin - 1f || i.yMax > outer.yMax + 1f) return false;
            if (!hasText) return true;
            Rect l = LocalBox(btnRect, label);
            if (l.xMin < outer.xMin - 1f || l.xMax > outer.xMax + 1f ||
                l.yMin < outer.yMin - 1f || l.yMax > outer.yMax + 1f) return false;
            return l.xMin >= i.xMax + 7.5f;
        }
        Rect lbl = LocalBox(btnRect, label);
        return lbl.xMin >= outer.xMin - 1f && lbl.xMax <= outer.xMax + 1f &&
               lbl.yMin >= outer.yMin - 1f && lbl.yMax <= outer.yMax + 1f;
    }
}