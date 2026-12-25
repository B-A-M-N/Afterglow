"""Build Afterglow's distribution from explicit manifests. Python 3.9+.

Two separate artifact sets, never merged:

  USER  what a user receives: the clean world scripts, the standalone player
        page, the companion sources, the license and every applicable credit.
  DEV   developer materials: release tooling, provider regression fixtures,
        lab guides, the movie editor add-on, the portable overlay core.

A user artifact contains nothing from DEV. This file is the single source of
truth for that boundary; release_test.py re-derives it and fails the build if
the two ever disagree.

Deterministic output: sorted entries, fixed archive metadata, zeroed mtime,
path-derived GUIDs so unchanged script paths keep their identity.
"""
from pathlib import Path
from io import BytesIO
from tarfile import TarInfo, open as taropen, GNU_FORMAT
from tempfile import mkdtemp
from hashlib import sha256
import sys, time, uuid, zipfile, gzip

d = Path(__file__).resolve().parents[1]

# Set by --out. None means the timestamped dist/ directory.
_OUT = None

# --------------------------------------------------------------------------
# USER manifest: the only paths a user artifact may contain.
# --------------------------------------------------------------------------
USER_FILES = (
    "Afterglow.html",
    "LICENSE.txt",
    "START-HERE.md",
    "World/README.md",
    "World/Assets/Afterglow/AfterglowView.cs",
    "World/Assets/Afterglow/AfterglowRoomSession.cs",
    "World/Assets/Afterglow/AfterglowPlayback.cs",
    "World/Assets/Afterglow/Editor/AfterglowBuilder.cs",
    "World/Assets/Afterglow/Editor/AfterglowControls.cs",
    "World/Assets/Afterglow/Editor/AfterglowDock.cs",
    "World/Assets/Afterglow/Editor/AfterglowLayout.cs",
    "World/Assets/Afterglow/Editor/AfterglowTmpImport.cs",
    "World/Assets/Afterglow/Editor/AfterglowUiAssets.cs",
    "World/Assets/Afterglow/UI/AfterglowGlass.shader",
    "World/Assets/Afterglow/UI/AfterglowIdleScreen.shader",
    "World/Assets/Afterglow/UI/AfterglowIcons.png",
    "World/Assets/Afterglow/UI/DMSans-Regular.ttf",
    "World/Assets/Afterglow/UI/DMSans-Bold.ttf",
    "World/Assets/Afterglow/UI/DMSans-OFL.txt",
    "World/Assets/Afterglow/Editor/AfterglowPlaylist.cs",
    "World/Assets/Afterglow/Editor/AfterglowTestScene.cs",
    "C/__init__.py",
    "C/__main__.py",
    "C/session.py",
    "C/policy.py",
    "C/preflight.py",
    "C/browser.py",
    "C/browser_capture.py",
    "C/browser_ext.py",
    "C/extension/manifest.json",
    "C/extension/bg.js",
    "C/extension/offscreen.html",
    "C/extension/offscreen.js",
    "C/program.py",
    "C/application.py",
    "C/route.py",
    "C/relay.py",
    "C/probe.py",
    "C/companion.py",
    "C/encoders/__init__.py",
    "C/encoders/ffmpeg.py",
    "C/encoders/continuous.py",
    "C/sources.py",
    "C/ipc.py",
    "C/lifecycle.py",
    "C/ui/__init__.py",
    "C/ui/controller.py",
    "C/ui/host_service.py",
    "C/ui/onboarding.py",
    "C/ui/uploads.py",
    "C/ui/web.py",
    "C/ui/host.html",
    "C/ui/host.css",
    "C/ui/host.js",
    "Start-Afterglow-Windows.cmd",
    "Start-Afterglow-Linux.sh",
    "Start-Afterglow-Mac.command",
    "C/publishers/__init__.py",
    "C/publishers/ffmpeg_rtmp.py",
    "C/relays/__init__.py",
    "C/relays/generic_rtmp.py",
    "C/relays/mediamtx.py",
    "Relay/README.md",
    "Relay/relay_auth.py",
    "Relay/mediamtx-prod.yml",
    "Relay/Caddyfile.template",
    "Relay/sync-rtmps-cert.sh",
    "Relay/afterglow-auth.service.template",
    "Relay/afterglow-mediamtx.service.template",
    "Relay/afterglow-cert-sync.service.template",
    "Relay/afterglow-cert-sync.path.template",
    "Relay/relay.env.example",
    "Relay/install-relay.sh",
    "companion.example.json",
    "requirements.txt",
)

