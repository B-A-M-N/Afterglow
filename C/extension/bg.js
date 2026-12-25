// Service worker coordinator for Afterglow's managed tab capture.
async function ensureOffscreen() {
  if (await chrome.offscreen.hasDocument()) return;
  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["USER_MEDIA"],
    justification: "Capture the single approved fullscreen tab for Afterglow cast",
  });
}

globalThis.agStartCapture = async (opts) => {
  const options = opts || {};
  const tabs = await chrome.tabs.query({});
  let tab = null;
  if (options.url) {
    tab = tabs.find((t) => t.url === options.url);
  }
  if (!tab) {
    tab = tabs.find((t) => t.active && t.url && t.url.startsWith("https://"))
       || tabs.find((t) => t.url && t.url.startsWith("https://"))
       || tabs[0];
  }
  if (!tab || typeof tab.id !== "number") {
    return { ok: false, reason: "no_visible_video" };
  }
  let streamId;
  try {
    streamId = await new Promise((resolve, reject) => {
      chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id }, (id) => {
        if (chrome.runtime.lastError) reject(chrome.runtime.lastError.message);
        else if (!id) reject("empty stream id");
        else resolve(id);
      });
    });
  } catch (err) {
    return { ok: false, reason: "tab_capture_failed", detail: String(err) };
  }
  await ensureOffscreen();
  return await chrome.runtime.sendMessage({
    target: "offscreen",
    type: "start",
    streamId,
    width: options.width || 1280,
    height: options.height || 720,
    fps: options.fps || 30,
  });
};

globalThis.agReadPacket = async () => {
  try {
    return await chrome.runtime.sendMessage({ target: "offscreen", type: "read" });
  } catch (_) {
    return { done: true };
  }
};

globalThis.agStopCapture = async () => {
  try {
    return await chrome.runtime.sendMessage({ target: "offscreen", type: "stop" });
  } catch (_) {
    return { ok: true };
  }
};
