#include "OverlayApp.h"

#include "CefPlayer.h"
#include "D3D11Texture.h"
#include "MediaPicker.h"
#include "SteamVRInput.h"

#include <openvr.h>

#include <cmath>
#include <cstdio>

namespace ag {

namespace {
// The page is fixed-size so the texture is one size for the life of the
// overlay. 1280x720 is a multiple of four in both axes.
constexpr uint32_t kContentWidth = 1280;
constexpr uint32_t kContentHeight = 720;
std::string fileUrl(const std::string& path) {
    std::string url="file:///";
    for(unsigned char c : path) {
        if(c=='\\') url+='/';
        else if(std::isalnum(c) || c==':' || c=='/' || c=='-' || c=='.' || c=='_') url+=char(c);
        else { char piece[4]; std::snprintf(piece,4,"%%%02X",c); url+=piece; }
    }
    return url;
}
}  // namespace

OverlayApp::OverlayApp() = default;

OverlayApp::~OverlayApp() { stop(); }

bool OverlayApp::start(void* sandbox_info, std::string& error) {
    if (running_) return true;

    vr::EVRInitError initError = vr::VRInitError_None;
    system_ = vr::VR_Init(&initError, vr::VRApplication_Overlay);
    if (system_ == nullptr) {
        error = std::string("VR_Init failed: ") +
                vr::VR_GetVRInitErrorAsEnglishDescription(initError);
        return false;
    }

    // The portable layer is the authority on placement. Seed it from the HMD
    // pose so a cold start puts the panel in front of the wearer, not in front
    // of a stale origin.
    Vec3 headPosition;
    Quat headRotation;
    if (SteamVRInput().headPose(headPosition, headRotation)) {
        panel_.transform = spawnTransform(headPosition, headRotation);
    }
    panel_.aspect = static_cast<float>(kContentWidth) / kContentHeight;

    // The overlay texture must exist before the overlay is created, because
    // the compositor reads it from the first frame.
    texture_.reset(new D3D11Texture());
    if (!texture_->create(kContentWidth, kContentHeight, error)) {
        vr::VR_Shutdown();
        system_ = nullptr;
        return false;
    }

    vr::VROverlayError overlayError =
        vr::VROverlay()->CreateOverlay("afterglow.player", "Afterglow", &overlay_);
    if (overlayError != vr::VROverlayError_None) {
        error = std::string("CreateOverlay failed: ") +
                vr::VROverlay()->GetOverlayErrorNameFromEnum(overlayError);
        texture_.reset();
        vr::VR_Shutdown();
        system_ = nullptr;
        return false;
    }

    vr::VROverlay()->SetOverlayWidthInMeters(overlay_, panel_.widthMeters);
    // The overlay is drawn in the standing universe, at the panel's transform.
    // Keeping the transform explicit is what stops it drifting when the wearer
    // recentres.
    vr::HmdMatrix34_t matrix = {};
    const Quat& q = panel_.transform.rotation;
    // Build the rotation matrix from the quaternion, then set the translation.
    float xx = q.x * q.x, yy = q.y * q.y, zz = q.z * q.z;
    float xy = q.x * q.y, xz = q.x * q.z, yz = q.y * q.z;
    float wx = q.w * q.x, wy = q.w * q.y, wz = q.w * q.z;
    matrix.m[0][0] = 1 - 2 * (yy + zz); matrix.m[0][1] = 2 * (xy - wz);
    matrix.m[0][2] = 2 * (xz + wy);     matrix.m[0][3] = panel_.transform.position.x;
    matrix.m[1][0] = 2 * (xy + wz);     matrix.m[1][1] = 1 - 2 * (xx + zz);
    matrix.m[1][2] = 2 * (yz - wx);     matrix.m[1][3] = panel_.transform.position.y;
    matrix.m[2][0] = 2 * (xz - wy);     matrix.m[2][1] = 2 * (yz + wx);
    matrix.m[2][2] = 1 - 2 * (xx + yy); matrix.m[2][3] = panel_.transform.position.z;
    vr::VROverlay()->SetOverlayTransformAbsolute(
        overlay_, vr::TrackingUniverseStanding, &matrix);

    player_.reset(new CefPlayer());
    // The page is beside the executable. A missing page is a startup failure,
    // not a blank panel: the operator would otherwise see a working overlay
    // showing nothing.
    wchar_t page[MAX_PATH] = {};
    DWORD size=GetModuleFileNameW(nullptr, page, MAX_PATH);
    fs::path html=fs::path(page,page+size).parent_path() / "Afterglow.html";
    std::error_code ec;
    if(!size || size>=MAX_PATH || !fs::is_regular_file(html,ec)) {
        error="Afterglow.html must be beside the executable";
        vr::VROverlay()->DestroyOverlay(overlay_);
        overlay_ = vr::k_ulOverlayHandleInvalid;
        texture_.reset();
        vr::VR_Shutdown();
        system_ = nullptr;
        return false;
    }
    const auto bytes=html.u8string();
    std::string url=fileUrl(std::string(bytes.begin(),bytes.end()));
    if (!player_->start(sandbox_info, url, [this](const uint8_t* bgra, uint32_t w, uint32_t h,
                                    uint32_t stride) {
            // The callback runs on the CEF render thread. Uploading there
            // would race the frame; it is queued and applied on the main
            // thread instead.
            mailbox_.push(bgra,w,h,stride);
        }, [this] {
            std::string selected, reason;
            if (!picker_ || !picker_->chooseInScope(scope_,selected,reason)) {
                if (!reason.empty()) setCaption(reason);
                return std::string();
            }
            return selected;
        }, error)) {
        vr::VROverlay()->DestroyOverlay(overlay_);
        overlay_ = vr::k_ulOverlayHandleInvalid;
        texture_.reset();
        vr::VR_Shutdown();
        system_ = nullptr;
        return false;
    }

    input_.reset(new SteamVRInput());
    if (!input_->bind(error)) {
        // A missing action manifest means the panel cannot be moved. Fail
        // loudly rather than ship an overlay the wearer cannot control.
        player_->stop();
        player_.reset();
        vr::VROverlay()->DestroyOverlay(overlay_);
        overlay_ = vr::k_ulOverlayHandleInvalid;
        texture_.reset();
        vr::VR_Shutdown();
        system_ = nullptr;
        return false;
    }

    picker_.reset(new MediaPicker());
    scope_.addRoot(html.parent_path() / "Media");
    running_ = true;
    return true;
}

void OverlayApp::frame() {
    if (!running_) return;

    player_->pump();
    if (!player_->open()) { stop(); return; }

    // Input: a controller ray against the panel. The gesture state machine is
    // in core/Panel.h; this only feeds it.
    vr::VREvent_t event = {};
    while(system_->PollNextEvent(&event,sizeof(event))) {
        if(event.eventType==vr::VREvent_Quit) {
            system_->AcknowledgeQuit_Exiting();
            stop();
            return;
        }
    }
    auto& grab=grab_;
    const auto now=std::chrono::steady_clock::now();
    float dt=std::chrono::duration<float>(now-lastFrame_).count();
    lastFrame_=now;
    // A long stall must not count as a held gesture, or a paused process
    // would fire "bring here" the moment it resumes.
    if(dt<=0.0f) dt=0.016f;
    if(dt>0.25f) dt=0.25f;

    Vec3 headPos; Quat headRot;
    bool headValid=input_->headPose(headPos,headRot);

    // Read every controller first, then let the interaction layer decide.
    // Deciding inside the per-hand loop is how two hands ended up sending
    // mouse moves at once.
    HandFrame hands[2];
    ControllerFrame frames[2];
    for (uint32_t hand=0; hand<2; ++hand) {
        frames[hand]=input_->read(hand);
        hands[hand].present=frames[hand].present;
        hands[hand].trigger=frames[hand].trigger;
        hands[hand].grip=frames[hand].grip;
        hands[hand].menu=frames[hand].menu;
        hands[hand].hit=frames[hand].present &&
            hitTest(panel_,frames[hand].position,frames[hand].forward).hit;
    }
    Interaction::Action action=interaction_.step(hands,dt,headValid,headPos,headRot,panel_);
    if(action==Interaction::Action::RequestFile) player_->requestFile();
    if(action==Interaction::Action::ToggleVisible) {
        // The panel carries the flag; the runtime owns the window.
        if(panel_.visible) vr::VROverlay()->ShowOverlay(overlay_);
        else vr::VROverlay()->HideOverlay(overlay_);
        if(!panel_.visible) grab.state=GrabState::None;
    }

    for (uint32_t hand = 0; hand < 2; ++hand) {
        const ControllerFrame& controller=frames[hand];
        if (!controller.present) {
            if(grab.hand==int(hand)) grab.state=GrabState::None;
            continue;
        }
        // Only the hand the interaction layer chose moves the cursor. The
        // other hand can still grip and drag, because a grab is deliberate.
        if(interaction_.hoverHand==int(hand) && hands[hand].hit) {
            const auto target=hitTest(panel_,controller.position,controller.forward);
            player_->pointer(int(target.u*(kContentWidth-1)),
                             int(target.v*(kContentHeight-1)),
                             controller.trigger,
                             std::abs(controller.scroll)>.25f?int(controller.scroll*25):0);
            pointer_=int(hand);
        } else if(pointer_==int(hand)) {
            player_->pointer(-1,-1,false,0);
            pointer_=-1;
        }

        if (controller.grip && grab.state == GrabState::None) {
            HitResult hit = hitTest(panel_, controller.position,
                                    controller.forward);
            if (hit.hit) {
                Vec3 c[4];
                panel_.corners(c);
                // The corner nearest the hit is the resize anchor; the body
                // is a move. A hit within a tenth of the panel's width of a
                // corner is treated as that corner.
                float bestDistance = 1e9f;
                Vec3 bestCorner;
                for (int i = 0; i < 4; ++i) {
                    Vec3 local = panel_.transform.toLocal(c[i]);
                    float d = (local - Vec3((hit.u - 0.5f) * panel_.widthMeters,
                                            (0.5f - hit.v) * panel_.heightMeters(),
                                            0)).length();
                    if (d < bestDistance) { bestDistance = d; bestCorner = local; }
                }
                if (bestDistance < panel_.widthMeters * 0.1f) {
                    beginResize(grab, controller.position, panel_, bestCorner,
                                static_cast<int>(hand));
                } else {
                    beginGrab(grab, controller.position, panel_,
                              static_cast<int>(hand));
                }
            }
        } else if (!controller.grip && grab.state != GrabState::None &&
                   grab.hand == static_cast<int>(hand)) {
            grab.state = GrabState::None;
        }

        if (grab.state == GrabState::Moving) {
            panel_.transform.position = grabFollow(grab, controller.position);
        } else if (grab.state == GrabState::Resizing) {
            resizeFollow(grab, controller.position, panel_);
        }
    }

    // Push the panel's size and transform to the runtime. The width is in
    // metres and the height follows the aspect, so the picture is never
    // stretched.
    vr::VROverlay()->SetOverlayWidthInMeters(overlay_, panel_.widthMeters);

    vr::HmdMatrix34_t matrix = {};
    const Quat& q = panel_.transform.rotation;
    float xx = q.x * q.x, yy = q.y * q.y, zz = q.z * q.z;
    float xy = q.x * q.y, xz = q.x * q.z, yz = q.y * q.z;
    float wx = q.w * q.x, wy = q.w * q.y, wz = q.w * q.z;
    matrix.m[0][0] = 1 - 2 * (yy + zz); matrix.m[0][1] = 2 * (xy - wz);
    matrix.m[0][2] = 2 * (xz + wy);     matrix.m[0][3] = panel_.transform.position.x;
    matrix.m[1][0] = 2 * (xy + wz);     matrix.m[1][1] = 1 - 2 * (xx + zz);
    matrix.m[1][2] = 2 * (yz - wx);     matrix.m[1][3] = panel_.transform.position.y;
    matrix.m[2][0] = 2 * (xz - wy);     matrix.m[2][1] = 2 * (yz + wx);
    matrix.m[2][2] = 1 - 2 * (xx + yy); matrix.m[2][3] = panel_.transform.position.z;
    vr::VROverlay()->SetOverlayTransformAbsolute(
        overlay_, vr::TrackingUniverseStanding, &matrix);

    submit();
}

void OverlayApp::submit() {
    if (!mailbox_.take(pixels_)) return;
    if(!texture_->update(pixels_.data(),kContentWidth*4)) {
        OutputDebugStringA("Afterglow texture upload failed");
        return;
    }
    vr::Texture_t texture = {};
    texture.handle = texture_->texture();
    texture.eType = vr::TextureType_DirectX;
    texture.eColorSpace = vr::ColorSpace_Auto;
    // A failure here means the compositor refused the texture. It is not
    // fatal, but it is not silent either: the overlay simply does not appear.
    if(vr::VROverlay()->SetOverlayTexture(overlay_, &texture)!=vr::VROverlayError_None) {
        OutputDebugStringA("Afterglow texture submission failed");
        return;
    }
    if(!shown_) shown_=vr::VROverlay()->ShowOverlay(overlay_)==vr::VROverlayError_None;
}

bool OverlayApp::approveRoot(const std::string& path) {
    return scope_.addRoot(fs::u8path(path));
}

void OverlayApp::setCaption(const std::string& text) {
    std::string escaped;
    for (char c : text) {
        if (c == '"') escaped += "\\\"";
        else if (c == '\\') escaped += "\\\\";
        else escaped += c;
    }
    player_->execute("say(\"" + escaped + "\");");
}

void OverlayApp::stop() {
    if (!running_) return;
    if (overlay_ != vr::k_ulOverlayHandleInvalid) {
        vr::VROverlay()->DestroyOverlay(overlay_);
        overlay_ = vr::k_ulOverlayHandleInvalid;
    }
    if (player_ != nullptr) {
        player_->stop();
        player_.reset();
    }
    input_.reset();
    picker_.reset();
    texture_.reset();
    if (system_ != nullptr) {
        vr::VR_Shutdown();
        system_ = nullptr;
    }
    running_ = false;
}

}  // namespace ag
