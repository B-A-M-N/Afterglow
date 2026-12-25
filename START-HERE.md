# Afterglow  ·  0.6

Two ways to watch in PC VR. Each works independently.

**AI disclosure** — An AI assistant wrote the custom code and this guide. Both tools run without an AI service. This kit includes no generated illustrations, voices or music. The picture check uses standard color bars, a running clock and a quiet test tone. You can skip either tool, edit it, or remove it. No Afterglow account or subscription is required.

## For her

1. Open **Afterglow.html** in its own browser window on the SteamVR computer. Choose **Screen test** for a quick picture and sound check.
2. Choose **Browse sources**, **Open files** or paste an HTTPS link. Use **+** to queue another video. The arrow on a queue item moves it up. Select **•••** for link options. The world list is separate and can be saved as an M3U.
3. Choose **SteamVR setup** to float the window. The settings button offers larger controls, automatic advance and a photo toggle. During playback press **T** for cinema mode and **Esc** to return.

Keep the tab open to retain the queue and preferences. The lab, developer handoff and Unity package can stay on the creator's computer. Asset credits and font licenses are under **About & shortcuts**.

## Share a session with a compatible room

Use a private host computer for the companion. Viewers need access to the relay and a compatible player. This preview includes no public relay, movie directory or native SteamVR binary. Keep the personal HTML player for local viewing. Do not distribute a permanent viewing link.

### Install and one-click start

**One-click launchers (no terminal setup):**
- **Windows:** double-click **Start-Afterglow-Windows.cmd**.
- **Linux:** run `bash Start-Afterglow-Linux.sh` (or make it executable and launch it from your file manager). On first run it also adds an **Afterglow Host** entry to your desktop application menu so later launches are a single click from your app launcher.
- **macOS:** double-click **Start-Afterglow-Mac.command** in Finder.

On first run the launcher creates a private `.venv` folder inside the extracted kit, installs `requirements.txt`, downloads Playwright's Chromium if needed, and opens **Afterglow Host** as its own app window on `127.0.0.1`. If `companion.json` does not exist yet, the page shows a **Connect your relay once** setup card: enter your relay's HTTPS viewing domain, RTMPS ingest and revocation endpoints, confirm the four policy statements, and paste the two credentials — they go straight to your OS keyring and never into `companion.json`. You can also choose the local loopback test relay there for offline testing on the same machine.

Requirements on the host computer: Python 3.10 or newer and an FFmpeg installation with H.264, AAC, VP8 and Opus support. On Linux a desktop session and Chromium runtime libraries are needed (Tkinter is no longer used by the console). Manual terminal installation still works from the extracted folder:

~~~bash
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium
python3 -m C.companion setup --config companion.json
python3 -m C.companion doctor
python3 -m C.companion window
~~~

`python -m C` (with no arguments) also opens the host console.

The setup command leaves provider declarations disabled. An operator must confirm the service supports them before setting each reviewed flag to true. Store the ingest password in the configured OS keyring service under the host username. Store an independent HTTPS DELETE bearer there under the username with .revoke appended. Do not put either secret in the profile. The built-in provider contract uses RTMPS ingest with user and pass parameters, a unique read-only HTTPS path /{session}/index.m3u8 or /hls/{session}/index.m3u8, and HTTPS DELETE revocation. The service must enforce separate grants, expiration and revocation. Use a dedicated test provider before any live screening. Doctor only checks configuration. A link is a transferable viewing capability.

The developer command python3 -m C.companion setup --loopback writes a private MediaMTX profile for an existing loopback lab with RTMP 19350, HLS 18880, API 19997 and HTTP auth callback 19998/auth. The companion owns the callback. This profile cannot deliver to a remote viewer. Setup refuses to overwrite existing profiles.

### Host controls

1. Drag video files onto **Drop videos here** (or click **Add videos…**) — files are copied into `~/Videos/Afterglow` and listed in **Your videos**. Choosing a title never publishes it. Follow the 1–2–3 strip at the top: tick the permission switch, then press **Go live · file** (in Your videos) or open a website with **Open** and press **Share video** (in Stream a website). For browser sharing, fullscreen the video player in Chromium first — embedded players must use their own fullscreen button. Leaving fullscreen switches viewers to the silent waiting card. Local Chromium preview audio stays muted on your speakers while viewers hear captured audio. Closing Chromium manually disables Share until you open a page again.
2. When the cast starts, the viewing link appears in the top card. Use **Copy room link** to copy it, then in VRChat open **Media & Cast**, paste it into the link box and press **Play in room**. The world routes links on its companion relay host to Live and other public HTTPS links to VOD automatically. The URL may be visible to viewers and clipboard managers; never share credentials or a private browser URL.
3. Use **Pause** to switch viewers to the silent waiting card on the same link, and **Resume** for a paused local file. Reconfirm browser sharing after pause, navigation or capture loss. **Esc** stops and revokes the companion cast, and **Stop & revoke** in the console or **Quit** revokes the link. In the world, the room's **Stop room** button clears the shared room state (host-only controls are hidden from guests). Previously buffered media may finish playing. Check the revocation result in the console.
4. A small generation mark in the lower left verifies the receiver has the selected output. If the relay restarts, the waiting card returns on the original link. An HLS receiver may need to reconnect. Confirm the next title again.
5. For unattended local file playback, use python3 -m C.companion start --authorized --source clip.mp4 with optional --link-file followed by a new path in a private directory. The link file is removed on clean exit. End with Ctrl+C. No permission to broadcast follows from owning a copy or having access to a website.

### World

Follow [the Unity guide](World/README.md). The clean fixture uses a placeholder host. To create an unpublished deployment copy, launch Unity with AFTERGLOW_VIEW_HOST set to the approved viewing hostname only. Open the saved clean scene and use Afterglow menu step 9. Review the generated copy, host, paths, owner controls and trust settings before any private test. No live VRChat or Windows headset certification is included.
