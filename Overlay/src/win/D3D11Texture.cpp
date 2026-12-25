#include "D3D11Texture.h"

#include <d3d11.h>
#include <dxgi.h>

#include <cstdio>

namespace ag {

D3D11Texture::D3D11Texture() = default;

D3D11Texture::~D3D11Texture() { release(); }

bool D3D11Texture::create(uint32_t width, uint32_t height, std::string& error) {
    if (width == 0 || height == 0 || (width % 4) != 0 || (height % 4) != 0) {
        char buffer[160];
        std::snprintf(buffer, sizeof(buffer),
                      "the content size %ux%u is not a positive multiple of four",
                      width, height);
        error = buffer;
        return false;
    }

    release();

    // A single-adapter overlay. The overlay texture must be shareable so the
    // compositor can read it, and it is written by the CPU, so it is a
    // dynamic texture updated with UpdateSubresource.
    D3D_FEATURE_LEVEL levels[] = {D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0};
    HRESULT hr = D3D11CreateDevice(
        nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, levels,
        ARRAYSIZE(levels), D3D11_SDK_VERSION, &device_, nullptr, &context_);
    if (FAILED(hr)) {
        char buffer[160];
        std::snprintf(buffer, sizeof(buffer),
                      "D3D11CreateDevice failed: 0x%08lx", static_cast<unsigned long>(hr));
        error = buffer;
        return false;
    }

    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = width;
    desc.Height = height;
    desc.MipLevels = 1;
    desc.ArraySize = 1;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.Usage = D3D11_USAGE_DEFAULT;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    desc.MiscFlags = D3D11_RESOURCE_MISC_SHARED;

    hr = device_->CreateTexture2D(&desc, nullptr, &texture_);
    if (FAILED(hr)) {
        char buffer[160];
        std::snprintf(buffer, sizeof(buffer),
                      "CreateTexture2D failed: 0x%08lx", static_cast<unsigned long>(hr));
        error = buffer;
        release();
        return false;
    }

    width_ = width;
    height_ = height;
    return true;
}

bool D3D11Texture::update(const uint8_t* bgra, uint32_t stride) {
    if (texture_ == nullptr || context_ == nullptr || bgra == nullptr) return false;
    // A buffer from a different size would upload a torn frame. Refuse it
    // rather than guess.
    if (stride < width_ * 4) return false;

    D3D11_BOX box = {};
    box.right = width_;
    box.bottom = height_;
    box.back = 1;
    context_->UpdateSubresource(texture_, 0, &box, bgra, stride, 0);
    return true;
}

void D3D11Texture::release() {
    if (texture_ != nullptr) { texture_->Release(); texture_ = nullptr; }
    if (context_ != nullptr) { context_->Release(); context_ = nullptr; }
    if (device_ != nullptr) { device_->Release(); device_ = nullptr; }
    width_ = 0;
    height_ = 0;
}

}  // namespace ag
