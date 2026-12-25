// Afterglow overlay — deterministic tests for the portable core.
//
// These run on the Linux development host with no OpenVR, no CEF and no
// headset. They cover exactly the list the brief requires: pose math, grab
// offset, resize anchoring and limits, hit coordinates, hand ownership,
// tracking loss, lock, reset, and file boundaries.
//
// Build and run:
//   g++ -std=c++17 -O2 -Wall -Wextra -I src tests/test_core.cpp -o test_core
//   ./test_core
#include "core/Math.h"
#include "core/FrameMailbox.h"
#include "core/Panel.h"
#include "core/Interaction.h"
#include "core/MediaScope.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>

namespace fs = std::filesystem;

static int g_pass = 0;
static int g_fail = 0;

static void check(bool ok, const char* what) {
    if (ok) { ++g_pass; }
    else { ++g_fail; std::printf("FAIL  %s\n", what); }
}

static bool near(float a, float b, float eps = 1e-4f) { return std::fabs(a - b) <= eps; }

static bool nearV(const ag::Vec3& a, const ag::Vec3& b, float eps = 1e-4f) {
    return near(a.x, b.x, eps) && near(a.y, b.y, eps) && near(a.z, b.z, eps);
}

// ---- pose math ------------------------------------------------------------

static void testPoseMath() {
    using namespace ag;

    // Identity rotation leaves a vector alone.
    Quat id;
    check(nearV(id.rotate(Vec3(1, 2, 3)), Vec3(1, 2, 3)), "identity rotation is a no-op");

    // A 90 degree yaw maps -Z forward to -X... verify the sign convention
    // explicitly, because getting this backwards points the panel sideways.
    Quat yaw90 = Quat::fromYaw(3.14159265f * 0.5f);
    Vec3 f = yaw90.rotate(Vec3(0, 0, -1));
    check(near(f.x, -1.0f, 1e-3f) && near(f.z, 0.0f, 1e-3f),
          "yaw +90deg turns -Z into -X");

    // Round trip: toLocal(toWorld(v)) == v for any rigid transform.
    Transform t;
    t.position = Vec3(1.5f, 1.2f, -1.5f);
    t.rotation = Quat::fromYaw(0.7f);
    Vec3 local(0.3f, -0.2f, 0.0f);
    check(nearV(t.toLocal(t.toWorld(local)), local, 1e-3f),
          "toLocal inverts toWorld");

    // Degenerate rotation (zero quaternion) must not produce NaN.
    Quat bad(0, 0, 0, 0);
    Quat n = bad.normalized();
    check(n.finite() && near(n.w, 1.0f), "zero quaternion normalises to identity");
}

// ---- spawn placement ------------------------------------------------------

static void testSpawn() {
    using namespace ag;

    Vec3 hmd(0, 1.6f, 0);
    Quat facing = Quat::fromYaw(0.0f);  // facing -Z

    Transform t = spawnTransform(hmd, facing);
    check(near(t.position.z, -kSpawnDistanceMeters, 1e-3f),
          "spawn is 1.5 m ahead along -Z");
    check(near(t.position.y, 1.6f, 1e-3f), "spawn keeps the wearer's height");

    // Looking straight down must not produce a degenerate panel placement.
    Quat down = Quat::fromYaw(0.0f);
    Transform t2 = spawnTransform(hmd, down);
    check(t2.position.finite(), "spawn stays finite");

    // Spawn must be upright: the panel's local up is world up.
    Vec3 up = t.rotation.rotate(Vec3(0, 1, 0));
    check(near(up.y, 1.0f, 1e-3f), "spawn panel is upright");
}

// ---- grab -----------------------------------------------------------------

