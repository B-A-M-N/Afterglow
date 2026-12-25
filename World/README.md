# Afterglow world

A shared screen in your VRChat world, built from three scripts and the SDK's
own AVPro player. No third-party package is required.

## What is in here

| File | Role |
| --- | --- |
| `AfterglowView.cs` | Local controls: place the screen, mute, pick a saved link, and the explicit action buttons. |
| `AfterglowRoomSession.cs` | The only component that synchronizes the room. It owns authority, validation, rate limiting and recovery. |
| `AfterglowPlayback.cs` | Local status on the player. It never takes ownership and never starts a stream. |
| `Editor/AfterglowBuilder.cs` | Generates the cinema: one input field, four buttons, one session writer. |
| `Editor/AfterglowPlaylist.cs` | Imports a reviewed M3U into the saved list. |
| `Editor/AfterglowTestScene.cs` | Builds a clean test scene with no third-party package. |

`AfterglowRoomSession` is the only synchronized writer. Never add a second
component that synchronizes the same player, and never edit SDK files to make
one behave.

## Install

1. Import the package into a world project with the VRChat SDK installed.
2. Open the SDK sample player prefab (`UdonSyncPlayer (AVPro)`) so it is
   available to the builder.
3. **Tools → Afterglow → 1 - Prepare Udon programs**, then compile all
   UdonSharp programs.
4. **Tools → Afterglow → 2 - Add shared AVPro screen**. Position the stage and
   check that the screen faces the seats.
5. **Tools → Afterglow → 4 - Check selected cinema** verifies the wiring.
6. Build & Test, then run **Tools → Afterglow → 8 - Create clean test scene**
   for an isolated scene.

The builder refuses to continue if the scripts are not paired, if the prefab
has no video player, or if a button cannot be bound exactly once.

## Who may choose what plays

The creator of an Invite or Friends instance is the host. Only that person's
buttons act. Instance master alone, or automatic object ownership, grants no
control. If the host leaves, the room returns to idle and the link is cleared.

A viewer can always mute and retry locally. A viewer cannot change the source,
stop the room, or take control of the host's browser.

## Controls

| Button | Effect |
| --- | --- |
| **Media & Cast** | Opens the Media & Cast panel. |
| **Watch cast** | Plays a live viewing address from a relay you configured (accent button, from your host companion). |
| **Play link** | Plays a direct on-demand video address in the link field for the room. |
| **Stop room** | Clears the link and returns the room to idle (current host only). |
| **Retry** | Retries the current selection locally. It does not change the revision. |
| **Saved links / Play for room** | Filters saved M3U links; select a row, then choose **Play for room**. First/last page buttons report when there is no further page, and a filter with zero matches says to clear it rather than claiming no links are saved. |

A short line under the link field restates **Watch cast** (live) versus **Play link**
(direct video). Only **Watch cast** is highlighted, so the panel has one primary
action. On an accepted link or cast the panel closes and playback progress appears
on the status bar below the screen; a refused link keeps the panel open with the
reason in its bottom line.

The seven buttons (**Place here, Smaller, Larger, Retry, Mute, Hands off, Home**)
sit on one dark bar with single-line labels. Below them, a separate dark **room
status** bar always reports what the room session is doing (loading, playing,
reconnecting or refusing), even when no panel is open.

One paste is the portable baseline. Udon cannot build a URL from a string it
received at runtime, so a person pastes the address and presses a button.
Nothing is submitted when the field loses focus.

## What may be played

- Direct public HTTPS media, and watch links that VRChat can resolve.
- A watch cast needs an already-created viewing address matching a relay you
  configured in the session's cast host list. With no relay configured, no
  cast is accepted.
- Private, local, numeric or non-default-port addresses are refused.
- Credentials in an address, and secret-bearing query names, are refused.

These are syntax and form checks. They cannot prove where a redirect or a DNS
lookup will go, which is why the receiver stays local to your world.

## The saved list

**Tools → Afterglow → 3** imports an M3U. The import:

- accepts public HTTPS media in an explicit form (`.mp4`, `.m4v`, `.webm`,
  `.mov`, `.m3u8`, `.mpd`) or a host you have reviewed;
- caps the list at 256 entries and 4 MiB per file;
- shows a review dialog with the hosts it found;
- never replaces your list with an empty one.

**Tools → Afterglow → 4** checks the wiring. A fresh installation has an empty
list, and that is a valid state.

## Local testing

The offline C# suite compiles these three scripts against narrow doubles and
runs them outside Unity: `dotnet run --project Tests/Dotnet/Offline.csproj`.
It covers authority, URL validation, revision coalescing, stale snapshots,
host departure, bounded retry and the status listener.

The real-SDK compile check is `python3 Tests/sdk-compile.py`. Both must pass
before a world build is worth testing.

## Credits and licensing

See `LICENSE.txt` in the kit root. It identifies the third-party assets and the
CC BY trailer preview. Keep the credit text in the desktop player intact when
you redistribute.