# --------------------------------------------------------------------------
# DEV manifest: developer-only materials. Shipped to no user artifact.
# --------------------------------------------------------------------------
DEV_FILES = (
    "Afterglow-Agent.md",
    "Afterglow-Lab.html",
    "TESTING.md",
    "Dev/UnityEditor/AfterglowMovieTools.cs",
    "Dev/UnityEditor/patch-mediaui.py",
    "Dev/UnityEditor/MOVIES.md",
    "Dev/LabTests/Offline.csproj",
    "Dev/LabTests/Program.cs",
    "Dev/LabTests/Stubs.cs",
    "Dev/LabTests/fixtures/AfterglowView.legacy.cs",
    "Dev/LabTests/fixtures/AfterglowPlayback.legacy.cs",
    "Tools/release.py",
    "Tools/make_ui_assets.py",
    "Tools/release_test.py",
    "Tools/release_check.py",
    "Tools/unity_gate.py",
    "Tools/unity_probe.py",
    "Tools/local_cast_check.py",
    "Tools/mediamtx_check.py",
    "Tools/kit_test.py",
    "Tools/long_playback.py",
    "Tools/privacy_check.py",
    "Tools/page_contract.py",
    "Tools/secure_check.py",
    "Tools/LOCAL-ACCEPTANCE.md",
    "Tools/mixed_check.py",
    "Tools/timing_check.py",
    "Tools/monitor_regression.py",
    "Tools/sample_owned.py",
    "Tools/qualify_unity.py",
    "Tools/UnityProbes/AfterglowPrepareProbe.cs",
    "Tools/UnityProbes/AfterglowGenerateProbe.cs",
    "Tools/UnityProbes/AfterglowReopenProbe.cs",
    "Tools/continuity_check.py",
    "Tools/endurance_check.py",
    "Tools/deployment_check.py",
    "Tests/Dotnet/Offline.csproj",
    "Tests/Dotnet/Program.cs",
    "Tests/Dotnet/Stubs.cs",
    "Tests/browser.py",
    "Tests/lab.py",
    "Tests/movies.cjs",
    "Tests/player.cjs",
    "Tests/refresh-lab.cjs",
    "Tests/sdk-compile.py",
    "Tests/mediaui_patch.py",
    "Tests/mediaui-regression/Cases.cs",
    "Tests/mediaui-regression/Doubles.cs",
    "Tests/mediaui-regression/Offline.csproj",
    "C/tests/__init__.py",
    "C/tests/test_companion.py",
    "Overlay/README.md",
    "Overlay/CMakeLists.txt",
    "Overlay/verify.sh",
    "Overlay/BASELINE.txt",
    "Overlay/src/core/Math.h",
    "Overlay/src/core/FrameMailbox.h",
    "Overlay/src/core/MediaScope.h",
    "Overlay/src/core/Panel.h",
    "Overlay/src/win/CefPlayer.cpp",
    "Overlay/src/win/CefPlayer.h",
    "Overlay/src/win/D3D11Texture.cpp",
    "Overlay/src/win/D3D11Texture.h",
    "Overlay/src/win/MediaPicker.cpp",
    "Overlay/src/win/MediaPicker.h",
    "Overlay/src/win/OverlayApp.cpp",
    "Overlay/src/win/OverlayApp.h",
    "Overlay/src/win/SteamVRInput.cpp",
    "Overlay/src/win/SteamVRInput.h",
    "Overlay/src/win/main.cpp",
    "Tools/overlay_structure_check.py",
    "Overlay/tests/test_core.cpp",
    "Install/Afterglow-Setup.iss",
    "Install/provision-windows.ps1",
    "Install/README.md",
)

