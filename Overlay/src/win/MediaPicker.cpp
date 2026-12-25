#include "MediaPicker.h"

#include <windows.h>

#include <commdlg.h>

namespace ag {

std::string MediaPicker::choose() {
    wchar_t buffer[MAX_PATH] = {};
    OPENFILENAMEW ofn = {};
    ofn.lStructSize = sizeof(ofn);
    ofn.lpstrFile = buffer;
    ofn.nMaxFile = MAX_PATH;
    ofn.lpstrFilter =
        L"Media files\0*.mp4;*.webm;*.mkv;*.mov;*.m4v;*.ogv;*.avi;*.ts;*.m3u8;*.vtt\0"
        L"All files\0*.*\0";
    ofn.lpstrTitle = L"Choose a media file";
    ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR |
                OFN_DONTADDTORECENT;

    if (!GetOpenFileNameW(&ofn)) {
        // A cancel is not an error. A dialog that failed to open is, and the
        // two are told apart so the caller does not report a cancel as a bug.
        DWORD code = CommDlgExtendedError();
        if (code != 0) {
            char message[128];
            std::snprintf(message, sizeof(message),
                          "the file dialog failed with code %lu",
                          static_cast<unsigned long>(code));
            error_ = message;
        }
        return std::string();
    }

    // The dialog returns a wide path. Convert it once, here, so no caller has
    // to guess at a code page.
    int needed = WideCharToMultiByte(CP_UTF8, 0, buffer, -1, nullptr, 0, nullptr,
                                     nullptr);
    if (needed <= 0) {
        error_ = "the chosen path could not be converted";
        return std::string();
    }
    std::string path(static_cast<size_t>(needed), '\0');
    WideCharToMultiByte(CP_UTF8, 0, buffer, -1, &path[0], needed, nullptr, nullptr);
    path.pop_back();  // the trailing NUL
    return path;
}

bool MediaPicker::chooseInScope(const MediaScope& scope, std::string& path,
                                std::string& error) {
    error_.clear();
    std::string chosen = choose();
    if (chosen.empty()) {
        if (!error_.empty()) {
            error = error_;
            return false;
        }
        // Cancelled: not an error, and no path.
        return false;
    }
    if (!scope.allows(fs::u8path(chosen))) {
        error = "that file is outside the approved folders";
        return false;
    }
    path = chosen;
    return true;
}

}  // namespace ag
