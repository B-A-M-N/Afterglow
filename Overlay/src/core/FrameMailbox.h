#pragma once
#include <cstdint>
#include <cstring>
#include <mutex>
#include <vector>

namespace ag {
class FrameMailbox {
    std::mutex mutex_;
    const uint32_t w_, h_;
    bool pending_ = false;
    std::vector<uint8_t> pixels_;
public:
    FrameMailbox(uint32_t w, uint32_t h) : w_(w), h_(h) {}
    bool push(const uint8_t* src, uint32_t w, uint32_t h, uint32_t stride) {
        if (!src || w != w_ || h != h_ || stride < w*4 || stride > 65536) return false;
        std::lock_guard<std::mutex> lock(mutex_);
        pixels_.resize(size_t(w) * h * 4);
        for(uint32_t i=0; i<h; ++i)
            std::memcpy(pixels_.data()+size_t(i)*w*4,src+size_t(i)*stride,w*4);
        pending_=true;
        return true;
    }
    bool take(std::vector<uint8_t>& out) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!pending_) return false;
        out.swap(pixels_);
        pending_=false;
        return true;
    }
};
}
