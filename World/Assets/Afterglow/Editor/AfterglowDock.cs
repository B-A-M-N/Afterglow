// AI-assisted Unity editor tool. Uses only assets from this project.
// The floating cinema dock under the screen, its settings popover and the two
// overlays that sit in front of the shared video surface (standby screen and
// brightness dimmer). Everything here is local to each wearer; room state is
// written only by AfterglowRoomSession.
using System;
using System.Linq;
using UdonSharp;
using UnityEditor;
using UnityEditor.Events;
using UnityEngine;
using UnityEngine.UI;
using TMPro;
using VRC.Udon;

public static partial class AfterglowBuilder
{
    // Dock layout in canvas px (1 px = 2 mm). Panel 1190 x 130:
    //   progress row  y +44  (42 high)   scrub slider, LIVE badge, timecode
    //   transport bar y -27  (76 high)   glass bar behind the controls
    // Left to right on the bar: Play/Pause, speaker, volume, [room status],
    // sun, brightness, size -, size +, place here, settings, Media & Cast.
    // Neighbouring controls keep at least 14 px between them.
    const float DockBarY = -27f;
    const float DockRowY = 44f;

    static void MakeDock(AfterglowView view, AfterglowRoomSession session, UdonBehaviour target,
                         TMP_FontAsset font, Transform stage, float bottom)
    {
        var dock = Panel(stage, "Cinema dock", 1190, 130, new Vector3(0f, bottom - .18f, -.09f));

        // ---- Unified frosted dock glass (covers both progress row and transport bar) ----
        var bar = Rect(dock, "Transport bar", 0, 1190, 130);
        bar.anchoredPosition = new Vector2(0, 0);
        Rounded(bar.gameObject.AddComponent<Image>(), new Color32(20, 18, 30, 255), false, StyleGlass);

        // ---- Left: transport and volume -----------------------------------
        var playLabel = Option(dock, target, font, "", nameof(AfterglowView.TogglePause), -547, DockBarY, 60, ToneAccent, 60, "pause");
        view.transportButton = ButtonGo(playLabel);
        view.transportIcon = view.transportButton.transform.Find("Icon").GetComponent<Image>();
        view.playSprite = IconSprite("play");
        view.pauseSprite = IconSprite("pause");

        var muteLabel = Option(dock, target, font, "", nameof(AfterglowView.ToggleAudio), -477, DockBarY, 52, ToneNormal, 52, "volume");
        view.muteIconImage = ButtonGo(muteLabel).transform.Find("Icon").GetComponent<Image>();
        view.volumeSprite = IconSprite("volume");
        view.mutedSprite = IconSprite("mute");
        GameObject unusedHandle;
        view.volumeSlider = MakeSlider(dock, target, "Volume", nameof(AfterglowView.OnVolumeSlider),
                                       -377, DockBarY, 120, 36, 0f, 1f, 1f, 8f, 24f, out unusedHandle);

        // ---- Centre: the one room status line ---------------------------------
        var statusPill = Rect(dock, "Room status", 0, 282, 56);
        statusPill.anchoredPosition = new Vector2(-161, DockBarY);
        Rounded(statusPill.gameObject.AddComponent<Image>(), new Color32(255, 255, 255, 14), false, StylePill);
        session.status = Caption(statusPill, font, "Room is idle.", 0, 0, 258, 48, 22);
        session.status.alignment = TextAlignmentOptions.Center;
        session.status.enableWordWrapping = true;
        session.status.enableAutoSizing = true;
        session.status.fontSizeMin = 13;
        session.status.fontSizeMax = 22;
        session.status.overflowMode = TextOverflowModes.Truncate;
        session.status.color = new Color32(194, 188, 203, 255);

        // ---- Right: screen controls and the Media & Cast entry --------------------
        var sun = Rect(dock, "Brightness icon", 9, 28, 28);
        sun.anchoredPosition = new Vector2(9, DockBarY);
        var sunImage = sun.gameObject.AddComponent<Image>();
        sunImage.sprite = IconSprite("sun");
        sunImage.preserveAspect = true;
        sunImage.raycastTarget = false;
        sunImage.color = Muted;
        view.brightnessSlider = MakeSlider(dock, target, "Brightness", nameof(AfterglowView.OnBrightnessSlider),
                                           79, DockBarY, 100, 36, 0.35f, 1f, 1f, 8f, 24f, out unusedHandle);
        Option(dock, target, font, "", nameof(AfterglowView.Smaller), 167, DockBarY, 48, ToneNormal, 48, "minus");
        Option(dock, target, font, "", nameof(AfterglowView.Larger), 229, DockBarY, 48, ToneNormal, 48, "plus");
        view.positionLabel = Option(dock, target, font, "", nameof(AfterglowView.PlaceAfterDelay), 291, DockBarY, 48, ToneNormal, 48, "pin");
        Option(dock, target, font, "", nameof(AfterglowView.ToggleSettings), 353, DockBarY, 48, ToneNormal, 48, "settings");
        Option(dock, target, font, "Media & Cast", nameof(AfterglowView.ToggleSources), 484, DockBarY, 186, ToneAccent, 56, "cast");

        // ---- Progress row ----------------------------------------------------------
        var live = Rect(dock, "Live badge", -522, 110, 34);
        live.anchoredPosition = new Vector2(-522, DockRowY);
        Rounded(live.gameObject.AddComponent<Image>(), new Color32(34, 70, 58, 235), false, StylePill);
        var liveText = Caption(live, font, "● LIVE", 0, 0, 100, 30, 20);
        liveText.alignment = TextAlignmentOptions.Center;
        liveText.fontStyle = FontStyles.Bold;
        liveText.color = Mint;
        view.liveBadge = live.gameObject;
        live.gameObject.SetActive(false);

        GameObject seekHandle;
        view.seekSlider = MakeSlider(dock, target, "Seek", nameof(AfterglowView.OnSeekSlider),
                                     -137, DockRowY, 880, 36, 0f, 1f, 0f, 8f, 22f, out seekHandle);
        view.seekHandle = seekHandle;
        view.seekSlider.interactable = false;
        view.timeLabel = Caption(dock, font, "--:-- / --:--", 453, DockRowY, 248, 36, 24);
        view.timeLabel.alignment = TextAlignmentOptions.MidlineRight;
        view.timeLabel.color = Cream;
    }

