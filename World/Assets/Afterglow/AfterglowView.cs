// AI-assisted source. Local controls, a saved list and explicit actions.
// Playback is synchronized by AfterglowRoomSession and nothing else here.
using UdonSharp;
using UnityEngine;
using UnityEngine.UI;
using TMPro;
using VRC.SDKBase;
using VRC.SDK3.Components;

[UdonBehaviourSyncMode(BehaviourSyncMode.None)]
public class AfterglowView : UdonSharpBehaviour
{
    public Transform stage;
    public TextMeshProUGUI positionLabel;
    public TextMeshProUGUI gestureLabel;
    public TextMeshProUGUI muteLabel;
    public AudioSource[] speakers;
    public bool allowKeyboard = true;
    public bool handsEnabled = false;
    [Range(1.3f, 4f)] public float distance = 2.25f;

    // Cinema dock and overlays (all local to this viewer).
    public CanvasGroup drawerGroup;
    public GameObject settingsPanel;
    public CanvasGroup settingsGroup;
    public GameObject transportButton;
    public Image transportIcon;
    public Sprite playSprite;
    public Sprite pauseSprite;
    public Image muteIconImage;
    public Sprite volumeSprite;
    public Sprite mutedSprite;
    public Slider volumeSlider;
    public Slider brightnessSlider;
    public Slider seekSlider;
    public GameObject seekHandle;
    public GameObject liveBadge;
    public TextMeshProUGUI timeLabel;
    public GameObject idleScreen;
    public Image dimmer;
    public GameObject recallStation;

    private Vector3 homePosition;
    private Vector3 homeScale;
    private Quaternion homeRotation;
    private float scale = 1f;
    private bool[] mutedBefore;
    private float[] volumeBefore;
    private bool muted;
    private float volume = 1f;
    private float brightness = 1f;
    private bool held;
    private float holdTime;
    private float summonAt;
    private float nextSample;
    private float nextHudSync;
    private bool updatingUi;
    private bool seekPending;
    private float seekTargetRatio;
    private float seekCommitAt;

    private Vector3 drawerBaseScale = Vector3.one;
    private Vector3 settingsBaseScale = Vector3.one;
    private bool baseScalesSaved;
    private float drawerAnim = 1f;
    private float settingsAnim = 1f;

    // Local source selection. Every submission goes through the session.
    public GameObject catalogPanel;
    public VRCUrlInputField mediaInput;
    public AfterglowRoomSession session;
    public TextMeshProUGUI directStatus;
    public string[] sourceNames;
    public VRCUrl[] sourceUrls;
    public TextMeshProUGUI[] sourceRows;
    public TextMeshProUGUI[] sourceHosts;
    public Image[] sourceThumbs;
    public TextMeshProUGUI sourceStatus;
    public TextMeshProUGUI sourcePage;
    public InputField sourceFilter;
    // Controls only the room host may use. Hidden locally for viewers so
    // buttons never look clickable only to refuse on press. Authority is
    // still enforced inside AfterglowRoomSession on every submission.
    public GameObject[] hostOnlyControls = new GameObject[0];
    public GameObject guestBanner;

    private bool lastHostAllowed;
    private bool authorityKnown;
    private float nextAuthorityCheck;

    private int[] matches = new int[256];
    private int matchCount;
    private int first;
    private int chosen = -1;

    public void ToggleSources()
    {
        if (catalogPanel == null) return;
        if (catalogPanel.activeSelf) { catalogPanel.SetActive(false); return; }
        if (settingsPanel != null) settingsPanel.SetActive(false);
        RefreshAuthority();
        catalogPanel.SetActive(true);
        BeginPanelAnim(catalogPanel, drawerGroup, drawerBaseScale, true);
        if (directStatus != null) directStatus.text = "";
        FilterSources();
    }

    public void ToggleSettings()
    {
        if (settingsPanel == null) return;
        if (settingsPanel.activeSelf) { settingsPanel.SetActive(false); return; }
        if (catalogPanel != null) catalogPanel.SetActive(false);
        settingsPanel.SetActive(true);
        BeginPanelAnim(settingsPanel, settingsGroup, settingsBaseScale, false);
    }

