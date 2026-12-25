"""Independent verification of a built Afterglow user artifact.

Usage: python3 Tools/release_test.py PATH/Afterglow-Kit.zip [--scene PATH.unity]

Exit 0 pass, 1 findings, 2 incomplete (input error or a required check that
could not run).

The build and this test are separate programs on purpose. A builder that
certifies its own output cannot detect a manifest that drifted.
"""
import io
import re
import sys
import tarfile
import zipfile
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release  # manifests only; importing does not build

ROOT = release.d
PACKAGE = "Afterglow-World.unitypackage"

# A user artifact must not bind to a third-party service, a lab relay, or a
# local preview server. Each of these is a review item, not proof of anything
# by itself; together they are the boundary this test enforces.
FORBIDDEN = (
    ("legacy-browser", r"nya[.]llc"),
    ("legacy-movies", r"vr-m[.]net|VRMovie|Popcorn Palace"),
    ("external-search", r"yts[.]foulfoxhacks[.]dev|u2b[.]cx"),
    ("test-relay", r"free[.]nyst[.]live|AG_TEST_VIEW|roomTestFeed"),
    ("lab-browser", r"fmhy|\bFMHY\b"),
    ("mediaui-package", r"gay[.]arti[.]mediaui|Afterglow MediaUI|\bMediaUI\b"),
    ("log-commands", r"AGRoom:|output_log_"),
    ("lab-preview", r"127[.]0[.]0[.]1:18975"),
)
FORBIDDEN = tuple((k, re.compile(v.encode(), re.I)) for k, v in FORBIDDEN)

