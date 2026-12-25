#include "CefPlayer.h"

#include "include/cef_app.h"
#include "include/cef_client.h"
#include "include/cef_render_handler.h"
#include "include/cef_sandbox_win.h"
#include <windows.h>

#include <algorithm>
#include <cstring>
#include <vector>

namespace ag {

namespace {

// The render handler copies each painted frame into a buffer owned by the
// player. It runs on the CEF render thread, so the copy is the only thing it
// does: no locking against the main thread, no allocation proportional to the
// frame.
class RenderHandler : public CefRenderHandler {
  public:
    explicit RenderHandler(CefPlayer::FrameCallback callback)
        : callback_(std::move(callback)) {}

    void GetViewRect(CefRefPtr<CefBrowser> browser, CefRect& rect) override {
        (void)browser;
        rect = CefRect(0, 0, static_cast<int>(width_), static_cast<int>(height_));
    }

    void OnPaint(CefRefPtr<CefBrowser> browser, PaintElementType type,
                 const RectList& dirty, const void* buffer, int width,
                 int height) override {
        (void)browser;
        (void)dirty;
        if (type != PET_VIEW || buffer == nullptr || width <= 0 || height <= 0) {
            return;
        }
        // CEF hands over BGRA, top-down, with a stride of width * 4. Copy it
        // rather than retaining the pointer: the buffer is reused by CEF as
        // soon as OnPaint returns.
        width_ = static_cast<uint32_t>(width);
        height_ = static_cast<uint32_t>(height);
        stride_ = width_ * 4;
        if(callback_) callback_(static_cast<const uint8_t*>(buffer),width_,height_,stride_);
    }

    // A popup would render into a separate window. The overlay has no second
    // window, so popups are suppressed rather than lost.
    void OnPopupShow(CefRefPtr<CefBrowser> browser, bool show) override {
        (void)browser;
        (void)show;
    }

    void OnPopupSize(CefRefPtr<CefBrowser> browser,
                     const CefRect& rect) override {
        (void)browser;
        (void)rect;
    }

    void setSize(uint32_t width, uint32_t height) {
        width_ = width;
        height_ = height;
    }

    IMPLEMENT_REFCOUNTING(RenderHandler);

  private:
    CefPlayer::FrameCallback callback_;
    std::vector<uint8_t> pixels_;
    uint32_t width_ = 0;
    uint32_t height_ = 0;
    uint32_t stride_ = 0;
};

// The browser client. Only the render handler is needed; the other callbacks
// are here so a dialog or a popup is handled explicitly rather than defaulted.
class BrowserClient : public CefClient, public CefLifeSpanHandler, public CefDialogHandler {
  public:
    BrowserClient(CefRefPtr<RenderHandler> render, CefRefPtr<CefBrowser>* out,
                  std::string localPage, CefPlayer::Pick pick)
        : render_(std::move(render)), browser_(out), localPage_(std::move(localPage)), pick_(std::move(pick)) {}

    CefRefPtr<CefDialogHandler> GetDialogHandler() override { return this; }

    bool OnFileDialog(CefRefPtr<CefBrowser> browser, FileDialogMode mode, const CefString&,
                      const CefString&, const std::vector<CefString>&,
                      const std::vector<CefString>&, const std::vector<CefString>&,
                      CefRefPtr<CefFileDialogCallback> callback) override {
        if (browser->GetMainFrame()->GetURL().ToString()==localPage_ &&
            (mode==FILE_DIALOG_OPEN || mode==FILE_DIALOG_OPEN_MULTIPLE)) {
            auto path=pick_();
            if (!path.empty() && browser->GetMainFrame()->GetURL().ToString()==localPage_) {
                callback->Continue({CefString(path)});
                return true;
            }
        }
        callback->Cancel();
        return true;
    }


    CefRefPtr<CefRenderHandler> GetRenderHandler() override { return render_; }
    CefRefPtr<CefLifeSpanHandler> GetLifeSpanHandler() override { return this; }

    bool OnBeforePopup(CefRefPtr<CefBrowser> browser,
                       CefRefPtr<CefFrame> frame, int, const CefString& target_url,
                       const CefString& target_frame_name,
                       WindowOpenDisposition disposition, bool,
                       const CefPopupFeatures& popup_features,
                       CefWindowInfo& window_info,
                       CefRefPtr<CefClient>& client,
                       CefBrowserSettings& settings,
                       CefRefPtr<CefDictionaryValue>& extra_info,
                       bool* no_javascript_access) override {
        (void)browser; (void)frame; (void)target_url; (void)target_frame_name;
        (void)disposition; (void)popup_features; (void)window_info;
        (void)client; (void)settings; (void)extra_info;
        (void)no_javascript_access;
        // No second window exists to show it in. Block it.
        return true;
    }

