"""Page-side capture scripts, refusal reasons, frame inspection and the capture guard."""
from __future__ import annotations

import time
from typing import Dict

_FRAME_PROBE_JS = r"""() => {
  const visible = (v) => {
    const r = v.getBoundingClientRect();
    return v.getClientRects().length > 0 && r.width >= 64 && r.height >= 64;
  };
  const videos = [...document.querySelectorAll("video")];
  const eligible = videos.filter((v) => visible(v) && v.readyState >= 2 && v.videoWidth > 0);
  const playing = eligible.filter((v) => !v.paused && !v.ended);
  const drm = eligible.some((v) => !!v.mediaKeys);
  return {
    fullscreen: !!document.fullscreenElement,
    eligible: eligible.length,
    playing: playing.length,
    drm,
  };
}"""


# Executed in a Chromium isolated world. The page never gets a Python binding,
# a capture handle, the viewer URL or a desktop/microphone permission.
_BEGIN = r"""
(async () => {
 // A streaming page routinely carries hidden 0x0 preload or trailer videos
 // beside the real player. Requiring exactly one video in the DOM refused a
 // page that had one playable video and one hidden element, which is most of
 // them. What matters is that exactly one *visible, loaded* video is playing.
 const visible = v => {
   const r = v.getBoundingClientRect();
   return v.getClientRects().length > 0 && r.width >= 64 && r.height >= 64;
 };
 const eligible = [...document.querySelectorAll("video")]
   .filter(v => visible(v) && v.readyState >= 2 && v.videoWidth > 0);
 if (eligible.length === 0) return {ok:false, reason:"no_visible_video"};
 const playing = eligible.filter(v => !v.paused && !v.ended);
 if (playing.length > 1) return {ok:false, reason:"multiple_videos"};
 const v = playing.length === 1 ? playing[0] : eligible[0];
 if (v.mediaKeys) return {ok:false, reason:"drm_protected"};
 const original = v.currentSrc;
 if (!original || v.srcObject) return {ok:false, reason:"cross_origin"};
 const full = document.fullscreenElement;
 let stream;
 try { stream = v.captureStream(); } catch (_) { return {ok:false, reason:"cross_origin"}; }
 if (stream.getVideoTracks().length !== 1) {
   stream.getTracks().forEach(t=>t.stop());
   return {ok:false, reason:"no_video"};
 }
 if (stream.getAudioTracks().length !== 1) {
   // The picture is fine; the audio is what is missing. Stop the video track
   // too, or a capture that was refused leaves a live track behind.
   stream.getTracks().forEach(t=>t.stop());
   return {ok:false, reason:"no_audio"};
 }
 // What was on the page when the capture began. A video injected later is a
 // new surface the wearer never agreed to share, and it is the case the
 // privacy check's "second video" gate exercises.
 const initialCount = document.querySelectorAll("video").length;
 const rec = new MediaRecorder(stream,{mimeType:"video/webm;codecs=vp8,opus", videoBitsPerSecond:3000000});
 const chunks=[];
 let bad=false;
 const stop=()=>{bad=true; if(rec.state!=="inactive")rec.stop()};
 for(const event of ["emptied","encrypted","pause","ended","error","abort"])
     v.addEventListener(event,stop,{once:true});
 for(const t of stream.getTracks()) t.addEventListener("ended",stop,{once:true});
 rec.onerror=stop;
 rec.ondataavailable=e=>{if(chunks.length>=12 || e.data.size>2097152)stop();else chunks.push(e.data)};
 globalThis.readPacket=async()=>{
   const now=[...document.querySelectorAll("video")]
     .filter(x=>visible(x) && x.readyState>=2 && x.videoWidth>0);
   // The element captured at the start is still the one being shared. If it
   // went away, was replaced, or a *new* video was injected, the frame that
   // arrives next belongs to a surface the wearer never agreed to share.
   const injected = document.querySelectorAll("video").length > initialCount;
   const another = now.some(x => x !== v && !x.paused && !x.ended);
   if(bad || v.mediaKeys || v.srcObject || !v.isConnected || v.currentSrc!==original ||
      v.ended || v.paused || injected || another ||
      (full && document.fullscreenElement!==full) || stream.getTracks().some(t=>t.readyState!=="live" || t.muted))
      return null;
   if(!chunks.length)return "";
   const data=new Uint8Array(await chunks.shift().arrayBuffer());
   let result="";
   for(let i=0;i<data.length;i+=8192)result+=String.fromCharCode(...data.subarray(i,i+8192));
   return btoa(result);
 };
 globalThis.endPacket=()=>{stop();stream.getTracks().forEach(t=>t.stop());v.pause()};
 await v.play();
 rec.start(160);
 return {ok:true}
})()
"""


# What each refusal means, in words a host can act on. "It did not work" is
# not a usable answer when the fix is "unmute the video" or "pause the other
# player on the page".
_REASONS = {
    "no_visible_video": "No playable video detected yet. Start playback in Chromium first.",
    "not_playing": "Start playback first in Chromium before sharing.",
    "multiple_videos": "Pause other videos on the page so only one is active.",
    "drm_protected": "This source uses protected playback (DRM/EME) and cannot be captured.",
    "no_audio": "The video has no capturable audio track (check if it is muted or cross-origin).",
    "cross_origin": "Browser cross-origin restrictions blocked capturing this element.",
    "no_video": "The page exposed no capturable video track.",
    "fullscreen_required": "Fullscreen the video in Chromium first, then press Share video.",
    "frame_uninspectable": "Could not verify an embedded player frame safely.",
    "track_lost": "Video or audio track stopped during capture.",
    "tab_capture_failed": "Browser tab capture could not start for this tab.",
}


def _inspect_frames(page) -> Dict[str, object]:
    """Check main frame and all child iframes (including cross-origin OOPIFs).

    Records visible (>= 64x64) HTTP(S) frames that fail evaluation so callers
    can fail closed without false-positiving on hidden 0x0/1x1 tracking iframes.
    """
    fullscreen = False
    eligible = 0
    playing = 0
    drm = False
    uninspectable = 0
    for frame in list(page.frames):
        try:
            detached = frame.is_detached()
        except Exception:
            detached = False
        if detached:
            continue
        try:
            info = frame.evaluate(_FRAME_PROBE_JS) or {}
        except Exception:
            try:
                f_url = frame.url or ""
            except Exception:
                f_url = ""
            if f_url.startswith(("http://", "https://")):
                try:
                    el = frame.frame_element()
                    box = el.bounding_box() if el is not None else None
                    if box is None or box.get("width", 0) < 64 or box.get("height", 0) < 64:
                        continue
                except Exception:
                    pass
                uninspectable += 1
            continue
        if info.get("fullscreen"):
            fullscreen = True
        eligible += int(info.get("eligible") or 0)
        playing += int(info.get("playing") or 0)
        if info.get("drm"):
            drm = True
    return {
        "fullscreen": fullscreen,
        "eligible": eligible,
        "playing": playing,
        "drm": drm,
        "uninspectable": uninspectable,
    }


class ElementCapture:
    def __init__(self):
        import os, threading
        self.reader, self.writer = os.pipe()
        self.done = threading.Event()
        self.connected = threading.Event()
        self.beat = time.monotonic()
        # Set by the recorder when the page refuses, so the caller can say why.
        self.reason = ""

    def valid(self):
        return not self.done.is_set() and time.monotonic()-self.beat < 1.25

    def cancel(self):
        self.done.set()

    pause = cancel

    def connect(self):
        self.connected.set()
