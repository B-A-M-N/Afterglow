// Afterglow overlay — minimal vector/quaternion math.
// Deliberately dependency-free so the same code compiles on Linux for tests
// and on Windows against OpenVR.
#pragma once
#include <cmath>

namespace ag {

struct Vec3 {
    float x = 0, y = 0, z = 0;
    Vec3() = default;
    Vec3(float x_, float y_, float z_) : x(x_), y(y_), z(z_) {}

    Vec3 operator+(const Vec3& o) const { return Vec3(x + o.x, y + o.y, z + o.z); }
    Vec3 operator-(const Vec3& o) const { return Vec3(x - o.x, y - o.y, z - o.z); }
    Vec3 operator*(float s) const { return Vec3(x * s, y * s, z * s); }

    float dot(const Vec3& o) const { return x * o.x + y * o.y + z * o.z; }
    Vec3 cross(const Vec3& o) const {
        return Vec3(y * o.z - z * o.y, z * o.x - x * o.z, x * o.y - y * o.x);
    }
    float length() const { return std::sqrt(dot(*this)); }

    Vec3 normalized() const {
        float len = length();
        // A zero-length vector has no direction. Return a zero vector rather
        // than dividing by zero, and let the caller decide what that means.
        if (len < 1e-8f) return Vec3(0, 0, 0);
        return Vec3(x / len, y / len, z / len);
    }

    bool finite() const {
        return std::isfinite(x) && std::isfinite(y) && std::isfinite(z);
    }
};

inline Vec3 operator*(float s, const Vec3& v) { return v * s; }

// Rotation about the world Y axis, which is what "face the wearer" needs.
// Using a quaternion keeps the transform composable with OpenVR poses.
struct Quat {
    float x = 0, y = 0, z = 0, w = 1;
    Quat() = default;
    Quat(float x_, float y_, float z_, float w_) : x(x_), y(y_), z(z_), w(w_) {}

    static Quat fromYaw(float radians) {
        float half = radians * 0.5f;
        return Quat(0, std::sin(half), 0, std::cos(half));
    }

    Quat operator*(const Quat& o) const {
        return Quat(
            w * o.x + x * o.w + y * o.z - z * o.y,
            w * o.y - x * o.z + y * o.w + z * o.x,
            w * o.z + x * o.y - y * o.x + z * o.w,
            w * o.w - x * o.x - y * o.y - z * o.z);
    }

    Vec3 rotate(const Vec3& v) const {
        // q * v * q^-1, expanded to avoid the temporary allocations.
        Quat p(v.x, v.y, v.z, 0);
        Quat conj(-x, -y, -z, w);
        Quat r = (*this) * p * conj;
        return Vec3(r.x, r.y, r.z);
    }

    Quat normalized() const {
        float n = std::sqrt(x * x + y * y + z * z + w * w);
        if (n < 1e-8f) return Quat();
        return Quat(x / n, y / n, z / n, w / n);
    }

    bool finite() const {
        return std::isfinite(x) && std::isfinite(y) && std::isfinite(z) && std::isfinite(w);
    }
};

// A rigid transform: rotation plus translation, no scale. The overlay's size
// is carried separately in meters so SetOverlayWidthInMeters can own it.
struct Transform {
    Vec3 position;
    Quat rotation;

    Vec3 toWorld(const Vec3& local) const {
        return position + rotation.rotate(local);
    }
    Vec3 toLocal(const Vec3& world) const {
        // Inverse of a rigid transform is transpose of rotation, then subtract.
        Quat conj(-rotation.x, -rotation.y, -rotation.z, rotation.w);
        return conj.rotate(world - position);
    }
};

}  // namespace ag