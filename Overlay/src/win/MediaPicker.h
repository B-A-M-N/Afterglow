// Afterglow overlay — the media picker.
//
// A Windows file dialog, gated by MediaScope. The dialog is only a way to
// produce a path; the scope decides whether that path may be played. Picking a
// file outside an approved root is refused with a sentence, not silently
// ignored, because "it did nothing" is not a usable answer.
#pragma once

#include "../core/MediaScope.h"

#include <string>

namespace ag {

class MediaPicker {
  public:
    // Show the dialog. Returns an empty string when the user cancels.
    std::string choose();

    // Choose and validate. Returns false with a sentence when the chosen file
    // is outside the scope or is not supported media.
    bool chooseInScope(const MediaScope& scope, std::string& path,
                       std::string& error);

    // The last error, for callers that cannot take a reference.
    const std::string& error() const { return error_; }

  private:
    std::string error_;
};

}  // namespace ag
