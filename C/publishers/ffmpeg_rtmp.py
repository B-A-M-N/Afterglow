"""Isolated libav publisher. Only descriptor numbers enter process arguments."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

from ..relay import read_config


def _read_all(fd: int) -> bytes:
    chunks = []
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _run(command: list, env: dict) -> int:
    """Run ffmpeg with its stderr discarded.

    ffmpeg prints the destination on failure, and the destination carries the
    per-session publish credential in its query string. That text has reached
    the operator's terminal, which is exactly the leak this worker exists to
    prevent. The exit status is the signal; the destination is not a
    diagnostic.
    """
    return int(subprocess.call(command, env=env, stderr=subprocess.DEVNULL))


def publish(credential_fd: int, config_fd: int, spawn=None) -> int:
    """Read the private configuration and push. Returns an exit status."""

    try:
        credential = _read_all(credential_fd).decode("utf-8", "replace").strip()
    except OSError as exc:
        print("afterglow-publisher: cannot read the credential: %s" % exc, file=sys.stderr)
        return 2
    if not credential:
        print("afterglow-publisher: the credential channel was empty", file=sys.stderr)
        return 2
    try:
        config = read_config(config_fd, credential.encode())
    except Exception as exc:  # noqa: BLE001 - any framing or auth failure stops here
        print("afterglow-publisher: %s" % exc, file=sys.stderr)
        return 2
    push = config.get("push", "")
    if not push or "://" not in push:
        print("afterglow-publisher: the configuration carried no usable destination",
              file=sys.stderr)
        return 2
    # RTMP carries FLV. A local file sink cannot: the FLV muxer buffers until
    # close, so nothing is decodable until the cast has already ended. The
    # container follows the destination.
    muxer = "flv" if push.lower().startswith(("rtmp://", "rtmps://")) else "mpegts"
    # The injected offline transport is retained for testing only.
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
    from ..preflight import find_ffmpeg
    command = [
        find_ffmpeg() or "ffmpeg", "-hide_banner", "-loglevel", "error",
        # A gate restarts the publisher against the same destination, so an
        # existing file must be replaced rather than refused.
        "-y",
        "-i", "pipe:0",
        "-c", "copy",
        "-f", muxer,
        push,
    ]
    if spawn is not None:
        return int(spawn(command, env=env))  # injected transport for offline tests
    try:
        import av
        av.logging.set_level(av.logging.PANIC)
        class _PipeReader:
            def __init__(self, stream):
                self._stream = stream
            def read(self, size=-1):
                return self._stream.read(size)
        with av.open(_PipeReader(sys.stdin.buffer), mode="r", buffer_size=2048, options={"analyzeduration":"500000","probesize":"256000"}) as src:
            opts = {"tls_verify":"1"} if push.startswith("rtmps://") else {}
            with av.open(push, "w", format=muxer, options=opts, timeout=(8, 8)) as output:
                tracks = {st.index: output.add_stream_from_template(st) for st in src.streams}
                for pkt in src.demux():
                    if pkt.dts is not None:
                        pkt.stream = tracks[pkt.stream.index]
                        output.mux(pkt)
        return 0
    except Exception as exc:
        print("Publisher failed", type(exc).__name__, file=sys.stderr)
        return 2


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="afterglow-publisher")
    parser.add_argument("--credential-fd", type=int, required=True)
    parser.add_argument("--config-fd", type=int, required=True)
    args = parser.parse_args(argv)
    if os.name=="nt":
        import msvcrt
        args.credential_fd=msvcrt.open_osfhandle(args.credential_fd,os.O_RDONLY|os.O_BINARY)
        args.config_fd=msvcrt.open_osfhandle(args.config_fd,os.O_RDONLY|os.O_BINARY)
    return publish(args.credential_fd, args.config_fd)


if __name__ == "__main__":
    sys.exit(main())