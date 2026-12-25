// AI-assisted source. The only component that synchronizes the room's player.
// Selection is local. Only an explicit, authorized action crosses the network,
// and only the viewing link does.
using UdonSharp;
using UnityEngine;
using TMPro;
using VRC.SDKBase;
using VRC.SDK3.Components;
using VRC.SDK3.Components.Video;
using VRC.Udon;

[UdonBehaviourSyncMode(BehaviourSyncMode.Manual)]
public class AfterglowRoomSession : UdonSharpBehaviour
{
    // Modes are plain integers because Udon does not synchronize enums.
    public const int Idle = 0;
    public const int Live = 1;
    public const int Vod = 2;

    // Typed status tones for the dock status pill (no string-matching).
    public const int ToneNeutral = 0;
    public const int ToneLive = 1;
    public const int ToneWarn = 2;
    public const int ToneError = 3;

    // The whole room state. Nothing else here is shared.
    [UdonSynced] public int revision = 0;
    [UdonSynced] public int hostPlayerId = -1;
    [UdonSynced] public int mode = Idle;
    [UdonSynced] public VRCUrl viewUrl;
    // The media position the host was at when this revision started, and the
    // server clock reading taken with it. A late joiner or a resync derives
    // its position from the pair instead of assuming zero.
    [UdonSynced] public double vodTime = 0.0;
    [UdonSynced] public double vodServerTime = 0.0;
    // Transport state within one VOD revision. A pause freezes the position at
    // vodTime; a seek rewrites the pair. vodSeq changes on every transport
    // change so viewers apply it once without reloading the video.
    [UdonSynced] public bool vodPaused = false;
    [UdonSynced] public int vodSeq = 0;

    public VRC.SDK3.Video.Components.Base.BaseVRCVideoPlayer player;
    public AfterglowPlayback feedback;
    public TextMeshProUGUI status;

    // Exact hosts a watch cast may use. Empty means no cast is configured.
    public string[] castHosts;
    // Empty means any reviewed public HTTPS media link is accepted for VOD.
    public string[] mediaHosts;
    // A deployment scene names a real relay. A test scene may name a
    // placeholder, which is why this is a flag rather than a rule: the same
    // Validate accepts a fixture in a test and refuses it in a deployment.
    public bool deployment;

    private const float MinLoadGap = 5.25f;
    private const int MaxAttempts = 3;
    // How long a press that claimed ownership stays queued. The transfer is
    // asynchronous and normally lands in well under a second; three seconds is
    // generous, and a press that has not landed by then is a press the wearer
    // can make again.
    private const float QueuedLifetime = 3.0f;
    // The attempt budget is cleared only after this much continuous playback,
    // so a stream that starts and then fails forever cannot spin without end.
    private const float StablePlayback = 3.0f;
    private float[] retryAfter = new float[] { 6f, 12f, 24f };

    private int applied = -1;
    private int appliedSeq = 0;
    // A single-shot request captured by a press that had to claim ownership
    // first. Cleared the moment it runs, when it expires, or on a stop.
    private int queuedKind = 0;
    private VRCUrl queuedUrl = VRCUrl.Empty;
    private float queuedUntil = 0f;
    private int lastLoadRevision = -1;
    private int rejected = -1;

    // One pending load at a time. A newer revision replaces it, so a late
    // retry can never resurrect a stale request. The URL is held as the object
    // the room was given: Udon cannot build a VRCUrl from a string at runtime.
    private int pending;
    private int pendingKind;
    private int pendingRevision;
    private VRCUrl pendingUrl = VRCUrl.Empty;
    private double pendingTime;
    private float pendingAt;
    private int attempts;
    private float nextLoad;
    private float alignAt;
    private float stableAt;

    private void Start()
    {
        // The permitted host claims the session object up front, so the first
        // press is not spent on ownership.
        if (IsPermittedHost()) Networking.SetOwner(Networking.LocalPlayer, gameObject);
        ConsiderSnapshot();
    }