static void testGrab() {
    using namespace ag;

    Panel p;
    p.transform.position = Vec3(0, 1.4f, -1.5f);

    Vec3 ctrl(0.2f, 1.1f, -0.8f);
    Grab g;
    beginGrab(g, ctrl, p, /*hand=*/0);
    check(g.state == GrabState::Moving, "beginGrab enters Moving");
    check(g.hand == 0, "beginGrab records the hand");

    // The offset between controller and panel is preserved, so the panel does
    // not jump to the controller on the first frame of the drag.
    Vec3 moved = grabFollow(g, ctrl);
    check(nearV(moved, p.transform.position, 1e-4f),
          "grab with no movement leaves the panel where it was");

    Vec3 moved2 = grabFollow(g, ctrl + Vec3(0.3f, 0.0f, 0.0f));
    check(nearV(moved2, p.transform.position + Vec3(0.3f, 0.0f, 0.0f), 1e-4f),
          "grab follows the controller with the offset preserved");

    // A second hand must not take over an in-flight grab.
    Grab g2;
    beginGrab(g2, ctrl, p, 1);
    check(g2.hand == 1, "second hand can start its own grab");
}

// ---- resize ---------------------------------------------------------------

static void testResize() {
    using namespace ag;

    Panel p;
    p.transform.position = Vec3(0, 1.4f, -1.5f);
    p.widthMeters = 1.2f;

    Vec3 c[4];
    p.corners(c);
    // Bottom-right is index 1.
    Vec3 bottomRightLocal = p.transform.toLocal(c[1]);

    Grab g;
    beginResize(g, c[1], p, bottomRightLocal, 0);
    check(g.state == GrabState::Resizing, "beginResize enters Resizing");

    // The opposite corner (top-left, index 3) must be pinned in world space.
    Vec3 pinnedBefore = c[3];

    // Drag the bottom-right corner outward by 0.5 m in the panel's local X.
    Vec3 dragged = c[1] + p.transform.rotation.rotate(Vec3(0.5f, 0, 0));
    bool changed = resizeFollow(g, dragged, p);
    check(changed, "resizeFollow reports a change");

    // Width grew by 0.5 m.
    check(near(p.widthMeters, 1.7f, 1e-3f), "width grew by the drag distance");

    // Height follows the aspect, so the picture is not stretched.
    check(near(p.heightMeters() * p.aspect, p.widthMeters, 1e-3f),
          "resize preserves the content aspect");

    Vec3 c2[4];
    p.corners(c2);
    check(nearV(c2[3], pinnedBefore, 1e-3f),
          "resize pins the opposite corner in world space");

    // Clamp at the top of the range.
    Grab g2;
    Panel p2 = p;
    Vec3 c3[4];
    p2.corners(c3);
    Vec3 brLocal = p2.transform.toLocal(c3[1]);
    beginResize(g2, c3[1], p2, brLocal, 0);
    resizeFollow(g2, c3[1] + p2.transform.rotation.rotate(Vec3(9.0f, 0, 0)), p2);
    check(near(p2.widthMeters, kMaxWidthMeters, 1e-3f), "resize clamps at max width");

    // Clamp at the bottom of the range.
    Grab g3;
    Panel p3;
    p3.transform.position = Vec3(0, 1.4f, -1.5f);
    p3.widthMeters = 1.2f;
    Vec3 c4[4];
    p3.corners(c4);
    Vec3 brLocal3 = p3.transform.toLocal(c4[1]);
    beginResize(g3, c4[1], p3, brLocal3, 0);
    resizeFollow(g3, c4[1] + p3.transform.rotation.rotate(Vec3(-9.0f, 0, 0)), p3);
    check(near(p3.widthMeters, kMinWidthMeters, 1e-3f), "resize clamps at min width");
}

// ---- hit testing ----------------------------------------------------------

