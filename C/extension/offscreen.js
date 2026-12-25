// Captures only the single tab stream authorized by Afterglow's host process.
let recorder = null;
let stream = null;
let chunks = [];
let active = false;
let failed = false;
let failReason = "";
const muteTimers = new Set();

function clearMuteTimers() {
  for (const id of muteTimers) {
    try {
      clearTimeout(id);
    } catch (_) {}
  }
  muteTimers.clear();
}

function stopAll() {
  active = false;
  clearMuteTimers();
  chunks = [];
  if (recorder) {
    try {
      if (recorder.state !== "inactive") recorder.stop();
    } catch (_) {}
    recorder = null;
  }
  if (stream) {
    for (const track of stream.getTracks()) {
      try {
        track.stop();
      } catch (_) {}
    }
    stream = null;
  }
}

function failCapture(reason) {
  failed = true;
  failReason = reason || "track_lost";
  stopAll();
}

async function encodeChunk(blob) {
  const data = new Uint8Array(await blob.arrayBuffer());
  let out = "";
  for (let i = 0; i < data.length; i += 8192) {
    out += String.fromCharCode(...data.subarray(i, i + 8192));
  }
  return btoa(out);
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.target !== "offscreen") return false;

  if (msg.type === "start") {
    (async () => {
      stopAll();
      failed = false;
      failReason = "";
      try {
        const maxW = msg.width || 1280;
        const maxH = msg.height || 720;
        const maxFps = msg.fps || 30;
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            mandatory: {
              chromeMediaSource: "tab",
              chromeMediaSourceId: msg.streamId,
            },
          },
          video: {
            mandatory: {
              chromeMediaSource: "tab",
              chromeMediaSourceId: msg.streamId,
              maxWidth: maxW,
              maxHeight: maxH,
              maxFrameRate: maxFps,
            },
          },
        });
        if (stream.getVideoTracks().length !== 1) {
          stopAll();
          sendResponse({ ok: false, reason: "no_video" });
          return;
        }
        if (stream.getAudioTracks().length !== 1) {
          stopAll();
          sendResponse({ ok: false, reason: "no_audio" });
          return;
        }
        for (const track of stream.getTracks()) {
          let pendingMute = null;
          track.addEventListener("ended", () => {
            failCapture("track_lost");
          }, { once: true });
          track.addEventListener("mute", () => {
            if (pendingMute) {
              clearTimeout(pendingMute);
              muteTimers.delete(pendingMute);
            }
            const timerId = setTimeout(() => {
              muteTimers.delete(timerId);
              if (pendingMute === timerId) pendingMute = null;
              if (active && track.muted) {
                failCapture("track_lost");
              }
            }, 1500);
            pendingMute = timerId;
            muteTimers.add(timerId);
          });
          track.addEventListener("unmute", () => {
            if (pendingMute) {
              clearTimeout(pendingMute);
              muteTimers.delete(pendingMute);
              pendingMute = null;
            }
          });
        }
        recorder = new MediaRecorder(stream, {
          mimeType: "video/webm;codecs=vp8,opus",
          videoBitsPerSecond: 3000000,
        });
        recorder.onerror = () => {
          failCapture("track_lost");
        };
        recorder.ondataavailable = (ev) => {
          if (!active || failed) return;
          if (!ev.data || ev.data.size === 0) return;
          if (chunks.length >= 16 || ev.data.size > 4194304) {
            failCapture("track_lost");
            return;
          }
          chunks.push(ev.data);
        };
        active = true;
        recorder.start(160);
        sendResponse({ ok: true });
      } catch (err) {
        failCapture("tab_capture_failed");
        sendResponse({ ok: false, reason: "tab_capture_failed", detail: String(err) });
      }
    })();
    return true;
  }

  if (msg.type === "read") {
    (async () => {
      if (failed || !active || !stream) {
        sendResponse({ done: true, reason: failReason || "track_lost" });
        return;
      }
      if (stream.getTracks().some((t) => t.readyState !== "live")) {
        failCapture("track_lost");
        sendResponse({ done: true, reason: "track_lost" });
        return;
      }
      if (!chunks.length) {
        sendResponse({ done: false, chunk: "" });
        return;
      }
      const next = chunks.shift();
      try {
        const b64 = await encodeChunk(next);
        sendResponse({ done: false, chunk: b64 });
      } catch (_) {
        failCapture("track_lost");
        sendResponse({ done: true, reason: "track_lost" });
      }
    })();
    return true;
  }

  if (msg.type === "stop") {
    stopAll();
    sendResponse({ ok: true });
    return false;
  }

  return false;
});