    public bool IsPermittedHost()
    {
        if (!Utilities.IsValid(Networking.LocalPlayer)) return false;
        if (Networking.IsInstanceOwner) return true;
        // Local Build & Test (or a Group instance with no instance owner) has
        // no instance owner; only local non-deployment scenes let master host.
        // Deployment scenes stay strictly instance-owner only.
        return !deployment && !Utilities.IsValid(Networking.InstanceOwner) && Networking.IsMaster;
    }

    public bool IsCurrentHost()
    {
        return IsPermittedHost() && Utilities.IsValid(Networking.LocalPlayer) &&
               Networking.LocalPlayer.playerId == hostPlayerId;
    }

    private bool HoldsSession()
    {
        return Networking.IsOwner(gameObject);
    }

    // The object's actual owner, or an invalid player when nobody owns it.
    private VRCPlayerApi ObjectOwner()
    {
        return Networking.GetOwner(gameObject);
    }

    // Drop a queued request without running it. Called when it runs, when it
    // expires, and on a stop, so a press can never fire twice.
    private void ClearQueued()
    {
        queuedKind = 0;
        queuedUrl = VRCUrl.Empty;
        queuedUntil = 0f;
    }

    public bool HasQueuedRequest() { return queuedKind != 0; }

    // ---------------------------------------------------------------- submit

    // The sentence a queued claim returns. It is a constant because the view
    // has to tell "the request is queued" apart from "the request failed" and
    // string-matching a literal in two files is how they drift apart.
    public const string Claiming = "Claiming room control...";

    // Every path (direct link, saved list, queue, cast) goes through here.
    // On failure nothing is mutated, so the field, the list and any current
    // playback are left exactly as they were.
    public string Submit(int kind, VRCUrl link)
    {
        if (kind != Live && kind != Vod) return "Unknown request.";
        if (!IsPermittedHost()) return "Only the room host can choose what plays.";
        if (!HoldsSession())
        {
            // Validate before claiming ownership. A link that cannot play must
            // fail on the spot; taking the room state for nothing would make
            // the wearer press again to discover the same error.
            string invalid = Validate(kind, link);
            if (invalid != "") return invalid;
            // The transfer is asynchronous. Queue this one press and run it
            // when ownership lands, instead of asking for a second press.
            queuedKind = kind;
            queuedUrl = link;
            queuedUntil = Time.time + QueuedLifetime;
            Networking.SetOwner(Networking.LocalPlayer, gameObject);
            return Claiming;
        }
        if (pending != 0) return "Waiting for the current change to apply.";

        string error = Validate(kind, link);
        if (error != "") return error;

        revision = revision + 1;
        hostPlayerId = Networking.LocalPlayer.playerId;
        mode = kind;
        viewUrl = link;
        // The position is recorded by the player when it really starts.
        vodTime = 0.0;
        vodServerTime = 0.0;
        vodPaused = false;

        ApplyActive();
        RequestSerialization();
        return "";
    }

    public void StopRoom()
    {
        if (!IsPermittedHost()) return;
        // A stop abandons any press that was waiting for ownership. Otherwise
        // a stop followed by a transfer would start the abandoned request.
        ClearQueued();
        if (!HoldsSession()) return;
        // A stop on an already idle room is a no-op. It must not spend a
        // revision or interrupt anything.
        if (mode == Idle && hostPlayerId < 0) return;
        revision = revision + 1;
        hostPlayerId = -1;
        mode = Idle;
        viewUrl = VRCUrl.Empty;
        vodTime = 0.0;
        vodServerTime = 0.0;
        vodPaused = false;
        ApplyCleared();
        RequestSerialization();
    }

    // Host-only VOD transport. Both calls keep the room revision and change
    // only the position pair, the pause flag and vodSeq, so viewers follow in
    // place instead of reloading the video. They return "" on success or the
    // reason the request was refused.
    public string SetPausedVod(bool paused)
    {
        string refusal = TransportRefusal();
        if (refusal != "") return refusal;
        if (vodPaused == paused) return "";
        vodTime = CurrentPosition();
        vodServerTime = Networking.GetServerTimeInSeconds();
        vodPaused = paused;
        vodSeq = vodSeq + 1;
        ApplyTransport();
        RequestSerialization();
        return "";
    }