    // Everything the settings popover holds, kept off the primary dock.
    static void MakeSettings(AfterglowView view, UdonBehaviour target, TMP_FontAsset font, Transform stage, float bottom)
    {
        var panel = Panel(stage, "Settings", 300, 260, new Vector3(0.706f, bottom + .24f, -.12f));
        Rounded(panel.gameObject.AddComponent<Image>(), new Color32(20, 18, 30, 255), true, StyleGlass);
        view.settingsGroup = panel.gameObject.AddComponent<CanvasGroup>();
        view.settingsPanel = panel.gameObject;
        view.gestureLabel = Option(panel, target, font, "Hand summon", nameof(AfterglowView.ToggleHands), 0, 76, 260, ToneNormal, 60, "hand");
        Option(panel, target, font, "Retry", nameof(AfterglowView.Retry), 0, 0, 260, ToneNormal, 60, "retry");
        Option(panel, target, font, "Home", nameof(AfterglowView.ReturnHome), 0, -76, 260, ToneNormal, 60, "home");
        panel.gameObject.SetActive(false);
    }

    // A flat slider: translucent track, peach fill, round knob. The whole
    // 36 px band is the click target so a thin track is easy to hit in VR.
    static Slider MakeSlider(Transform parent, UdonBehaviour target, string name, string method, float x, float y,
                             float width, float height, float min, float max, float value,
                             float track, float knob, out GameObject handleObject)
    {
        var root = Rect(parent, name, x, width, height);
        root.anchoredPosition = new Vector2(x, y);
        var hit = root.gameObject.AddComponent<Image>();
        hit.sprite = WhiteSprite();
        hit.color = new Color(1f, 1f, 1f, 0f);
        hit.raycastTarget = true;

        var back = Rect(root, "Background", 0, width, track);
        back.anchorMin = new Vector2(0f, .5f);
        back.anchorMax = new Vector2(1f, .5f);
        back.sizeDelta = new Vector2(-knob, track);
        back.anchoredPosition = Vector2.zero;
        Rounded(back.gameObject.AddComponent<Image>(), new Color32(255, 255, 255, 44), false, StylePill);

        var fillArea = Rect(root, "Fill Area", 0, width, track);
        fillArea.anchorMin = new Vector2(0f, .5f);
        fillArea.anchorMax = new Vector2(1f, .5f);
        fillArea.sizeDelta = new Vector2(-knob, track);
        fillArea.anchoredPosition = Vector2.zero;
        var fill = Rect(fillArea, "Fill", 0, 0, 0);
        fill.anchorMin = new Vector2(0f, 0f);
        fill.anchorMax = new Vector2(0f, 1f);
        fill.sizeDelta = Vector2.zero;
        fill.anchoredPosition = Vector2.zero;
        Rounded(fill.gameObject.AddComponent<Image>(), Peach, false, StylePill);

        var slide = Rect(root, "Handle Slide Area", 0, width, knob);
        slide.anchorMin = new Vector2(0f, .5f);
        slide.anchorMax = new Vector2(1f, .5f);
        slide.sizeDelta = new Vector2(-knob, knob);
        slide.anchoredPosition = Vector2.zero;
        var handle = Rect(slide, "Handle", 0, knob, 0);
        handle.anchorMin = new Vector2(0f, 0f);
        handle.anchorMax = new Vector2(0f, 1f);
        handle.sizeDelta = new Vector2(knob, 0f);
        handle.anchoredPosition = Vector2.zero;
        var handleImage = handle.gameObject.AddComponent<Image>();
        Rounded(handleImage, Cream, false, StylePill);

        var slider = root.gameObject.AddComponent<Slider>();
        slider.fillRect = fill;
        slider.handleRect = handle;
        slider.targetGraphic = hit;
        slider.transition = Selectable.Transition.None;
        slider.direction = Slider.Direction.LeftToRight;
        slider.navigation = new Navigation { mode = Navigation.Mode.None };
        slider.minValue = min;
        slider.maxValue = max;
        slider.wholeNumbers = false;
        slider.value = value;
        if (slider.onValueChanged.GetPersistentEventCount() != 0)
            throw new InvalidOperationException("Slider " + name + " already had a persistent listener.");
        UnityEventTools.AddStringPersistentListener(slider.onValueChanged, target.SendCustomEvent, method);
        if (slider.onValueChanged.GetPersistentEventCount() != 1)
            throw new InvalidOperationException("Slider " + name + " did not bind exactly once.");
        handleObject = handle.gameObject;
        return slider;
    }