    private void BeginPanelAnim(GameObject panel, CanvasGroup group, Vector3 baseScale, bool isDrawer)
    {
        if (!baseScalesSaved) SaveBaseScales();
        if (isDrawer) drawerAnim = 0f; else settingsAnim = 0f;
        if (group != null) group.alpha = 0f;
        if (panel != null) panel.transform.localScale = baseScale * 0.96f;
    }

    private void SaveBaseScales()
    {
        baseScalesSaved = true;
        if (catalogPanel != null) drawerBaseScale = catalogPanel.transform.localScale;
        if (settingsPanel != null) settingsBaseScale = settingsPanel.transform.localScale;
    }

    public void FilterSources()
    {
        if (sourceRows == null || sourceFilter == null || sourceNames == null || sourceUrls == null) return;
        string term = sourceFilter.text.Trim().ToLower();
        matchCount = 0;
        first = 0;
        int limit = Mathf.Min(256, Mathf.Min(sourceNames.Length, sourceUrls.Length));
        for (int i = 0; i < limit; i++)
        {
            if (string.IsNullOrEmpty(sourceNames[i]) || !Utilities.IsValid(sourceUrls[i])) continue;
            if (string.IsNullOrEmpty(sourceUrls[i].Get())) continue;
            if (term.Length == 0 || sourceNames[i].ToLower().Contains(term))
            {
                matches[matchCount] = i;
                matchCount++;
            }
        }
        ShowPage();
    }

    public void ResetSources()
    {
        if (sourceFilter != null) sourceFilter.text = "";
        FilterSources();
    }

    private string HostOf(VRCUrl url)
    {
        if (!Utilities.IsValid(url)) return "";
        string host = url.Get();
        if (string.IsNullOrEmpty(host)) return "";
        if (host.StartsWith("https://")) host = host.Substring(8);
        else if (host.StartsWith("http://")) host = host.Substring(7);
        int slash = host.IndexOf("/");
        if (slash >= 0) host = host.Substring(0, slash);
        return host;
    }

    private Color32 CardColor(int index)
    {
        int slot = index % 6;
        if (slot == 0) return new Color32(42, 31, 45, 255);
        if (slot == 1) return new Color32(45, 36, 29, 255);
        if (slot == 2) return new Color32(28, 36, 50, 255);
        if (slot == 3) return new Color32(42, 30, 38, 255);
        if (slot == 4) return new Color32(26, 40, 42, 255);
        return new Color32(46, 34, 30, 255);
    }

    private void ShowPage()
    {
        chosen = -1;
        DrawSources();
        if (matchCount > 0)
        {
            sourceStatus.text = session == null || session.IsPermittedHost()
                ? "Tap a card to play for the room."
                : "Saved titles. Only the room host starts playback for the room.";
            return;
        }
        // Distinguish an unimported list from a filter that hid everything:
        // telling someone with 50 saved links "No saved links" sends them to
        // re-import a list they already have.
        bool anySaved = sourceNames != null && sourceUrls != null &&
                        sourceNames.Length > 0 && sourceUrls.Length > 0;
        bool isHost = session == null || session.IsPermittedHost();
        sourceStatus.text = anySaved
            ? (isHost ? "No saved links match this filter. Clear the filter or paste a link above."
                      : "No saved links match this filter. Try Clear.")
            : (isHost ? "No saved links yet. Paste a link above."
                      : "No saved links in this room yet.");
    }

    private void DrawSources()
    {
        int end = Mathf.Min(first + 4, matchCount);
        for (int r = 0; r < 4; r++)
        {
            TextMeshProUGUI line = sourceRows[r];
            line.text = "";
            if (sourceHosts != null && r < sourceHosts.Length && sourceHosts[r] != null)
                sourceHosts[r].text = "";
            if (first + r < end)
            {
                int index = matches[first + r];
                line.text = sourceNames[index];
                if (sourceHosts != null && r < sourceHosts.Length && sourceHosts[r] != null)
                    sourceHosts[r].text = HostOf(sourceUrls[index]);
                if (sourceThumbs != null && r < sourceThumbs.Length && sourceThumbs[r] != null)
                    sourceThumbs[r].color = CardColor(index);
            }
            line.transform.parent.gameObject.SetActive(first + r < end);
        }
        sourcePage.text = matchCount == 0 ? "No matches" : (first + 1).ToString() + " - " + end.ToString() + "  /  " + matchCount.ToString();
    }