    public string SeekVod(float seconds)
    {
        string refusal = TransportRefusal();
        if (refusal != "") return refusal;
        if (float.IsNaN(seconds) || seconds < 0f) seconds = 0f;
        float duration = player.GetDuration();
        if (duration > 0f && seconds > duration) seconds = duration;
        vodTime = (double)seconds;
        vodServerTime = Networking.GetServerTimeInSeconds();
        vodSeq = vodSeq + 1;
        ApplyTransport();
        RequestSerialization();
        return "";
    }

    private string TransportRefusal()
    {
        if (!IsPermittedHost()) return "Only the room host can control playback.";
        if (mode != Vod) return "Only a video can be paused or seeked.";
        if (!HoldsSession()) return "Control of the room is not held yet.";
        if (!Utilities.IsValid(player) || (!player.IsPlaying && !vodPaused)) return "Nothing is playing yet.";
        if (pending != 0) return "Waiting for the current change to apply.";
        return "";
    }

    private double CurrentPosition()
    {
        if (Utilities.IsValid(player) && (player.IsPlaying || vodPaused)) return (double)player.GetTime();
        return MediaPosition();
    }

    // Applies the synced transport to the local player in place.
    private void ApplyTransport()
    {
        appliedSeq = vodSeq;
        if (!Utilities.IsValid(player) || mode != Vod) return;
        player.SetTime((float)MediaPosition());
        if (vodPaused) player.Pause();
        else player.Play();
        SayTone(vodPaused ? "Video paused." : "Video playing.", vodPaused ? ToneWarn : ToneLive);
    }

    // A retry of the current live revision is a local action. It never bumps
    // the revision, so every viewer keeps its own position.
    //
    // Returns "" when the retry was scheduled, or the reason it was refused.
    // A silent refusal looks exactly like a broken button, which is why the
    // view reports this rather than claiming a retry that did not happen.
    public string Retry()
    {
        if (mode == Idle) return "Nothing is playing.";
        if (!Utilities.IsValid(viewUrl)) return "Nothing is playing.";
        if (pending != 0) return "Already loading...";
        if (Time.time < nextLoad)
        {
            int wait = Mathf.CeilToInt(nextLoad - Time.time);
            return "Wait " + wait + "s before retrying.";
        }
        Schedule(mode, viewUrl, mode == Vod ? MediaPosition() : 0.0);
        return "";
    }

    // ----------------------------------------------------------- validation

    // Smart Play: a link whose host is on castHosts plays as a Live cast; any
    // other HTTPS link plays as VOD. Validate() still performs every check.
    public int KindForLink(VRCUrl link)
    {
        if (!Utilities.IsValid(link)) return Vod;
        string s = link.Get();
        if (string.IsNullOrEmpty(s) || !s.StartsWith("https://")) return Vod;
        int end = s.IndexOf("/", 8);
        if (end < 0) end = s.Length;
        string host = s.Substring(8, end - 8).ToLower();
        if (host.EndsWith(":443")) host = host.Substring(0, host.Length - 4);
        return HostAllowed(host, castHosts) ? Live : Vod;
    }