SECRETS = (
    ("private-key", rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("bearer", rb"(?i)\bBearer[ ]+[A-Za-z0-9\-_.]{16,}"),
    ("aws-key", rb"AKIA[0-9A-Z]{16}"),
    ("assignment", rb"(?i)(api[_-]?key|secret|token|password|passwd|credential|push[_-]?key)"
                   rb"[ ]*[:=][ ]*[\"'][A-Za-z0-9_\-/+=]{16,}[\"']"),
)
SECRETS = tuple((k, re.compile(v)) for k, v in SECRETS)

# Absolute URLs a companion source may contain. Everything else is a finding:
# a start page, a default feed or a relay endpoint must be configured by the
# user, never compiled in.
ALLOWED_URLS = (
    "https://www.youtube.com/",
    "https://youtu.be/",
)


class Result:
    def __init__(self):
        self.failures = []
        self.notes = []
        self.incomplete = []

    def fail(self, check, detail):
        self.failures.append((check, detail))
        print("FAIL  %-22s %s" % (check, detail))

    def note(self, text):
        self.notes.append(text)
        print("note  " + text)

    def skip(self, check, why):
        self.incomplete.append((check, why))
        print("SKIP  %-22s %s" % (check, why))


def check_publisher_uris(name, body, res):
    """A protocol name is not a destination; a concrete push host is.

    The companion has to name RTMP to validate a profile, and the example
    configuration has to show the shape. Neither is a compiled-in destination.
    A real host is.
    """
    for match in re.finditer(rb"rtmps?://([^\s\"'<>/]+)", body):
        host = match.group(1).decode("utf-8", "replace").lower().split(":")[0]
        if host.endswith((".invalid", ".example", ".test", ".localhost")):
            continue
        if host in ("localhost", "127.0.0.1", "::1"):
            continue
        res.fail("publisher-uri", "%s  concrete push host" % name)


def scan(name, body, res, text=False):
    """Forbidden markers and secret shapes in one shipped payload.

    The compiled-in-default check runs only on companion code. A URL in the
    player page or the docs is prose or a hyperlink; a URL in a module is
    somewhere the program would start without being asked.
    """
    for key, pattern in FORBIDDEN:
        n = len(pattern.findall(body))
        if n:
            res.fail("forbidden:" + key, "%s  matches=%d" % (name, n))
    for key, pattern in SECRETS:
        n = len(pattern.findall(body))
        if n:
            res.fail("secret:" + key, "%s  matches=%d" % (name, n))
    check_publisher_uris(name, body, res)
    if text:
        for m in sorted(set(re.findall(rb"https?://[^\s\"'<>)\\\\]+", body))):
            url = m.decode("utf-8", "replace")
            if "%" in url:
                # A format template, not a destination.
                continue
            if url.startswith(("http://127.0.0.1", "https://127.0.0.1", "http://localhost")):
                continue
            # A reserved TLD cannot resolve. It is a placeholder in a prompt or
            # an example, not a destination, and RFC 2606 set it aside for
            # exactly this.
            host = url.split("://", 1)[1].split("/", 1)[0].split(":")[0].lower()
            if host.endswith((".invalid", ".example", ".test", ".localhost")):
                continue
            if any(url.startswith(a) for a in ALLOWED_URLS):
                continue
            res.fail("url-default", "%s  %s" % (name, url))


def check_zip(path, res):
    expected = {"Afterglow/" + n for n in release.USER_FILES}
    expected.add("Afterglow/World/" + PACKAGE)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if z.testzip() is not None:
            res.fail("zip-integrity", path.name)
            return None
        if sorted(names) != sorted(expected):
            res.fail("zip-paths", "missing=%s extra=%s" % (
                sorted(expected - set(names)), sorted(set(names) - expected)))
        for name in names:
            body = z.read(name)
            if name.endswith("/" + PACKAGE):
                continue
            local = ROOT / name[len("Afterglow/"):]
            if not local.is_file():
                res.fail("zip-bytes", "%s has no source" % name)
            elif local.read_bytes() != body:
                res.fail("zip-bytes", name)
            scan(name, body, res, text=name.endswith(".py"))
        inner = z.read("Afterglow/World/" + PACKAGE) if "Afterglow/World/" + PACKAGE in names else None
    if inner is None:
        res.fail("zip-package", "nested %s missing" % PACKAGE)
        return None
    res.note("nested package: %d bytes, sha256 %s" % (len(inner), sha256(inner).hexdigest()[:13]))
    return inner


def check_package(inner, res):
    """Exact paths, exact bytes, path-derived GUIDs, no extra entries."""
    scripts = sorted(n for n in release.USER_FILES
                     if n.startswith("World/Assets/") and n.endswith(".cs"))
    ui_assets = sorted(release.WORLD_UI_ASSETS)
    for n in ui_assets:
        if n not in release.USER_FILES:
            res.fail("pkg-ui-manifest", n + " is packaged but not in USER_FILES")
        if not n.startswith("World/Assets/Afterglow/UI/"):
            res.fail("pkg-ui-manifest", n + " is outside World/Assets/Afterglow/UI/")
    want = {n[len("World/"):] for n in scripts + ui_assets}
    import uuid
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(inner), mode="r:gz") as t:
        for member in t:
            if member.isdir():
                if member.name in seen:
                    res.fail("pkg-entry", "duplicate folder " + member.name)
                seen.add(member.name)
                continue
            if not member.isfile():
                res.fail("pkg-entry", "non-regular entry " + member.name)
                continue
            parts = member.name.split("/")
            if len(parts) != 2 or parts[1] not in ("asset", "asset.meta", "pathname"):
                res.fail("pkg-entry", "unexpected " + member.name)
                continue
            seen.add(member.name)
            if parts[1] != "pathname":
                continue
            path = t.extractfile(member).read().decode()
            if path not in want:
                res.fail("pkg-path", path)
                continue
            guid = uuid.uuid5(uuid.NAMESPACE_URL, "Afterglow/0.1/" + path).hex
            if parts[0] != guid:
                res.fail("pkg-guid", path)
            asset = t.extractfile(guid + "/asset").read()
            if asset != (ROOT / "World" / path).read_bytes():
                res.fail("pkg-bytes", path)
            meta = t.extractfile(guid + "/asset.meta").read().decode()
            if "guid: " + guid not in meta:
                res.fail("pkg-meta", path)
            importer = {".cs": "MonoImporter:", ".shader": "ShaderImporter:", ".png": "TextureImporter:",
                        ".ttf": "TrueTypeFontImporter:", ".txt": "DefaultImporter:"}.get(Path(path).suffix)
            if importer is None or importer not in meta:
                res.fail("pkg-meta-importer", path)
            if path.endswith(".png"):
                missing = [n for n in release.ICON_NAMES if "name: " + n + "\n" not in meta]
                if missing:
                    res.fail("pkg-icon-sprites", "missing %s" % missing)
            scan("pkg:" + path, asset, res)
    got = set()
    with tarfile.open(fileobj=io.BytesIO(inner), mode="r:gz") as t:
        for m in t:
            if m.isfile() and m.name.endswith("/pathname"):
                got.add(t.extractfile(m).read().decode())
    if got != want:
        res.fail("pkg-paths", "missing=%s extra=%s" % (sorted(want - got), sorted(got - want)))
    res.note("unity package: %d scripts + %d UI assets, path-derived GUIDs verified" % (len(scripts), len(ui_assets)))