    public void SourcesBack()
    {
        if (first >= 4) { first -= 4; ShowPage(); return; }
        sourceStatus.text = matchCount == 0 ? "There is nothing to page through yet." : "Already on the first page.";
    }
    public void SourcesNext()
    {
        if (first + 4 < matchCount) { first += 4; ShowPage(); return; }
        sourceStatus.text = matchCount == 0 ? "There is nothing to page through yet." : "Already on the last page.";
    }
    public void ChooseFirst() { Choose(0); }
    public void ChooseSecond() { Choose(1); }
    public void ChooseThird() { Choose(2); }
    public void ChooseFourth() { Choose(3); }

    // One-tap play for the room host; browse-only preview for guests.
    private void Choose(int row)
    {
        if (first + row >= matchCount) return;
        chosen = matches[first + row];
        DrawSources();
        sourceStatus.text = sourceNames[chosen] + "  /  " + HostOf(sourceUrls[chosen]);
        if (session != null && session.IsPermittedHost())
            Deliver(session.KindForLink(sourceUrls[chosen]), sourceUrls[chosen]);
    }

    // ------------------------------------------------------------- actions

    // One paste is the portable baseline; nothing submits on end-edit. One
    // smart Play button: companion cast links on castHosts go Live, and
    // every other HTTPS video link goes to VOD. The wearer never chooses a verb.
    public void Play()
    {
        if (mediaInput == null) { Report("No link field."); return; }
        if (session == null) { Report("No room session. Rebuild this cinema."); return; }
        VRCUrl link = mediaInput.GetUrl();
        if (!Utilities.IsValid(link) || string.IsNullOrEmpty(link.Get()))
        { Report("Enter a video or cast link first."); return; }
        Deliver(session.KindForLink(link), link);
    }

    public void PlaySource()
    {
        if (chosen < 0) { Report("Select a title first."); return; }
        if (session == null) { Report("No room session. Rebuild this cinema."); return; }
        Deliver(session.KindForLink(sourceUrls[chosen]), sourceUrls[chosen]);
    }

    private void Deliver(int kind, VRCUrl link)
    {
        string error = session.Submit(kind, link);
        if (error != "" && error != AfterglowRoomSession.Claiming)
        {
            // A refusal belongs beside the field that caused it. Leave the
            // panel open so the wearer can fix the link or pick another row.
            Report(error);
            return;
        }
        // Once accepted (or queued behind an ownership claim), get out of the
        // picture. The room session's own Say() text is on the always-visible
        // status bar; only a queued claim needs a sentence copied to it.
        if (catalogPanel != null) catalogPanel.SetActive(false);
        chosen = -1;
        if (error == AfterglowRoomSession.Claiming) ReportTone(error, AfterglowRoomSession.ToneWarn);
    }

    public void StopRoom()
    {
        if (session == null) return;
        // The view must not claim a stop the session refused. An idle room has
        // nothing to stop whoever asks, and only the current host may stop a
        // room that is playing.
        if (session.mode == AfterglowRoomSession.Idle)
        {
            if (session.HasQueuedRequest() && session.IsPermittedHost())
            {
                session.StopRoom();
                ReportTone("Pending request cancelled.", AfterglowRoomSession.ToneNeutral);
                return;
            }
            ReportTone("The room is already idle.", AfterglowRoomSession.ToneNeutral);
            return;
        }
        if (!session.IsCurrentHost()) { ReportTone("Only the room host can stop the room.", AfterglowRoomSession.ToneError); return; }
        session.StopRoom();
        ReportTone("Room stopped.", AfterglowRoomSession.ToneNeutral);
    }

