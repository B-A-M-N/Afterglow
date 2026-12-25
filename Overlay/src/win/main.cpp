// Afterglow overlay — entry point.
//
// A SteamVR overlay application. It starts, creates the panel, and runs a
// frame loop until the runtime asks it to stop. Every failure is reported with
// a sentence rather than a blank window, because a silent failure in an overlay
// is indistinguishable from a working one that is out of view.
#include "OverlayApp.h"

#include <windows.h>
#include "include/cef_app.h"
#include "include/cef_version_info.h"
#include "include/cef_sandbox_win.h"

#include <cstdio>
#include <string>

namespace {

void report(const std::string& message) {
    // An overlay has no console. A message box is the only channel that is
    // guaranteed to be seen, and a failure that is not seen is a failure that
    // gets reported as "it does not work".
    MessageBoxA(nullptr, message.c_str(), "Afterglow",
                MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
}

}  // namespace

CEF_BOOTSTRAP_EXPORT int RunWinMain(HINSTANCE instance, LPTSTR, int,
                                    void* sandbox_info, cef_version_info_t*) {
    int code=CefExecuteProcess(CefMainArgs(instance), nullptr, sandbox_info);
    if (code>=0) return code;
    ag::OverlayApp app;
    std::string error;
    if (!app.start(sandbox_info, error)) {
        report("Afterglow could not start.\n\n" + error);
        return 1;
    }

    // The runtime drives the frame rate. Poll until it asks us to stop; a
    // sleep between polls keeps an idle overlay off a core.
    while (app.running()) {
        app.frame();

        Sleep(11);
    }

    app.stop();
    return 0;
}
