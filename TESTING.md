# Afterglow 0.6  ·  What we can test before a world exists

## Existing-world test first

Open **Afterglow-Lab.html** and choose **Existing-world test**. This is a local checklist for use alongside VRChat. Only the links you open in a browser and the URLs you submit in VRChat contact external services. The page cannot inspect your client. Allow six seconds between submissions. Skip URLs you do not trust.

1. Join [Thad Tiny Library (AI Inside)](https://vrchat.com/home/world/wrld_760b95b6-7dcd-4939-9b0a-7837ab24c2f6) in a solo Invite instance. A [walkthrough at 12:38](https://www.youtube.com/watch?v=F-1ITkMfTAU&t=758s) shows **Load URL**. A [community discussion](https://www.reddit.com/r/VRchat/comments/1smcf6g/question_on_types_of_worlds/) describes a raw text reader. Neither establishes arbitrary JSON support, a direct client connection or compatibility today. This is a candidate you can try yourself. No one else needs to visit it.
2. If the tablet offers a text preview, use it. No narration is needed. If it requires a book host, account or AI processing, record **No compatible reader** and stop. Assume inputs may be synchronized or sent to a service. Use the public examples only.
3. Copy the plain text URL into the reader, then the sample JSON URL. Only mark success when the expected words or fields appear. Both control URLs returned the expected content over ordinary HTTPS during development. URL loading in VRChat is a separate test.
4. If both work, use the lab's fixed Big Buck Bunny search address in the same reader. It uses Afterglow's proposed search route. Avoid opening that address in a browser. The desktop request returned an HTML response with script content. Record the result without following redirects or entering credentials. Stop on denial. Never use a video input for JSON.
5. Independently, try the provided Sintel trailer in the [VizVid Demo World](https://vrchat.com/home/world/wrld_7239d09c-7b25-43a5-8ccd-502d986b016a) in a solo Invite instance. [VizVid's publisher](https://booth.pm/en/items/5056077) lists this demo. Use its video input. A successful clip checks that player and media host only.
6. **Save report** downloads the selected outcomes locally. The report omits URLs, credentials, full replies and personal identifiers. Selections clear on reload. For provider JSON you have permission to use, replay a redacted sample in the **Offline lab**.

A result list shows that this reader can return that search in this instance. It cannot identify whether the request went directly to VRMovie, prove access from another world, or verify selection and playback. A text-only or book-only reader failure tells us nothing about VRMovie. The final test still runs in Afterglow.

## New reliability checks

- A separate UdonSharp listener observes [video events](https://creators.vrchat.com/worlds/udon/graph/event-nodes/) on the local SDK player. Submission, ready and start are distinct. If a start event does not arrive in 30 seconds the status says so. Invalid media, access denied, rate limiting, player failures and unknown errors have separate messages. These are per-player events. They carry no source identity, so a competing submission can change what starts. Verify the title, picture and audio on both clients.
- A provider 429 pauses provider lookups locally for one minute, an Afterglow design choice. A trusted control can still run. The player never retries automatically on Afterglow's behalf. Udon has separate [string](https://creators.vrchat.com/worlds/udon/string-loading/) and [video](https://creators.vrchat.com/worlds/udon/video-players/) restrictions.
- A timed-out request no longer blocks every subsequent search. The panel sets aside up to two overdue addresses and ignores late replies. An identical outstanding address stays unavailable because the callback identifies requests by URL. Use another title or Sources. If three calls never return, use Sources or rejoin.
- The two previous Google-hosted MP4 samples returned 403 from the development environment. Their replacements, the [Sintel trailer](https://media.w3.org/2010/05/sintel/trailer.mp4) and [Flower](https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4), both downloaded and decoded locally as H.264/AAC. Files are linked, not bundled. Availability can change. Use step 10 on an older cinema to update only unchanged starter entries.

## Offline simulation

Open **Afterglow-Lab.html** in a desktop browser. The simulation runs locally with no background requests. Nothing to install or host. The companion for actual personal viewing remains **Afterglow.html**.

1. Select any result, or use **Next** nine times and choose result 50. The names are generated locally from the search term.
2. Press **Check title** and then **Simulate Play for room**. Expect one simulated send and a local color-bar clip. No video URL is opened. The lab advances a simulated clock between lookups.
3. In **Provider reply**, try a search refusal, a selection refusal, a web page and an ID without a title. None should send a new video. **Expire** advances the clock past the confirmation window.
4. To test a response you already have permission to use, choose **Paste saved responses**. Replace the examples with redacted JSON and choose **Replay responses**. Use the matching row. The lab never follows URLs or renders reply text as HTML. Do not paste credentials or personal data.
5. To exercise the real personal player, open **Afterglow.html** on the PC and press **Screen test**. The player can also open supported sites in a browser. SteamVR supplies the floating window.

## What the evidence says

| Question | Evidence and limits |
| --- | --- |
| Does VRMovie allow Afterglow? | Unknown. A single ordinary desktop search for Big Buck Bunny returned HTTP 403 with HTML. That result cannot distinguish service policy, network filtering, client requirements or a changed route. No redirect was executed. |
| Is there an official simulator for this request? | I found no public provider sandbox or standalone client for it. The [provider page](https://web.vr-m.net/) describes account linking. [ClientSim](https://creators.vrchat.com/worlds/clientsim/) runs in Unity and has limitations. A desktop request cannot certify behavior inside a VRChat instance. |
| Is the response format confirmed? | The proposed format comes from a [community project](https://github.com/ItsAlphaNeon/OpenVRMInterface/tree/4f0e84edc068280ba49b3b0ba22cad721b47be4b). Its server is not used. Returning only an ID, a different title, or an unsupported ID stops playback. The 50-result ceiling is local. |
| Are the SDK bindings plausible? | Verified the SDK 3.10.7 Worlds and Base downloads against the [official index](https://vrchat.github.io/packages/index.json). Checked both prefab paths, the AVPro input's OnURLChanged event, UdonSharp callbacks and the program asset field. Compiled both runtime scripts with Roslyn against the SDK's VRCSDK3, VRCSDKBase and VRC.Udon.Common assemblies with stand-ins for Unity, UdonSharp and UdonBehaviour. No SDK binaries ship here. |
| What ran outside Unity? | 452 C# assertions with test doubles, plus Node regression tests. The downloaded official index passed offline control replay. The saved HTML body from the 403 was rejected as a web page. Headless Chromium 131 exercised the checklist gating, refusal handling, report download and reset, plus the offline lab including result 50, errors, expiry, narrow layout and local video. The player passed layout checks at six widths from 360 to 1440 pixels at both control sizes. The embedded video played. VTT loading, queue reordering, auto-advance, cinema mode, URL routing, source search and list edits passed in Chromium. Keyboard activation and removal now keep focus inside the queue; the error state names no missing control and swaps its icon; drag and drop, copy fallback, HTTPS and signed-link refusal, site departure and M3U round trip are covered. A separate networked run played the Sintel trailer MP4 (854x480, advancing clock) and loaded youtube.com in the same tab. No network requests occurred during the offline browser tests. |
| What remains? | Unity editor scripts, scene creation, UdonSharp compilation, live access, MediaUI integration, SteamVR placement and real multiplayer playback remain unverified. [AVPro needs the client](https://creators.vrchat.com/worlds/udon/video-players/). |

## Unity test project

A clean Worlds project can be created from the Unity 3D template with the SDK packages embedded in `Packages/` and the full `com.unity.modules.*` set in `manifest.json`. Import `World/Afterglow-World.unitypackage` (or the `World/Assets/Afterglow` tree with its `.meta` files), then run the editor steps. The editor tools detect batch mode and log instead of blocking on a dialog, so the following runs headlessly:

```bash
Unity -batchmode -quit -nographics -projectPath PROJECT -executeMethod AfterglowTestHarness.Run -logFile /tmp/afterglow.log
```

The harness (test-only, outside the release package) runs step 1, compiles UdonSharp, runs step 8, inspects the scene, runs steps 4 and 7, imports an M3U through the real parser, saves, reopens and re-checks. It writes `/tmp/afterglow-unity-report.txt` and exits non-zero on any failed check. See `UNITY-VERIFICATION.md`.

## Repeatable tests without a project

Keep **Tests** outside Unity. From this folder, with a .NET 8 SDK, Node 20 or
newer, and a Python environment with Playwright, run the following. Each check
is independent, and each one is offline.

```sh
python3 Tools/release.py                      # build the user artifact
python3 Tools/release_test.py <kit>/Afterglow-Kit.zip
node Tests/player.cjs                          # desktop player, mocked DOM
.home/bamn/Afterglow/.venv/bin/python Tests/browser.py   # desktop player, real browser
/home/bamn/Afterglow/.venv/bin/python -m unittest discover -s C/tests -t .   # companion
dotnet run --project Tests/Dotnet/Offline.csproj            # world runtime, doubles
python3 Tests/sdk-compile.py                                # world runtime + editor, real SDK
cmake -S Overlay -B build -G Ninja && cmake --build build --target ag_core_tests
```

What each one actually proves:

| Check | Proves | Does not prove |
| --- | --- | --- |
| `Tools/release_test.py` | The ZIP's exact paths and bytes match the approved manifest, the nested package's GUIDs and assets match, no third-party binding, no secret shape, no compiled-in default in companion code. | Anything about a scene, or any runtime behaviour. |
| `Tests/player.cjs` | The player's address validation, queue, M3U round trip, the media-form gate for world lists, paging, and that a provider-shaped address gets no special treatment. | Anything a browser would do. |
| `Tests/browser.py` | Layout at six widths, WebM playback, captions, queue, cinema mode, keyboard focus, error recovery, and that no request leaves the page unasked. | Real media, real accounts. |
| `C/tests/test_companion.py` | The session refuses navigation while live, a duplicate stop is harmless, an expired capability is refused, the program output gates before recovery, a route is allocated per cast, and the host window's pure guidance plus real Tk widgets (enabled/disabled contrast, filter/selection lockstep, busy lock, stop cleanup, non-overlapping button geometry) behave. | A real encoder or relay. Visual review still needs rendered captures. |
| `Tests/Dotnet/Offline.csproj` | Authority, URL validation, revision coalescing, stale snapshots, host departure, bounded retry, the status listener, and view feedback placement (refusals stay in the open panel; accepted or ownership-claiming requests close it and report on the room status bar). | Unity serialization, Udon execution limits, or the SDK's own player. |
| `Tests/sdk-compile.py` | The three runtime scripts and three editor scripts compile with 0 errors against Unity 2022.3.22f1 and VRChat SDK 3.10.7. | That UdonSharp emits valid Udon, or that the scene builds. |
| `ag_core_tests` | The portable overlay core: panel maths, coordinate mapping, media scope. | Anything about Windows, OpenVR, CEF or a headset. |

## Continuity across source changes (verified)

`C/encoders/continuous.py` removes the gap the per-source encoder leaves. Every
source is transcoded once to MPEG-TS with identical codec parameters, and a
single long-lived ffmpeg reads those segments and copies them to the publisher.
The publisher never restarts, so the ingest stays connected across
card -> title A -> card -> title B -> title C -> stop.

`Program._sync_transport` asks the encoder whether its pipe survives a source
change (`stable_pipe`) and does not restart the publisher when it does. That is
asked explicitly rather than inferred, because restarting would reintroduce the
gap the encoder exists to remove.

`python3 Tools/continuity_check.py` measures it rather than asserting it. One
ffmpeg reader is opened on the viewing URL and kept open for the whole
sequence; its per-second frame timestamps are collected and the largest gap
between them is reported.

```
26 frames, largest gap 1.00s, span 25.0s
```

One frame period at `fps=1`, across five transitions, with the link and the
session unchanged and the reader never reopened. Title A decodes red and loud,
title B blue and quiet, title C green — the audio marker follows the title.

A switch takes effect at the end of the current segment, which bounds the
transition latency by the segment length and never cuts a frame in half. That
is a deliberate trade: a broadcast does not cut a title mid-frame.

## The window

`C/ui/controller.py` holds the library and cast decisions; `C/ui/web.py` serves
the host console on `127.0.0.1` over stdlib HTTP with a per-session token, and
`C/ui/host.html` / `host.css` / `host.js` render it. The state and gating rules
live in `HostSession` (enforced on the server for every action), and the unit
suite drives both the Python session and a real Chromium DOM against it.

The console shows a library card (drag-and-drop and file upload, filter, Go
live), a browser card (Open, Preview, Share video) and one shared permission
switch with Pause, Resume, Copy link and Stop & revoke. What each one does is
enforced in the session, not in the button:

| Control | Effect |
| --- | --- |
| Select | chooses a title. Publishes nothing. |
| Go live | publishes the selected title, after the isolation check |
| Pause | gates the cast. The link stays where it is. |
| Resume | returns to the same title on the same link |
| Stop | stops the cast and revokes the route |

The library lists local video files from one directory and nothing else. A
symlink that leaves the directory is not listed, and a path outside it is
refused on selection.

### Isolation is a precondition, not a setting

`C/sources.py` captures from a dedicated X display and a dedicated Pulse sink,
and from nothing else. Before any capture it proves the display is up, the sink
is present, and only one window is visible on that display — a second window
would be capturable, so it is refused.

If isolation is lost while a cast is running, the wizard reports the waiting
screen and the cast is gated. The viewer sees the waiting card, which is silent,
rather than whatever is on the display. That is the behaviour the order asks
for, and it is tested.

A URL field, whole-desktop capture and a hardcoded test result are all refused
as substitutes for browsing. The browser module is policy-gated per request, per
redirect and per subresource, blocks service workers, and closes unrequested
popups instead of adopting them.

### What the window does not do yet

There is no pause/resume of the *source* — Pause gates the cast, it does not
hold a position in the file. There is no Windows lifecycle or IPC. The preview
pane is a single decoded frame, not a moving preview. The window has been
constructed and driven under Xvfb; it has not been run on a real desktop with a
real isolated display.

## Endurance

`python3 Tools/endurance_check.py --minutes 120` builds the kit, extracts it
into an empty directory, and imports the package **from there**. Nothing from
the development tree is imported and no internal test-only method is called: it
is the same `Application`, `Program`, encoder, probe and route the packaged
companion uses.

It drives card -> title A -> card -> title B -> card -> title C -> stop in a
loop for the whole run, against the loopback relay, with one reader open the
entire time. Every sample records the largest gap the reader has seen, the
resident memory of the companion and of every ffmpeg it spawned, whether the
reader is still alive, and the phase. Results are written incrementally, so an
interrupted run still reports what it established.

### The result, 120 minutes

```
minutes        120
cycles         511        card -> A -> card -> B -> card -> C -> stop, repeated
frames         7227       decoded by one reader that never reloaded
largest gap    1.0 s      exactly one frame period at fps=1: no dropouts
link fixed     yes        the viewing URL never changed
revoked        yes        the route held no session after stop
events         none       no reader loss, no recovery, no error
companion MB   26.4 -> 27.0    +0.6 MB over two hours
encoder MB     140.0 -> 140.0  flat
```

The companion grows 0.6 MB in two hours, which is not zero and is stated as it
is. Extrapolated it is about 12 MB a day; nothing in the run suggests a leak,
but two hours is two hours and this is the number, not a verdict.

The largest gap is exactly one frame period, because the reader samples at one
frame per second and consecutive frames land one second apart. A gap larger
than that would be a dropout; there was none.

### A secret leak this found

The first run printed the destination to the terminal:

```
rtmp://127.0.0.1:19350/<session>?user=host&pass=<credential>: Operation not permitted
```

ffmpeg prints the destination on failure, and the destination carries the
per-session publish credential in its query string. The publisher worker
inherited stderr, so that text reached the operator's terminal — the exact leak
the worker's private-descriptor design exists to prevent.

`C/publishers/ffmpeg_rtmp.py` now runs ffmpeg with stderr discarded. The exit
status is the signal; the destination is not a diagnostic. A regression test
captures the process's stderr and asserts the credential does not appear in it.

## Lifecycle and the control channel

`C/lifecycle.py` holds three things the window needs. One instance: an
exclusive lock on a file, so a second window cannot start a second cast, and a
stale lock file does not block the next start because the lock is on the open
file description rather than the name. A clean shutdown: SIGINT and SIGTERM run
the same teardown the Stop button runs, so an interrupted cast revokes its route
instead of leaving one behind. Session end: logind's PrepareForSleep and the
session's own logout both arrive as SIGTERM and land in the same handler.

`C/ipc.py` is the channel the overlay uses, because the overlay is a separate
process and cannot call into the companion. It needs status, start, stop, and
the state changes.

No TCP port is opened anywhere. Linux and macOS use a Unix domain socket in a
0700 directory, with a per-run token in a 0600 file as a second barrier. The
Windows path is a named pipe, and it is **not implemented on this build** — the
module raises `NotSupported` rather than pretending.

The protocol is newline-delimited JSON: token, acknowledgement, one request, one
response, then the connection closes. There is no session to keep alive.

The window marshals every control call onto the Tk thread with `after`, and a
window that does not answer within 30 seconds is a failure rather than a hang.

Verified under Xvfb with the overlay driving the window: status, select, go
live, pause, resume, stop, and an unknown command reported as an error. 89
Python tests pass, including the token refusal, the 0700/0600 permissions, a
handler that raises being reported rather than crashing the channel, and SIGTERM
running the teardown in a child process.

## The application controller

`C/application.py` is the one controller the UI, the CLI and the tests drive.
Nothing else starts a cast and nothing else decides what to do when the
transport dies.

`supervise()` watches the publisher, the decoder and the source. A dead
publisher, a decoder that stops producing frames or audio, or a source that
ends is handled there: gate, recover within a bounded budget, or stop. A host
is never left looking at a live badge over a dead stream.

## The network check (verified)

`python3 Tools/mediamtx_check.py` runs a real RTMP push and a real HLS read
against a self-hosted MediaMTX on 127.0.0.1. No public exposure, no router
change, no purchase.

Verification is by **marker**, not by frame difference. Two frames of one moving
title differ from each other, so a frame hash cannot tell title A from title B.
Each title carries a distinct colour and a distinct audio level, and the
receiver is checked against the marker belonging to the title that should be
playing.

It proves: a route is provisioned per cast and the relay reports it receiving;
the waiting card decodes independently; title A decodes as red and loud, title
B as blue and quiet, on ONE link; a late joiner decodes the current title; a
publish with the wrong credential is refused and a valid one still works
afterwards (valid, refused, valid); a read with the wrong credential is refused
and a valid one still works; a killed publisher is recovered by the controller
without assistance and the original viewer sees the cast resume; stop revokes
the route and the old link stops working; a grant past its lifetime is refused;
no path is left behind.

It does **not** prove VRChat's own playback, and it does not upload a world.

### The relay

`/home/bamn/afterglow-relay/` holds MediaMTX v1.23.0 (sha256
`cd82c51ba450f2a495a54e3a2780c63cfe06fc2686ef453171b71759f1c30bbc`) and
`mediamtx-loopback.yml`. Every listener binds to 127.0.0.1: RTMP 19350, HLS
18880, API 19997, auth callback 19998. MoQ, WebRTC, SRT and RTSP are disabled,
because their default listeners bind to all interfaces.

`hlsVariant` is `mpegts`, not the v1.23 default `lowLatency`: ffmpeg 4.4's HLS
demuxer does not handle LL-HLS parts reliably, so the probe failed
intermittently against a healthy relay.

`C/relays/mediamtx.py` is the adapter and the only authority for the
credentials: MediaMTX calls back to an HTTP endpoint on every publish and every
read, and the adapter answers from an in-memory registry. No credential is
written to MediaMTX's configuration file. A grant lives exactly as long as its
cast.

### One exposure, stated

RTMP carries its credentials in the URL, so the per-session publish credential
appears in the publisher worker's own ffmpeg argv. It is generated per cast, it
expires with the cast, and the relay is loopback-only. A provider that accepts a
credential out of band would not have this exposure.

### Defects the network check found

1. `Program.recover()` refused when the publisher was dead, because it checked
   `route.ready()` before `_sync_transport()` could restart it. A dead publisher
   is the usual reason to recover. It now checks that the viewing URL did not
   change.
2. `published()` matched `confName`, which is `all_others` for a dynamic path,
   so the relay never reported a cast as receiving. It now matches `name`.
3. `Program.go_live()` reported a live cast when the publisher died during the
   probe: buffered media satisfied the probe, and `published` was read after it.
   Publisher and session identity are now rechecked after probing.

## The real-pipeline check (verified)

`python3 Tools/local_cast_check.py` runs the shipped encoder, the shipped
publisher worker (real spawn, real credential descriptor, real authenticated
configuration descriptor, minimal environment) and the shipped probe against a
local file sink. No relay, no credential, no network.

It proves: the waiting card encodes and the receiver decodes advancing frames
and audio from the viewing URL; a title goes live on that link and decodes; a
second title on the **same** link decodes differently, so the link carries the
cast rather than a frozen frame; the viewing URL does not change across titles;
the encoder's command line contains no display or microphone capture device;
and stop revokes the route, clears the session and hands the next cast a
different link.

It does **not** prove a provider allocates a route, authenticates a viewer, or
revokes over the network. That needs a real relay and credentials.

Three defects this check found, all fixed:

1. `FfprobeMediaProbe` asked ffprobe for `frame=pts_time`, which only exists in
   ffmpeg 5.x. On 4.4 the entry comes back empty and readiness could never be
   reached. It now asks for `best_effort_timestamp_time`.
2. The publisher hardcoded `-f flv`. The FLV muxer buffers until close, so a
   file sink was undecodable until the cast had already ended. The container
   now follows the destination: FLV for RTMP, MPEG-TS otherwise.
3. The publisher did not pass `-y`. A gate restarts the publisher against the
   same destination, ffmpeg refused to overwrite, the worker died, and the
   receiver decoded the previous title's file — which is exactly what the
   "not a frozen frame" assertion caught.

## The Unity log gate (verified)

A PASS marker is not evidence. `Tools/unity_probe.py` runs one probe in a fresh
process, writes a unique log, and gates the **whole** log after the process
exits:

```bash
python3 Tools/unity_probe.py --project /path/to/import-test \
        --method AfterglowReopenProbe.Run
```

It fails on a C# compiler error, an UdonSharp error (including "not exposed to
Udon"), a prefab or scene upgrade deferred because of script errors, Unity
reporting that scripts have compiler errors, an unhandled exception, a fatal
error, a non-zero exit, a missing completion record, or a missing PASS marker.
A forced editor exit of zero does not override an error found in the log.

The probes themselves require a **fresh compile that completed** and validate
the executable program data of the view, the session and the playback listener
(`CompiledVersion == ScriptVersion`, non-empty byte code, entry points). An
asset that merely exists is not a compiled program.

Regression: the log from the candidate this replaced must fail the gate.

```bash
python3 Tools/unity_gate.py /tmp/probe24.log \
        "[AfterglowReopen] RESULT       PASS" "[AfterglowReopen] programs=3"
# FAIL udonsharp-error, deferred-upgrade, missing-completion
```

One editor-internal exception is classified separately, because it is
reproduced in isolation and is not this project's code: Unity's
`SceneTemplateService` calls `SceneTemplateUtils.GetSceneTemplateInfos()` on
every scene save, and that method throws `ArgumentNullException` in this
project even with no scene template assets present. It is reported as an
environment finding and only accepted with `--allow-environment`.

**CS2001 trap.** Unity caches the compile input list per assembly. Removing a
probe source leaves a stale entry, and the next run fails with
`error CS2001: Source file '...' could not be found` — a compile failure that
has nothing to do with the code. The driver touches every probe source before
it runs, which forces a re-glob and drops the stale entry. If the probe set
changes by hand, touch the sources (or clear `Library/Bee`) before running.

## Link validation and deployment readiness

`AfterglowRoomSession.Validate` is the receiver's only gate, and it is tested
directly rather than by inspection. `Tests/Dotnet` runs the real implementation
against a sanitized representative link from each adapter:

- a production cast link and a production VOD link are accepted;
- the lab link (loopback, plain HTTP, credential in the query) is rejected;
- a loopback host, a mismatched host, a publisher URL, credentials in the link
  and a non-default port are all rejected;
- a credential parameter is rejected, and so is an **encoded** one: a parameter
  name is never percent-decoded before the check, so `%74oken` cannot smuggle a
  secret past the list;
- an empty allowlist is an unconfigured room, not permission;
- a placeholder host is accepted in a test scene and refused in a deployment.

`Tools/deployment_check.py` reads the serialized `castHosts` and refuses an
unconfigured scene, an example-only scene, or a scene not marked as a
deployment. It is separate from the release test on purpose: the shipped test
scene is *supposed* to name a placeholder.

## The assembled-scene audit (verified)

The procedure that produced it, and the traps that cost time:

1. Create a Unity 2022.3.22f1 project and place the SDK under `Packages/` as
   `com.vrchat.worlds` and `com.vrchat.base`. Do not import `Assets/` material
   from a lab project.
2. Import the package from the **command line**: `-importPackage <kit>.unitypackage
   -quit`. `AssetDatabase.ImportPackage(path, false)` inside `-executeMethod`
   returns success and imports **nothing** in batch mode — a silent no-op that
   looks like a malformed package. It is not: the lab's own package behaves the
   same way.
3. A batch probe that names `AfterglowBuilder`, `AfterglowView` or any other
   project type cannot exist before the import: the editor compiles `Assets/`
   before `-executeMethod` runs. Stage the probe files — import with them
   removed, then add them for the generation run.
4. `UdonSharpProgramAsset` lives in `UdonSharp.UdonSharpProgramAsset` inside the
   `UdonSharp.Editor` assembly, which Unity compiles but does not load into the
   probe's domain. `Assembly.LoadFrom("Library/ScriptAssemblies/UdonSharp.Editor.dll")`
   then match on `Type.Name`. `CompileAllCsPrograms` takes **two** arguments
   (`forceCompile`, `editorBuild`), not one.
5. Unity's batchmode can abort at `RuntimeCleanup` in
   `Baselib_Semaphore_FutexBased` when another editor instance runs against the
   same install. The work still completed; check the artefacts rather than
   assuming the run failed.

What the audit asserts on the saved scene, and why it is shaped that way:

- component counts come from **script GUIDs** (`uuid5` of the asset path, the
  same scheme the builder uses). `m_Name:` carries GameObject names only, so
  counting `m_Name: AfterglowRoomSession` reads zero on a correct scene.
- exactly one session writer, one view, one listener; one `EventSystem`; at
  least one Canvas (`--- !u!223`); one link field; the four explicit buttons.
- no `OnURLChanged` auto-submit, no `roomTestFeed`, no `AG_TEST_VIEW`, no
  embedded URL, and the link field empty.

A second probe reopens the saved scene in a **new process** and re-reads the
serialized state, because that is the only place a reference that did not
survive serialisation becomes visible. It asserts both root behaviours carry a
compiled `programSource`, `session.player`, `session.feedback`, `session.status`,
`view.session`, `view.mediaInput` and `view.catalogPanel` are non-null, the link
field is empty, and all 22 buttons are bound exactly once to the view's backing
behaviour.

That reopen audit found two defects the first pass could not see: every button
was bound to a **second, empty** `UdonBehaviour` with no program (the events
serialised cleanly and did nothing at runtime), and `session.status` was never
assigned. Both are fixed in the builder and now asserted.

## Historical provider notes

The sections below describe the retired provider path (movie search, MediaUI
and the shared-ID relay). They are kept because the behaviour they record is
real and because the lab still exercises it. Nothing in them describes the
current production build, and none of it may be copied into a user artifact.

### The lab harnesses

- `Tests/movies.cjs` is **retired**. It translated the provider panel methods
  out of `AfterglowView.cs`; those methods were removed from the shipped view
  and the movie tools moved to `Dev/UnityEditor`. It now asserts the removal
  instead, so a provider panel reappearing in the shipped view fails.
  `Tests/refresh-lab.cjs` reads the translation from it and is retired with it.
- `Tests/mediaui-regression/Offline.csproj -p:ManagerFile=/path/NyaResultsManager.cs`
  compiles the patched MediaUI manager against stand-ins for Unity, the SDK,
  JSON and the clock.
- `Tests/lab.py` exercises the offline lab page.
- `Dev/LabTests/Offline.csproj` runs the provider suite against a **frozen copy**
  of the pre-clean production view (`fixtures/AfterglowView.legacy.cs`). It is
  frozen on purpose: the production view no longer has those methods, and
  re-pointing the suite at the current view would silently test nothing.

Neither harness reproduces Unity serialization, Udon execution limits, exact
[VRCJSON lazy parsing](https://creators.vrchat.com/worlds/udon/data-containers/vrcjson/)
or the network identity of a real client.

### Live provider checks (lab only)

A result list shows that the reader can return a search in that instance. It
cannot prove which host served the reply. A 429 paused lookups locally for a
minute as an Afterglow design choice. A 401 or 403 ended the test for that
operation. These notes are historical: the production world no longer contacts
any provider.