    public void Retry()
    {
        if (session == null) return;
        if (session.mode == AfterglowRoomSession.Idle) { ReportTone("Nothing is playing.", AfterglowRoomSession.ToneNeutral); return; }
        // The session says why it refused. Reporting a retry that did not
        // happen is the bug this replaces.
        string refused = session.Retry();
        if (refused != "") { ReportTone(refused, AfterglowRoomSession.ToneError); return; }
        ReportTone("Retrying the current selection.", AfterglowRoomSession.ToneWarn);
    }

    public void TogglePause()
    {
        if (session == null) return;
        string error = session.SetPausedVod(!session.vodPaused);
        if (error != "") { Report(error); return; }
        SyncHud();
    }

    public void OnSeekSlider()
    {
        if (updatingUi || seekSlider == null || session == null) return;
        if (session.mode != AfterglowRoomSession.Vod || !session.IsPermittedHost()) return;
        if (!Utilities.IsValid(session.player)) return;
        float duration = session.player.GetDuration();
        if (duration <= 0f) return;
        seekPending = true;
        seekTargetRatio = Mathf.Clamp01(seekSlider.value);
        seekCommitAt = Time.time + 0.35f;
        if (timeLabel != null) timeLabel.text = FormatTime(seekTargetRatio * duration) + " / " + FormatTime(duration);
    }

    public void OnVolumeSlider()
    {
        if (updatingUi || volumeSlider == null) return;
        volume = Mathf.Clamp01(volumeSlider.value);
        if (muted && volume > 0.001f)
        {
            muted = false;
            ApplyMuteState();
        }
        ApplySpeakerVolume();
        Labels();
    }

    public void OnBrightnessSlider()
    {
        if (updatingUi || brightnessSlider == null) return;
        brightness = Mathf.Clamp(brightnessSlider.value, 0.35f, 1f);
        if (dimmer != null) dimmer.color = new Color(0f, 0f, 0f, 1f - brightness);
    }

    private void Report(string text)
    {
        ReportTone(text, AfterglowRoomSession.ToneError);
    }

    private void ReportTone(string text, int tone)
    {
        // One message, mirrored to the modal line (when open) and the always-
        // visible Room status bar, so feedback never disagrees between bars.
        if (directStatus != null) directStatus.text = text;
        if (session != null) session.SetStatus(text, tone);
    }

    // ------------------------------------------------------------ movement

    private void Start()
    {
        SaveBaseScales();
        RefreshAuthority();
        if (stage == null) { enabled = false; return; }
        homePosition = stage.localPosition;
        homeRotation = stage.localRotation;
        homeScale = stage.localScale;
        if (speakers != null)
        {
            mutedBefore = new bool[speakers.Length];
            volumeBefore = new float[speakers.Length];
            for (int i = 0; i < speakers.Length; i++)
                volumeBefore[i] = speakers[i] != null ? speakers[i].volume : 1f;
        }
        if (recallStation != null) recallStation.SetActive(false);
        Labels();
        SyncHud();
    }

    // Host-only controls are hidden from non-hosts (local view only). All
    // server-side/session authority checks remain unchanged.
    public void RefreshAuthority()
    {
        bool allowed = session != null && session.IsPermittedHost();
        lastHostAllowed = allowed;
        authorityKnown = true;
        ApplyHostControls(allowed);
    }

    private void ApplyHostControls(bool allowed)
    {
        if (guestBanner != null) guestBanner.SetActive(!allowed);
        if (hostOnlyControls == null) return;
        for (int i = 0; i < hostOnlyControls.Length; i++)
            if (hostOnlyControls[i] != null) hostOnlyControls[i].SetActive(allowed);
    }

    private void Labels()
    {
        if (positionLabel != null && !string.IsNullOrEmpty(positionLabel.text))
            positionLabel.text = summonAt > 0f ? "Look now" : "Place here";
        if (gestureLabel != null) gestureLabel.text = handsEnabled ? "Summon on" : "Hand summon";
        if (muteLabel != null) muteLabel.text = muted ? "Unmute" : "Mute";
        if (muteIconImage != null)
        {
            bool silent = muted || volume <= 0.001f;
            Sprite icon = silent ? mutedSprite : volumeSprite;
            if (icon != null) muteIconImage.sprite = icon;
        }
    }

