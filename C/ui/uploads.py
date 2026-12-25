"""Video upload staging for the host console: extension/size checks and atomic .part writes."""
import os
import tempfile
from pathlib import Path

from .controller import VIDEO_EXTENSIONS

MAX_UPLOAD_BYTES = 64 * 1024 ** 3
UPLOAD_CHUNK = 1024 * 1024


def stage_upload(library: str, filename: str, stream, length: int):
    safe = Path((filename or "").replace("\\", "/")).name
    if safe in ("", ".", "..") or not safe.lower().endswith(VIDEO_EXTENSIONS):
        return {"ok": False, "status": 400, "error": "Only video files (.mp4, .mkv, .webm, .mov, .m4v) can be added."}
    if length is None or length < 0 or length > MAX_UPLOAD_BYTES:
        return {"ok": False, "status": 413, "error": "File size is invalid or too large."}
    dest = Path(library) / safe
    if dest.exists():
        stem, ext = dest.stem, dest.suffix
        n = 2
        while dest.exists():
            dest = Path(library) / f"{stem} ({n}){ext}"
            n += 1
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".upload-", suffix=".part", dir=library)
    remaining = length
    try:
        with os.fdopen(tmp_fd, "wb") as handle:
            while remaining > 0:
                chunk = stream.read(min(UPLOAD_CHUNK, remaining))
                if not chunk:
                    raise ValueError("Upload ended early.")
                handle.write(chunk)
                remaining -= len(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(dest))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        return {"ok": False, "status": 400, "error": "Upload did not complete."}
    return {"ok": True, "path": str(dest.resolve()), "name": dest.name}
