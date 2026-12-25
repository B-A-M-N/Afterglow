// Offline suite for the clean production sources. Compiles the real
// AfterglowView.cs, AfterglowRoomSession.cs and AfterglowPlayback.cs against
// narrow doubles. No network, no sockets, no Unity.
//
// The doubles stand in for the SDK only. Deployment scenes stay strictly
// Networking.IsInstanceOwner; only non-deployment local Build & Test scenes
// allow Networking.IsMaster when no instance owner exists.
using System;
using System.Linq;
using System.Reflection;
using UnityEngine;
using UnityEngine.UI;
using TMPro;
using VRC.SDKBase;
using VRC.SDK3.Components;
using VRC.SDK3.Components.Video;
using VRC.SDK3.Video.Components.Base;

class Program {
 static int checks;
 static void Check(bool pass,string name){
    if(!pass)throw new Exception("FAIL: "+name+" at check "+checks);
    checks++;
 }
 static void Tick(float seconds){ Time.time+=seconds; }

 static AfterglowRoomSession session;
 static AfterglowView view;
 static BaseVRCVideoPlayer player;

 static void Build(){
    player=new BaseVRCVideoPlayer();
    session=new AfterglowRoomSession{player=player,status=new TextMeshProUGUI(),castHosts=new[]{"view.example"},mediaHosts=new string[0]};
    view=new AfterglowView{
        session=session, mediaInput=new VRCUrlInputField(), catalogPanel=new GameObject(),
        positionLabel=new TextMeshProUGUI(), gestureLabel=new TextMeshProUGUI(), muteLabel=new TextMeshProUGUI(),
        directStatus=new TextMeshProUGUI(), sourceStatus=new TextMeshProUGUI(), sourcePage=new TextMeshProUGUI(),
        sourceFilter=new InputField(), hostOnlyControls=Enumerable.Range(0,4).Select(i=>new GameObject()).ToArray(),
        sourceRows=Enumerable.Range(0,4).Select(i=>new TextMeshProUGUI()).ToArray(),
        guestBanner=new GameObject()
    };
    view.guestBanner.SetActive(false);
    AsHost();
    Networking.ServerTime=1000.0;
    Time.time=100;
 }
 // The host: instance owner, object owner, local player 1.
 static void AsHost(){
    Networking.InstanceOwner=new VRCPlayerApi{playerId=1}; Networking.IsMaster=true; Networking.LocalPlayerValid=true;
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=1;
 }
 // A viewer: not the instance owner, not the object owner, local player id.
 static AfterglowRoomSession AsViewer(int localId,int ownerId,BaseVRCVideoPlayer p){
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777}; Networking.IsMaster=false; Networking.LocalPlayerValid=true;
    Networking.OwnerPlayerId=ownerId; Networking.LocalPlayerId=localId;
    return new AfterglowRoomSession{player=p,    status=new TextMeshProUGUI(),castHosts=new[]{"view.example"},mediaHosts=new string[0]};
 }
 static void UpdateSession(AfterglowRoomSession s){
    typeof(AfterglowRoomSession).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance)
        .Invoke(s,null);
 }
 static void Copy(AfterglowRoomSession from,AfterglowRoomSession to){
    to.revision=from.revision; to.hostPlayerId=from.hostPlayerId; to.mode=from.mode;
    to.viewUrl=from.viewUrl; to.vodTime=from.vodTime; to.vodServerTime=from.vodServerTime;
    to.vodPaused=from.vodPaused; to.vodSeq=from.vodSeq;
 }
 static string Submit(string link){ return session.Submit(AfterglowRoomSession.Vod,new VRCUrl(link)); }

 static int Main(){
    Build();

    // ---- link validation: the real Validate, not a copy of it
    // A sanitized representative link from each adapter goes through the same
    // implementation the world runs, with the host list the scene carries.
    session.castHosts=new[]{"live.mysite.tv"};
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://live.mysite.tv/hls/abc123/index.m3u8"))=="",
        "a production cast link is accepted");
    Check(session.Validate(AfterglowRoomSession.Vod,
        new VRCUrl("https://cdn.mysite.tv/v/9f2c/master.m3u8"))=="",
        "a production VOD link is accepted");

    foreach (string path in new[]{"publish/abc/index.m3u8","abc/index.m3u8?x=1",
            "abc/index.m3u8#viewer","abc%2fkey/index.m3u8","../index.m3u8","index.m3u8"})
        Check(session.Validate(AfterglowRoomSession.Live,new VRCUrl("https://live.mysite.tv/"+path))!="","reject "+path);
    session.deployment=true;
    Check(session.Validate(AfterglowRoomSession.Live,new VRCUrl("https://live.mysite.tv/abcdefghij_z/index.m3u8"))=="","deploy path");
    session.deployment=false;
    // The lab link: loopback, plain HTTP, and a credential in the query.
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("http://127.0.0.1:18880/cast/index.m3u8?user=viewer&pass=abc"))!="",
        "the lab link is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://127.0.0.1/cast/index.m3u8"))!="",
        "a loopback host is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://live.mysite.tv/hls/abc123/index.m3u8?pass=abc"))!="",
        "a credential parameter is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://live.mysite.tv/hls/abc123/index.m3u8?%70ass=abc"))!="",
        "an encoded credential parameter is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://live.mysite.tv/hls/abc123/index.m3u8?%74oken=abc"))!="",
        "an encoded token parameter is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("rtmp://ingest.mysite.tv/live/abc123"))!="",
        "a publisher URL is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://other.mysite.tv/hls/abc123/index.m3u8"))!="",
        "a mismatched host is rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://user:pw@live.mysite.tv/hls/abc123/index.m3u8"))!="",
        "credentials in the link are rejected");
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://live.mysite.tv:8443/hls/abc123/index.m3u8"))!="",
        "a non-default port is rejected");

    // A placeholder is a test fixture, not a deployment.
    session.castHosts=new[]{"view.example"};
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://view.example/hls/abc123/index.m3u8"))=="",
        "a placeholder is accepted in a test scene");
    session.deployment=true;
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://view.example/hls/abc123/index.m3u8"))!="",
        "a placeholder is rejected in deployment");
    session.deployment=false;

    // An empty allowlist is an unconfigured room, not permission.
    session.castHosts=new string[0];
    Check(session.Validate(AfterglowRoomSession.Live,
        new VRCUrl("https://live.mysite.tv/hls/abc123/index.m3u8")).Contains("No relay"),
        "an empty allowlist is an unconfigured room");
    session.castHosts=new[]{"view.example"};

    // ---- IsPermittedHost: deployment owner-only vs local Build & Test master
    Build();
    session.deployment=false;
    Networking.InstanceOwner=null; Networking.IsMaster=true;
    Check(session.IsPermittedHost(), "local Build & Test master with no instance owner is permitted");
    Check(Submit("https://example.org/bt.mp4")=="", "Build & Test master can submit in local test scene");

    Build();
    session.deployment=true;
    Networking.InstanceOwner=null; Networking.IsMaster=true;
    Check(!session.IsPermittedHost(), "deployment build refuses master when no instance owner exists");
    Check(Submit("https://example.org/bt.mp4").Contains("Only the room host"),
        "deployment build master submission refused");

    Build();
    session.deployment=false;
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777}; Networking.IsMaster=true;
    Check(!session.IsPermittedHost(), "non-owner master refused when an instance owner exists");

    Build();
    session.deployment=false;
    Networking.InstanceOwner=null; Networking.IsMaster=false;
    Check(!session.IsPermittedHost(), "non-master with no instance owner refused in local test scene");

    // ---- view.StopRoom() while a queued ownership claim is pending
    Build();
    Networking.OwnerPlayerId=-1;
    view.catalogPanel.SetActive(true);
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/queued-claim.mp4"));
    view.Play();
    Check(session.HasQueuedRequest() && session.mode==AfterglowRoomSession.Idle,
        "ownership claim queued while room still idle");
    // Ownership has not transferred yet when Stop room is pressed.
    Networking.OwnerPlayerId=-1;
    view.StopRoom();
    Check(!session.HasQueuedRequest(), "StopRoom cleared the queued request while idle");
    Check(session.status.text.Contains("Pending request cancelled."),
        "view reports pending request cancelled");
    // When ownership lands later, the cancelled claim must not start playback.
    Networking.OwnerPlayerId=1;
    session.OnOwnershipTransferred(new VRCPlayerApi{playerId=1});
    Tick(10); UpdateSession(session);
    Check(player.Plays==0 && session.mode==AfterglowRoomSession.Idle,
        "cancelled queued request never starts on later ownership transfer");

    // A non-host cannot cancel a queued request via view.StopRoom().
    Build();
    Networking.OwnerPlayerId=-1;
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/other-claim.mp4"));
    view.Play();
    Check(session.HasQueuedRequest(), "host queued claim pending before non-host stop attempt");
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777}; Networking.IsMaster=false;
    view.StopRoom();
    Check(session.HasQueuedRequest(), "non-host cannot clear the host's queued claim");
    Build();

    // ---- source list: cards, guest browse-only, paging, filter, empty state, host one-tap play
    view.sourceNames=Enumerable.Range(1,6).Select(i=>"Source "+i).ToArray();
    view.sourceUrls=Enumerable.Range(1,6).Select(i=>new VRCUrl("https://example.org/"+i)).ToArray();
    view.sourceHosts=Enumerable.Range(0,4).Select(i=>new TextMeshProUGUI()).ToArray();
    // Guest browses without starting playback.
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777}; Networking.IsMaster=false;
    view.FilterSources(); view.ChooseThird();
    Check(view.sourceRows[2].text=="Source 3","card title");
    Check(view.sourceHosts[2].text=="example.org","card host pill");
    Check(view.sourceStatus.text.Contains("example.org"),"host preview");
    view.ChooseFirst();
    Check(view.sourceStatus.text.Contains("Source 1"),"single selection");
    view.SourcesNext();
    Check(view.sourceRows[0].text=="Source 5"&&view.sourceRows[2].text=="","paging");
    view.sourceFilter.text="source 6"; view.FilterSources();
    Check(view.sourceRows[0].text=="Source 6"&&view.sourceRows[1].text=="","filter");
    Check(session.revision==0&&player.Plays==0,"guest browsing is local");
    AsHost();

    view.SourcesBack();
    Check(view.sourceStatus.text.Contains("first page"),"boundary back explains first page");
    view.sourceNames=new string[0]; view.sourceUrls=new VRCUrl[0];
    view.sourceFilter.text=""; view.FilterSources();
    Check(view.sourceRows[0].text==""&&view.sourcePage.text=="No matches","empty list state");
    Check(view.sourceStatus.text.Contains("No saved links"),"empty list guidance");
    view.SourcesNext();
    Check(view.sourceStatus.text.Contains("nothing to page through"),"empty paging is not silent");
    view.sourceNames=new[]{"Alpha","Beta"}; view.sourceUrls=new[]{new VRCUrl("https://example.org/1"),new VRCUrl("https://example.org/2")};
    view.sourceFilter.text="zzz-no-match"; view.FilterSources();
    Check(view.sourceStatus.text.Contains("match this filter")&&view.sourceStatus.text.Contains("Clear the filter"),"filter miss is distinct from empty library");

    // ---- submission needs authority, and failure mutates nothing
    view.sourceNames=Enumerable.Range(1,2).Select(i=>"S"+i).ToArray();
    view.sourceUrls=Enumerable.Range(1,2).Select(i=>new VRCUrl("https://example.org/"+i)).ToArray();
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777};
    view.FilterSources(); view.ChooseFirst();
    Check(Submit("https://example.org/a.mp4").Contains("Only the room host"),"non-host refused");
    Check(session.revision==0&&player.Plays==0&&session.mode==AfterglowRoomSession.Idle,"refusal mutates nothing");
    view.Play();
    Check(view.directStatus.text.Contains("Enter a video or cast link first"),"empty field refused");
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/a.mp4"));
    view.Play();
    Check(view.directStatus.text.Contains("Only the room host"),"view reports refusal");
    AsHost();

    // ---- a scene object starts unowned: the first press claims it AND is
    // queued, so it runs when ownership lands. The wearer presses once.
    Networking.OwnerPlayerId=-1;
    Check(Submit("https://example.org/a.mp4").Contains("Claiming"),"claims ownership");
    Check(session.revision==0&&player.Plays==0,"no write while claiming");
    Check(Networking.OwnerPlayerId==1,"ownership claimed");
    session.OnOwnershipTransferred(Networking.LocalPlayer);
    Check(session.revision==1,"the queued press ran on transfer");
    Check(session.mode==AfterglowRoomSession.Vod,"the queued press chose the video");
    Build();

    // ---- an invalid link fails before ownership is claimed, so a bad press
    // never takes the room state for nothing
    Networking.OwnerPlayerId=-1;
    Check(Submit("http://example.org/a.mp4").Contains("HTTPS"),
          "an invalid link is refused before the claim");
    Check(Networking.OwnerPlayerId==-1,"a refused link does not claim ownership");
    Check(session.revision==0,"a refused link writes nothing");
    Build();

    // ---- a queued press that expires is dropped, not fired later
    Networking.OwnerPlayerId=-1;
    string claim = Submit("https://example.org/a.mp4");
    Check(claim.Contains("Claiming"),"a queued claim says so");
    Tick(5);
    UpdateSession(session);
    Check(session.status.text.Contains("Could not claim"),
          "an expired claim is reported, not left hanging on 'Claiming'");
    session.OnOwnershipTransferred(Networking.LocalPlayer);
    Check(session.revision==0,"an expired press does not run");
    Build();

    // ---- validation
    foreach(string bad in new[]{
        "http://example.org/a.mp4",
        "https://user:pw@example.org/a.mp4",
        "https://example.org:8443/a.mp4",
        "https://127.0.0.1/a.mp4",
        "https://10.0.0.5/a.mp4",
        "https://8.8.8.8/a.mp4",
        "https://example.org/a.mp4?token=abc",
        "https://example.org/a.mp4?api_key=abc",
        "https://example.org/a b.mp4",
        "https://example.org/%zz.mp4",
        "https://bad_host.example/a.mp4"
    }){
        Check(Submit(bad).Length>0,"refused "+bad);
        Check(session.revision==0,"refused leaves revision "+bad);
    }
    Check(session.Validate(AfterglowRoomSession.Vod,new VRCUrl("https://example.org/a.mp4")).Length==0,"valid link accepted");
    Check(session.Validate(AfterglowRoomSession.Live,new VRCUrl("https://other.example/x/index.m3u8")).Length>0,"cast host allowlist");
    // An empty allowlist is an unconfigured room, said plainly, not a silent
    // acceptance of any address.
    session.castHosts=new string[0];
    Check(session.Validate(AfterglowRoomSession.Live,new VRCUrl("https://view.example/x/index.m3u8"))
        .Contains("No relay is configured"),"unconfigured cast state is visible");
    session.castHosts=new[]{"view.example"};
    Check(session.Validate(AfterglowRoomSession.Live,new VRCUrl("https://view.example/x/index.m3u8")).Length==0,
        "configured cast host accepted");

    // ---- a successful submit writes one revision and loads once
    Check(Submit("https://example.org/a.mp4")=="","submit accepted");
    Check(session.revision==1&&session.mode==AfterglowRoomSession.Vod,"state written");
    Check(session.hostPlayerId==1,"host recorded");
    Check(session.viewUrl.Get()=="https://example.org/a.mp4","url stored");
    Tick(6); UpdateSession(session);
    Check(player.Plays==1&&player.LastUrl=="https://example.org/a.mp4","first load");

    // ---- a second revision inside the gap coalesces instead of double loading
    Tick(1);
    Check(Submit("https://example.org/b.mp4")=="","second submit accepted");
    Check(session.revision==2&&player.Plays==1,"coalesced while throttled");
    Tick(6); UpdateSession(session);
    Check(player.Plays==2&&player.LastUrl=="https://example.org/b.mp4","latest revision wins");

    // ---- live cast joins the edge, no stored position
    Check(session.Submit(AfterglowRoomSession.Live,new VRCUrl("https://view.example/x/index.m3u8"))=="","cast accepted");
    Check(session.mode==AfterglowRoomSession.Live,"mode live");
    Tick(6); UpdateSession(session);
    Check(player.Plays==3&&player.LastUrl=="https://view.example/x/index.m3u8","cast loads");

    // ---- stop clears everything and is idempotent
    session.StopRoom();
    Check(session.mode==AfterglowRoomSession.Idle&&session.hostPlayerId==-1,"idle after stop");
    Check(session.viewUrl.Get()=="","url cleared");
    Check(player.Stops==1,"playback stopped");
    session.StopRoom();
    Check(player.Stops==1,"second stop is harmless");

    // ---- a field edit alone never loads: Enter and focus loss
    // The link field carries no end-edit and no submit listener, so typing,
    // pressing Enter and leaving the field change nothing. A paste is committed
    // by the field; the load is caused only by a button.
    Build();
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/a.mp4"));
    Tick(10); UpdateSession(session);
    Check(session.revision == 0 && player.Plays == 0, "a field edit alone does not load");
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/b.mp4"));
    Tick(10); UpdateSession(session);
    Check(session.revision == 0 && player.Plays == 0, "Enter and focus loss do not load");
    view.mediaInput.SetUrl(null);
    Tick(10); UpdateSession(session);
    Check(session.revision == 0 && player.Plays == 0, "clearing the field does not load");

    // ---- an unauthorized viewer on every reachable control
    Build();
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777};
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/a.mp4"));
    view.sourceNames=Enumerable.Range(1,4).Select(i=>"S"+i).ToArray();
    view.sourceUrls=Enumerable.Range(1,4).Select(i=>new VRCUrl("https://example.org/"+i)).ToArray();
    view.FilterSources(); view.ChooseFirst();
    int revisionBefore=session.revision;
    view.Play();
    Check(view.directStatus.text.Contains("Only the room host"),"smart Play refused for non-host");
    view.PlaySource();
    Check(view.directStatus.text.Contains("Only the room host"),"PlaySource refused");
    Check(view.hostOnlyControls.All(o=>o.activeSelf),"host-only fixture controls start visible");
    view.RefreshAuthority();
    Check(view.hostOnlyControls.All(o=>!o.activeSelf),"host-only controls hidden from non-host");
    Check(view.guestBanner.activeSelf,"guestBanner shown for non-host");
    view.sourceNames=new string[0]; view.sourceUrls=new VRCUrl[0];
    view.sourceFilter.text=""; view.FilterSources();
    Check(view.sourceStatus.text=="No saved links in this room yet." && !view.sourceStatus.text.Contains("above"),
        "guest empty-list copy never tells guests to paste a link above");
    AsHost(); view.RefreshAuthority();
    Check(view.hostOnlyControls.All(o=>o.activeSelf),"host-only controls restored for host");
    Check(!view.guestBanner.activeSelf,"guestBanner hidden for host");
    view.FilterSources();
    Check(view.sourceStatus.text.Contains("Paste a link above"),"host empty-list copy prompts to paste a link");
    // Throttled Update() checks authority at most once per 0.5s.
    var updateView=typeof(AfterglowView).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance);
    Tick(0.6f); updateView.Invoke(view,null);
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777};
    Tick(0.1f); updateView.Invoke(view,null);
    Check(!view.guestBanner.activeSelf,"authority change inside 0.5s window is not polled every frame");
    Tick(0.6f); updateView.Invoke(view,null);
    Check(view.guestBanner.activeSelf,"authority change is picked up after the 0.5s throttle window");
    AsHost(); view.RefreshAuthority();
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777};
    view.StopRoom();
    Check(view.directStatus.text.Contains("already idle"),"StopRoom on an idle room is refused");
    view.Retry();
    Check(view.directStatus.text.Contains("Nothing is playing"),"Retry refused while idle");
    Check(session.revision==revisionBefore&&player.Plays==0,"no control writes for a non-host");
    // Browsing stays local for the same viewer.
    view.ToggleSources(); view.FilterSources(); view.ChooseSecond(); view.SourcesNext();
    view.SourcesBack(); view.ResetSources();
    Check(session.revision==revisionBefore&&player.Plays==0,"browsing stays local");

    // A viewer in a room that is already playing must still be refused.
    Build();
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777};
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    view.StopRoom();
    Check(view.directStatus.text.Contains("Only the room host"),"StopRoom refused while live");
    Check(session.mode==AfterglowRoomSession.Live,"the room is untouched");

    // ---- a host pressing Stop on an idle room is told the truth
    Build();
    view.StopRoom();
    Check(view.directStatus.text.Contains("already idle"),"idle stop is reported, not claimed");
    Check(session.revision==0,"an idle stop spends no revision");

    // ---- view feedback placement: refusals stay beside the input; accepted
    // or ownership-claiming requests close the panel so picture and the
    // always-visible status bar are unobstructed
    Build();
    view.catalogPanel.SetActive(false); view.ToggleSources();
    Check(view.catalogPanel.activeSelf && view.directStatus.text=="","opening panel clears stale feedback");
    view.Play();
    Check(view.catalogPanel.activeSelf && view.directStatus.text.Contains("Enter a video or cast link first"),"empty field refusal stays in panel");
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/movie.mp4"));
    view.Play();
    Check(!view.catalogPanel.activeSelf && session.mode==AfterglowRoomSession.Vod && session.status.text.Length>0,
        "accepted direct link closes panel and leaves status to session");

    Build();
    view.catalogPanel.SetActive(true);
    view.mediaInput.SetUrl(new VRCUrl("https://view.example/hls/abc123/index.m3u8"));
    view.Play();
    Check(!view.catalogPanel.activeSelf && session.mode==AfterglowRoomSession.Live && session.status.text.Length>0,
        "smart Play routes castHosts link to Live and closes panel");
    // Smart Play auto-routing: castHosts (case and :443 normalized) -> Live, other HTTPS -> Vod.
    Check(session.KindForLink(new VRCUrl("https://VIEW.example:443/hls/x/index.m3u8"))==AfterglowRoomSession.Live,
        "KindForLink matches cast host case-insensitively and strips :443");
    Check(session.KindForLink(new VRCUrl("https://other.example/movie.mp4"))==AfterglowRoomSession.Vod,
        "KindForLink routes non-cast host to VOD");
    Check(session.KindForLink(new VRCUrl("http://view.example/hls/x/index.m3u8"))==AfterglowRoomSession.Vod,
        "KindForLink does not treat plain http as a Live cast");
    Build();
    view.catalogPanel.SetActive(true);
    view.mediaInput.SetUrl(new VRCUrl("http://view.example/hls/abc/index.m3u8"));
    view.Play();
    Check(view.catalogPanel.activeSelf && session.mode==AfterglowRoomSession.Idle && view.directStatus.text.Contains("HTTPS"),
        "smart Play never bypasses HTTPS validation");

    // Hand summon label naming is clear and stateful.
    Build();
    view.ToggleHands();
    Check(view.gestureLabel.text=="Summon on" || view.gestureLabel.text=="Hand summon",
        "gesture toggle updates label");

    Build();
    view.catalogPanel.SetActive(true);
    view.mediaInput.SetUrl(new VRCUrl("https://view.example/hls/abc123/index.m3u8"));
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777}; Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    view.Play();
    Check(view.catalogPanel.activeSelf && view.directStatus.text.Contains("Only the room host"),"refused link keeps panel open");

    Build();
    view.catalogPanel.SetActive(true);
    Networking.OwnerPlayerId=-1;
    view.mediaInput.SetUrl(new VRCUrl("https://example.org/claim.mp4"));
    view.Play();
    Check(!view.catalogPanel.activeSelf && session.status.text.Contains("Claiming"),
        "queued ownership claim closes panel and reports on status bar");

    Build();
    view.catalogPanel.SetActive(true);
    view.sourceNames=new[]{"One"}; view.sourceUrls=new[]{new VRCUrl("https://example.org/one.mp4")};
    view.FilterSources();
    Networking.OwnerPlayerId=-1;
    view.ChooseFirst();
    Check(!view.catalogPanel.activeSelf && session.status.text.Contains("Claiming"),
        "saved-list one-tap claim reports on status bar too");

    // ---- deserialization: stale and self revisions are ignored
    Build();
    session.revision=5; session.mode=AfterglowRoomSession.Vod;
    session.hostPlayerId=2; session.viewUrl=new VRCUrl("https://example.org/c.mp4");
    // The object is owned by player 1, so a snapshot claiming host 2 is not
    // accepted: the claimed host must own the room state.
    session.OnDeserialization();
    Tick(6); UpdateSession(session);
    Check(player.Plays==0,"owner mismatch ignored");
    // Now the claimed host really owns it.
    Networking.OwnerPlayerId=2;
    session.OnDeserialization();
    Tick(6); UpdateSession(session);
    Check(player.Plays==1&&player.LastUrl=="https://example.org/c.mp4","remote revision applied");
    session.revision=4; session.OnDeserialization();
    Tick(6); UpdateSession(session);
    Check(player.Plays==1,"stale revision ignored");
    session.revision=5; session.OnDeserialization();
    Check(player.Plays==1,"same revision not reapplied");

    // ---- an idle snapshot from the host clears local playback
    session.revision=6; session.mode=AfterglowRoomSession.Idle;
    session.hostPlayerId=-1; session.viewUrl=VRCUrl.Empty;
    session.OnDeserialization();
    Check(player.Stops==1,"idle snapshot stops playback");
    // Idle with a host still recorded is not a state any writer produces. It
    // is malformed and must not be treated as a stop.
    Build();
    session.revision=2; session.mode=AfterglowRoomSession.Idle;
    session.hostPlayerId=1; session.viewUrl=VRCUrl.Empty;
    session.OnDeserialization();
    Check(session.status.text.Contains("unsupported mode"),"idle with a host is rejected");

    // ---- malformed active states are ignored, not applied
    Build();
    session.revision=3; session.mode=AfterglowRoomSession.Vod;
    session.hostPlayerId=2; session.viewUrl=new VRCUrl("https://example.org/a.mp4");
    session.OnDeserialization();
    Check(session.status.text.Contains("rejected"),"owner mismatch reported");

    session.revision=4; session.mode=7; session.hostPlayerId=1;
    session.OnDeserialization();
    Check(session.status.text.Contains("unsupported mode"),"unsupported mode reported");

    session.revision=5; session.mode=AfterglowRoomSession.Vod; session.hostPlayerId=-1;
    session.OnDeserialization();
    Check(session.status.text.Contains("no host"),"missing host reported");

    session.revision=6; Networking.OwnerPlayerId=-1; session.hostPlayerId=1;
    session.OnDeserialization();
    Check(session.status.text.Contains("no owner"),"unowned state reported");
    Tick(60); UpdateSession(session);
    Check(player.Plays==0,"malformed states never load");

    // ---- a snapshot that arrives before the local player is ready is kept
    Build();
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    Networking.LocalPlayerValid=false;
    session.revision=2; session.mode=AfterglowRoomSession.Vod;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://example.org/ready.mp4");
    session.OnDeserialization();
    Check(player.Plays==0&&session.revision==2,"retained while not ready");
    Networking.LocalPlayerValid=true;
    Tick(6); UpdateSession(session);
    Check(player.Plays==1&&player.LastUrl=="https://example.org/ready.mp4","applied once ready");

    // ---- the real stop snapshot reaches every viewer
    // Two objects. The host runs the real Submit and the real StopRoom. The
    // viewer receives every synced field verbatim, in the order a real client
    // would: revision 1 first, then the stop.
    Build();
    Check(session.Submit(AfterglowRoomSession.Live,new VRCUrl("https://view.example/x/index.m3u8"))=="","host submits cast");
    Tick(6); UpdateSession(session);
    Check(player.Plays==1&&player.IsPlaying,"host is playing");

    var viewerPlayer=new BaseVRCVideoPlayer();
    var viewer=AsViewer(2,1,viewerPlayer);
    Copy(session,viewer);
    viewer.OnDeserialization();
    Tick(6); UpdateSession(viewer);
    Check(viewerPlayer.Plays==1&&viewerPlayer.IsPlaying,"viewer joined the cast");

    AsHost();
    session.StopRoom();
    Check(session.mode==AfterglowRoomSession.Idle&&session.hostPlayerId==-1,"host cleared");
    Check(session.revision==2,"stop spent one revision");

    // The viewer receives exactly what the host wrote. hostPlayerId is -1,
    // which the old gate returned on before it could stop anything.
    AsViewer(2,1,viewerPlayer);
    Copy(session,viewer);
    viewerPlayer.Stops=0;
    viewer.OnDeserialization();
    Check(viewerPlayer.Stops==1,"viewer stopped once");
    Check(!viewerPlayer.IsPlaying,"viewer is not playing");
    Check(viewer.mode==AfterglowRoomSession.Idle&&viewer.hostPlayerId==-1,"viewer cleared its state");
    viewer.OnDeserialization();
    Check(viewerPlayer.Stops==1,"duplicate stop is harmless");
    // A late start callback must not resume it, and neither may time.
    viewer.OnVideoStartLocal();
    viewer.OnVideoReadyLocal();
    Tick(60); UpdateSession(viewer);
    Check(viewerPlayer.Plays==1&&!viewerPlayer.IsPlaying,"no playback after 60 s");
    Check(viewerPlayer.Stops==1,"still stopped after 60 s");

    // ---- a stop that arrives while a load is still queued
    Build();
    Check(session.Submit(AfterglowRoomSession.Live,new VRCUrl("https://view.example/x/index.m3u8"))=="","cast accepted");
    session.StopRoom();
    Tick(60); UpdateSession(session);
    Check(player.Plays==0&&player.Stops==0,"a queued load is cancelled, not issued");

    // ---- a stop during loading, then a stale start
    Build();
    Check(session.Submit(AfterglowRoomSession.Vod,new VRCUrl("https://example.org/a.mp4"))=="","vod accepted");
    Tick(6); UpdateSession(session);
    Check(player.Plays==1,"loading");
    session.StopRoom();
    Check(player.Stops==1,"stopped during loading");
    session.OnVideoStartLocal();
    Check(!player.IsPlaying,"a stale start after stop does not resume");

    // ---- host departure invalidates, and only the owner publishes it
    Build();
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    session.OnPlayerLeft(new VRCPlayerApi{playerId=3});
    Check(session.mode==AfterglowRoomSession.Live,"unrelated departure ignored");
    session.OnPlayerLeft(new VRCPlayerApi{playerId=1});
    Check(session.mode==AfterglowRoomSession.Idle&&session.hostPlayerId==-1,"host departure clears");

    // A viewer does not publish a cleared state; it stops and waits.
    Build();
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    int hostRevision=session.revision;
    session.OnPlayerLeft(new VRCPlayerApi{playerId=1});
    Check(session.mode==AfterglowRoomSession.Live,"a viewer does not rewrite the room state");
    Check(session.revision==hostRevision,"a viewer does not spend a revision");

    // Ownership transfer: a client that was the host and is no longer
    // permitted clears. A client that is not the host ignores it.
    Build();
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777};
    session.OnOwnershipTransferred(new VRCPlayerApi{playerId=2});
    Check(session.mode==AfterglowRoomSession.Idle&&session.hostPlayerId==-1,"withdrawn host clears");
    Build();
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    session.OnOwnershipTransferred(new VRCPlayerApi{playerId=2});
    Check(session.mode==AfterglowRoomSession.Live,"a viewer ignores ownership transfer");

    // Ownership moves AFTER the host departs: the client that now owns the
    // room state publishes the clear, because the claim is stale.
    Build();
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    session.OnPlayerLeft(new VRCPlayerApi{playerId=1});
    Check(session.mode==AfterglowRoomSession.Live,"the viewer waits for the owner");
    Networking.OwnerPlayerId=2;
    session.OnOwnershipTransferred(new VRCPlayerApi{playerId=2});
    Check(session.mode==AfterglowRoomSession.Idle&&session.hostPlayerId==-1,"the new owner clears");

    // Ownership moves to the host while it is still permitted: the claim is
    // not stale, and a viewer takes no part.
    Build();
    Networking.OwnerPlayerId=1; Networking.LocalPlayerId=2;
    session.revision=1; session.mode=AfterglowRoomSession.Live;
    session.hostPlayerId=1; session.viewUrl=new VRCUrl("https://view.example/y/index.m3u8");
    session.OnDeserialization();
    session.OnOwnershipTransferred(new VRCPlayerApi{playerId=1});
    Check(session.mode==AfterglowRoomSession.Live,"a transfer back to the host changes nothing");

    // ---- a stop after a transient error cancels the queued retry
    Build();
    Submit("https://example.org/a.mp4");
    Tick(6); UpdateSession(session);
    Check(player.Plays==1,"loaded before the error");
    session.OnVideoErrorLocal(VideoError.PlayerError);
    session.StopRoom();
    Tick(60); UpdateSession(session);
    Check(player.Plays==1,"the queued retry never loads after a stop");
    Check(!player.IsPlaying,"stopped after the error");
    Check(session.mode==AfterglowRoomSession.Idle,"idle after the error stop");

    // ---- retry is a local action and never advances the revision
    Build();
    Submit("https://example.org/a.mp4");
    int before=session.revision;
    Tick(6); UpdateSession(session);
    int plays=player.Plays;
    session.Retry();
    Check(session.revision==before,"retry does not bump revision");
    Tick(6); UpdateSession(session);
    Check(player.Plays==plays,"retry inside the throttle is refused");
    Tick(6);
    session.Retry();
    Tick(1); UpdateSession(session);
    Check(player.Plays==plays+1,"retry reloads after the throttle");

    // ---- a refused retry says why, instead of claiming one happened
    string throttled = session.Retry();
    Check(throttled.Contains("Wait") && throttled.Contains("s before retrying"),
          "a retry inside the throttle reports the wait");
    Build();
    Check(session.Retry()=="Nothing is playing.", "an idle retry says so");

    // ---- error handling: denied does not retry, transient backs off
    Build();
    Submit("https://example.org/a.mp4");
    Tick(6); UpdateSession(session);
    session.OnVideoErrorLocal(VideoError.AccessDenied);
    Tick(30); UpdateSession(session);
    Check(player.Plays==1,"denied does not retry");
    session.OnVideoErrorLocal(VideoError.PlayerError);
    Tick(5); UpdateSession(session);
    Check(player.Plays==1,"transient waits");
    Tick(2); UpdateSession(session);
    Check(player.Plays==2,"transient retries after the delay");
    session.OnVideoErrorLocal(VideoError.PlayerError);
    Tick(13); UpdateSession(session);
    Check(player.Plays==3,"second transient retry");
    session.OnVideoErrorLocal(VideoError.PlayerError);
    Tick(25); UpdateSession(session);
    Check(player.Plays==4,"third transient retry");
    session.OnVideoErrorLocal(VideoError.PlayerError);
    Check(session.status.text.Contains("Use Retry"),"gives up after the budget");
    Tick(30); UpdateSession(session);
    Check(player.Plays==4,"no fourth attempt");

    // ---- a rate limit never loads sooner than the minimum gap across starts
    Build();
    Submit("https://example.org/a.mp4");
    Tick(6); UpdateSession(session);
    Check(player.Plays==1,"loaded");
    session.OnVideoErrorLocal(VideoError.RateLimited);
    Tick(4); UpdateSession(session);
    Check(player.Plays==1,"rate limit waits past the backoff");
    Tick(2); UpdateSession(session);
    Check(player.Plays==2,"rate limit respects the 5.25 s minimum");

    // ---- the attempt budget is cleared only after stable playback
    Build();
    Submit("https://example.org/a.mp4");
    Tick(6); UpdateSession(session);
    session.OnVideoStartLocal();
    Tick(4); UpdateSession(session);            // stable for longer than 3 s
    session.OnVideoErrorLocal(VideoError.PlayerError);
    Tick(5); UpdateSession(session);
    Check(player.Plays==1,"budget was reset, so the first backoff applies");
    Tick(2); UpdateSession(session);
    Check(player.Plays==2,"retry after a reset budget");

    // ---- a late joiner seeks to the host's position, never to zero
    Build();
    Networking.ServerTime=5000.0;
    Check(Submit("https://example.org/v.mp4")=="","vod submit");
    Tick(6); UpdateSession(session);
    player.Position=12.5f;
    session.OnVideoStartLocal();
    Check(Math.Abs(session.vodTime-12.5)<0.001,"position recorded at a real start");
    Check(Math.Abs(session.vodServerTime-5000.0)<0.001,"server reference recorded");

    var latePlayer=new BaseVRCVideoPlayer();
    var late=AsViewer(2,1,latePlayer);
    Copy(session,late);
    Networking.ServerTime=5030.0;               // 30 s after the host started
    late.OnDeserialization();
    Tick(6); UpdateSession(late);
    Check(latePlayer.Plays==1,"late joiner loads");
    latePlayer.Duration=0f;
    late.OnVideoReadyLocal();
    Check(Math.Abs(latePlayer.LastTime-42.5)<0.01,"position derived from the server clock");
    latePlayer.Seeks=0;
    latePlayer.Duration=20f;
    late.revision=0; late.OnDeserialization();  // same revision, no reload
    Check(latePlayer.Plays==1,"a position-only change does not reload");

    // ---- VOD transport: pause, resume and seek are host-only, in place and synced
    Build();
    Networking.ServerTime=7000.0;
    Check(session.SeekVod(5f).Contains("Only a video"),"seek refused when idle");
    Check(Submit("https://example.org/t.mp4")=="","transport vod submit");
    Tick(6); UpdateSession(session);
    player.Duration=100f; player.Position=20f;
    session.OnVideoStartLocal();
    int tRev=session.revision, tPlays=player.Plays;
    Networking.ServerTime=7010.0; player.Position=30f;
    Check(session.SetPausedVod(true)=="","host pauses");
    Check(session.status.text=="Video paused.","pause updates Room status");
    Check(session.vodPaused&&session.revision==tRev&&session.vodSeq==1,"pause keeps revision, bumps vodSeq");
    Check(Math.Abs(session.vodTime-30.0)<0.001&&Math.Abs(session.vodServerTime-7010.0)<0.001,"pause records the position pair");
    Check(player.Pauses==1&&player.Plays==tPlays,"host player paused in place");
    Check(session.SetPausedVod(true)=="" && session.vodSeq==1,"repeat pause is a no-op");
    Check(session.SeekVod(500f)=="" && Math.Abs(session.vodTime-100.0)<0.001,"seek clamps to duration");
    Check(session.SeekVod(-4f)=="" && session.vodTime==0.0,"seek clamps to zero");
    Check(session.SeekVod(45f)=="" && session.vodSeq==4 && Math.Abs(player.LastTime-45f)<0.01,"seek moves the host player");
    // Late joiner entering a paused VOD sees "Video paused." on start.
    var pausedJoinPlayer=new BaseVRCVideoPlayer{Duration=100f,IsPlaying=true,IsReady=true};
    var pausedJoiner=AsViewer(3,1,pausedJoinPlayer);
    Copy(session,pausedJoiner);
    pausedJoiner.OnVideoStartLocal();
    Check(pausedJoiner.status.text=="Video paused."&&pausedJoinPlayer.Pauses==1,"paused late joiner shows paused status");
    AsHost();
    // Debounced seek slider: rapid drags do not spam vodSeq or RequestSerialization until 0.35s elapses.
    view.seekSlider=new Slider(); view.timeLabel=new TextMeshProUGUI();
    int seqBeforeDrag=session.vodSeq, serBeforeDrag=session.Serializations;
    view.seekSlider.value=0.25f; view.OnSeekSlider();
    Tick(0.10f);
    typeof(AfterglowView).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(view,null);
    view.seekSlider.value=0.60f; view.OnSeekSlider();
    Check(session.vodSeq==seqBeforeDrag&&session.Serializations==serBeforeDrag,"seek drag debounces without spamming sync");
    Check(view.timeLabel.text=="01:00 / 01:40","seek drag previews target timecode");
    Tick(0.40f);
    typeof(AfterglowView).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(view,null);
    Check(session.vodSeq==seqBeforeDrag+1&&Math.Abs(session.vodTime-60.0)<0.1,"seek commits once after debounce");
    // PlaceAfterDelay reports countdown feedback, reveals recallStation on PlaceNow,
    // and ReturnHome hides recallStation + restores room status when cancelling a countdown.
    view.stage=new Transform();
    view.recallStation=new GameObject();
    view.recallStation.SetActive(false);
    string statusBeforePlace=session.status.text;
    view.PlaceAfterDelay();
    Check(session.status.text.Contains("Look where you want"),"PlaceAfterDelay reports countdown");
    view.ReturnHome();
    Check(session.status.text==statusBeforePlace,"ReturnHome restores room status when cancelling countdown");
    Check(!view.recallStation.activeSelf,"recallStation stays hidden at home");
    view.PlaceAfterDelay();
    Tick(1.7f);
    typeof(AfterglowView).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(view,null);
    Check(session.status.text==statusBeforePlace,"PlaceNow restores room status");
    Check(view.recallStation.activeSelf,"PlaceNow reveals recallStation when screen moves away");
    view.ReturnHome();
    Check(!view.recallStation.activeSelf,"ReturnHome hides recallStation again");
    // Guest RefreshAuthority hides all hostOnlyControls (including card Go badges).
    view.hostOnlyControls=Enumerable.Range(0,7).Select(i=>new GameObject()).ToArray();
    Networking.InstanceOwner=new VRCPlayerApi{playerId=777}; Networking.IsMaster=false;
    view.RefreshAuthority();
    Check(view.guestBanner.activeSelf && view.hostOnlyControls.All(g=>!g.activeSelf),"guest hides host controls and card Go badges");
    AsHost();
    view.RefreshAuthority();
    Check(!view.guestBanner.activeSelf && view.hostOnlyControls.All(g=>g.activeSelf),"host restores host controls and card Go badges");
    var tvPlayer=new BaseVRCVideoPlayer{Duration=100f,IsPlaying=true,IsReady=true};
    var tViewer=AsViewer(2,1,tvPlayer);
    Copy(session,tViewer);
    tViewer.revision=session.revision; tViewer.OnDeserialization(); Tick(6); UpdateSession(tViewer);
    int tvPlays=tvPlayer.Plays;
    Networking.ServerTime=7100.0;
    tViewer.vodSeq=session.vodSeq+1; tViewer.vodPaused=true; tViewer.vodTime=60.0; tViewer.vodServerTime=7100.0;
    tViewer.OnDeserialization();
    Check(tvPlayer.Plays==tvPlays,"a transport change never reloads");
    Check(tvPlayer.Pauses==1&&Math.Abs(tvPlayer.LastTime-60f)<0.01,"guest follows pause and position");
    tViewer.OnDeserialization();
    Check(tvPlayer.Pauses==1,"transport applied once per vodSeq");
    tViewer.vodSeq++; tViewer.vodPaused=false; tViewer.vodTime=60.0; tViewer.vodServerTime=7100.0; Networking.ServerTime=7110.0;
    tViewer.OnDeserialization();
    Check(tvPlayer.Resumes==1&&Math.Abs(tvPlayer.LastTime-70f)<0.01,"guest resumes at the derived position");
    Check(tViewer.SetPausedVod(true).Contains("Only the room host"),"guest cannot pause");
    Check(tViewer.SeekVod(5f).Contains("Only the room host"),"guest cannot seek");
    AsHost(); session.StopRoom();
    Check(!session.vodPaused,"stop clears the pause flag");
    Check(session.SetPausedVod(true)!="","no transport on an idle room");

    Build();
    var liveFeedback=new AfterglowPlayback{    status=new TextMeshProUGUI(),session=session};
    session.feedback=liveFeedback;
    session.Submit(AfterglowRoomSession.Live,new VRCUrl("https://view.example/x/index.m3u8"));
    Tick(6); UpdateSession(session);
    liveFeedback.OnVideoStart();
    liveFeedback.OnVideoEnd();
    liveFeedback.OnVideoEnd();
    Tick(2); UpdateSession(session);
    Check(player.Plays==1,"live EOF respects cooldown");
    Tick(5); UpdateSession(session);
    Check(player.Plays==2,"live EOF reconnects once");
    liveFeedback.OnVideoEnd();
    session.StopRoom();
    Tick(60); UpdateSession(session);
    Check(player.Plays==2,"stop retires pending live EOF retry");

    // ---- the listener gets a fresh attempt per load, including retries
    Build();
    var feedback=new AfterglowPlayback{    status=new TextMeshProUGUI(),session=session};
    session.feedback=feedback;
    Submit("https://example.org/a.mp4");
    Tick(6); UpdateSession(session);
    Check(feedback.status.text.Contains("Waiting"),"first attempt announced");
    feedback.OnVideoError(VideoError.PlayerError);
    Check(feedback.status.text.Contains("Player error"),"first error reported");
    Tick(7); UpdateSession(session);
    Check(player.Plays==2,"retry loaded");
    Check(feedback.status.text.Contains("Waiting"),"retry announced a new attempt");
    feedback.OnVideoError(VideoError.RateLimited);
    Check(feedback.status.text.ToLower().Contains("rate limit"),"second error is not swallowed");
    Tick(7); UpdateSession(session);
    Check(player.Plays==3,"third attempt loaded");
    feedback.OnVideoStart();
    Check(feedback.status.text.Contains("started"),"success after two failures");
    Check(session.status.text.Contains("playing"),"session told about the start");

    // ---- shared Room status label: playback writes diagnostics and never wipes newer messages
    Build();
    session.status=new TextMeshProUGUI();
    var sharedFb=new AfterglowPlayback{status=session.status,session=session};
    session.feedback=sharedFb;
    sharedFb.ExpectPlayback();
    Check(session.status.text.Contains("Waiting"),"playback diagnostic writes to shared session.status");
    sharedFb.OnVideoEnd();
    var endedText=session.status.text;
    Check(endedText.Length>0,"playback end diagnostic shown on shared status");
    session.status.text="Newer room message.";
    Tick(13f);
    typeof(AfterglowPlayback).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(sharedFb,null);
    Check(session.status.text=="Newer room message.","clearAt timer never wipes a newer room status message");
    sharedFb.OnRoomStopped();
    Check(session.status.text=="Newer room message.","OnRoomStopped never wipes a newer room status message");
    var sharedFb2=new AfterglowPlayback{status=session.status,session=null};
    sharedFb2.OnVideoEnd();
    Check(session.status.text.Length>0,"second diagnostic shown");
    Tick(13f);
    typeof(AfterglowPlayback).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(sharedFb2,null);
    Check(session.status.text=="","unchanged playback diagnostic still clears on its timer");
    Build();
    session.RestoreRoomStatus();
    Check(session.status.text=="Room is idle.","session baseline Room status restored");
    var fbRoom=new AfterglowPlayback{status=session.status,session=session};
    fbRoom.OnVideoEnd();
    Check(session.status.text!="Room is idle.","playback diagnostic temporarily overlays baseline Room status");
    Tick(13f);
    typeof(AfterglowPlayback).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(fbRoom,null);
    Check(session.status.text=="Room is idle.","clearAt restores baseline Room status instead of leaving shared bar blank");

    // ---- one deadline, one report per terminal event
    Build();
    var solo=new AfterglowPlayback{    status=new TextMeshProUGUI(),session=session};
    solo.ExpectPlayback();
    Check(solo.status.text.Contains("Waiting"),"expect playback");
    solo.OnVideoReady();
    Check(solo.status.text.Contains("ready"),"ready event");
    session.mode=AfterglowRoomSession.Live;      // a start while idle is rejected
    solo.OnVideoStart();
    Check(solo.status.text.Contains("started"),"start event");
    Check(session.status.text.Contains("playing"),"session told about the start");
    solo.OnVideoError(VideoError.PlayerError);
    string first=solo.status.text;
    solo.OnVideoError(VideoError.PlayerError);
    Check(solo.status.text==first,"error reported once");
    solo.OnVideoEnd();
    string ended=solo.status.text;
    solo.OnVideoEnd();
    Check(solo.status.text==ended,"end reported once");
    solo.ExpectPlayback();
    Tick(31);
    typeof(AfterglowPlayback).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance)
        .Invoke(solo,null);
    Check(solo.status.text.Contains("No start event"),"deadline fires once");
    // A stop clears the listener's deadline and its one-report flags.
    solo.OnVideoError(VideoError.PlayerError);
    solo.OnRoomStopped();
    Check(solo.status.text=="","stop clears the status");
    solo.OnVideoError(VideoError.PlayerError);
    Check(solo.status.text.Contains("Player error"),"the next attempt reports again");

    Console.WriteLine("PASS "+checks+" C# assertions | authority, validation, coalescing, stale revisions, stop snapshot, retry, timing, feedback | offline");
    return 0;
 }
}