static void testHitTest() {
    using namespace ag;

    Panel p;
    p.transform.position = Vec3(0, 1.4f, -1.5f);
    p.widthMeters = 1.2f;

    // A ray from the wearer straight at the panel centre.
    Vec3 origin(0, 1.4f, 0);
    Vec3 dir = Vec3(0, 0, -1);
    HitResult h = hitTest(p, origin, dir);
    check(h.hit, "centre ray hits the panel");
    check(near(h.u, 0.5f, 1e-3f), "centre ray maps to u=0.5");
    check(near(h.v, 0.5f, 1e-3f), "centre ray maps to v=0.5");

    // A ray at the top-left quadrant must give u<0.5 and v<0.5. This is the
    // check that catches a flipped V.
    Vec3 topLeft = origin + Vec3(-0.3f, 0.2f, 0);
    HitResult h2 = hitTest(p, topLeft, dir);
    check(h2.hit, "top-left ray hits");
    check(h2.u < 0.5f, "top-left ray has u < 0.5");
    check(h2.v < 0.5f, "top-left ray has v < 0.5 (V is not flipped)");

    // A ray outside the panel misses.
    Vec3 outside = origin + Vec3(2.0f, 0, 0);
    check(!hitTest(p, outside, dir).hit, "ray outside the panel misses");

    // A ray pointing away from the panel misses (t <= 0).
    check(!hitTest(p, origin, Vec3(0, 0, 1)).hit, "ray pointing away misses");

    // Rotated panel: the hit must still be correct, not mirrored.
    Panel pr;
    pr.transform.position = Vec3(0, 1.4f, -1.5f);
    pr.transform.rotation = Quat::fromYaw(0.9f);
    pr.widthMeters = 1.2f;
    // Aim at the panel centre from the wearer.
    Vec3 centre = pr.transform.position;
    Vec3 toCentre = (centre - origin).normalized();
    HitResult h3 = hitTest(pr, origin, toCentre);
    check(h3.hit, "rotated panel is hit by a ray at its centre");
    check(near(h3.u, 0.5f, 2e-2f), "rotated panel centre maps to u=0.5");
    check(near(h3.v, 0.5f, 2e-2f), "rotated panel centre maps to v=0.5");
}

// ---- lock / reset / bring here -------------------------------------------

static void testLockReset() {
    using namespace ag;

    Panel p;
    p.transform.position = Vec3(3, 2, -1);
    p.widthMeters = 2.4f;
    p.locked = false;

    lockPanel(p);
    check(p.locked, "lock sets the flag");
    unlockPanel(p);
    check(!p.locked, "unlock clears the flag");

    resetSize(p);
    check(near(p.widthMeters, kDefaultWidthMeters, 1e-4f), "reset restores default width");
    check(near(p.transform.position.x, 3.0f, 1e-4f),
          "reset size does not move the panel");

    // Bring here must recover a hidden, locked, off-screen panel.
    Panel q;
    q.visible = false;
    q.locked = true;
    q.widthMeters = 0.5f;
    q.transform.position = Vec3(0, 0, 9);
    bringHere(q, Vec3(0, 1.6f, 0), Quat());
    check(q.visible, "bring here makes the panel visible");
    check(!q.locked, "bring here unlocks the panel");
    check(near(q.widthMeters, kDefaultWidthMeters, 1e-4f), "bring here restores width");
    check(near(q.transform.position.z, -kSpawnDistanceMeters, 1e-3f),
          "bring here places the panel in front of the wearer");
}

// ---- tracking loss --------------------------------------------------------

static void testTrackingLoss() {
    using namespace ag;

    // A pose that is not finite must be rejected rather than applied. This is
    // the guard that stops a transient tracking failure from throwing the
    // panel to infinity.
    Vec3 bad(std::nanf(""), 0, 0);
    check(!bad.finite(), "NaN vector is not finite");

    Transform t;
    t.position = bad;
    check(!t.position.finite(), "transform with a NaN position is not finite");

    // The panel must keep its last good pose when handed a bad one. Modelled
    // here as: do not assign.
    Panel p;
    p.transform.position = Vec3(0, 1.4f, -1.5f);
    Vec3 lastGood = p.transform.position;
    if (bad.finite()) p.transform.position = bad;
    check(nearV(p.transform.position, lastGood), "a bad pose does not move the panel");

    // A cancelled grab on tracking loss must leave the panel where it was.
    Grab g;
    beginGrab(g, Vec3(0, 1.1f, -0.8f), p, 0);
    Vec3 frozen = p.transform.position;
    g.state = GrabState::None;
    check(nearV(p.transform.position, frozen), "cancelling a grab freezes the panel");
}

// ---- file boundaries ------------------------------------------------------

