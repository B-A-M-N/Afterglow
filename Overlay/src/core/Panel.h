// Afterglow overlay — the persistent player panel.
//
// Everything here is pure math with no OpenVR, D3D or CEF dependency, so the
// same code that drives the real overlay on Windows also compiles and runs on
// the Linux development host as a test target.
//
// The panel owns: where it sits, how wide it is, whether it is locked, and the
// grab/resize gestures. The renderer owns pixels; this owns placement.
#pragma once
#include "Math.h"
#include <algorithm>

namespace ag {

// Comfortable range from the brief. Width is the panel's horizontal extent in
// meters; height is derived from the content aspect so the picture is never
// stretched.
constexpr float kMinWidthMeters = 0.45f;
constexpr float kMaxWidthMeters = 3.5f;
constexpr float kDefaultWidthMeters = 1.2f;
constexpr float kDefaultAspect = 16.0f / 9.0f;

// Placed 1.5 m ahead and 1.2 m wide, facing the wearer, per the brief.
constexpr float kSpawnDistanceMeters = 1.5f;

enum class GrabState { None, Moving, Resizing };

struct Panel {
    Transform transform;
    float widthMeters = kDefaultWidthMeters;
    float aspect = kDefaultAspect;   // width / height of the content
    bool locked = false;
    bool visible = true;

    float heightMeters() const {
        // A non-positive aspect would invert or explode the height. Clamp to a
        // sane minimum so a malformed content size cannot produce a degenerate
        // overlay that the runtime rejects.
        float a = aspect > 0.01f ? aspect : kDefaultAspect;
        return widthMeters / a;
    }

