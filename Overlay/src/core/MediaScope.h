// Afterglow overlay — local media scope.
//
// The overlay may only read files inside folders the user approved during
// setup, plus the user's Videos folder. This module decides that question and
// nothing else: it never opens a file, never enumerates a directory.
//
// The rules that matter:
//   * a path is only in scope if it is inside an approved root after full
//     canonicalisation
//   * symlinks and junctions are resolved before the check, so a link planted
//     inside an approved folder cannot point outside it
//   * the check is done on the canonical path, never on the user-supplied text
//
// Kept free of platform APIs beyond std::filesystem so it compiles and is
// testable on the Linux host as well as on Windows.
#pragma once
#include <filesystem>
#include <string>
#include <vector>
#include <algorithm>

namespace ag {

namespace fs = std::filesystem;

// Extensions the overlay will accept as playable media. A file outside this
// list is refused before any decoder is asked, so a .bat or a .lnk can never
// be fed to the player.
inline bool isSupportedMedia(const fs::path& p) {
    static const char* kExt[] = {".mp4", ".webm", ".mkv", ".mov", ".m4v",
                                 ".ogv", ".avi", ".ts", ".m3u8", ".vtt"};
    std::string ext = p.extension().string();
    std::transform(ext.begin(), ext.end(), ext.begin(),
                   [](unsigned char c) { return (char)std::tolower(c); });
    for (const char* e : kExt) {
        if (ext == e) return true;
    }
    return false;
}

class MediaScope {
  public:
    // Add an approved root. The root is canonicalised now, once, so later
    // checks do not depend on the process's current working directory.
    bool addRoot(const fs::path& root) {
        std::error_code ec;
        fs::path canonical = fs::weakly_canonical(root, ec);
        if (ec) return false;
        if (!fs::is_directory(canonical, ec) || ec) return false;
        // Normalise to an absolute path with a trailing separator so a prefix
        // match cannot accept "/videos" when the root is "/videos-private".
        fs::path abs = fs::absolute(canonical, ec);
        if (ec) return false;
        roots_.push_back(normalise(abs));
        return true;
    }

    void clearRoots() { roots_.clear(); }
    size_t rootCount() const { return roots_.size(); }

    // True when `candidate` resolves to a file inside an approved root.
    //
    // Returns false for: non-existent paths, directories, unsupported
    // extensions, and anything that escapes the root through a symlink or a
    // `..` component.
    bool allows(const fs::path& candidate) const {
        if (roots_.empty()) return false;

        std::error_code ec;
        // weak_canonical resolves symlinks for the parts that exist and
        // lexically normalises the rest, which is what a path typed by the
        // user or handed over by a page needs.
        fs::path canonical = fs::weakly_canonical(candidate, ec);
        if (ec) return false;
        if (!fs::is_regular_file(canonical, ec) || ec) return false;
        if (!isSupportedMedia(canonical)) return false;

        fs::path normal = normalise(fs::absolute(canonical, ec));
        if (ec) return false;

        for (const fs::path& root : roots_) {
            if (isUnder(normal, root)) return true;
        }
        return false;
    }

  private:
    std::vector<fs::path> roots_;

    // Convert to a generic, lower-cased-on-Windows form with a trailing
    // separator. The trailing separator is what makes the prefix check safe.
    static fs::path normalise(const fs::path& p) {
        fs::path generic = p.generic_string();
        std::string s = generic.string();
#if defined(_WIN32)
        std::transform(s.begin(), s.end(), s.begin(),
                       [](unsigned char c) { return (char)std::tolower(c); });
#endif
        while (!s.empty() && (s.back() == '/' || s.back() == '\\')) s.pop_back();
        s.push_back('/');
        return fs::path(s);
    }

    // True when `path` is strictly inside `root`, both already normalised.
    static bool isUnder(const fs::path& path, const fs::path& root) {
        std::string a = path.string();
        std::string b = root.string();
        if (a.size() <= b.size()) return false;  // equal or shorter: not inside
        return a.compare(0, b.size(), b) == 0;
    }
};

}  // namespace ag