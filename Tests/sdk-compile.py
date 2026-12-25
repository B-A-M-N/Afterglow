#!/usr/bin/env python3
"""Compile the Afterglow C# against the real Unity and VRChat SDK assemblies.

Downloads the public VRChat SDK packages (no account, no login) and uses the
installed Unity editor's reference assemblies. Only the Udon/UdonSharp base
types and the UdonSharp editor API are shimmed, because those ship as source
inside the SDK and are compiled by Unity itself.

Usage:
    python Tests/sdk-compile.py [--unity PATH] [--sdk PATH] [--keep]

Environment:
    UNITY_ROOT      Unity editor root containing Data/ (auto-detected if unset)
    AFTERGLOW_SDK   SDK download cache (default: <kit>/.sdk-cache)
    DOTNET_ROOT     .NET SDK root (auto-detected if unset)

Exit code 0 means both assemblies compiled with no errors.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
SDK_VERSION = "3.10.7"
SDK_ZIPS = {
    "worlds": f"https://github.com/vrchat/packages/releases/download/{SDK_VERSION}/com.vrchat.worlds-{SDK_VERSION}.zip",
    "base": f"https://github.com/vrchat/packages/releases/download/{SDK_VERSION}/com.vrchat.base-{SDK_VERSION}.zip",
}

RUNTIME_SHIM = r'''
// Minimal stand-ins for the two Udon/UdonSharp base types only.
using UnityEngine;
using VRC.Udon.Common;
using VRC.Udon.Common.Enums;
using VRC.Udon.Common.Interfaces;

namespace VRC.Udon
{
    public class UdonBehaviour : MonoBehaviour, IUdonEventReceiver
    {
        public void SendCustomEvent(string evt) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b, object c) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b, object c, object d) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b, object c, object d, object f) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b, object c, object d, object f, object g) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b, object c, object d, object f, object g, object h) { }
        public void SendCustomNetworkEvent(NetworkEventTarget t, string e, object a, object b, object c, object d, object f, object g, object h, object i) { }
        public void RequestSerialization() { }
        public void SendCustomEventDelayedSeconds(string e, float s, EventTiming t) { }
        public void SendCustomEventDelayedFrames(string e, int f, EventTiming t) { }
        public bool DisableInteractive { get => false; set { } }
        public bool DisableEventProcessing { get => false; set { } }
        public string InteractionText { get => ""; set { } }
        public void RunProgram(string p) { }
        public bool RunEvent(string e) => false;
        public bool RunEvent<T0>(string e, (string symbolName, T0 value) a) => false;
        public bool RunEvent<T0, T1>(string e, (string symbolName, T0 value) a, (string symbolName, T1 value) b) => false;
        public bool RunEvent<T0, T1, T2>(string e, (string symbolName, T0 value) a, (string symbolName, T1 value) b, (string symbolName, T2 value) c) => false;
        public bool RunEvent(string e, params (string symbolName, object value)[] args) => false;
        public void RunInputEvent(string e, UdonInputEventArgs args) { }
        public System.Type GetProgramVariableType(string name) => null;
        public T GetProgramVariable<T>(string name) => default;
        public object GetProgramVariable(string name) => null;
        public bool TryGetProgramVariable<T>(string name, out T value) { value = default; return false; }
        public bool TryGetProgramVariable(string name, out object value) { value = null; return false; }
        public void SetProgramVariable<T>(string name, T value) { }
        public void SetProgramVariable(string name, object value) { }
    }
}

namespace UdonSharp
{
    public enum BehaviourSyncMode { None, Manual, Event, Full }

    public class UdonBehaviourSyncModeAttribute : System.Attribute
    {
        public UdonBehaviourSyncModeAttribute(BehaviourSyncMode mode) { }
    }

    [System.AttributeUsage(System.AttributeTargets.Field)]
    public class UdonSyncedAttribute : System.Attribute { }

    public class UdonSharpBehaviour : VRC.Udon.UdonBehaviour
    {
        public virtual void OnVideoStart() { }
        public virtual void OnVideoReady() { }
        public virtual void OnVideoEnd() { }
        public virtual void OnVideoError(VRC.SDK3.Components.Video.VideoError error) { }
        public virtual void OnDeserialization() { }
        public virtual void OnPlayerLeft(VRC.SDKBase.VRCPlayerApi player) { }
        public virtual void OnOwnershipTransferred(VRC.SDKBase.VRCPlayerApi player) { }
        public virtual void OnStringLoadSuccess(VRC.SDK3.StringLoading.IVRCStringDownload response) { }
        public virtual void OnStringLoadError(VRC.SDK3.StringLoading.IVRCStringDownload response) { }
    }
}
'''

EDITOR_SHIM = r'''
// Minimal stand-ins for the UdonSharp editor API only.
using UnityEngine;
using UnityEditor;

namespace UdonSharpEditor
{
    public class UdonSharpProgramAsset : ScriptableObject
    {
        public MonoScript sourceCsScript;
    }

    public static class UdonSharpEditorUtility
    {
        public static VRC.Udon.UdonBehaviour GetBackingUdonBehaviour(Component component) => null;
        public static void CopyProxyToUdon(UdonSharp.UdonSharpBehaviour proxy) {}
    }

    public static class UdonSharpUndo
    {
        public static T AddComponent<T>(GameObject go) where T : Component => null;
    }

    public static class UdonSharpBehaviourExtensions
    {
        public static T AddUdonSharpComponent<T>(this GameObject go) where T : UdonSharp.UdonSharpBehaviour => null;
    }
}
'''


def find_unity(explicit: str | None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("UNITY_ROOT"):
        candidates.append(Path(os.environ["UNITY_ROOT"]))
    # Prefer the VRChat-supported 2022.3 LTS editor over any newer install.
    for pattern in ("2022.3*", "*"):
        candidates += [Path(p) for p in sorted(glob.glob(str(Path.home() / f"Unity/Hub/Editor/{pattern}/Editor")))]
    for root in candidates:
        data = root / "Data"
        if (data / "Managed").is_dir() and (data / "UnityReferenceAssemblies").is_dir():
            return data
    raise SystemExit("Unity 2022.3 editor not found. Set UNITY_ROOT to the editor directory containing Data/.")


def find_csc() -> tuple[str, Path]:
    dotnet = os.environ.get("DOTNET_ROOT")
    exe = shutil.which("dotnet") or (str(Path(dotnet) / "dotnet") if dotnet else None)
    if not exe:
        raise SystemExit("dotnet not found. Install the .NET 8 SDK or set DOTNET_ROOT.")
    roots = [Path(dotnet)] if dotnet else []
    roots += [Path(exe).resolve().parent]
    for root in roots:
        hits = sorted(glob.glob(str(root / "sdk/*/Roslyn/bincore/csc.dll")))
        if hits:
            return exe, Path(hits[-1])
    raise SystemExit("Roslyn csc.dll not found under the .NET SDK.")


def fetch_sdk(cache: Path) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    for name, url in SDK_ZIPS.items():
        target = cache / name
        if (target / "Runtime").is_dir():
            continue
        archive = cache / f"{name}.zip"
        if not archive.is_file():
            print(f"Downloading {url}")
            urllib.request.urlretrieve(url, archive)
        with zipfile.ZipFile(archive) as z:
            z.extractall(target)
    return cache


def unity_refs(data: Path) -> list[Path]:
    refs = []
    api = data / "UnityReferenceAssemblies/unity-4.8-api"
    for name in ("mscorlib.dll", "System.dll", "System.Core.dll", "Facades/netstandard.dll"):
        refs.append(api / name)
    refs += sorted((data / "Managed/UnityEngine").glob("*.dll"))
    refs.append(data / "Resources/PackageManager/ProjectTemplates/libcache/com.unity.template.3d-8.1.3/ScriptAssemblies/UnityEngine.UI.dll")
    tmp = sorted((data / "Resources/PackageManager/ProjectTemplates/libcache").glob("com.unity.template.*/ScriptAssemblies/Unity.TextMeshPro.dll"))
    if not tmp:
        raise SystemExit("Unity.TextMeshPro.dll not found in template ScriptAssemblies")
    refs.append(tmp[0])
    return [r for r in refs if r.is_file()]


def editor_refs(data: Path) -> list[Path]:
    refs = []
    for path in sorted((data / "Managed").glob("UnityEditor*.dll")):
        if path.name == "UnityEditor.dll":
            continue  # facade duplicates the modules
        refs.append(path)
    return refs


def sdk_refs(sdk: Path) -> list[Path]:
    wanted = [
        "worlds/Runtime/VRCSDK/Plugins/VRCSDK3.dll",
        "base/Runtime/VRCSDK/Plugins/VRCSDKBase.dll",
        "worlds/Runtime/Udon/External/VRC.Udon.Common.dll",
        "worlds/Runtime/VRCSDK/Plugins/VRCSDK3-Editor.dll",
        "worlds/Editor/Udon/External/VRC.Udon.EditorBindings.dll",
        "worlds/Editor/Udon/External/VRC.Udon.Graph.dll",
        "worlds/Editor/Udon/External/VRC.Udon.Compiler.dll",
        "worlds/Editor/Udon/External/VRC.Udon.UAssembly.dll",
        "worlds/Editor/Udon/External/VRC.Udon.VRCGraphModules.dll",
        "worlds/Editor/Udon/External/VRC.Udon.VRCTypeResolverModules.dll",
    ]
    missing = [w for w in wanted if not (sdk / w).is_file()]
    if missing:
        raise SystemExit("SDK package layout changed, missing: " + ", ".join(missing))
    return [sdk / w for w in wanted]


def compile(csc: tuple[str, Path], out: Path, refs: list[Path], sources: list[Path], extra: list[str]) -> None:
    exe, dll = csc
    cmd = [exe, str(dll), "-nologo", "-nostdlib+", "-target:library", "-langversion:9",
           f"-out:{out}"] + [f"-r:{r}" for r in refs] + [str(s) for s in sources] + extra
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr)
        raise SystemExit(f"Compilation failed: {out.name}")
    print(f"compiled {out.name} ({out.stat().st_size} bytes)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unity", help="Unity editor root containing Data/")
    ap.add_argument("--sdk", help="SDK cache directory")
    ap.add_argument("--keep", action="store_true", help="keep the temporary build directory")
    args = ap.parse_args()

    data = find_unity(args.unity)
    csc = find_csc()
    sdk = fetch_sdk(Path(args.sdk) if args.sdk else KIT / ".sdk-cache")
    refs = unity_refs(data) + sdk_refs(sdk)

    work = Path(tempfile.mkdtemp(prefix="afterglow-sdk-compile-"))
    try:
        runtime_shim = work / "UdonShim.cs"
        runtime_shim.write_text(RUNTIME_SHIM, encoding="utf-8")
        runtime = work / "Afterglow.Runtime.dll"
        compile(csc, runtime, refs,
                [runtime_shim, KIT / "World/Assets/Afterglow/AfterglowView.cs",
                 KIT / "World/Assets/Afterglow/AfterglowRoomSession.cs",
                 KIT / "World/Assets/Afterglow/AfterglowPlayback.cs"], [])

        editor_shim = work / "UdonSharpEditorShim.cs"
        editor_shim.write_text(EDITOR_SHIM, encoding="utf-8")
        editor = work / "Afterglow.Editor.dll"
        compile(csc, editor, refs + editor_refs(data) + [runtime],
                [editor_shim] + sorted((KIT / "World/Assets/Afterglow/Editor").glob("*.cs")), [])
    finally:
        if args.keep:
            print(f"kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)

    print(f"PASS  Afterglow runtime and editor scripts compile against Unity {data.parent.parent.name} and VRChat SDK {SDK_VERSION} | Udon/UdonSharp base types shimmed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