    // The four corners in world space, counter-clockwise seen from the front.
    // Used by both hit testing and the resize anchors.
    void corners(Vec3 out[4]) const {
        float hw = widthMeters * 0.5f;
        float hh = heightMeters() * 0.5f;
        out[0] = transform.toWorld(Vec3(-hw, -hh, 0));  // bottom-left
        out[1] = transform.toWorld(Vec3( hw, -hh, 0));  // bottom-right
        out[2] = transform.toWorld(Vec3( hw,  hh, 0));  // top-right
        out[3] = transform.toWorld(Vec3(-hw,  hh, 0));  // top-left
    }
};

// Where the panel goes on a cold start. Uses the wearer's HMD pose so the
// panel lands in front of where they are actually looking, not in front of a
// stale origin.
inline Transform spawnTransform(const Vec3& hmdPosition, const Quat& hmdRotation) {
    Transform t;
    // Forward is the HMD's -Z. Place the panel along it at the spawn distance.
    Vec3 forward = hmdRotation.rotate(Vec3(0, 0, -1));
    // Keep the panel upright: drop the vertical component so it does not tilt
    // when the wearer is looking down.
    Vec3 flat(forward.x, 0, forward.z);
    flat = flat.normalized();
    if (flat.length() < 0.5f) {
        // Looking straight up or down: forward is degenerate. Fall back to
        // world -Z so the panel still appears somewhere sensible.
        flat = Vec3(0, 0, -1);
    }
    t.position = hmdPosition + flat * kSpawnDistanceMeters;
    // Yaw only, so the panel stands vertical. atan2 gives the angle of the
    // flattened forward vector from -Z.
    float yaw = std::atan2(flat.x, -flat.z);
    t.rotation = Quat::fromYaw(yaw);
    return t;
}

// ---- grab -----------------------------------------------------------------

struct Grab {
    GrabState state = GrabState::None;
    Vec3 controllerAtStart;   // controller position when the grab began
    Vec3 panelAtStart;        // panel position when the grab began
    Vec3 cornerAtStart;       // the corner being dragged, in panel-local space
    Vec3 oppositeAtStart;     // the fixed opposite corner, in world space
    int hand = -1;            // which hand owns this gesture
};

// Begin a move gesture. The offset between controller and panel is preserved
// so the panel does not jump to the controller.
inline void beginGrab(Grab& g, const Vec3& controller, const Panel& p, int handId) {
    g.state = GrabState::Moving;
    g.controllerAtStart = controller;
    g.panelAtStart = p.transform.position;
    g.hand = handId;
}

// Begin a resize gesture from a corner. The opposite corner stays fixed in
// world space, which is what makes a corner drag feel anchored.
inline void beginResize(Grab& g, const Vec3& controller, const Panel& p,
                        const Vec3& cornerLocal, int handId) {
    g.state = GrabState::Resizing;
    g.controllerAtStart = controller;
    g.panelAtStart = p.transform.position;
    g.cornerAtStart = cornerLocal;
    Vec3 c[4];
    p.corners(c);
    // cornerLocal is one of the four; find its index to get the opposite.
    int idx = -1;
    float best = 1e9f;
    for (int i = 0; i < 4; ++i) {
        Vec3 local = p.transform.toLocal(c[i]);
        Vec3 d = local - cornerLocal;
        float dist = d.dot(d);
        if (dist < best) { best = dist; idx = i; }
    }
    g.oppositeAtStart = c[(idx + 2) % 4];
    g.hand = handId;
}

// Follow the controller during a move. Returns the new panel position.
// The panel keeps the offset captured at grab time.
inline Vec3 grabFollow(const Grab& g, const Vec3& controller) {
    return controller + (g.panelAtStart - g.controllerAtStart);
}

// Follow the controller during a corner resize.
//
// The dragged corner follows the controller; the opposite corner is pinned in
// world space. Width comes from the local horizontal distance between them,
// clamped to the comfortable range, and height follows the aspect so the
// picture is never stretched.
//
// Returns false when the clamp absorbed the whole gesture, so the caller can
// skip a runtime update.
inline bool resizeFollow(const Grab& g, const Vec3& controller, Panel& p) {
    if (g.state != GrabState::Resizing) return false;

    // Both corners in the panel's current local frame.
    Vec3 oppositeLocal = p.transform.toLocal(g.oppositeAtStart);
    Vec3 draggedLocal = p.transform.toLocal(controller);

    // Signed distance along the panel's own X. The dragged corner sits on the
    // opposite side of the pinned one, so the sign of the expected direction
    // depends on which side the pinned corner is on. Taking abs() here (as an
    // earlier version did) makes a corner dragged *through* the pinned corner
    // grow the panel again instead of shrinking it to the minimum.
    float direction = (oppositeLocal.x < 0) ? 1.0f : -1.0f;
    float signedWidth = (draggedLocal.x - oppositeLocal.x) * direction;
    // Crossing the pinned corner means the width collapsed. Clamp it rather
    // than letting it invert.
    float targetWidth = std::max(kMinWidthMeters, std::min(kMaxWidthMeters, signedWidth));

    if (std::abs(targetWidth - p.widthMeters) < 1e-5f) return false;

    float oldH = p.heightMeters();
    p.widthMeters = targetWidth;
    float newH = p.heightMeters();

    // The pinned corner's local coordinates change when the panel resizes,
    // because the centre is the origin and the corner sits at (+-w/2, +-h/2).
    // Keep that corner at the same world point by moving the centre by the
    // difference, rotated into world space.
    float signX = (oppositeLocal.x >= 0) ? 1.0f : -1.0f;
    float signY = (oppositeLocal.y >= 0) ? 1.0f : -1.0f;
    Vec3 cornerOld(signX * oldH * 0.0f + oppositeLocal.x, oppositeLocal.y, 0);
    Vec3 cornerNew(signX * (targetWidth * 0.5f), signY * (newH * 0.5f), 0);
    (void)oldH;
    Vec3 shiftLocal = cornerOld - cornerNew;
    p.transform.position = p.transform.position + p.transform.rotation.rotate(shiftLocal);
    return true;
}

// ---- hit testing ----------------------------------------------------------

struct HitResult {
    bool hit = false;
    float u = 0;          // 0..1 across the content, left to right
    float v = 0;          // 0..1 down the content, top to bottom
    float distance = 0;   // metres from the ray origin
};

// Intersect a ray with the panel plane and map the hit to content UV.
//
// V is flipped because the panel's local +Y is up and the content's V runs
// down. Getting this backwards makes every click land mirrored vertically,
// which is the classic overlay pointer bug.
inline HitResult hitTest(const Panel& p, const Vec3& rayOrigin, const Vec3& rayDir) {
    HitResult r;
    // Both the origin and the direction go through the same inverse rotation.
    // Applying the forward rotation to the direction (as an earlier version
    // did) mirrors the hit across the panel for any non-identity yaw.
    Quat conj(-p.transform.rotation.x, -p.transform.rotation.y,
              -p.transform.rotation.z, p.transform.rotation.w);
    Vec3 localOrigin = p.transform.toLocal(rayOrigin);
    Vec3 localDir = conj.rotate(rayDir);

    // The panel is the z = 0 plane in its own frame.
    if (std::abs(localDir.z) < 1e-8f) return r;  // parallel, no hit
    float t = -localOrigin.z / localDir.z;
    if (t <= 0) return r;  // behind the origin

    Vec3 at = localOrigin + localDir * t;
    float hw = p.widthMeters * 0.5f;
    float hh = p.heightMeters() * 0.5f;
    if (std::abs(at.x) > hw || std::abs(at.y) > hh) return r;

    r.hit = true;
    r.distance = t;
    r.u = (at.x + hw) / (2 * hw);
    r.v = (hh - at.y) / (2 * hh);  // flip Y
    return r;
}

// ---- lock / reset ---------------------------------------------------------

inline void lockPanel(Panel& p) { p.locked = true; }
inline void unlockPanel(Panel& p) { p.locked = false; }

// Reset size returns to the default width without moving the panel, so the
// wearer keeps their chosen position but gets a readable size back.
inline void resetSize(Panel& p) { p.widthMeters = kDefaultWidthMeters; }

// Bring here: a visible, readable, unlocked screen in front of the wearer,
// even if it was hidden or behind them.
inline void bringHere(Panel& p, const Vec3& hmdPosition, const Quat& hmdRotation) {
    p.visible = true;
    p.locked = false;
    p.widthMeters = kDefaultWidthMeters;
    p.transform = spawnTransform(hmdPosition, hmdRotation);
}

}  // namespace ag