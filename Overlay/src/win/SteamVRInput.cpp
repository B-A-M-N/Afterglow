#include "SteamVRInput.h"

#include <openvr.h>

namespace ag {

bool SteamVRInput::bind(std::string& error) {
    bound_=vr::VRSystem()!=nullptr;
    if (!bound_) error="Controller system unavailable";
    return bound_;
}

ControllerFrame SteamVRInput::read(uint32_t hand) {
    ControllerFrame frame;
    if (!bound_ || hand > 1) return frame;
    auto role = hand==0 ? vr::TrackedControllerRole_LeftHand : vr::TrackedControllerRole_RightHand;
    const auto i = vr::VRSystem()->GetTrackedDeviceIndexForControllerRole(role);
    if (i>=vr::k_unMaxTrackedDeviceCount) return frame;
    vr::TrackedDevicePose_t pose = {};
    vr::VRControllerState_t state = {};
    if (vr::VRSystem()->GetControllerStateWithPose(vr::TrackingUniverseStanding,i,&state,sizeof(state),&pose) && pose.bPoseIsValid) {
        const auto& m=pose.mDeviceToAbsoluteTracking;
        frame.scroll=state.rAxis[0].y;
        frame.present = true;
        frame.position = Vec3(m.m[0][3], m.m[1][3], m.m[2][3]);
        // The controller's forward is its -Z column.
        frame.forward = Vec3(-m.m[0][2], -m.m[1][2], -m.m[2][2]).normalized();
        frame.trigger = (state.ulButtonPressed &
                         vr::ButtonMaskFromId(vr::k_EButton_SteamVR_Trigger)) != 0;
        frame.grip = (state.ulButtonPressed &
                      vr::ButtonMaskFromId(vr::k_EButton_Grip)) != 0;
        frame.menu = (state.ulButtonPressed &
                      vr::ButtonMaskFromId(vr::k_EButton_ApplicationMenu)) != 0;
        return frame;
    }
    return frame;
}

bool SteamVRInput::headPose(Vec3& position, Quat& rotation) {
    if (vr::VRSystem() == nullptr) return false;
    vr::TrackedDevicePose_t pose = {};
    vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(
        vr::TrackingUniverseStanding, 0.0f, &pose, 1);
    if (!pose.bPoseIsValid) return false;
    const vr::HmdMatrix34_t& m = pose.mDeviceToAbsoluteTracking;
    position = Vec3(m.m[0][3], m.m[1][3], m.m[2][3]);
    // Extract yaw from the forward vector. The panel only ever yaws, so the
    // pitch and roll the headset carries are deliberately dropped.
    Vec3 forward(-m.m[0][2], -m.m[1][2], -m.m[2][2]);
    Vec3 flat(forward.x, 0, forward.z);
    if (flat.length() < 0.5f) flat = Vec3(0, 0, -1);
    flat = flat.normalized();
    rotation = Quat::fromYaw(std::atan2(-flat.x, -flat.z));
    return true;
}

}  // namespace ag