# Path fragments that must never appear in either manifest. Defence in depth:
# the manifest is explicit, and this still asserts it.
DENIED_PARTS = (
    "client-test", "runs", "__pycache__", ".git", ".venv", "Library",
    "Packages", "ProjectSettings", "Logs", "UserSettings",
)
DENIED_NAMES = {
    ".route", ".env", "channel", "stop", ".session.lock", "smoke.status",
    "build.log", "compile-first.log",
}
DENIED_SUFFIX = {
    ".log", ".key", ".pem", ".pfx", ".p12", ".vrcw", ".bundle", ".unity3d",
    ".jpg", ".jpeg", ".png", ".mp4", ".webm", ".wav", ".ts", ".m3u8",
}


# Authored UI assets that ship inside Afterglow-World.unitypackage next to the
# scripts. This is the ONLY place a .png (or any DENIED_SUFFIX type) is
# allowed, and only for these exact paths under World/Assets/Afterglow/UI/.
WORLD_UI_ASSETS = (
    "World/Assets/Afterglow/UI/AfterglowGlass.shader",
    "World/Assets/Afterglow/UI/AfterglowIdleScreen.shader",
    "World/Assets/Afterglow/UI/AfterglowIcons.png",
    "World/Assets/Afterglow/UI/DMSans-Regular.ttf",
    "World/Assets/Afterglow/UI/DMSans-Bold.ttf",
    "World/Assets/Afterglow/UI/DMSans-OFL.txt",
)

# Sprite names in atlas order (5 columns x 4 rows of 128 px). Must match
# Tools/make_ui_assets.py and AfterglowUiAssets.cs.
ICON_NAMES = ("play", "pause", "stop", "volume", "mute", "sun", "expand", "shrink", "pin", "retry",
              "cast", "settings", "close", "search", "prev", "next", "home", "hand", "plus", "minus")


def deny_reason(name):
    parts = Path(name).parts
    if Path(name).is_absolute() or ".." in parts:
        return "absolute or parent path"
    if not parts:
        return "empty path"
    if any(p in DENIED_PARTS for p in parts):
        return "excluded directory"
    if parts[-1] in DENIED_NAMES:
        return "excluded file"
    if Path(name).suffix.lower() in DENIED_SUFFIX and name not in WORLD_UI_ASSETS:
        return "excluded type"
    return ""


def package_guid(path):
    """Deterministic path-derived GUID. Unchanged paths keep their identity."""
    return uuid.uuid5(uuid.NAMESPACE_URL, "Afterglow/0.1/" + path).hex


_FOOTER = "  userData:\n  assetBundleName:\n  assetBundleVariant:\n"