def check_scene(path, res):
    """The assembled scene, after save and reopen, must be the clean one.

    Unity serializes a MonoBehaviour by script GUID and a GameObject by name.
    Counting class names reads zero on a correct scene, so the component counts
    come from the same path-derived GUID scheme the builder uses.
    """
    import uuid
    text = Path(path).read_text(errors="replace")

    def guid(rel):
        return uuid.uuid5(uuid.NAMESPACE_URL, "Afterglow/0.1/" + rel).hex

    def count(pattern):
        return len(re.findall(pattern, text))

    expected = (
        ("session", guid("Assets/Afterglow/AfterglowRoomSession.cs"), 1),
        ("view", guid("Assets/Afterglow/AfterglowView.cs"), 1),
        ("listener", guid("Assets/Afterglow/AfterglowPlayback.cs"), 1),
    )
    for label, g, want in expected:
        n = count(r"guid: " + g)
        if n != want:
            res.fail("scene-" + label, "script guid count=%d want=%d" % (n, want))

    for label, pattern, want in (
        ("eventsystem", r"m_Name: EventSystem", 1),
        ("input-field", r"m_Name: Viewing link", 1),
        # Single smart Play button replaces the old PlayDirect + WatchCast pair.
        ("button-play", r"m_Name: Play\n", 1),
        ("button-legacy-play", r"m_Name: PlayDirect", 0),
        ("button-cast", r"m_Name: WatchCast", 0),
        ("button-stop", r"m_Name: StopRoom", 1),
        # Retry sits inside the Settings popover, off the primary dock.
        ("button-retry", r"m_Name: Retry", 1),
    ):
        # Exact, not a minimum. A second EventSystem or a duplicated control is
        # a defect, and a minimum would accept it.
        n = count(pattern)
        if n != want:
            res.fail("scene-" + label, "count=%d want=%d" % (n, want))

    # The panels are canvases by design, so this one is a floor, not a count.
    if count(r"--- !u!223 ") < 1:
        res.fail("scene-canvas", "no canvas")

    for label, pattern in (
        ("auto-submit", r"OnURLChanged"),
        ("lab-relay", r"roomTestFeed"),
        ("test-view", r"AG_TEST_VIEW"),
    ):
        n = count(pattern)
        if n:
            res.fail("scene-" + label, "matches=%d" % n)

    urls = re.findall(r"https?://[^\s\"'<>]+", text)
    if urls:
        # The count, never the value. A finding must not echo a link that may
        # be a bearer URL.
        res.fail("scene-url-default", "%d embedded URL(s)" % len(urls))

    res.note("scene audit ran on %s" % Path(path).name)


def check_preflight(zip_path, res):
    """Supplemental only: the supplied preflight lists review items.

    Its result is reported as what it is. Zero findings, review items and an
    incomplete scan are three different outcomes, and an exit code this tool
    does not know is a failure to establish a result, not a pass.
    """
    tool = ROOT / "Tools" / "release_check.py"
    if not tool.is_file():
        res.skip("preflight", "Tools/release_check.py not present")
        return
    import subprocess
    inner = Path(zip_path).parent / PACKAGE
    targets = [str(zip_path)] + ([str(inner)] if inner.is_file() else [])
    try:
        proc = subprocess.run([sys.executable, str(tool), *targets],
                              capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        res.skip("preflight", "could not run: %s" % exc)
        return
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    for line in lines:
        res.note("preflight: " + line)
    if proc.returncode == 0:
        res.note("preflight: no findings")
    elif proc.returncode == 1:
        res.note("preflight: %d review item(s), informational" % max(len(lines), 1))
    elif proc.returncode == 2:
        res.skip("preflight", "incomplete scan")
    else:
        res.skip("preflight", "unexpected exit code %d" % proc.returncode)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 2
    zip_path = Path(argv[0])
    scene = None
    if "--scene" in argv:
        i = argv.index("--scene")
        if i + 1 >= len(argv):
            print("--scene requires a path")
            return 2
        scene = Path(argv[i + 1])
    if not zip_path.is_file():
        print("no such artifact: %s" % zip_path)
        return 2
    res = Result()
    inner = check_zip(zip_path, res)
    if inner is not None:
        check_package(inner, res)
    if scene is not None:
        check_scene(scene, res)
    else:
        res.skip("scene", "no --scene given; the assembled scene needs a Unity build "
                          "and cannot be certified from the package alone")
    check_preflight(zip_path, res)

    print()
    print("findings=%d  skipped=%d" % (len(res.failures), len(res.incomplete)))
    if res.incomplete:
        return 2
    return 1 if res.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))