    // Syntax checking only. It cannot prove where a redirect or a DNS lookup
    // will go, which is why the receiver stays local to this world.
    public string Validate(int kind, VRCUrl link)
    {
        if (!Utilities.IsValid(link)) return "Invalid link.";
        string s = link.Get();
        if (string.IsNullOrEmpty(s)) return "Enter a link first.";
        if (s.Length > 2048) return "Link is too long.";
        if (!s.StartsWith("https://")) return "Only HTTPS links are accepted.";
        for (int i = 0; i < s.Length; i++)
        {
            char c = s[i];
            if (c < 33 || c == 127) return "Link contains a control character.";
        }
        if (s.Contains("\\")) return "Link contains a backslash.";
        if (s.Contains("@")) return "Credentials in a link are not accepted.";

        int start = 8;
        int end = s.IndexOf("/", start);
        if (end < 0) end = s.Length;
        string host = s.Substring(start, end - start).ToLower();
        if (host.EndsWith(":443")) host = host.Substring(0, host.Length - 4);
        if (host.Contains(":")) return "Only the default port is accepted.";
        if (!HostShape(host)) return "Host is not a public name.";
        if (deployment && Placeholder(host)) return "This room is not configured for deployment.";

        // Malformed escapes are refused anywhere past the host, in the path and
        // in the query, so an address cannot smuggle a separator through.
        if (!EscapesOk(s.Substring(end))) return "Malformed escape in the link.";

        int query = s.IndexOf("?", end);
        if (query >= 0)
        {
            string error = QueryShape(s.Substring(query + 1));
            if (error != "") return error;
        }

        if (kind == Live)
        {
            // An empty allowlist is not "anything goes": it is an unconfigured
            // room, and the difference is visible to the host.
            if (castHosts == null || castHosts.Length == 0)
                return "No relay is configured for this room.";
            if (!HostAllowed(host, castHosts))
                return "No relay accepts this address.";
            string path = s.Substring(end);
            if (!path.EndsWith("/index.m3u8")) return "Expected a cast playlist.";
            int offset = path.StartsWith("/hls/") ? 5 : 1;
            int length = path.Length - offset - 11;
            if (length < 1 || length > 128 || (deployment && length < 12))
                return "Invalid cast identifier.";
            for (int i = offset; i < offset + length; i++)
            {
                char c = path[i];
                if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                    (c >= '0' && c <= '9') || c == '-' || c == '_') continue;
                return "Unexpected cast path.";
            }
        }
        if (kind == Vod && mediaHosts != null && mediaHosts.Length > 0 && !HostAllowed(host, mediaHosts))
            return "This host is not on the reviewed list.";
        return "";
    }

    private bool HostShape(string host)
    {
        if (string.IsNullOrEmpty(host) || host.Length < 4) return false;
        if (!host.Contains(".")) return false;
        if (host.StartsWith(".")) return false;
        if (host.EndsWith(".")) return false;
        if (host.Contains("..")) return false;
        if (host.StartsWith("-")) return false;
        if (host.EndsWith("-")) return false;
        if (host.Contains(".-")) return false;
        if (host.Contains("-.")) return false;
        bool numeric = true;
        for (int i = 0; i < host.Length; i++)
        {
            char c = host[i];
            if (c >= '0' && c <= '9') continue;
            if (c == '.') continue;
            numeric = false;
            if (c >= 'a' && c <= 'z') continue;
            if (c == '-') continue;
            return false;
        }
        // A dotted numeric host is an address, not a public name. It may be a
        // local destination, so it is refused here.
        if (numeric) return false;
        return true;
    }

    // A placeholder is a name that cannot resolve to a real relay. It is
    // fine in a test scene and wrong in a deployment.
    private bool Placeholder(string host)
    {
        if (host.Contains("example")) return true;
        if (host.EndsWith(".invalid")) return true;
        if (host.EndsWith(".test")) return true;
        if (host == "localhost") return true;
        return false;
    }

    private bool HostAllowed(string host, string[] list)
    {
        if (list == null || list.Length == 0) return false;
        for (int i = 0; i < list.Length; i++)
        {
            if (string.IsNullOrEmpty(list[i])) continue;
            if (list[i].ToLower() == host) return true;
        }
        return false;
    }

    private string QueryShape(string query)
    {
        if (query.Length == 0) return "";
        string[] parts = query.Split('&');
        for (int i = 0; i < parts.Length; i++)
        {
            string part = parts[i];
            if (part.Length == 0) continue;
            int eq = part.IndexOf('=');
            string name = eq < 0 ? part : part.Substring(0, eq);
            if (name.Length == 0) return "Malformed query.";
            string lower = name.ToLower();
            // A parameter name is never escaped. Decoding it before the check
            // would let "%74oken" smuggle a secret past the list below, so an
            // escape in a name is refused outright rather than decoded.
            if (name.IndexOf('%') >= 0) return "Malformed query.";
            if (lower.Contains("token") || lower.Contains("secret") || lower.Contains("password") ||
                lower.Contains("credential") || lower.Contains("apikey") || lower.Contains("api_key") ||
                lower.Contains("session") || lower.Contains("signature") || lower == "key" ||
                lower == "auth" || lower == "jwt" || lower == "sig" || lower == "expires" ||
                lower == "policy" || lower == "pass" || lower == "passwd" || lower == "pwd" ||
                lower.StartsWith("x-amz-") || lower.StartsWith("x-goog-"))
                return "A secret-bearing link is not accepted.";
            for (int j = 0; j < name.Length; j++)
            {
                char c = name[j];
                if (c == '%')
                {
                    if (j + 2 >= name.Length || !Hex(name[j + 1]) || !Hex(name[j + 2]))
                        return "Malformed escape in the link.";
                    j += 2;
                    continue;
                }
                if (c == '=' || c == '&' || c < 33 || c == 127)
                    return "Malformed query.";
            }
        }
        return "";
    }

    private bool EscapesOk(string s)
    {
        for (int i = 0; i < s.Length; i++)
        {
            if (s[i] != '%') continue;
            if (i + 2 >= s.Length || !Hex(s[i + 1]) || !Hex(s[i + 2])) return false;
            i += 2;
        }
        return true;
    }

    private bool Hex(char c)
    {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
    }

    // ------------------------------------------------------- synchronization

    public override void OnDeserialization()
    {
        ConsiderSnapshot();
    }

    // One gate for every way a snapshot can reach this client: a
    // deserialization, the host's own write, and the first frame after the
    // local player becomes valid. A snapshot that arrived before readiness is
    // retained here (the synced fields already hold it) and reconsidered when
    // the local player is ready.
    private void ConsiderSnapshot()
    {
        if (!Utilities.IsValid(Networking.LocalPlayer)) return;
        if (revision < applied) return;
        if (revision == applied)
        {
            // The same revision may carry a newer position reference. The
            // synced fields already hold it; a client that is playing keeps
            // playing and the next schedule reads the pair. A transport change
            // (pause, resume, seek) is followed in place, once per vodSeq.
            if (mode == Vod && vodSeq != appliedSeq && !HoldsSession() && player != null && !(pending != 0))
                ApplyTransport();
            return;
        }

        // 1. The canonical cleared state. A stop is an increase in revision
        //    with no host at all, so it is recognized before any requirement
        //    for a present host. This is the case a negative ID used to skip.
        if (mode == Idle && hostPlayerId < 0)
        {
            ApplyCleared();
            return;
        }

        // 2. An active state needs a supported mode, a present owner and
        //    agreement between the object's actual owner and the claimed host.
        //    The synced player ID alone is not proof of anything.
        if (mode != Live && mode != Vod)
        {
            Reject("unsupported mode");
            return;
        }
        if (hostPlayerId < 0)
        {
            Reject("no host is recorded");
            return;
        }
        VRCPlayerApi owner = ObjectOwner();
        if (!Utilities.IsValid(owner))
        {
            Reject("the room state has no owner");
            return;
        }
        if (owner.playerId != hostPlayerId)
        {
            Reject("the claimed host does not own the room state");
            return;
        }

        // This client wrote the revision. Applying it again would restart
        // local playback.
        if (HoldsSession() && hostPlayerId == Networking.LocalPlayer.playerId)
        {
            applied = revision;
            return;
        }

        ApplyActive();
    }

    // Apply once per revision. Any local work belonging to the previous
    // revision is cancelled first.
    private void ApplyActive()
    {
        applied = revision;
        appliedSeq = vodSeq;
        CancelLocalWork();

        string error = Validate(mode, viewUrl);
        if (error != "")
        {
            StopLocalPlayback();
            SayTone("Room state rejected: " + error, ToneError);
            return;
        }

        if (mode == Live)
        {
            // Join the live edge. No position is stored for a live cast.
            Schedule(Live, viewUrl, 0.0);
            SayTone("Joining the live cast.", ToneWarn);
            return;
        }

        Schedule(Vod, viewUrl, MediaPosition());
        SayTone("Loading the shared video.", ToneWarn);
    }

    // The cleared state: retire this revision exactly once, cancel every
    // queued callback, drop the alignment, tell the listener the room ended
    // and stop the local player. A duplicate stop is harmless because the
    // revision no longer advances.
    private void ApplyCleared()
    {
        applied = revision;
        lastLoadRevision = -1;
        CancelLocalWork();
        if (feedback != null) feedback.OnRoomStopped();
        StopLocalPlayback();
        SayTone("Room is idle.", ToneNeutral);
    }

    // A malformed active state is ignored. It is reported once per revision so
    // a broken writer cannot flood the status line.
    private void Reject(string why)
    {
        if (rejected == revision) return;
        rejected = revision;
        SayTone("Room state rejected: " + why + ".", ToneError);
    }

    // The position a VOD should seek to, derived from the host's recorded
    // position and server clock. Server time is converted to local time so a
    // late joiner and a resync agree.
    private double MediaPosition()
    {
        double elapsed = Networking.CalculateServerDeltaTime(
            Networking.GetServerTimeInSeconds(), vodServerTime);
        if (elapsed < 0.0) elapsed = 0.0;
        double position = vodPaused ? vodTime : vodTime + elapsed;
        if (position < 0.0) position = 0.0;
        if (Utilities.IsValid(player))
        {
            float duration = player.GetDuration();
            if (duration > 0f && position > (double)duration) position = duration;
        }
        return position;
    }

    private void Schedule(int kind, VRCUrl url, double time)
    {
        pending = 1;
        pendingKind = kind;
        pendingRevision = revision;
        pendingUrl = url;
        pendingTime = time;
        attempts = 0;
        float earliest = nextLoad;
        pendingAt = earliest > Time.time ? earliest : Time.time;
    }

    private void CancelLocalWork()
    {
        pending = 0;
        attempts = 0;
        alignAt = 0f;
        stableAt = 0f;
        // The stored reference is released with the attempt it belonged to.
        pendingUrl = VRCUrl.Empty;
    }

    private void StopLocalPlayback()
    {
        if (!Utilities.IsValid(player)) return;
        if (player.IsPlaying || player.IsReady) player.Stop();
    }

    private string lastRoomStatus = "Room is idle.";
    private int lastRoomTone = ToneNeutral;

    public Color32 ToneColor(int tone)
    {
        if (tone == ToneLive) return new Color32(156, 230, 204, 255);     // mint
        if (tone == ToneWarn) return new Color32(255, 210, 156, 255);     // amber
        if (tone == ToneError) return new Color32(255, 154, 154, 255);    // coral
        return new Color32(194, 188, 203, 255);                           // neutral
    }

    public void SetStatus(string text, int tone)
    {
        if (status == null) return;
        status.text = text;
        status.color = ToneColor(tone);
    }

    private void SayTone(string text, int tone)
    {
        lastRoomStatus = text;
        lastRoomTone = tone;
        SetStatus(text, tone);
    }

    private void Say(string text)
    {
        SayTone(text, ToneNeutral);
    }

    // Restores the session's steady room status after a transient playback
    // diagnostic on the shared label clears (instead of leaving the bar blank).
    public void RestoreRoomStatus()
    {
        if (status != null && lastRoomStatus.Length > 0) SetStatus(lastRoomStatus, lastRoomTone);
    }

    private void Update()
    {
        // A snapshot that arrived before the local player was ready is
        // reconsidered here, once readiness is established.
        ConsiderSnapshot();

        // A claim that never arrived leaves the room on "Claiming room
        // control..." forever, which is indistinguishable from a hung client.
        // The queue is a request, not a state, and it expires. This runs after
        // ConsiderSnapshot because that reports the room state, and the expiry
        // is the more specific thing the wearer needs to read.
        if (queuedKind != 0 && Time.time > queuedUntil)
        {
            ClearQueued();
            SayTone("Could not claim room control. Press again.", ToneError);
        }

        // The attempt budget is cleared only after stable playback, never by
        // issuing a load.
        if (stableAt > 0f && Time.time >= stableAt)
        {
            stableAt = 0f;
            attempts = 0;
        }

        if (pending == 0) return;
        if (Time.time < pendingAt) return;
        if (!Utilities.IsValid(player))
        {
            CancelLocalWork();
            SayTone("No player on this session.", ToneError);
            return;
        }

        // A newer revision or a different mode has replaced this attempt.
        if (pendingRevision != revision || pendingKind != mode)
        {
            CancelLocalWork();
            return;
        }

        // The room is no longer playing anything, or the stored reference was
        // released. A late callback must not resume playback.
        if (mode == Idle || !Utilities.IsValid(pendingUrl) || string.IsNullOrEmpty(pendingUrl.Get()))
        {
            CancelLocalWork();
            StopLocalPlayback();
            return;
        }

        // Playback is authorized only while the same validation that admitted
        // the snapshot still passes for the stored reference.
        if (Validate(mode, pendingUrl) != "")
        {
            CancelLocalWork();
            StopLocalPlayback();
            SayTone("Room state rejected.", ToneError);
            return;
        }

        if (player.IsPlaying && lastLoadRevision == pendingRevision && mode == Live && attempts == 0)
        {
            // Already on this revision and playing. Nothing to do.
            CancelLocalWork();
            return;
        }

        nextLoad = Time.time + MinLoadGap;
        lastLoadRevision = pendingRevision;
        int kind = pendingKind;
        VRCUrl url = pendingUrl;
        double time = pendingTime;
        pending = 0;
        pendingUrl = VRCUrl.Empty;

        // Align after the player reports ready, never before. SetTime on a
        // player that has not loaded is dropped.
        alignAt = (kind == Vod && time > 0.0) ? (float)time : 0f;
        // One deadline per attempt, owned by the listener. A retry gets its
        // own, so a second failure is reported again.
        if (feedback != null) feedback.ExpectPlayback();
        player.PlayURL(url);

        SayTone(kind == Live ? "Loading the live cast." : "Loading the video.", ToneWarn);
    }

    // A failure belongs to this receiver, not to the room. The room state is
    // untouched so every other viewer keeps its place.
    public void OnLiveInterrupted()
    {
        if (mode != Live || pending != 0 || lastLoadRevision != revision) return;
        stableAt = 0f;
        AttemptRetry(1.0f);
    }

    public void OnVideoErrorLocal(VideoError error)
    {
        // A stop arrived while this callback was in flight.
        if (mode == Idle) return;
        stableAt = 0f;
        if (error == VideoError.RateLimited)
        {
            Say("The player is rate limited. Waiting before retrying.");
            AttemptRetry(0.5f);
            return;
        }
        if (error == VideoError.AccessDenied || error == VideoError.InvalidURL)
        {
            Say(error == VideoError.AccessDenied
                ? "Access denied. The link is not playable in this world."
                : "That link is not playable. Check the address.");
            CancelLocalWork();
            return;
        }
        AttemptRetry(1.0f);
    }

    // Called by the listener when the player reports ready. VOD is aligned
    // here, once, for the current attempt.
    public void OnVideoReadyLocal()
    {
        if (mode == Idle || alignAt <= 0f || !Utilities.IsValid(player)) return;
        player.SetTime(alignAt);
        alignAt = 0f;
    }

    public void OnVideoStartLocal()
    {
        // A stop arrived while this callback was in flight.
        if (mode == Idle) return;
        stableAt = Time.time + StablePlayback;
        // A viewer that joins a paused video freezes at the shared position.
        if (mode == Vod && vodPaused)
        {
            SayTone("Video paused.", ToneWarn);
            if (Utilities.IsValid(player)) player.Pause();
            return;
        }
        SayTone(mode == Live ? "Live cast playing." : "Video playing.", ToneLive);
        if (mode != Vod || !Utilities.IsValid(player)) return;
        // Record the position and the server clock together, at a real start.
        // Every later joiner derives its position from this pair.
        vodTime = (double)player.GetTime();
        vodServerTime = Networking.GetServerTimeInSeconds();
        if (HoldsSession()) RequestSerialization();
    }

    // Bounded recovery for the same revision only. A changed revision starts
    // over with a fresh attempt budget.
    private void AttemptRetry(float factor)
    {
        if (mode == Idle)
        {
            CancelLocalWork();
            return;
        }
        if (attempts >= MaxAttempts)
        {
            Say("Playback stopped after several attempts. Use Retry.");
            CancelLocalWork();
            return;
        }
        float wait = retryAfter[attempts] * factor;
        attempts++;
        if (attempts >= MaxAttempts)
        {
            Say("Last attempt before giving up. Waiting " + ((int)wait).ToString() + "s.");
        }
        pending = 1;
        pendingKind = mode;
        pendingRevision = revision;
        pendingUrl = viewUrl;
        pendingTime = mode == Vod ? MediaPosition() : 0.0;
        // Never load more often than the minimum gap across starts, and never
        // sooner than this attempt's own backoff.
        pendingAt = Time.time + wait;
        if (nextLoad > pendingAt) pendingAt = nextLoad;
    }

    // ------------------------------------------------------------ authority

    public override void OnPlayerLeft(VRCPlayerApi playerLeft)
    {
        if (!Utilities.IsValid(playerLeft)) return;
        if (playerLeft.playerId != hostPlayerId) return;
        HostGone("The host left. The room is idle.");
    }

    public override void OnOwnershipTransferred(VRCPlayerApi newOwner)
    {
        if (!Utilities.IsValid(Networking.LocalPlayer)) return;
        if (!Utilities.IsValid(newOwner)) return;

        // A press that claimed ownership queued its request. This is the
        // transfer that press asked for, so run it before any host-gone
        // handling: the room was idle when the press was made, and the press
        // is the reason ownership moved.
        if (queuedKind != 0)
        {
            if (HoldsSession() && IsPermittedHost() && Time.time <= queuedUntil)
            {
                int kind = queuedKind;
                VRCUrl url = queuedUrl;
                ClearQueued();
                string result = Submit(kind, url);
                if (result != "") Say(result);
                return;
            }
            // Expired, or ownership went somewhere else. A stale request must
            // not fire later.
            ClearQueued();
        }

        if (hostPlayerId < 0) return;

        // The client that was the host and has lost the instance-owner role
        // may publish a cleared idle snapshot, and nothing else.
        if (Networking.LocalPlayer.playerId == hostPlayerId)
        {
            if (!IsPermittedHost()) HostGone("Control was withdrawn. The room is idle.");
            return;
        }

        // The claimed host no longer owns the room state. Ownership only moves
        // when its owner leaves or a stop is written, so the claim is stale and
        // the client that now owns the object publishes the clear. Viewers do
        // not own it, so they take no part.
        if (HoldsSession()) HostGone("The host is no longer here. The room is idle.");
    }

    // Only the owner may publish a cleared state. A client that does not own
    // the object stops locally and waits for the owner to publish.
    private void HostGone(string why)
    {
        applied = revision;
        CancelLocalWork();
        StopLocalPlayback();
        if (!HoldsSession())
        {
            Say(why);
            return;
        }
        hostPlayerId = -1;
        mode = Idle;
        viewUrl = VRCUrl.Empty;
        vodTime = 0.0;
        vodServerTime = 0.0;
        vodPaused = false;
        revision = revision + 1;
        Say(why);
        RequestSerialization();
    }
}