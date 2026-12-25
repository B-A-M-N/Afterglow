// Afterglow overlay — the D3D11 texture the overlay presents.
//
// CEF renders into a CPU buffer. This class uploads that buffer into a
// D3D11 texture and hands it to OpenVR. The upload is the only place pixels
// move, so it is the only place the frame rate can be lost.
#pragma once

#include <d3d11.h>

#include <cstdint>
#include <string>

namespace ag {

class D3D11Texture {
  public:
    D3D11Texture();
    ~D3D11Texture();

    // Create the device and the texture. `width`/`height` are the content
    // size; both must be non-zero and a multiple of four, because the upload
    // copies whole rows.
    bool create(uint32_t width, uint32_t height, std::string& error);

    // Upload a tightly packed BGRA buffer. Returns false when the size does
    // not match, so a stale buffer is never presented as a new frame.
    bool update(const uint8_t* bgra, uint32_t stride);

    ID3D11Texture2D* texture() const { return texture_; }
    uint32_t width() const { return width_; }
    uint32_t height() const { return height_; }

    void release();

  private:
    ID3D11Device* device_ = nullptr;
    ID3D11DeviceContext* context_ = nullptr;
    ID3D11Texture2D* texture_ = nullptr;
    uint32_t width_ = 0;
    uint32_t height_ = 0;
};

}  // namespace ag
