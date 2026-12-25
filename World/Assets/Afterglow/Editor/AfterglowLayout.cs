// The layout validator, shared by the in-editor check and the build probe.
//
// Headless tests cannot see a layout. The panel that shipped with the link
// field running 161 px under four buttons, and two of those buttons stacked on
// each other, passed every headless check. This measures the real rectangles
// and fails on a collision.
//
// Everything is measured in the panel's own local space, where one unit is one
// canvas pixel. Measuring in world space instead reads metres: a panel scaled
// to 0.002 is about 2 m wide, so a 1 m tolerance let a control hang 500 px off
// the edge and still pass.
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace Afterglow.Editor
{
    public static class AfterglowLayout
    {
        // The minimum clear space between two distinct controls, in pixels.
        public const float MinGutter = 12f;
        // A border may be a pixel off; anything more is a real collision.
        public const float Tolerance = 1f;

        static bool IsInteractable(RectTransform t)
        {
            foreach (var component in t.GetComponents<MonoBehaviour>())
            {
                if (component == null) continue;
                string name = component.GetType().Name;
                if (name == "Button" || name == "InputField" || name == "VRCUrlInputField" || name == "Slider") return true;
            }
            return false;
        }

        static Rect LocalRect(RectTransform panel, RectTransform t)
        {
            var corners = new Vector3[4];
            t.GetWorldCorners(corners);
            float minX = float.MaxValue, maxX = float.MinValue;
            float minY = float.MaxValue, maxY = float.MinValue;
            foreach (var corner in corners)
            {
                Vector3 p = panel.InverseTransformPoint(corner);
                minX = Mathf.Min(minX, p.x); maxX = Mathf.Max(maxX, p.x);
                minY = Mathf.Min(minY, p.y); maxY = Mathf.Max(maxY, p.y);
            }
            return new Rect(minX, minY, maxX - minX, maxY - minY);
        }

        static Rect PanelRect(RectTransform panel)
        {
            Vector2 size = panel.rect.size;
            return new Rect(-size.x / 2f, -size.y / 2f, size.x, size.y);
        }

        // Status labels are named "Text" by the builder's caption helper, so
        // they cannot be found by name. The view holds the references, and a
        // check that looked for a name would examine nothing and pass.
        static List<RectTransform> StatusLabels()
        {
            var found = new List<RectTransform>();
            var view = Object.FindObjectOfType<AfterglowView>();
            if (view == null) return found;
            foreach (var label in new[] { view.directStatus, view.sourceStatus, view.sourcePage, view.timeLabel })
            {
                if (label != null && label.rectTransform != null) found.Add(label.rectTransform);
            }
            // The room's always-visible status label sits below the stage
            // buttons. Leaving it out of this list is how a label overlapping
            // the strip previously passed with zero problems.
            var session = Object.FindObjectOfType<AfterglowRoomSession>();
            if (session != null && session.status != null && session.status.rectTransform != null)
                found.Add(session.status.rectTransform);
            return found;
        }

        // Every problem, as a sentence. An empty list means the layout is sound.
        // The count of what was examined comes back too, because "no problems"
        // from a check that examined nothing is the failure this exists to catch.
        public static List<string> Problems(out int checkedControls)
        {
            var problems = new List<string>();
            var labels = StatusLabels();
            // FindObjectsInactive.Include is required: the catalog panel starts
            // inactive, and a check that skips it passes while examining only
            // the stage controls. That is how the original overlap went unnoticed.
            var canvases = Object.FindObjectsByType<Canvas>(
                FindObjectsInactive.Include, FindObjectsSortMode.None);
            checkedControls = 0;
            foreach (var canvas in canvases)
            {
                var panel = canvas.transform as RectTransform;
                if (panel == null) continue;
                var controls = panel.GetComponentsInChildren<RectTransform>(true)
                    .Where(IsInteractable).ToList();
                foreach (var label in labels)
                {
                    if (label.IsChildOf(panel) && !controls.Contains(label)) controls.Add(label);
                }
                if (controls.Count == 0) continue;
                checkedControls += controls.Count;

                Rect outer = PanelRect(panel);
                for (int i = 0; i < controls.Count; i++)
                {
                    Rect a = LocalRect(panel, controls[i]);
                    if (a.x < outer.x - Tolerance || a.y < outer.y - Tolerance ||
                        a.xMax > outer.xMax + Tolerance || a.yMax > outer.yMax + Tolerance)
                        problems.Add(string.Format(
                            "{0} is outside its panel ({1:F0},{2:F0})-({3:F0},{4:F0})",
                            controls[i].name, a.x, a.y, a.xMax, a.yMax));
                    for (int j = i + 1; j < controls.Count; j++)
                    {
                        Rect b = LocalRect(panel, controls[j]);
                        float dx = Mathf.Max(a.xMin - b.xMax, b.xMin - a.xMax);
                        float dy = Mathf.Max(a.yMin - b.yMax, b.yMin - a.yMax);
                        float gap = Mathf.Max(dx, dy);
                        if (gap < 0f)
                        {
                            // An input field and its own placeholder overlap by
                            // design: they are the same control.
                            if (controls[i].parent == controls[j].parent &&
                                controls[i].name == controls[j].name) continue;
                            problems.Add(string.Format(
                                "{0} and {1} overlap by {2:F1} x {3:F1} px",
                                controls[i].name, controls[j].name,
                                Mathf.Min(a.xMax, b.xMax) - Mathf.Max(a.xMin, b.xMin),
                                Mathf.Min(a.yMax, b.yMax) - Mathf.Max(a.yMin, b.yMin)));
                        }
                        else if (gap < MinGutter)
                        {
                            problems.Add(string.Format(
                                "{0} and {1} are only {2:F1} px apart (minimum {3:F0})",
                                controls[i].name, controls[j].name, gap, MinGutter));
                        }
                    }
                }
            }
            return problems;
        }
    }
}