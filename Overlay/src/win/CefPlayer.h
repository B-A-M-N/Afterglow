// Afterglow overlay — the off-screen browser that renders Afterglow.html.
//
// The overlay does not open a window. CEF renders the page off-screen into a
// shared buffer, which is uploaded to the overlay texture each frame. That is
// what makes the same page the desktop player and the headset player.
//
// The page reaches the player through CEF's V8 bindings. The names it binds
// are listed in Overlay/README.md and checked by verify.sh; a missing name is
// a hard failure at startup, not a silent dead control.
#pragma once

#include "include/cef_browser.h"

#include <cstdint>
#include <functional>
#include <string>

namespace ag {

class CefPlayer {
  public:
    using FrameCallback = std::function<void(const uint8_t* bgra,
                                             uint32_t width, uint32_t height,
                                             uint32_t stride)>;

    using Pick = std::function<std::string()>;
    void requestFile();
    CefPlayer();
    ~CefPlayer();

    // Start CEF and load the page from `url`. `onFrame` is called on the CEF
    // render thread whenever a new frame is ready; it must not block.
    bool start(void* sandbox_info, const std::string& url, FrameCallback onFrame, Pick pick,
               std::string& error);

    // Pump CEF's message loop. Must be called on the main thread each frame.
    void pump();
    void pointer(int x,int y,bool pressed,int scroll);

    // Run a script in the page. Used for the player commands the page does
    // not expose as a control.
    bool open() const { return browser_.get()!=nullptr; }
    bool execute(const std::string& script);

    // True once CEF has finished its first paint, so the overlay is not
    // submitted as a blank texture on the first frame.
    bool painted() const { return painted_; }

    void stop();

  private:
    CefRefPtr<CefBrowser> browser_;
    std::string localPage_;
    bool pressed_ = false;
    bool painted_ = false;
    bool started_ = false;
};

}  // namespace ag
