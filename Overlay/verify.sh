#!/usr/bin/env bash
# Afterglow overlay — verification script.
#
# Runs on the Linux development host. Checks the things that can be checked
# without Windows and without a headset, and says plainly which checks it
# cannot run.
#
#   ./verify.sh
#
# Exit codes: 0 all portable checks passed, 1 a portable check failed,
#             2 the baseline was modified.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 2
ROOT="$PWD"
scratch=$(mktemp -d) || exit 2
trap 'rm -rf -- "$scratch"' EXIT

fail=0

echo "=== 1. baseline assets unchanged ==="
# These are the hashes recorded in Overlay/BASELINE.txt before any Overlay/
# work existed. If Afterglow.html changes, the overlay is no longer rendering
# the file the project shipped and every result below is meaningless.
check_hash() {
    local expected="$1" file="$2"
    local actual
    actual=$(sha256sum "$file" | cut -d' ' -f1)
    if [ "$actual" = "$expected" ]; then
        echo "  OK    $file"
    else
        echo "  FAIL  $file"
        echo "        expected $expected"
        echo "        actual   $actual"
        fail=1
    fi
}
# Re-pinned 2026-12-24: the third-party directory was removed on purpose.
# The provenance is recorded in BASELINE.txt; the pre-change hash is retained
# there as the record of what was replaced.
# Re-pinned 2026-12-25: Quick launch opens in a new tab (queue kept); Browse and
# Cast help copy updated to the single smart Play button and in-page M3U import.
# Prior reviewed hash 7735ac85247eabd7948b5a3480f1d325af40bf94fee96bb61ed8f5fcf9a6178c
# is retained in Overlay/BASELINE.txt.
check_hash b8973a6b574380d3a4abe44ee66bc96e4222f74dc536fc40bf11ef9bcfcea473 Afterglow.html
check_hash d3f99f01dc0bf8e5dc836226beb023cfe6c7e201654c2a9803be9bf812e87d78 Afterglow-Lab.html
check_hash a4ea596bc7e00e1b9936c7e8b39f5846d42cb9db88afe63443ba1cb02a6f2eb4 LICENSE.txt

echo
echo "=== 2. element IDs the overlay binds to ==="
# The overlay's CEF adapter reaches these. If one disappears the adapter must
# fail loudly rather than render a panel with a dead control.
for id in choose files captions listfile url test focusMode big; do
    n=$(grep -c "id=\"$id\"" Afterglow.html)
    if [ "$n" -eq 1 ]; then
        echo "  OK    #$id"
    else
        echo "  FAIL  #$id found $n times, expected 1"
        fail=1
    fi
done

echo
echo "=== 3. existing player regressions ==="
if node Tests/player.cjs >"$scratch"/ag-player.log 2>&1; then
    echo "  OK    node Tests/player.cjs"
else
    echo "  FAIL  node Tests/player.cjs"
    tail -5 "$scratch"/ag-player.log
    fail=1
fi
if [ -n "${PYTHON:-}" ] || [ -x .venv/bin/python ]; then
    if "${PYTHON:-.venv/bin/python}" -B Tests/browser.py >"$scratch"/ag-browser.log 2>&1; then
        echo "  OK    .venv/bin/python Tests/browser.py"
    else
        echo "  FAIL  .venv/bin/python Tests/browser.py"
        tail -5 "$scratch"/ag-browser.log
        fail=1
    fi
else
    echo "  SKIP  .venv/bin/python not present"
fi

echo
echo "=== 4. portable core tests ==="

if cmake -S Overlay -B "$scratch/build" -G Ninja >"$scratch"/ag-cmake.log 2>&1 \
   && cmake --build "$scratch/build" >>"$scratch"/ag-cmake.log 2>&1; then
    echo "  OK    configured and built"
else
    echo "  FAIL  configure or build"
    tail -10 "$scratch"/ag-cmake.log
    fail=1
fi
if [ -x "$scratch/build"/ag_core_tests ]; then
    if "$scratch/build"/ag_core_tests; then
        echo "  OK    ag_core_tests"
    else
        echo "  FAIL  ag_core_tests"
        fail=1
    fi
else
    echo "  FAIL  ag_core_tests binary missing"
    fail=1
fi

echo
echo "=== 5. windows layer structure ==="
# The Windows SDK, OpenVR and CEF are not on this host, so src/win cannot be
# compiled here. What can be checked without them is that every file is
# structurally complete: a file with an unbalanced brace cannot compile, and
# that is knowable now.
if python3 Tools/overlay_structure_check.py >"$scratch"/ag-ovl-structure.log 2>&1; then
    echo "  OK    every src/win file is balanced"
else
    echo "  FAIL  a src/win file is unbalanced"
    tail -5 "$scratch"/ag-ovl-structure.log
    fail=1
fi

echo
echo "=== 6. not checkable on this host ==="
echo "  SKIP  Windows x64 build        native link requires MSVC"
echo "  SKIP  OpenVR overlay lifecycle needs a live runtime"
echo "  SKIP  CEF off-screen rendering needs a Windows launch"
echo "  SKIP  H.264/AAC in the overlay needs the shipped renderer on Windows"
echo "  SKIP  controller input         no SteamVR runtime"
echo "  SKIP  headset acceptance       no headset"
echo "  SKIP  performance vs VRChat    needs the Windows rig"

echo
if [ "$fail" -eq 0 ]; then
    echo "PORTABLE CHECKS PASSED"
    echo "Windows build and headset verification are outstanding; see Overlay/README.md."
    exit 0
fi
echo "PORTABLE CHECKS FAILED"
exit 1