    // ------------------------------------------------- screen overlays

    // The AVPro quad. Chosen as the largest mesh on the prefab, the same one
    // Fit() frames the cinema around.
    static MeshRenderer FindScreen(GameObject player)
    {
        return player.GetComponentsInChildren<MeshRenderer>(true)
            .OrderByDescending(r => r.bounds.size.x * r.bounds.size.y).FirstOrDefault();
    }

    // A standby overlay and a brightness dimmer, both on the screen's own
    // surface. They are display-only: no collider, no raycaster, no events.
    static void MakeScreenOverlays(AfterglowView view, TMP_FontAsset font, GameObject player)
    {
        var screen = FindScreen(player);
        if (screen == null) throw new InvalidOperationException("The prefab has no screen surface.");
        var parent = screen.transform.parent != null ? screen.transform.parent : player.transform;
        Vector3 size = screen.transform.localScale;
        Vector3 center = screen.transform.localPosition;
        Quaternion turn = screen.transform.localRotation;

        // Architectural cinema surround frame behind the screen quad so the
        // display reads as a crafted installation rather than a raw floating quad.
        var bezel = Child(parent, "Screen bezel");
        bezel.localPosition = center + turn * new Vector3(0f, 0f, 0.008f);
        bezel.localRotation = turn;
        bezel.localScale = Vector3.one;
        float bezelPixel = size.x / 1190f;
        var bezelRect = Rect(bezel, "Bezel frame", 0, 1222, Mathf.Max(8f, 1190f * size.y / size.x + 32f));
        bezelRect.localScale = Vector3.one * bezelPixel;
        bezelRect.localPosition = Vector3.zero;
        bezelRect.gameObject.AddComponent<Canvas>().renderMode = RenderMode.WorldSpace;
        Rounded(bezelRect.gameObject.AddComponent<Image>(), new Color32(20, 18, 30, 255), false, StyleGlass);

        // Standby: dark warm cinema in place of a bright empty video texture.
        var idle = Child(parent, "Idle screen");
        idle.localPosition = center + turn * new Vector3(0f, 0f, -0.003f);
        idle.localRotation = turn;
        idle.localScale = Vector3.one;
        var quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
        quad.name = "Idle surface";
        UnityEngine.Object.DestroyImmediate(quad.GetComponent<Collider>());
        quad.transform.SetParent(idle, false);
        quad.transform.localScale = new Vector3(size.x, size.y, 1f);
        var renderer = quad.GetComponent<MeshRenderer>();
        renderer.sharedMaterial = IdleMaterial();
        renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
        renderer.receiveShadows = false;

        // The standby wording sits on a non-interactive canvas the same width
        // as the dock (1190 px), so it scales with the screen.
        float pixel = size.x / 1190f;
        var label = Rect(idle, "Standby text", 0, 1190, 240);
        label.localScale = Vector3.one * pixel;
        label.localPosition = new Vector3(0f, size.y * -0.02f, -0.002f);
        var canvas = label.gameObject.AddComponent<Canvas>();
        canvas.renderMode = RenderMode.WorldSpace;
        var eyebrow = Caption(label, font, "AFTERGLOW", 0, 52, 800, 36, 22);
        eyebrow.alignment = TextAlignmentOptions.Center;
        eyebrow.fontStyle = FontStyles.Bold;
        eyebrow.characterSpacing = 14f;
        eyebrow.color = new Color32(255, 193, 148, 175);
        eyebrow.enableAutoSizing = false;
        var ready = Caption(label, font, "Ready to watch", 0, -14, 1000, 96, 62);
        ready.alignment = TextAlignmentOptions.Center;
        ready.fontStyle = FontStyles.Bold;
        ready.characterSpacing = 2.5f;
        ready.color = new Color32(255, 242, 232, 215);
        ready.enableAutoSizing = false;
        view.idleScreen = idle.gameObject;

        // Dimmer: a black, ray-transparent canvas whose alpha the brightness
        // slider drives. It is local and never synced.
        var dimmerRoot = Child(parent, "Screen dimmer");
        dimmerRoot.localPosition = center + turn * new Vector3(0f, 0f, -0.006f);
        dimmerRoot.localRotation = turn;
        dimmerRoot.localScale = Vector3.one;
        var dimmerRect = Rect(dimmerRoot, "Dimmer surface", 0, 1190, Mathf.Max(8f, 1190f * size.y / size.x));
        dimmerRect.localScale = Vector3.one * pixel;
        dimmerRect.localPosition = Vector3.zero;
        dimmerRect.gameObject.AddComponent<Canvas>().renderMode = RenderMode.WorldSpace;
        var dim = dimmerRect.gameObject.AddComponent<Image>();
        dim.sprite = WhiteSprite();
        dim.color = new Color(0f, 0f, 0f, 0f);
        dim.raycastTarget = false;
        view.dimmer = dim;
    }
}