    void OnAfterCreated(CefRefPtr<CefBrowser> browser) override {
        // CreateBrowser does not return the browser. This is the only place it
        // becomes available, and it must be kept for ExecuteJavaScript.
        if (browser_ != nullptr) *browser_ = browser;
    }

    void OnBeforeClose(CefRefPtr<CefBrowser>) override {
        if (browser_) *browser_=nullptr;
    }
    IMPLEMENT_REFCOUNTING(BrowserClient);

  private:
    CefRefPtr<RenderHandler> render_;
    CefRefPtr<CefBrowser>* browser_ = nullptr;
    std::string localPage_;
    CefPlayer::Pick pick_;
};

}  // namespace

CefPlayer::CefPlayer() = default;
CefPlayer::~CefPlayer() { stop(); }

bool CefPlayer::start(void* sandbox_info, const std::string& url, FrameCallback onFrame, Pick pick,
                      std::string& error) {
    if (started_) {
        error = "CEF is already running";
        return false;
    }

    CefMainArgs args(GetModuleHandleW(nullptr));
    CefSettings settings;
    // Windowless: the page is painted into a buffer, never into a window.
    settings.windowless_rendering_enabled = TRUE;
    // The overlay ships beside the page, so the cache and the locale are
    // local to the install and no user profile is written.

    CefString(&settings.locale).FromASCII("en-US");

    if (!CefInitialize(args, settings, nullptr, sandbox_info)) {
        error = "CefInitialize failed; check that the CEF binaries are beside "
                "the executable";
        return false;
    }

    // The page must be a fixed size, because the overlay texture has one size.
    // 1280x720 keeps the texture a multiple of four in both axes.
    CefRefPtr<RenderHandler> render = new RenderHandler([this, onFrame](
            const uint8_t* bgra, uint32_t w, uint32_t h, uint32_t stride) {
        // The first paint is what makes the texture real. Before it, the
        // overlay is submitted as a blank card rather than an uninitialised
        // buffer.
        painted_ = true;
        if (onFrame) onFrame(bgra, w, h, stride);
    });
    render->setSize(1280, 720);

    CefWindowInfo info;
    info.SetAsWindowless(nullptr);

    CefBrowserSettings browser_settings;
    browser_settings.windowless_frame_rate = 30;

    CefRefPtr<BrowserClient> client = new BrowserClient(render, &browser_, url, std::move(pick));
    if (!CefBrowserHost::CreateBrowserSync(info, client, CefString(url),
                                       browser_settings, nullptr, nullptr)) {
        CefShutdown();
        error = "CEF refused to create the browser";
        return false;
    }

    localPage_ = url;
    started_ = true;
    return true;
}

void CefPlayer::pump() {
    if (!started_) return;
    // The message loop is non-blocking here: the overlay drives the frame
    // rate, and CEF is serviced once per frame.
    CefDoMessageLoopWork();
}

void CefPlayer::pointer(int x,int y,bool pressed,int scroll) {
    if (!browser_) return;
    CefMouseEvent e;
    e.x=x; e.y=y;
    e.modifiers=pressed ? EVENTFLAG_LEFT_MOUSE_BUTTON : 0;
    auto host=browser_->GetHost();
    host->SendMouseMoveEvent(e,false);
    if (pressed!=pressed_) {
        host->SetFocus(true);
        host->SendMouseClickEvent(e,MBT_LEFT,!pressed,1);
        pressed_=pressed;
    }
    if (scroll) host->SendMouseWheelEvent(e,0,scroll);
}

void CefPlayer::requestFile() {
    if (!execute("document.getElementById('open').focus();")) return;
    auto host=browser_->GetHost();
    host->SetFocus(true);
    CefKeyEvent e;
    e.windows_key_code=VK_SPACE;
    e.character=e.unmodified_character=' ';
    for(auto kind : {KEYEVENT_RAWKEYDOWN,KEYEVENT_CHAR,KEYEVENT_KEYUP}) {
        e.type=kind;
        host->SendKeyEvent(e);
    }
}

bool CefPlayer::execute(const std::string& script) {
    if (!started_ || !browser_ || browser_->IsLoading()) return false;
    CefRefPtr<CefFrame> frame = browser_->GetMainFrame();
    if (frame.get() == nullptr || frame->GetURL().ToString()!=localPage_) return false;
    frame->ExecuteJavaScript(script, frame->GetURL(), 0);
    return true;
}

void CefPlayer::stop() {
    if (!started_) return;
    if (browser_.get() != nullptr) {
        browser_->GetHost()->CloseBrowser(true);
        while (browser_) { CefDoMessageLoopWork(); Sleep(1); }
    }
    CefShutdown();
    started_ = false;
}

}  // namespace ag
