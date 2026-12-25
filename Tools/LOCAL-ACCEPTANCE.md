# Afterglow packaged acceptance on Linux

Run these checks from the release source directory in a Python 3.11+ virtual environment with the kit requirements installed. Use a clean user-owned workspace. Install Chromium with Playwright and make sure its sandbox can start. The checks use Tk, FFmpeg, openssl, xdotool, xvfb-run, a MediaMTX 1.23 binary and local temporary directories. They do not start Steam, the VRChat client, build a world for the client, publish a world, or use your existing relay. Do not run Python with optimizations that disable test assertions.

Supply KIT, MTX and HASH. Use absolute paths and the out-of-band SHA-256 of the exact candidate under test. Test only trusted archives. The tests launch extracted code.

~~~bash
set -e
python3 -B Tools/monitor_regression.py
python3 -B Tools/kit_test.py "$KIT" "$MTX" "$HASH"
python3 -B Tools/mediamtx_check.py "$KIT" "$MTX" "$HASH"
python3 -B Tools/secure_check.py "$KIT" "$MTX" "$HASH"
python3 -B Tools/continuity_check.py "$KIT" "$MTX" --sha256 "$HASH"
xvfb-run -a -s "-screen 0 1440x900x24 -nolisten tcp" python3 -B Tools/privacy_check.py "$KIT" "$MTX" "$HASH"
python3 -B Tools/mixed_check.py "$KIT" "$MTX" "$HASH"
python3 -B Tools/timing_check.py "$KIT" "$MTX" "$HASH"
python3 -B Tools/page_contract.py "$KIT" "$HASH"
xvfb-run -a -s "-screen 0 1440x900x24 -nolisten tcp" python3 -Bu Tools/endurance_check.py "$KIT" "$MTX" --sha256 "$HASH" --minutes 120
python3 -Bu Tools/long_playback.py "$KIT" "$MTX" 90 "$HASH"
~~~

Use a private output directory for all logs. The test processes create separate MediaMTX instances on ephemeral IPv4 loopback ports and reap only their own handles. The UI run uses the real host controls on a private virtual display. Its coordinates assume the shipped layout and standard DPI. The local TLS fixture provides an ephemeral CA only to its own processes and replaces keyring access with temporary secrets in memory. It exercises the packaged transport adapter directly. It cannot qualify a particular public service. MediaMTX HLS session parameters can authorize reads even after the initial password is removed. Treat complete links, playlists, cookies and segments as sensitive.

The long test repeats licensed-for-testing diagnostic source material inside one long WebM file. It exercises real-time playback through source EOF. It does not substitute for a complete authorized movie, commercial web service, headset, or network audience. The reader inspects decoder timestamps in arrival order and verifies moving video, audio spectra, and transitions. It fails on nonpositive time differences, video steps of 55 ms or more, audio steps of 34 ms or more, a 6 s arrival gap or unexpected reader exit. These are software decoder checks. Decoder input bursts are different from on-screen presentation stalls. A one-second segment cadence is expected.

The short HD test includes a deliberate worker termination. Read original_recovered separately from recovery_verified. A new decoder on the existing link establishes successful reconnection. It does not prove uninterrupted reception. The privacy trial reports the last noncard picture and sound against the planned browser event, including viewer buffering. Its color and spectral detectors sample the center pixel and dominant audio band. They cannot certify every possible source or detect arbitrarily quiet leakage.

## Unpublished Unity import

Use a project with matching installed Packages and ProjectSettings. The test copies only those two directories, extracts the nested unitypackage, checks each imported script byte for byte, prepares and compiles the programs, generates a clean scene, and reopens it in another process. The input project is never opened. The probes are development tools for disposable output projects only. The generation probe deletes any old copies of the example scene in its test project.

~~~bash
python3 -Bu Tools/qualify_unity.py "$KIT" "$HASH" "$SEED_PROJECT" "$PRIVATE_TEST_PARENT"
~~~

Inspect every environment note. The SDK scene-template exception can occur on scene save on this host. Asset creation exceptions, script errors, missing compiled bytecode and an unexpected deployment acceptance must fail. Keep the placeholder host until the operator has selected a real provider. Never ship a live bearer or credentials in the world.

