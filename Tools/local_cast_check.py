"""Real-pipeline check against a local sink.

Exercises the shipped encoder, the shipped publisher worker (real spawn, real
credential descriptor, real authenticated configuration descriptor, minimal
environment) and the shipped probe, against a local file sink. The only hop
this does not exercise is the RTMP ingest, because it needs no relay and no
credential.

What it proves, in order:

  * the waiting card encodes and the receiver decodes advancing frames and
    audio from the viewing URL, independently of the encoder;
  * a title goes live on that link and decodes;
  * a second title on the SAME link decodes differently, so the link carries
    the cast rather than a frozen frame;
  * the viewing URL does not change across titles;
  * the encoder never sees a display or microphone capture device;
  * stop revokes the route, retires the identifier, and the next open returns
    a different one.

It does NOT prove a provider allocates a route, authenticates a viewer, or
revokes over the network. That needs a real relay and credentials.

Usage: python3 Tools/local_cast_check.py [--keep]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from C.encoders.ffmpeg import EncoderConfig, FFmpegEncoder  # noqa: E402
from C.probe import FfprobeMediaProbe  # noqa: E402
from C.program import MediaSource, Phase, Program  # noqa: E402
from C.relay import OperatorRelay, RelayProfile  # noqa: E402
from C.route import RoutePolicy  # noqa: E402

FAILURES = []


def check(condition, name, detail=""):
    print("%-4s %-52s %s" % ("ok" if condition else "FAIL", name, detail))
    if not condition:
        FAILURES.append(name)


def make_title(path, source, seconds=4):
    """An authorized source: generated here, not captured from anywhere."""
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", source,
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
         "-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path],
        check=True)
    return path


def frame_hash(url):
    """One decoded frame from the viewing URL, as a digest."""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", url,
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, timeout=60)
    if out.returncode != 0 or not out.stdout:
        return None
    return hashlib.sha256(out.stdout).hexdigest()[:16]


def main(argv):
    keep = "--keep" in argv
    root = tempfile.mkdtemp(prefix="afterglow-local-cast-")
    cast = os.path.join(root, "cast")
    os.makedirs(cast)
    # The view path is a different spelling of the same file, which is what a
    # relay that serves what it receives looks like.
    os.symlink(cast, os.path.join(root, "view"))
    try:
        profile = RelayProfile(
            name="local-sink",
            view_template="file://%s/view/{session}.ts" % root,
            publish_template="file://%s/cast/{session}.ts" % root,
            credential_service="afterglow-local",
            credential_user="test",
            lifetime=600,
            publisher=("python3", "-m", "C.publishers.ffmpeg_rtmp"),
            revoke_template="",
        )
        relay = OperatorRelay(
            profile,
            RoutePolicy(True, True, True, True),
            credential=lambda: "local-test-credential",
            revoker=lambda session_id: True,
            watchdog=False,
        )
        probe = FfprobeMediaProbe(
            lambda: relay.session.view_url if relay.session is not None else "",
            timeout=25, min_frames=3)
        encoder = FFmpegEncoder(EncoderConfig(width=640, height=360, fps=30,
                                              video_bitrate="600k"))
        program = Program(encoder, relay, probe, ready_timeout=30)

        print("-- waiting card")
        program.start()
        check(program.phase == Phase.READY, "card reaches ready", program.phase.value)
        check(not program.view()["published"], "ready is not published")
        check(relay.ready(), "the publisher is running")
        check(relay.session is not None, "a viewing session was allocated")
        link = relay.session.view_url
        check(probe.frames(), "the receiver decodes advancing frames")
        check(probe.audio(), "the receiver decodes audio")

        # No capture device anywhere in the encoder's command line.
        for source in (None, MediaSource("x", "file", True)):
            command = " ".join(encoder.command(source))
            check(not any(flag in command for flag in
                          ("x11grab", "pulse", "avfoundation", "gdigrab", "dshow")),
                  "no display or microphone capture for %s" % (source or "the card"))

        first = make_title(os.path.join(root, "title-one.mp4"),
                           "testsrc2=size=640x360:rate=30")
        second = make_title(os.path.join(root, "title-two.mp4"),
                            "smptebars=size=640x360:rate=30")

        print("-- title one")
        program.go_live(MediaSource(first, "file", True, "Title one"))
        check(program.phase == Phase.LIVE, "title one goes live", program.phase.value)
        check(program.view()["published"], "title one is published")
        check(relay.session.view_url == link, "the viewing link is unchanged")
        time.sleep(1.0)
        hash_one = frame_hash(link)
        check(hash_one is not None, "title one decodes", hash_one or "no frame")

        print("-- gate, then title two on the same link")
        program.gate("title end")
        check(program.phase == Phase.READY, "the gate returns to ready", program.phase.value)
        check(not program.view()["published"], "the gate stops publishing")
        program.go_live(MediaSource(second, "file", True, "Title two"))
        check(program.phase == Phase.LIVE, "title two goes live", program.phase.value)
        check(relay.session.view_url == link, "the link still has not changed")
        time.sleep(1.0)
        hash_two = frame_hash(link)
        check(hash_two is not None, "title two decodes", hash_two or "no frame")
        check(hash_one != hash_two, "the link carries the cast, not a frozen frame",
              "%s -> %s" % (hash_one, hash_two))

        print("-- stop")
        report = program.stop()
        check(report.revoked_route, "the route was revoked", str(report.revoked_route))
        check(report.stopped_publisher, "the publisher was stopped")
        check(program.route_id is None, "the route id was cleared")
        check(relay.session is None, "the session was cleared")
        again = relay.open(None)
        check(again.session_id != relay._retired and
              again.view_url != link, "a new cast gets a new link")
        relay.close()
        print("\n%s" % ("PASS" if not FAILURES else "FAIL: " + ", ".join(FAILURES)))
        return 0 if not FAILURES else 1
    finally:
        if "program" in locals():
            program.stop()
        if "probe" in locals():
            probe.close()
        if "relay" in locals():
            relay.close()
        if keep:
            print("kept %s" % root)
        else:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))