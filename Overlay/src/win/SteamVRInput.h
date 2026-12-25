// Afterglow overlay — controller input to panel gestures.
//
// Reads the controller pose, turns it into a ray, and hit-tests the panel.
// The gesture state machine lives in core/Panel.h; this file only produces the
// poses and the trigger edges it needs.
#pragma once

#include "../core/Panel.h"

#include <openvr.h>
#include <string>

namespace ag {

struct ControllerFrame {
    bool present = false;
    Vec3 position;
    Vec3 forward;      // the pointing direction, normalised
    bool trigger = false;
    bool grip = false;
    bool menu = false;
    float scroll = 0;
};

class SteamVRInput {
  public:
    // Bind the actions. Returns false when the action manifest is missing, so
    // the overlay fails at startup instead of showing a panel that cannot be
    // moved.
    bool bind(std::string& error);

    // Read one controller. `hand` is vr::k_unHandLeft or k_unHandRight.
    ControllerFrame read(uint32_t hand);

    // The HMD pose, for "bring here".
    bool headPose(Vec3& position, Quat& rotation);

  private:
    vr::VRActionHandle_t trigger_[2] = {vr::k_ulInvalidActionHandle,
                                        vr::k_ulInvalidActionHandle};
    vr::VRActionHandle_t grip_[2] = {vr::k_ulInvalidActionHandle,
                                     vr::k_ulInvalidActionHandle};
    vr::VRActionHandle_t menu_[2] = {vr::k_ulInvalidActionHandle,
                                     vr::k_ulInvalidActionHandle};
    vr::VRActionSetHandle_t set_ = vr::k_ulInvalidActionSetHandle;
    bool bound_ = false;
};

}  // namespace ag