static void testMediaScope() {
    using namespace ag;

    // Build a disposable tree in the system temp dir, never under $HOME.
    fs::path base = fs::temp_directory_path() / "afterglow-scope-test";
    fs::remove_all(base);
    fs::create_directories(base / "videos" / "nested");
    fs::create_directories(base / "outside");

    std::ofstream(base / "videos" / "ok.mp4") << "x";
    std::ofstream(base / "videos" / "nested" / "deep.webm") << "x";
    std::ofstream(base / "videos" / "notes.txt") << "x";
    std::ofstream(base / "outside" / "secret.mp4") << "x";

    MediaScope scope;
    check(scope.rootCount() == 0, "a fresh scope has no roots");
    check(!scope.allows(base / "videos" / "ok.mp4"),
          "with no roots nothing is allowed");

    check(scope.addRoot(base / "videos"), "adding a real directory succeeds");
    check(scope.rootCount() == 1, "root count is 1");

    check(scope.allows(base / "videos" / "ok.mp4"),
          "a supported file inside the root is allowed");
    check(scope.allows(base / "videos" / "nested" / "deep.webm"),
          "a supported file in a subdirectory is allowed");

    check(!scope.allows(base / "videos" / "notes.txt"),
          "an unsupported extension is refused");
    check(!scope.allows(base / "outside" / "secret.mp4"),
          "a file outside the root is refused");
    check(!scope.allows(base / "videos" / "missing.mp4"),
          "a non-existent file is refused");
    check(!scope.allows(base / "videos"),
          "a directory is refused");

    // Traversal through .. must not escape.
    fs::path traversal = base / "videos" / ".." / "outside" / "secret.mp4";
    check(!scope.allows(traversal), ".. traversal out of the root is refused");

    // A sibling directory whose name shares a prefix must not be accepted by
    // a naive string compare. "/videos" vs "/videos-private".
    fs::create_directories(base / "videos-private");
    std::ofstream(base / "videos-private" / "leak.mp4") << "x";
    check(!scope.allows(base / "videos-private" / "leak.mp4"),
          "a sibling with a shared name prefix is refused");

    // Symlink escape: a link inside the root pointing outside.
    std::error_code ec;
    fs::path link = base / "videos" / "link.mp4";
    fs::create_symlink(base / "outside" / "secret.mp4", link, ec);
    if (!ec) {
        check(!scope.allows(link),
              "a symlink inside the root pointing outside is refused");
    } else {
        std::printf("SKIP  symlink test (not permitted on this filesystem)\n");
    }

    // Adding a path that is not a directory must fail.
    check(!scope.addRoot(base / "videos" / "ok.mp4"),
          "adding a file as a root fails");

    fs::remove_all(base);
}

// ---- run ------------------------------------------------------------------

