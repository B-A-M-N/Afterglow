// Local diagnostics on the player itself. It never takes ownership and never
// starts a stream. One deadline owns the whole session, and a terminal event
// is reported exactly once.
using UdonSharp;
using UnityEngine;
using TMPro;
using VRC.SDK3.Components.Video;

[UdonBehaviourSyncMode(BehaviourSyncMode.None)]
public class AfterglowPlayback : UdonSharpBehaviour
{
    public TextMeshProUGUI status;
    public AfterglowRoomSession session;
    public GameObject idleScreen;

    private float deadline;
    private float clearAt;
    private int reportedEnd;
    private int reportedError;
    private string lastMessage = "";

    // Shares the room session's single Room status label. Only clears the bar
    // when it still shows this listener's own last line, never a newer room message.
    private void Show(string message, float duration, int tone)
    {
        lastMessage = message;
        if (status != null)
        {
            status.text = message;
            if (session != null) status.color = session.ToneColor(tone);
        }
        clearAt = Time.time + duration;
    }

    // Called by the room session when a load is requested. The revision ties
    // every callback to the attempt that caused it. It is called once per
    // actual load, including every retry, so each attempt gets its own
    // deadline and its own one-report budget.
    public void ExpectPlayback()
    {
        if (session != null)
        {
            deadline = Time.time + 30f;
            reportedEnd = 0;
            reportedError = 0;
            Show("Sent to the player. Waiting for a start event.", 31f, AfterglowRoomSession.ToneWarn);
            return;
        }
        deadline = Time.time + 30f;
        Show("Sent to the player. Waiting for a start event.", 31f, AfterglowRoomSession.ToneWarn);
    }

    // The room was cleared. The attempt this listener was watching is over:
    // drop the deadline, clear the status and reset the one-report flags so
    // the next load reports its own events instead of inheriting this one's.
    public void OnRoomStopped()
    {
        deadline = 0f;
        clearAt = 0f;
        reportedEnd = 0;
        reportedError = 0;
        if (status != null && lastMessage.Length > 0 && status.text == lastMessage) status.text = "";
        lastMessage = "";
        if (idleScreen != null) idleScreen.SetActive(true);
    }

    public override void OnVideoReady()
    {
        // VOD alignment happens here, after the player is actually ready.
        if (session != null) session.OnVideoReadyLocal();
        if (deadline > 0f) Show("Video ready. Waiting for playback.", 31f, AfterglowRoomSession.ToneWarn);
    }

    public override void OnVideoStart()
    {
        deadline = 0f;
        if (idleScreen != null) idleScreen.SetActive(false);
        if (session != null) session.OnVideoStartLocal();
        Show("Video started. Check picture and sound.", 7f, AfterglowRoomSession.ToneLive);
    }

    public override void OnVideoError(VideoError videoError)
    {
        deadline = 0f;
        if (reportedError == 1) return;
        reportedError = 1;
        string message = "Unknown video error. Try a known working source.";
        if (videoError == VideoError.InvalidURL) message = "Invalid video URL or unsupported media.";
        if (videoError == VideoError.AccessDenied) message = "Video access denied. Check URL permissions and allowed domains.";
        if (videoError == VideoError.RateLimited) message = "Video rate limit. Waiting before retrying.";
        if (videoError == VideoError.PlayerError) message = "Player error. Check the stream and try a known working clip.";
        Show(message, 18f, AfterglowRoomSession.ToneError);
        if (session != null) session.OnVideoErrorLocal(videoError);
    }

    // Some live receivers report EOF during a publisher restart.
    public override void OnVideoEnd()
    {
        if (reportedEnd == 1) return;
        reportedEnd = 1;
        deadline = 0f;
        if (session != null && session.mode == AfterglowRoomSession.Live && reportedError == 0)
        {
            session.OnLiveInterrupted();
            Show("Live feed interrupted. Reconnecting.", 12f, AfterglowRoomSession.ToneWarn);
            return;
        }
        Show("The video ended. The room stays on this link until the host changes it.", 12f, AfterglowRoomSession.ToneNeutral);
    }

    private void Update()
    {
        if (deadline > 0f && Time.time >= deadline)
        {
            deadline = 0f;
            if (session != null) session.OnLiveInterrupted();
            Show("No start event in 30s. Check playback before retrying.", 18f, AfterglowRoomSession.ToneError);
        }
        if (clearAt > 0f && Time.time >= clearAt)
        {
            clearAt = 0f;
            if (status != null && lastMessage.Length > 0 && status.text == lastMessage)
            {
                if (session != null) session.RestoreRoomStatus();
                else status.text = "";
            }
            lastMessage = "";
        }
    }
}