    private void ApplySpeakerVolume()
    {
        if (speakers == null) return;
        for (int i = 0; i < speakers.Length; i++)
        {
            AudioSource s = speakers[i];
            if (s == null) continue;
            float baseline = (volumeBefore != null && i < volumeBefore.Length) ? volumeBefore[i] : 1f;
            s.volume = baseline * volume;
        }
    }

    private void ApplyMuteState()
    {
        if (speakers == null || mutedBefore == null || speakers.Length == 0) return;
        for (int i = 0; i < speakers.Length; i++)
        {
            AudioSource s = speakers[i];
            if (s == null) continue;
            s.mute = muted ? true : mutedBefore[i];
        }
    }

    // Leave time to look away from the button. Home cancels a pending placement.
    public void PlaceAfterDelay()
    {
        summonAt = Time.time + 1.6f;
        Labels();
        ReportTone("Look where you want the screen...", AfterglowRoomSession.ToneWarn);
    }

    private void PlaceNow()
    {
        summonAt = 0f;
        Labels();
        VRCPlayerApi viewer = Networking.LocalPlayer;
        if (Utilities.IsValid(viewer) && stage != null)
        {
            VRCPlayerApi.TrackingData head = viewer.GetTrackingData(VRCPlayerApi.TrackingDataType.Head);
            // Retain pitch and roll so the picture can face a viewer lying on their side.
            stage.rotation = head.rotation;
            stage.position = head.position + head.rotation * Vector3.forward * Mathf.Clamp(distance, 1.3f, 4f);
            if (recallStation != null) recallStation.SetActive(true);
        }
        if (session != null) session.RestoreRoomStatus();
    }

    public void ReturnHome()
    {
        bool hadSummon = summonAt > 0f;
        summonAt = 0f;
        scale = 1f;
        if (stage != null)
        {
            stage.localPosition = homePosition;
            stage.localRotation = homeRotation;
            stage.localScale = homeScale;
        }
        if (recallStation != null) recallStation.SetActive(false);
        if (hadSummon && session != null) session.RestoreRoomStatus();
        Labels();
    }

    private void Resize(float delta)
    {
        scale = Mathf.Clamp(scale + delta, 0.6f, 1.6f);
        if (stage != null) stage.localScale = homeScale * scale;
    }
    public void Smaller() { Resize(-0.1f); }
    public void Larger() { Resize(0.1f); }

    // One local audio function. Per-speaker baseline mute is restored exactly,
    // so mute before a cast, during a cast and after a reconnect agree.
    public void ToggleAudio()
    {
        if (speakers == null || mutedBefore == null || speakers.Length == 0) return;
        if (!muted)
        {
            for (int i = 0; i < speakers.Length; i++)
                if (speakers[i] != null) mutedBefore[i] = speakers[i].mute;
        }
        muted = !muted;
        ApplyMuteState();
        Labels();
    }

    public void ToggleHands()
    {
        handsEnabled = !handsEnabled;
        held = false;
        holdTime = 0f;
        Labels();
    }

    private string FormatTime(float seconds)
    {
        if (float.IsNaN(seconds) || seconds < 0f) seconds = 0f;
        int total = Mathf.FloorToInt(seconds);
        int h = total / 3600;
        int m = (total % 3600) / 60;
        int s = total % 60;
        string ms = (m < 10 ? "0" : "") + m.ToString();
        string ss = (s < 10 ? "0" : "") + s.ToString();
        if (h > 0) return h.ToString() + ":" + ms + ":" + ss;
        return ms + ":" + ss;
    }