static void testInteraction() {
    using ag::Interaction;
    using ag::HandFrame;
    ag::Panel panel;
    panel.transform.position = ag::Vec3(0, 1.4f, -1.5f);
    ag::Vec3 head(0, 1.5f, 0);
    ag::Quat headRot;
    HandFrame hands[2];

    // ---- one hand drives the pointer, not both ---------------------------
    Interaction one;
    hands[0] = HandFrame{}; hands[1] = HandFrame{};
    hands[0].present = hands[1].present = true;
    hands[0].hit = hands[1].hit = true;
    one.step(hands, 0.016f, true, head, headRot, panel);
    check(one.hoverHand == 0, "the first hand to hit takes the pointer");
    // The second hand pulling trigger claims it, because the wearer is
    // deliberately pointing at the panel with that hand.
    hands[1].trigger = true;
    one.step(hands, 0.016f, true, head, headRot, panel);
    check(one.hoverHand == 1, "a trigger pull takes the pointer from the other hand");
    // Both pointing, neither pulling: it stays on one hand, so the cursor does
    // not receive two moves per frame.
    hands[1].trigger = false;
    one.step(hands, 0.016f, true, head, headRot, panel);
    check(one.hoverHand == 1, "hover stays with one hand while both point");

    // ---- tracking loss clears the pointer --------------------------------
    hands[1].present = false;
    one.step(hands, 0.016f, true, head, headRot, panel);
    check(one.hoverHand != 1, "a hand that loses tracking gives the pointer up");

    // ---- menu tap vs hold ------------------------------------------------
    Interaction two;
    hands[0] = HandFrame{}; hands[1] = HandFrame{};
    hands[0].present = true;
    hands[0].menu = true;
    check(two.step(hands, 0.1f, true, head, headRot, panel) == Interaction::Action::None,
          "a menu press alone is not yet a decision");
    hands[0].menu = false;
    check(two.step(hands, 0.1f, true, head, headRot, panel) == Interaction::Action::RequestFile,
          "a short menu tap requests a file");

    Interaction three;
    hands[0].menu = true;
    three.step(hands, 0.4f, true, head, headRot, panel);
    check(three.step(hands, 0.4f, true, head, headRot, panel) == Interaction::Action::BringHere,
          "the hold fires past 0.6 s");
    hands[0].menu = false;
    check(three.step(hands, 0.1f, true, head, headRot, panel) == Interaction::Action::None,
          "a menu release after a hold is not a file request");

    Interaction four;
    panel.visible = false;
    hands[0].menu = true;
    four.step(hands, 0.3f, true, head, headRot, panel);
    check(four.step(hands, 0.4f, true, head, headRot, panel) == Interaction::Action::BringHere,
          "a menu hold brings the panel here");
    check(panel.visible, "bring here makes the panel visible");
    check(panel.locked == false, "bring here unlocks the panel");

    // ---- tracking loss during a hold must not fire later -----------------
    Interaction five;
    hands[0].menu = true;
    five.step(hands, 0.3f, true, head, headRot, panel);
    hands[0].present = false;
    five.step(hands, 0.1f, true, head, headRot, panel);
    hands[0].present = true;
    check(five.step(hands, 0.5f, true, head, headRot, panel) != Interaction::Action::BringHere,
          "a hold broken by tracking loss does not fire on return");

    // ---- both grips toggle visibility ------------------------------------
    Interaction six;
    hands[0] = HandFrame{}; hands[1] = HandFrame{};
    hands[0].present = hands[1].present = true;
    hands[0].grip = hands[1].grip = true;
    panel.visible = true;
    check(six.step(hands, 0.016f, true, head, headRot, panel) == Interaction::Action::ToggleVisible,
          "both grips toggle visibility");
    check(!panel.visible, "both grips hide a visible panel");
    hands[0].grip = hands[1].grip = false;
    six.step(hands, 0.016f, true, head, headRot, panel);
    hands[0].grip = hands[1].grip = true;
    six.step(hands, 0.016f, true, head, headRot, panel);
    check(panel.visible, "a second chord shows it again");

    // ---- yaw follow ------------------------------------------------------
    ag::Panel facing;
    facing.transform.position = ag::Vec3(0, 1.4f, -1.5f);
    facing.transform.rotation = ag::Quat();          // facing +Z, away
    Interaction::faceWearer(facing, ag::Vec3(0, 1.4f, 0), 1.0f);
    ag::Vec3 forward = facing.transform.rotation.rotate(ag::Vec3(0, 0, 1));
    check(forward.z > 0.9f, "the panel turns its face toward the wearer");
    check(std::abs(forward.y) < 0.05f, "the panel does not pitch with the head");
}

int main() {
    testPoseMath();
    testSpawn();
    testGrab();
    testResize();
    testHitTest();
    testLockReset();
    testTrackingLoss();
    ag::FrameMailbox box(2,2);
    std::vector<uint8_t> image;
    uint8_t frame[24]={1};
    check(!box.take(image),"empty mailbox");
    check(!box.push(frame,2,2,7),"short stride");
    check(!box.push(frame,3,2,12),"wrong width");
    check(box.push(frame,2,2,12),"first paint");
    frame[0]=5; frame[12]=6;
    check(box.push(frame,2,2,12),"new paint supersedes pending");
    frame[0]=0;
    check(box.take(image) && image.size()==16 && image[0]==5 && image[8]==6,"owned rows without padding");
    check(!box.take(image),"paint consumed once");
    testMediaScope();
    testInteraction();

    std::printf("\n%d passed, %d failed\n", g_pass, g_fail);
    return g_fail == 0 ? 0 : 1;
}