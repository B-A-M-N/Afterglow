# Afterglow overlay

A native SteamVR overlay that renders the existing `Afterglow.html` player into
a movable panel in the wearer's tracking space. No browser window, no desktop
capture, no VRChat modification.

The portable Linux test executable passes 64 assertions. The six Windows translation units cross-compile to x64 objects with MinGW, OpenVR and CEF 150 headers. The final MSVC link, Windows named pipe and headset run remain unverified. The release ZIP omits this developer target.

## What exists

```
Overlay/
  CMakeLists.txt        two targets: ag_core_tests (everywhere) and afterglow
                        (Windows only, fails loudly without OpenVR + CEF)
  verify.sh             runs every check this host can run
  BASELINE.txt          hashes and test results recorded before any Overlay/ work
  src/core/
    Math.h              Vec3, Quat, Transform — dependency-free
    Panel.h             placement, grab, resize, hit test, lock, reset
    MediaScope.h        approved-folder scope, traversal and symlink escape
  src/win/              the Windows layer — cross-compiled, native link pending
    main.cpp            entry point, frame loop
    OverlayApp          OpenVR overlay lifecycle and panel gestures
    CefPlayer           off-screen browser rendering Afterglow.html
    D3D11Texture        the texture the overlay presents
    SteamVRInput        controller poses and action edges
    MediaPicker         file dialog, gated by MediaScope
  tests/
    test_core.cpp       64 assertions covering the list the brief requires
```

## What is tested, and how

```
./verify.sh
```

Checks, in order:

1. `Afterglow.html`, `Afterglow-Lab.html` and `LICENSE.txt` still match the
   baseline hashes. If the HTML changes, the overlay is no longer rendering the
   shipped file and every other result is void.
2. The eight element IDs the CEF adapter binds to are each present exactly once.
3. `node Tests/player.cjs` and `.venv/bin/python Tests/browser.py` still pass —
   the standalone player is not regressed.
4. `ag_core_tests`: 81 assertions.

The 81 assertions cover exactly the list the brief requires:

| Area | Assertions |
| --- | --- |
| Pose math | identity rotation, yaw sign convention, `toLocal` inverts `toWorld`, degenerate quaternion |
| Spawn | 1.5 m ahead, wearer's height, upright, finite when looking straight down |
| Grab | offset preserved (no jump on first frame), follows controller, hand recorded, second hand independent |
| Resize | width grows by drag distance, aspect preserved, **opposite corner pinned in world space**, clamps at 0.45 m and 3.5 m, clamp when dragged through the pinned corner |
| Hit test | centre maps to (0.5, 0.5), **top-left maps to u<0.5 and v<0.5** (catches a flipped V), outside misses, behind misses, rotated panel not mirrored |
| Lock / reset | lock flag, reset restores width without moving the panel, bring-here recovers hidden+locked+offscreen |
| Tracking loss | NaN rejected, bad pose does not move the panel, cancelling a grab freezes it |
| Interaction | one hand owns the pointer; a trigger pull takes it on its rising edge; hover survives while both hands point; tracking loss releases it; a menu tap requests a file; a menu hold past 0.6 s brings the panel here; a hold broken by tracking loss does not fire on return; both grips toggle visibility and cancel a grab; yaw follows the wearer without pitching |
| File boundaries | no roots = deny all, supported inside root, subdirectory, unsupported extension, outside root, non-existent, directory, `..` traversal, sibling with shared name prefix, **symlink escape**, file-as-root rejected |

## Two real bugs the tests caught

Both were found by running the tests, not by reading the code:

1. **Corner resize inverted.** `abs(draggedLocal.x - oppositeLocal.x)` made a
   corner dragged *through* the pinned corner grow the panel again instead of
   collapsing to the minimum. Fixed with a signed distance along the panel's
   own X, with the direction derived from which side the pinned corner is on.

2. **Hit test mirrored on rotated panels.** The direction vector was rotated by
   the forward quaternion while the origin used the inverse, so any non-identity
   yaw mirrored the hit. Both now go through the same inverse rotation.

## Windows build and acceptance

Use the x64 Visual Studio generator, an extracted CEF 150 Windows x64 binary distribution with the sandbox bootstrap, and the full OpenVR SDK including its runtime and license. The CMake target builds a DLL loaded by the sandbox bootstrap. It stages the runtime, resources, licenses, local player and an empty Media directory. Keep all files together.

~~~powershell
cmake -S Overlay -B Overlay/build-win -G "Visual Studio 17 2022" -A x64 -DOPENVR_SDK_DIR=C:/OpenVR -DCEF_ROOT=C:/cef
cmake --build Overlay/build-win --config Release
ctest --test-dir Overlay/build-win -C Release --output-on-failure
~~~

Run the executable only in an approved Windows headset session. The wearer should see a private panel in front of them. Verify controller trigger clicks and dragging, thumbstick scrolling, single-hand grip moves and corner resizing. Verify loss of tracking releases the interaction and a second hand cannot take over. The current input implementation uses OpenVR controller state. Device-specific mapping and availability require hardware tests.

### What is proven here, and what is not

The gesture decisions — one hand owning the pointer, a menu tap versus a hold,
the both-grips visibility chord, and yaw-follow — live in
`src/core/Interaction.h` and are covered by the 81 assertions above. That part
runs on this host with no headset.

`src/win/OverlayApp.cpp` is now a thin adapter over that struct: it reads the
controllers, calls `interaction_.step(...)`, and acts on the returned action.
**It has not been compiled on this host.** There is no MinGW cross-compiler and
no OpenVR SDK here, and the CMake target refuses to configure without both
rather than producing a stub that looks like it works. The adapter is
structurally balanced and reviewed, and nothing more than that is claimed.

Still `BLOCKED (requires Windows + SteamVR headset)`: the MSVC link, the Windows
named-pipe IPC path, replacing the desktop `MediaPicker` dialog with an in-VR
listing, and every live headset check.

Put authorized files in Media. The menu button focuses the page’s add-video control and sends Space. The local player’s native file inputs use a scoped dialog. Test video, sound and VTT selection, unsupported formats, cancel, caption errors, a file outside Media, browser close and runtime quit. Verify H.264/AAC availability with the specific CEF distribution. The packaged HTML commands can be rehearsed separately with Tools/page_contract.py.

This personal screen is visible only to its wearer. A shared screen requires a compatible world player and permission to submit a link. No VRChat client modification is part of this project.
