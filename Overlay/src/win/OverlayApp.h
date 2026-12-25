// Afterglow overlay — the Windows application object.
//
// Owns the OpenVR overlay, the D3D11 texture, the off-screen browser, the
// controller input and the media picker. Constructed on the main thread and
// updated once per frame.
//
// The panel's placement maths lives in core/Panel.h and is shared with the
// Linux test target. Nothing in this file does geometry; it wires the portable
// decisions to the Windows APIs.
#pragma once

#include "../core/MediaScope.h"
#include "../core/Panel.h"
#include "../core/Interaction.h"
#include "../core/FrameMailbox.h"

#include <openvr.h>

#include <chrono>
#include <memory>
#include <string>

namespace ag {

class CefPlayer;
class D3D11Texture;
class MediaPicker;
class SteamVRInput;

class OverlayApp {
  public:
    OverlayApp();
    ~OverlayApp();

    // Initialise OpenVR, D3D11 and CEF. Returns false and fills `error` with
    // an actionable sentence on failure. Partial failure cleans up after
    // itself, so start() can be retried.
    bool start(void* sandbox_info, std::string& error);

    // One frame: poll input, apply the panel decision, render, submit.
    void frame();

    // Shut down in reverse order of start(). Safe to call when not running.
    void stop();

    bool running() const { return running_; }
    const Panel& panel() const { return panel_; }

    // Add an approved root, as the setup step does.
    bool approveRoot(const std::string& path);

    // The panel the page should show: the current title, or the waiting card.
    void setCaption(const std::string& text);

  private:
    // Submit the browser's current frame as the overlay texture.
    void submit();

    Panel panel_;
    FrameMailbox mailbox_{1280,720};
    std::vector<uint8_t> pixels_;
    Grab grab_;
    // Which hand drives the pointer, and what each gesture means, are decided
    // in core/Interaction.h and tested on the Linux host. This only feeds it.
    Interaction interaction_;
    std::chrono::steady_clock::time_point lastFrame_{};
    int pointer_ = -1;
    bool shown_ = false;
    MediaScope scope_;
    std::unique_ptr<D3D11Texture> texture_;
    std::unique_ptr<CefPlayer> player_;
    std::unique_ptr<SteamVRInput> input_;
    std::unique_ptr<MediaPicker> picker_;

    vr::IVRSystem* system_ = nullptr;
    vr::VROverlayHandle_t overlay_ = vr::k_ulOverlayHandleInvalid;
    bool running_ = false;
};

}  // namespace ag
