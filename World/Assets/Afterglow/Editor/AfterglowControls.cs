// AI-assisted Unity editor tool. Uses only assets from this project.
// It generates the receiver explicitly: one input field, one smart Play
// button, one session writer. Nothing is bound to the SDK sample's end-edit path.
//
// This file builds the Media & Cast theater drawer and the shared UI helpers.
// The transport dock, settings popover and screen overlays are in
// AfterglowDock.cs.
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
    // Palette. Peach is the one accent; everything else is translucent white
    // over dark glass so the video stays the brightest thing in the room.
    static readonly Color32 Cream = new Color32(255, 248, 241, 255);
    static readonly Color32 Muted = new Color32(190, 185, 200, 255);
    static readonly Color32 Peach = new Color32(255, 193, 148, 255);
    static readonly Color32 Mint = new Color32(156, 230, 204, 255);
    static readonly Color32 InkOnPeach = new Color32(40, 25, 27, 255);

    // Button tones.
    const int ToneNormal = 0, ToneAccent = 1, ToneDanger = 2;

    static readonly Color32[] CardPalette =
    {
        new Color32(42, 31, 45, 255), new Color32(45, 36, 29, 255), new Color32(28, 36, 50, 255),
        new Color32(42, 30, 38, 255), new Color32(26, 40, 42, 255), new Color32(46, 34, 30, 255)
    };

    // The theater drawer. Opens from the dock's Media & Cast button, fades in
    // with a small scale-up (driven by AfterglowView.Update) and holds, top
    // down: header, link row, submission feedback, filter row, a 2x2 grid of
    // media cards, browse status and a pager. All gutters are >= 12 px.
    static void MakeControls(AfterglowView view, AfterglowRoomSession session, UdonBehaviour target,
                             TMP_FontAsset font, Transform stage, GameObject player)
    {
        var panel = Panel(stage, "Link and cast", 1080, 880, new Vector3(0, .10f, -.19f));
        view.catalogPanel = panel.gameObject;
        Rounded(panel.gameObject.AddComponent<Image>(), new Color32(20, 18, 30, 255), true, StyleDrawer);
        view.drawerGroup = panel.gameObject.AddComponent<CanvasGroup>();

        // ---- Header ------------------------------------------------------
        var dot = Rect(panel, "Accent", -498, 14, 14);
        dot.anchoredPosition = new Vector2(-498, 388);
        Rounded(dot.gameObject.AddComponent<Image>(), Peach, false, StylePill);
        var heading = Caption(panel, font, "Media & Cast", -270, 388, 420, 56, 34);
        heading.fontStyle = FontStyles.Bold;
        Option(panel, target, font, "", nameof(AfterglowView.ToggleSources), 482, 388, 56, 0, 56, "close");

        // ---- Link row (host) / viewer pill (guest) ------------------------
        var inputBox = Rect(panel, "Viewing link", 0, 604, 68);
        inputBox.anchoredPosition = new Vector2(-198, 300);
        var background = inputBox.gameObject.AddComponent<Image>();
        Rounded(background, new Color32(8, 7, 12, 230), true, StylePill);
        var field = inputBox.gameObject.AddComponent<VRCUrlInputField>();
        field.targetGraphic = background;
        field.navigation = new Navigation { mode = Navigation.Mode.None };
        field.textComponent = LegacyInputText(inputBox, "", 0, 0, 548, 56, 25);
        field.textComponent.horizontalOverflow = HorizontalWrapMode.Overflow;
        field.textComponent.verticalOverflow = VerticalWrapMode.Truncate;
        var linkPlaceholder = LegacyInputText(inputBox, "Paste a supported video URL or room link", 0, 0, 548, 56, 22);
        linkPlaceholder.color = new Color32(185, 182, 194, 255);
        linkPlaceholder.raycastTarget = false;
        field.placeholder = linkPlaceholder;
        field.characterLimit = 2048;
        view.mediaInput = field;
        StripAutoSubmit(field);

        // One smart Play button routes companion hosts to Live and all other
        // HTTPS links to VOD. Both Play and Stop carry explicit labels.
        var playLabel = Option(panel, target, font, "Play in room", nameof(AfterglowView.Play), 228, 300, 220, ToneAccent, 68, "play");
        var stopLabel = Option(panel, target, font, "Stop", nameof(AfterglowView.StopRoom), 426, 300, 148, ToneDanger, 68, "stop");

        // Viewers get a mode pill in the same band instead of an empty bar.
        var guestPill = Rect(panel, "Guest banner", 0, 960, 68);
        guestPill.anchoredPosition = new Vector2(0, 300);
        Rounded(guestPill.gameObject.AddComponent<Image>(), new Color32(255, 255, 255, 20), false, StylePill);
        var guestCap = Caption(guestPill, font, "You're watching this room. Only the host can change or stop playback.",
                               0, 0, 900, 44, 23);
        guestCap.alignment = TextAlignmentOptions.Center;
        guestCap.color = new Color32(214, 208, 224, 255);
        view.guestBanner = guestPill.gameObject;
        guestPill.gameObject.SetActive(false);

        // Persistent helper caption: separate from transient directStatus feedback.
        var urlGuide = Caption(panel, font, "Website pages must be shared from Afterglow Host. Paste the copied room link here.",
                               0, 244, 1000, 26, 18);
        urlGuide.alignment = TextAlignmentOptions.Center;
        urlGuide.enableAutoSizing = true;
        urlGuide.fontSizeMin = 14;
        urlGuide.fontSizeMax = 18;
        urlGuide.color = Muted;

        view.directStatus = Caption(panel, font, "", 0, 208, 1000, 30, 20);
        view.directStatus.alignment = TextAlignmentOptions.Center;
        view.directStatus.enableAutoSizing = true;
        view.directStatus.fontSizeMin = 14;
        view.directStatus.fontSizeMax = 20;
        view.directStatus.color = new Color32(255, 210, 156, 255);

        // ---- Filter row -----------------------------------------------------
        var filter = Rect(panel, "Filter by title", -166, 668, 56);
        filter.anchoredPosition = new Vector2(-166, 150);
        var filterBack = filter.gameObject.AddComponent<Image>();
        Rounded(filterBack, new Color32(8, 7, 12, 230), true, StylePill);
        var input = filter.gameObject.AddComponent<InputField>();
        input.targetGraphic = filterBack;
        input.navigation = new Navigation { mode = Navigation.Mode.None };
        input.textComponent = LegacyInputText(filter, "", 0, 0, 616, 48, 26);
        input.textComponent.horizontalOverflow = HorizontalWrapMode.Overflow;
        input.textComponent.verticalOverflow = VerticalWrapMode.Truncate;
        input.placeholder = LegacyInputText(filter, "Filter saved titles", 0, 0, 616, 48, 24);
        input.placeholder.color = new Color32(185, 182, 194, 255);
        input.characterLimit = 64;
        view.sourceFilter = input;
        Option(panel, target, font, "Find", nameof(AfterglowView.FilterSources), 259, 150, 150, ToneNormal, 56, "search");
        Option(panel, target, font, "Clear", nameof(AfterglowView.ResetSources), 425, 150, 150, ToneNormal, 56, "close");

        // ---- 2 x 2 media card grid --------------------------------------------
        string[] methods = { nameof(AfterglowView.ChooseFirst), nameof(AfterglowView.ChooseSecond),
                             nameof(AfterglowView.ChooseThird), nameof(AfterglowView.ChooseFourth) };
        float[] cx = { -256, 256, -256, 256 };
        float[] cy = { 4, 4, -216, -216 };
        view.sourceRows = new TextMeshProUGUI[4];
        view.sourceHosts = new TextMeshProUGUI[4];
        view.sourceThumbs = new Image[4];
        var cardGoBadges = new GameObject[4];
        for (int i = 0; i < 4; i++) cardGoBadges[i] = MakeCard(panel, target, font, view, methods[i], i, cx[i], cy[i]);

        // ---- Browse status and pager -----------------------------------------
        view.sourceStatus = Caption(panel, font, "", 0, -346, 1000, 36, 22);
        view.sourceStatus.alignment = TextAlignmentOptions.Center;
        view.sourceStatus.enableAutoSizing = true;
        view.sourceStatus.fontSizeMin = 15;
        view.sourceStatus.fontSizeMax = 22;
        view.sourceStatus.color = Muted;
        Option(panel, target, font, "Prev", nameof(AfterglowView.SourcesBack), -420, -406, 160, ToneNormal, 52, "prev");
        view.sourcePage = Caption(panel, font, "", -214, -406, 200, 44, 24);
        view.sourcePage.alignment = TextAlignmentOptions.Center;
        Option(panel, target, font, "Next", nameof(AfterglowView.SourcesNext), -8, -406, 160, ToneNormal, 52, "next");

        // Hidden from non-hosts so guests never see misleading submit buttons.
        // All controls stay active in the saved scene; AfterglowView.Start()
        // hides host-only controls locally on non-host clients at runtime.
        view.hostOnlyControls = new GameObject[]
        {
            inputBox.gameObject, ButtonGo(playLabel), ButtonGo(stopLabel),
            cardGoBadges[0], cardGoBadges[1], cardGoBadges[2], cardGoBadges[3]
        };
        panel.gameObject.SetActive(false);
    }

    // One saved item: a rounded glass card with a 16:9 accent thumbnail, a bold
    // title, the host domain and a play affordance. The whole card is the
    // button; the host plays on tap, a guest only browses.
    static GameObject MakeCard(RectTransform panel, UdonBehaviour target, TMP_FontAsset font, AfterglowView view,
                               string method, int index, float x, float y)
    {
        const float W = 488f, H = 196f;
        var card = Rect(panel, method, x, W, H);
        card.anchoredPosition = new Vector2(x, y);
        var cardImage = card.gameObject.AddComponent<Image>();
        Rounded(cardImage, Color.white, true, StyleCard);
        var button = card.gameObject.AddComponent<Button>();
        button.targetGraphic = cardImage;
        button.navigation = new Navigation { mode = Navigation.Mode.None };
        var colors = button.colors;
        colors.normalColor = new Color32(255, 255, 255, 24);
        colors.highlightedColor = new Color32(255, 255, 255, 46);
        colors.pressedColor = new Color32(255, 193, 148, 96);
        colors.selectedColor = colors.highlightedColor;
        colors.disabledColor = new Color32(255, 255, 255, 12);
        colors.fadeDuration = .08f;
        button.colors = colors;
        BindClick(button, target, method);

        // 16:9 thumbnail slot, warm accent colour chosen per title by the view.
        var thumb = Rect(card, "Thumbnail", -140, 176, 99);
        thumb.anchoredPosition = new Vector2(-140, 32.5f);
        var thumbImage = thumb.gameObject.AddComponent<Image>();
        Rounded(thumbImage, CardPalette[index % CardPalette.Length], false, StyleCard);
        var glyph = Rect(thumb, "Icon", 0, 40, 40);
        glyph.anchoredPosition = Vector2.zero;
        var glyphImage = glyph.gameObject.AddComponent<Image>();
        glyphImage.sprite = IconSprite("play");
        glyphImage.preserveAspect = true;
        glyphImage.raycastTarget = false;
        glyphImage.color = new Color32(255, 193, 148, 195);
        view.sourceThumbs[index] = thumbImage;

        // Title, bold, up to three lines.
        var title = Caption(card, font, "", 96, 32, 264, 99, 26);
        title.fontStyle = FontStyles.Bold;
        title.alignment = TextAlignmentOptions.TopLeft;
        title.enableWordWrapping = true;
        title.enableAutoSizing = true;
        title.fontSizeMin = 18;
        title.fontSizeMax = 26;
        title.overflowMode = TextOverflowModes.Truncate;
        view.sourceRows[index] = title;

        // Host domain pill and a play affordance.
        var pill = Rect(card, "Host", -88, 280, 36);
        pill.anchoredPosition = new Vector2(-88, -64);
        Rounded(pill.gameObject.AddComponent<Image>(), new Color32(255, 255, 255, 24), false, StylePill);
        var domain = Caption(pill, font, "", 0, 0, 256, 30, 18);
        domain.alignment = TextAlignmentOptions.Center;
        domain.color = Muted;
        domain.enableAutoSizing = true;
        domain.fontSizeMin = 12;
        domain.fontSizeMax = 18;
        domain.overflowMode = TextOverflowModes.Ellipsis;
        view.sourceHosts[index] = domain;

        var go = Rect(card, "Go", 208, 44, 44);
        go.anchoredPosition = new Vector2(208, -64);
        Rounded(go.gameObject.AddComponent<Image>(), Peach, false, StylePill);
        var goIcon = Rect(go, "Icon", 0, 22, 22);
        goIcon.anchoredPosition = new Vector2(1, 0);
        var goImage = goIcon.gameObject.AddComponent<Image>();
        goImage.sprite = IconSprite("play");
        goImage.preserveAspect = true;
        goImage.raycastTarget = false;
        goImage.color = InkOnPeach;
        return go.gameObject;
    }

    static void BindClick(Button button, UdonBehaviour target, string method)
    {
        if (button.onClick.GetPersistentEventCount() != 0)
            throw new InvalidOperationException("Button " + method + " already had a persistent listener.");
        UnityEventTools.AddStringPersistentListener(button.onClick, target.SendCustomEvent, method);
        if (button.onClick.GetPersistentEventCount() != 1)
            throw new InvalidOperationException("Button " + method + " did not bind exactly once.");
    }

    static GameObject ButtonGo(TextMeshProUGUI label) => label.transform.parent.gameObject;

    static Font LegacyFont() => Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");

    // Legacy Text is used ONLY inside VRCUrlInputField / InputField textComponent
    // slots, which are legacy InputField subclasses. All labels are TMP SDF.
    static Text LegacyInputText(RectTransform parent, string value, int x, int y, int width, int height, int size)
    {
        var r = Rect(parent, "InputText", x, width, height);
        r.anchoredPosition = new Vector2(x, y);
        var label = r.gameObject.AddComponent<Text>();
        label.text = value;
        label.font = LegacyFont();
        label.fontSize = size;
        label.raycastTarget = false;
        label.color = new Color32(255, 248, 241, 255);
        label.alignment = TextAnchor.MiddleLeft;
        return label;
    }

    static TextMeshProUGUI Caption(RectTransform parent, TMP_FontAsset font, string value, float x, float y, float width, float height, int size)
    {
        var r = Rect(parent, "Text", x, width, height);
        r.anchoredPosition = new Vector2(x, y);
        var label = r.gameObject.AddComponent<TextMeshProUGUI>();
        label.font = font;
        label.fontSharedMaterial = font.material;
        label.text = value;
        label.fontSize = size;
        label.fontSizeMin = 14;
        label.fontSizeMax = size;
        label.enableWordWrapping = false;
        label.overflowMode = TextOverflowModes.Overflow;
        label.raycastTarget = false;
        label.color = Cream;
        label.alignment = TextAlignmentOptions.MidlineLeft;
        return label;
    }

    // A button placed on a panel. An empty title makes an icon-only button; the
    // returned label is still the button's TMP label so callers can retitle it.
    static TextMeshProUGUI Option(RectTransform parent, UdonBehaviour target, TMP_FontAsset font, string title,
                                  string method, float x, float y, float width, int tone = ToneNormal, float height = 68,
                                  string icon = "")
    {
        var label = ButtonAt(parent, target, font, title, method, x, width, height, tone, icon);
        var btn = (RectTransform)label.transform.parent;
        btn.anchoredPosition = new Vector2(x, y);
        return label;
    }

    static void Rounded(Image image, Color32 color, bool raycast, int style = StylePill)
    {
        image.sprite = WhiteSprite();
        image.type = Image.Type.Simple;
        image.material = SurfaceMaterial(style);
        image.color = color;
        image.raycastTarget = raycast;
    }

    static RectTransform Rect(Transform parent, string name, float x, float width, float height)
    {
        var obj = new GameObject(name, typeof(RectTransform));
        var rect = (RectTransform)obj.transform;
        rect.SetParent(parent, false);
        rect.sizeDelta = new Vector2(width, height);
        rect.anchoredPosition = new Vector2(x, 0f);
        return rect;
    }

    static RectTransform Panel(Transform parent, string name, int width, int height, Vector3 position)
    {
        var rect = Rect(parent, name, 0, width, height);
        rect.localPosition = position;
        rect.localScale = Vector3.one * .002f;
        var obj = rect.gameObject;
        obj.AddComponent<Canvas>().renderMode = RenderMode.WorldSpace;
        obj.AddComponent<GraphicRaycaster>();
        obj.AddComponent<VRCUiShape>();
        var box = obj.GetComponent<BoxCollider>();
        if (box == null) box = obj.AddComponent<BoxCollider>();
        box.isTrigger = true;
        box.size = new Vector3(width, height, 1f);
        return rect;
    }

    // A button is bound exactly once, rendered on the shared glass material
    // with a crisp atlas icon and an auto-sizing single-line TMP SDF label.
    static TextMeshProUGUI ButtonAt(Transform panel, UdonBehaviour target, TMP_FontAsset font, string title,
                                    string method, float x, float width, float height, int tone, string icon)
    {
        var rect = Rect(panel, method, x, width, height);
        var image = rect.gameObject.AddComponent<Image>();
        Rounded(image, Color.white, true, StylePill);
        var button = rect.gameObject.AddComponent<Button>();
        button.targetGraphic = image;
        button.navigation = new Navigation { mode = Navigation.Mode.None };
        var colors = button.colors;
        switch (tone)
        {
            case ToneAccent:
                colors.normalColor = Peach;
                colors.highlightedColor = new Color32(255, 214, 180, 255);
                colors.pressedColor = new Color32(240, 165, 120, 255);
                break;
            case ToneDanger:
                colors.normalColor = new Color32(138, 44, 64, 235);
                colors.highlightedColor = new Color32(166, 58, 80, 245);
                colors.pressedColor = new Color32(104, 30, 48, 255);
                break;
            default:
                colors.normalColor = new Color32(255, 255, 255, 26);
                colors.highlightedColor = new Color32(255, 255, 255, 52);
                colors.pressedColor = new Color32(255, 193, 148, 110);
                break;
        }
        colors.selectedColor = colors.highlightedColor;
        colors.disabledColor = new Color32(255, 255, 255, 12);
        colors.fadeDuration = .08f;
        button.colors = colors;
        BindClick(button, target, method);

        Color32 labelColor = tone == ToneAccent ? InkOnPeach : Cream;
        bool hasTitle = !string.IsNullOrEmpty(title);
        bool hasIcon = !string.IsNullOrEmpty(icon);
        float labelWidth, labelX;
        if (hasIcon)
        {
            float iconSize = hasTitle ? (height >= 56 ? 28f : 24f) : Mathf.Min(32f, height - 22f);
            float gap = 10f;
            labelWidth = hasTitle ? Mathf.Min(width - 36f - iconSize - gap, Mathf.Max(40f, title.Length * 14f)) : 1f;
            float groupWidth = iconSize + (hasTitle ? gap + labelWidth : 0f);
            float iconCenter = -groupWidth / 2f + iconSize / 2f;
            labelX = hasTitle ? (-groupWidth / 2f + iconSize + gap + labelWidth / 2f) : 0f;
            var iconRect = Rect(rect, "Icon", iconCenter, iconSize, iconSize);
            iconRect.anchoredPosition = new Vector2(iconCenter, 0f);
            var iconImage = iconRect.gameObject.AddComponent<Image>();
            iconImage.sprite = IconSprite(icon);
            iconImage.type = Image.Type.Simple;
            iconImage.preserveAspect = true;
            iconImage.raycastTarget = false;
            iconImage.color = labelColor;
        }
        else
        {
            labelWidth = width - 20f;
            labelX = 0f;
        }
        var labelRect = Rect(rect, "Label", labelX, Mathf.Max(labelWidth, 1f), Mathf.Max(height - 8f, 8f));
        labelRect.anchoredPosition = new Vector2(labelX, 0);
        var text = labelRect.gameObject.AddComponent<TextMeshProUGUI>();
        text.font = font;
        text.fontSharedMaterial = font.material;
        text.fontSize = 24;
        text.fontSizeMin = 14;
        text.fontSizeMax = 24;
        text.enableAutoSizing = true;
        if (tone == ToneAccent) text.fontStyle = FontStyles.Bold;
        text.alignment = TextAlignmentOptions.Center;
        text.enableWordWrapping = false;
        text.overflowMode = TextOverflowModes.Overflow;
        text.raycastTarget = false;
        text.color = labelColor;
        text.text = title;
        return text;
    }
}