    private void SyncHud()
    {
        int mode = session != null ? session.mode : AfterglowRoomSession.Idle;
        bool hasPlayer = session != null && Utilities.IsValid(session.player);
        bool playing = mode != AfterglowRoomSession.Idle && hasPlayer && (session.player.IsPlaying || session.vodPaused);

        if (idleScreen != null && idleScreen.activeSelf == playing)
            idleScreen.SetActive(!playing);

        bool isLive = mode == AfterglowRoomSession.Live;
        bool isVod = mode == AfterglowRoomSession.Vod;
        if (!isVod) seekPending = false;
        bool canControl = isVod && session != null && session.IsPermittedHost();

        if (liveBadge != null) liveBadge.SetActive(isLive);
        if (transportButton != null) transportButton.SetActive(canControl);
        if (transportIcon != null && session != null)
        {
            Sprite icon = session.vodPaused ? playSprite : pauseSprite;
            if (icon != null) transportIcon.sprite = icon;
        }

        updatingUi = true;
        if (seekSlider != null)
        {
            seekSlider.gameObject.SetActive(!isLive);
            seekSlider.interactable = canControl;
            if (seekHandle != null) seekHandle.SetActive(canControl);
            if (!seekPending)
            {
                if (isVod && hasPlayer)
                {
                    float dur = session.player.GetDuration();
                    float cur = session.player.GetTime();
                    seekSlider.value = dur > 0f ? Mathf.Clamp01(cur / dur) : 0f;
                }
                else if (!isLive) seekSlider.value = 0f;
            }
        }
        updatingUi = false;

        if (timeLabel != null && !seekPending)
        {
            if (isLive) timeLabel.text = "LIVE";
            else if (isVod && hasPlayer)
            {
                float dur = session.player.GetDuration();
                float cur = session.player.GetTime();
                timeLabel.text = dur > 0f ? FormatTime(cur) + " / " + FormatTime(dur) : FormatTime(cur);
            }
            else timeLabel.text = "--:-- / --:--";
        }
    }

    private float StepPanelAnim(GameObject panel, CanvasGroup group, Vector3 baseScale, float progress)
    {
        if (panel == null || !panel.activeSelf || progress >= 1f) return progress;
        progress = Mathf.Clamp01(progress + Time.deltaTime / 0.18f);
        float ease = 1f - (1f - progress) * (1f - progress);
        if (group != null) group.alpha = ease;
        panel.transform.localScale = baseScale * Mathf.Lerp(0.96f, 1f, ease);
        return progress;
    }

    private void Update()
    {
        drawerAnim = StepPanelAnim(catalogPanel, drawerGroup, drawerBaseScale, drawerAnim);
        settingsAnim = StepPanelAnim(settingsPanel, settingsGroup, settingsBaseScale, settingsAnim);

        if (Time.time >= nextAuthorityCheck)
        {
            nextAuthorityCheck = Time.time + 0.5f;
            bool allowed = session != null && session.IsPermittedHost();
            if (!authorityKnown || allowed != lastHostAllowed) RefreshAuthority();
        }
        if (seekPending && Time.time >= seekCommitAt)
        {
            seekPending = false;
            if (session != null && session.mode == AfterglowRoomSession.Vod &&
                session.IsPermittedHost() && Utilities.IsValid(session.player))
            {
                float dur = session.player.GetDuration();
                if (dur > 0f)
                {
                    string error = session.SeekVod(seekTargetRatio * dur);
                    if (error != "") Report(error);
                }
            }
        }
        if (Time.time >= nextHudSync)
        {
            nextHudSync = Time.time + 0.25f;
            SyncHud();
        }
        if (allowKeyboard && Input.GetKeyDown(KeyCode.F8)) PlaceAfterDelay();
        if (summonAt > 0f && Time.time >= summonAt) PlaceNow();
        if (!handsEnabled || Time.time < nextSample) return;
        nextSample = Time.time + 0.1f;
        VRCPlayerApi p = Networking.LocalPlayer;
        if (!Utilities.IsValid(p) || !p.IsUserInVR()) { holdTime = 0f; held = false; return; }
        Vector3 h = p.GetTrackingData(VRCPlayerApi.TrackingDataType.Head).position;
        Vector3 l = p.GetTrackingData(VRCPlayerApi.TrackingDataType.LeftHand).position;
        Vector3 r = p.GetTrackingData(VRCPlayerApi.TrackingDataType.RightHand).position;
        bool raised = l.y > h.y + 0.10f && r.y > h.y + 0.10f && Vector3.Distance(l, r) < 0.35f;
        if (!raised) { holdTime = 0f; held = false; return; }
        if (held) return;
        if (holdTime == 0f) holdTime = Time.time;
        if (Time.time - holdTime >= 1.2f) { held = true; PlaceAfterDelay(); }
    }
}
