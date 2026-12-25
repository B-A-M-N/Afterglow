// Local diagnostics on the player itself. This never takes ownership or starts a stream.
using UdonSharp;
using UnityEngine;
using UnityEngine.UI;
using VRC.SDK3.Components.Video;

[UdonBehaviourSyncMode(BehaviourSyncMode.None)]
public class AfterglowPlayback : UdonSharpBehaviour
{
    public Text status;
    private float deadline;
    private float clearAt;

    private void Show(string message, float duration)
    {
        if (status != null) status.text = message;
        clearAt = Time.time + duration;
    }

    public void ExpectPlayback()
    {
        deadline = Time.time + 30f;
        Show("Sent to player. Waiting for a local start event.", 31f);
    }

    public override void OnVideoReady()
    {
        if (deadline > 0f) Show("Video ready. Waiting for playback.", 31f);
    }

    public override void OnVideoStart()
    {
        deadline = 0f;
        Show("Local video started. Check picture and sound.", 7f);
    }

    public override void OnVideoError(VideoError videoError)
    {
        deadline = 0f;
        string message = "Unknown video error. Try a known working source.";
        if (videoError == VideoError.InvalidURL) message = "Invalid video URL or unsupported media.";
        if (videoError == VideoError.AccessDenied) message = "Video access denied. Check URL permissions and allowed domains.";
        if (videoError == VideoError.RateLimited) message = "Video rate limit. Wait before selecting again.";
        if (videoError == VideoError.PlayerError) message = "Player error. Check the stream and try a known working clip.";
        Show(message, 18f);
    }

    private void Update()
    {
        if (deadline > 0f && Time.time >= deadline)
        {
            deadline = 0f;
            Show("No local start event in 30s. Check playback before retrying.",18f);
        }
        if (clearAt > 0f && Time.time >= clearAt)
        {
            clearAt = 0f;
            if (status != null) status.text = "";
        }
    }
}