def _sprite_sheet(png_path):
    cell, cols, rows = 128, 5, 4
    out = ["    sprites:\n"]
    for i, name in enumerate(ICON_NAMES):
        x, y = (i % cols) * cell, (rows - 1 - i // cols) * cell
        sid = uuid.uuid5(uuid.NAMESPACE_URL, "Afterglow/0.1/sprite/" + name).hex
        out.append(
            "    - serializedVersion: 2\n      name: %s\n      rect:\n        serializedVersion: 2\n"
            "        x: %d\n        y: %d\n        width: %d\n        height: %d\n"
            "      alignment: 0\n      pivot: {x: 0.5, y: 0.5}\n      border: {x: 0, y: 0, z: 0, w: 0}\n"
            "      outline: []\n      physicsShape: []\n      tessellationDetail: 0\n      bones: []\n"
            "      spriteID: %s\n      internalID: %d\n      vertices: []\n      indices: \n"
            "      edges: []\n      weights: []\n" % (name, x, y, cell, cell, sid, 21300000 + 2 * i))
    return "".join(out)


def asset_meta(path, guid):
    """The .meta for one packaged asset, by type."""
    head = "fileFormatVersion: 2\nguid: %s\n" % guid
    suffix = Path(path).suffix.lower()
    if suffix == ".cs":
        return head + ("MonoImporter:\n  externalObjects: {}\n  serializedVersion: 2\n"
                       "  defaultReferences: []\n  executionOrder: 0\n  icon: {instanceID: 0}\n") + _FOOTER
    if suffix == ".shader":
        return head + ("ShaderImporter:\n  externalObjects: {}\n  defaultTextures: []\n"
                       "  nonModifiableTextures: []\n  preprocessorOverride: 0\n") + _FOOTER
    if suffix == ".ttf":
        return head + ("TrueTypeFontImporter:\n  externalObjects: {}\n  serializedVersion: 4\n  fontSize: 16\n"
                       "  forceTextureCase: -2\n  characterSpacing: 0\n  characterPadding: 1\n"
                       "  includeFontData: 1\n  fontNames: []\n  fallbackFontReferences: []\n"
                       "  customCharacters: \n  fontRenderingMode: 0\n  ascentCalculationMode: 1\n"
                       "  useLegacyBoundsCalculation: 0\n  shouldRoundAdvanceValue: 1\n") + _FOOTER
    if suffix == ".png":
        return head + ("TextureImporter:\n  internalIDToNameTable: []\n  externalObjects: {}\n"
                       "  serializedVersion: 12\n  mipmaps:\n    mipMapMode: 0\n    enableMipMap: 0\n"
                       "    sRGBTexture: 1\n    linearTexture: 0\n    fadeOut: 0\n"
                       "  alphaUsage: 1\n  alphaIsTransparency: 1\n  spriteMode: 2\n  spritePixelsToUnits: 100\n"
                       "  spriteMeshType: 1\n  alignment: 0\n  spritePivot: {x: 0.5, y: 0.5}\n"
                       "  textureShape: 1\n  maxTextureSize: 1024\n  textureCompression: 1\n"
                       "  filterMode: 1\n  wrapMode: 1\n  nPOTScale: 0\n  textureType: 8\n  textureSettings:\n"
                       "    serializedVersion: 2\n    filterMode: 1\n    aniso: 1\n    mipBias: 0\n    wrapU: 1\n    wrapV: 1\n    wrapW: 1\n"
                       "  spriteSheet:\n    serializedVersion: 2\n" + _sprite_sheet(path) +
                       "    outline: []\n    physicsShape: []\n    bones: []\n    spriteID: \n"
                       "    internalID: 0\n    vertices: []\n    indices: \n    edges: []\n    weights: []\n"
                       "    secondaryTextures: []\n    nameFileIdTable: {}\n") + _FOOTER
    return head + "DefaultImporter:\n  externalObjects: {}\n" + _FOOTER


def verify_manifest(entries, label):
    seen = set()
    for name in entries:
        reason = deny_reason(name)
        if reason:
            raise ValueError("%s manifest: %s (%s)" % (label, name, reason))
        if name in seen:
            raise ValueError("%s manifest: duplicate %s" % (label, name))
        seen.add(name)
        source = d / name
        if source.is_symlink() or not source.is_file():
            raise ValueError("%s manifest: missing or symlinked %s" % (label, name))
        if not source.resolve().is_relative_to(d):
            raise ValueError("%s manifest: escapes root %s" % (label, name))
    return seen


def _destination(root: Path) -> Path:
    """Where this build goes.

    Builds used to land in the parent of the repository, which put a new
    `Afterglow-release-*` directory in $HOME every time the kit was built.
    They now land under `dist/` inside the repository, timestamped, and an
    explicit `--out` overrides it. Nothing existing is ever deleted.
    """
    if _OUT is not None:
        path = Path(_OUT).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = root / "dist" / stamp
    path.mkdir(parents=True, exist_ok=False)
    return path


def build():
    user = verify_manifest(USER_FILES, "USER")
    dev = verify_manifest(DEV_FILES, "DEV")
    if user & dev:
        raise ValueError("manifests overlap: %s" % sorted(user & dev))

    # The clean world scripts are exactly the C# under World/Assets. This check
    # is deliberately strict: a new script must be added to the manifest on
    # purpose, and an unmanifested script fails the build instead of shipping.
    scripts = [d / n for n in USER_FILES if n.startswith("World/Assets/") and n.endswith(".cs")]
    present = set((d / "World" / "Assets").rglob("*.cs"))
    if set(scripts) != present:
        raise ValueError(
            "Review the USER manifest script list in Tools/release.py before packaging. "
            "Unmanifested: %s" % sorted(str(p.relative_to(d)) for p in present - set(scripts))
        )

    dest = _destination(d)

# ---- nested Unity package --------------------------------------------
    package = dest / "Afterglow-World.unitypackage"
    with package.open("wb") as raw, gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as gz, \
            taropen(fileobj=gz, mode="w", format=GNU_FORMAT) as tar:
        for f in sorted(scripts + [d / n for n in WORLD_UI_ASSETS]):
            path = f.relative_to(d / "World").as_posix()
            guid = package_guid(path)
            meta = asset_meta(path, guid)
            folder = TarInfo(guid)
            folder.type = b"5"
            folder.mode = 0o755
            tar.addfile(folder)
            for name, data in (("asset", f.read_bytes()), ("asset.meta", meta.encode()), ("pathname", path.encode())):
                info = TarInfo(guid + "/" + name)
                info.size = len(data)
                tar.addfile(info, BytesIO(data))

    with taropen(package) as tar:
        dirs = [item.name for item in tar if item.isdir()]
        if len(dirs) != len(scripts) + len(WORLD_UI_ASSETS):
            raise ValueError("package entry count")
        for k in dirs:
            path = tar.extractfile(k + "/pathname").read().decode()
            if tar.extractfile(k + "/asset").read() != (d / "World" / path).read_bytes():
                raise ValueError(path)
            if k not in tar.extractfile(k + "/asset.meta").read().decode():
                raise ValueError(k)
            print("Unity archive matches", path)

    # ---- user ZIP --------------------------------------------------------
    bundle = dest / "Afterglow-Kit.zip"
    contents = {"Afterglow/" + n: (d / n).read_bytes() for n in USER_FILES}
    contents["Afterglow/World/" + package.name] = package.read_bytes()
    with zipfile.ZipFile(bundle, "w") as archive:
        for name, body in sorted(contents.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, body, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(bundle) as archive:
        if archive.testzip() is not None or archive.namelist() != sorted(contents):
            raise ValueError("ZIP verification failed")
        for name, body in contents.items():
            if archive.read(name) != body:
                raise ValueError(name)

    # The standalone page ships once, at the top level, already present in
    # USER_FILES. There is no second export loop: the lab page and the
    # development brief are DEV-only and must never reappear in a user artifact.

    digest = "".join(
        sha256(f.read_bytes()).hexdigest() + "  " + f.name + "\n" for f in sorted(dest.iterdir())
    )
    (dest / "SHA256SUMS.txt").write_text(digest, encoding="ascii")
    print("user manifest  %d files" % len(USER_FILES))
    print("dev manifest   %d files (not shipped)" % len(DEV_FILES))
    print("world scripts  %d" % len(scripts))
    print(dest)


if __name__ == "__main__":
    import argparse

    _OUT = None
    parser = argparse.ArgumentParser(description="Build the Afterglow kit.")
    parser.add_argument("--out", help="write the kit here instead of dist/<timestamp>")
    args = parser.parse_args()
    if args.out:
        _OUT = args.out
    build()