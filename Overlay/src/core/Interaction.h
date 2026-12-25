// Afterglow overlay — which hand acts, and what each gesture means.
//
// Panel.h owns where the panel is. This owns the decisions around it: one hand
// drives the pointer at a time, a menu hold means "bring it back", a menu tap
// means "pick a file", and both grips mean "show or hide". All of it is pure
// state with no OpenVR, D3D or CEF dependency, so the same decisions that run
// on the Windows overlay compile and are tested on the Linux host.
#pragma once
#include "Math.h"
#include "Panel.h"

#include <algorithm>
#include <cmath>

namespace ag {

// One controller's state for this frame. Produced by the platform layer, which
// is the only part that knows what an OpenVR action is called.
struct HandFrame {
    bool present = false;
    bool trigger = false;
    bool grip = false;
    bool menu = false;
    bool hit = false;      // the pointing ray struck the panel
};

struct Interaction {
    // A menu hold this long means "bring the panel here"; a shorter press is a
    // file request. Both gestures already exist in the action manifest, so the
    // wearer does not need a new binding to recover a lost screen.
    static constexpr float kHoldSeconds = 0.6f;

    enum class Action {
        None,
        RequestFile,   // a short menu tap
        BringHere,     // a menu hold
        ToggleVisible, // both grips together
    };

    // Which hand owns the pointer. -1 means none. Two hands sending mouse
    // moves at once is what made the cursor jitter when both controllers
    // pointed near the panel.
    int hoverHand = -1;
    bool triggerDown[2] = {};

    bool menuDown[2] = {};
    float menuSeconds[2] = {};
    bool holdSent[2] = {};

    bool gripsDown = false;

    Action step(const HandFrame hands[2], float dt,
                bool headValid, const Vec3& headPos, const Quat& headRot,
                Panel& panel) {
        Action action = Action::None;

        // ---- both grips: show or hide -----------------------------------
        bool bothGrips = hands[0].present && hands[1].present &&
                         hands[0].grip && hands[1].grip;
        if (bothGrips && !gripsDown) {
            panel.visible = !panel.visible;
            // A hidden panel must not keep a pointer or a grab alive.
            hoverHand = -1;
            action = Action::ToggleVisible;
        }
        gripsDown = bothGrips;

        // ---- menu: tap requests a file, hold brings the panel back ------
        for (int hand = 0; hand < 2; ++hand) {
            if (!hands[hand].present) {
                // Tracking loss mid-hold must not leave a half-finished
                // gesture that fires when tracking returns.
                menuDown[hand] = false;
                menuSeconds[hand] = 0.0f;
                holdSent[hand] = false;
                continue;
            }
            if (hands[hand].menu) {
                if (!menuDown[hand]) {
                    menuDown[hand] = true;
                    menuSeconds[hand] = 0.0f;
                    holdSent[hand] = false;
                }
                menuSeconds[hand] += dt;
                if (!holdSent[hand] && menuSeconds[hand] >= kHoldSeconds &&
                    headValid) {
                    bringHere(panel, headPos, headRot);
                    hoverHand = -1;
                    holdSent[hand] = true;
                    action = Action::BringHere;
                }
            } else if (menuDown[hand]) {
                // Released. Short enough to be a tap, and no hold already
                // fired, means the wearer wanted the file picker.
                if (!holdSent[hand] && menuSeconds[hand] < kHoldSeconds &&
                    action == Action::None) {
                    action = Action::RequestFile;
                }
                menuDown[hand] = false;
                menuSeconds[hand] = 0.0f;
            }
        }

        // ---- hover arbitration ------------------------------------------
        // A trigger pull claims the pointer, on its rising edge. Two hands
        // resting on the trigger must not fight over the cursor frame by
        // frame, and the wearer pulling a trigger is stating an intent.
        for (int hand = 0; hand < 2; ++hand) {
            bool rising = hands[hand].trigger && !triggerDown[hand];
            if (hands[hand].present && hands[hand].hit && rising) hoverHand = hand;
        }
        triggerDown[0] = hands[0].trigger;
        triggerDown[1] = hands[1].trigger;

        // A hand that stopped hitting, or lost tracking, gives the pointer up.
        if (hoverHand >= 0) {
            bool keep = hands[hoverHand].present && hands[hoverHand].hit;
            if (!keep) hoverHand = -1;
        }
        if (hoverHand < 0) {
            // Otherwise the first hand that hits may drive it. Without this a
            // wearer pointing at the panel with no trigger held would get no
            // hover at all, which is the state the cursor sat in before.
            for (int hand = 0; hand < 2; ++hand) {
                if (hands[hand].present && hands[hand].hit) {
                    hoverHand = hand;
                    break;
                }
            }
        }

        return action;
    }

    // Rotate the panel's yaw only, to face the wearer. Pitch and roll are left
    // alone: a screen that tilts with the head is harder to read, not easier.
    static void faceWearer(Panel& panel, const Vec3& headPos, float blend = 0.15f) {
        Vec3 delta = headPos - panel.transform.position;
        float yaw = std::atan2(delta.x, delta.z);
        // The panel's forward is +Z in its own frame, so the yaw that faces
        // the wearer is the one that points +Z at them.
        Quat target = Quat::fromYaw(yaw).normalized();
        float t = std::clamp(blend, 0.0f, 1.0f);
        Quat out;
        out.x = panel.transform.rotation.x + (target.x - panel.transform.rotation.x) * t;
        out.y = panel.transform.rotation.y + (target.y - panel.transform.rotation.y) * t;
        out.z = panel.transform.rotation.z + (target.z - panel.transform.rotation.z) * t;
        out.w = panel.transform.rotation.w + (target.w - panel.transform.rotation.w) * t;
        panel.transform.rotation = out.normalized();
    }
};

}  // namespace ag