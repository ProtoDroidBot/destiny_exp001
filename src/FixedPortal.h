#pragma once

#include <cmath>
#include <limits>

namespace fixed_portal
{
struct Vec3 { double x, y, z; };
struct Pair { Vec3 a, b; double radius; };
struct Sample { Vec3 position, velocity; };
struct Hit { int entrance; double seconds; Vec3 point; };

inline bool IsFinite(Vec3 v)
{
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}

inline bool IsValid(const Pair& p)
{
    if (!IsFinite(p.a) || !IsFinite(p.b) || !std::isfinite(p.radius) || p.radius <= 0.0)
        return false;
    const Vec3 offset{p.b.x-p.a.x, p.b.y-p.a.y, p.b.z-p.a.z};
    if (!IsFinite(offset)) return false;
    // Coplanar disks must be disjoint, including their rims. Halve the
    // offsets before testing to avoid overflow when doubling the radius.
    return offset.z != 0.0 || std::hypot(0.5*offset.x, 0.5*offset.y) > p.radius;
}

inline Vec3 MapVector(Vec3 v) { return {-v.x, v.y, -v.z}; }

// Entrance 0 maps A to B. Entrance 1 maps B to A. Both openings face +Z.
inline Vec3 MapPoint(const Pair& p, int entrance, Vec3 point)
{
    const Vec3 src = entrance == 0 ? p.a : p.b;
    const Vec3 dst = entrance == 0 ? p.b : p.a;
    return {dst.x - (point.x-src.x), dst.y + (point.y-src.y), dst.z - (point.z-src.z)};
}

namespace detail
{
inline bool ValidSample(const Sample& s) { return IsFinite(s.position) && IsFinite(s.velocity); }
inline double Middle(double lo, double hi) { return lo + 0.5 * (hi-lo); }
}

// sample(seconds) evaluates the uninterrupted subwarp path in the same frame
// as the apertures. Constant thrust and linear drag allow at most one Z
// velocity reversal in an interval. Split piecewise forces/impacts upstream.
// Eligibility uses a strict sphere-radius inset at the center-plane crossing.
// The aperture has no solid rim geometry. The caller owns wall/exit contacts.
// Both ends are checked, and the earliest front-to-back crossing wins. A
// solid at the same time wins. A start on the plane is never a new crossing.
// On failure the output is unchanged. The caller integrates the unused time.
template<class Sampler>
bool FindCrossing(const Pair& p, double bodyRadius, double seconds, const Sampler& sample,
                  Hit& hit, double solidSeconds = std::numeric_limits<double>::infinity())
{
    if (!IsValid(p) || !std::isfinite(bodyRadius) || bodyRadius < 0.0 || bodyRadius >= p.radius ||
        !std::isfinite(seconds) || seconds <= 0.0 || std::isnan(solidSeconds) || solidSeconds <= 0.0)
        return false;

    double start = 0.0, end = seconds;
    Sample first = sample(start), last = sample(end);
    if (!detail::ValidSample(first) || !detail::ValidSample(last)) return false;
    const bool turnsUp = first.velocity.z < 0.0 && last.velocity.z > 0.0;
    const bool turnsDown = first.velocity.z > 0.0 && last.velocity.z < 0.0;
    if (turnsUp || turnsDown)
    {
        // The tick endpoints alone can be on the same side of the aperture.
        double lo = start, hi = end;
        for (unsigned i = 0; i != 64; ++i)
        {
            const double t = detail::Middle(lo, hi);
            if (t == lo || t == hi) break;
            const Sample s = sample(t);
            if (!detail::ValidSample(s)) return false;
            if (s.velocity.z == 0.0) { lo = hi = t; break; }
            if ((s.velocity.z < 0.0) == turnsUp) lo = t;
            else hi = t;
        }
        const double turn = detail::Middle(lo, hi);
        if (turnsUp)   { end = turn; last = sample(end); }
        if (turnsDown) { start = turn; first = sample(start); }
        if (!detail::ValidSample(first) || !detail::ValidSample(last)) return false;
    }
    else if (first.velocity.z >= 0.0 && last.velocity.z >= 0.0) return false;

    Hit best{};
    bool found = false;
    const double eps = std::numeric_limits<double>::epsilon();
    for (int entrance = 0; entrance != 2; ++entrance)
    {
        const Vec3 center = entrance == 0 ? p.a : p.b;
        const double z0 = first.position.z - center.z, z1 = last.position.z - center.z;
        if (!std::isfinite(z0) || !std::isfinite(z1) || !(z0 > 0.0 && z1 <= 0.0)) continue;
        // A stationary end at the plane is a tangent. Allow for round-off
        // when locating a reversal using the normal excursion of this path.
        const double span = std::fabs(z0-z1);
        if ((turnsUp || last.velocity.z == 0.0) && -z1 <= 8.0*eps*span) continue;
        if (turnsDown && z0 <= 8.0*eps*span) continue;

        double lo = start, hi = end;
        if (z1 != 0.0)
        {
            for (unsigned i = 0; i != 64; ++i)
            {
                const double t = detail::Middle(lo, hi);
                if (t == lo || t == hi) break;
                const Sample s = sample(t);
                if (!detail::ValidSample(s)) return false;
                if (s.position.z > center.z) lo = t;
                else hi = t;
            }
        }
        if (hi >= solidSeconds || solidSeconds-hi <= 16.0*eps*seconds) continue;
        if (found && hi >= best.seconds) continue;
        Sample s = sample(hi);
        if (!detail::ValidSample(s)) return false;
        if (s.velocity.z >= 0.0) continue;
        const double radial = std::hypot(s.position.x-center.x, s.position.y-center.y);
        if (!(radial < p.radius-bodyRadius)) continue;
        s.position.z = center.z;
        if (!IsFinite(MapPoint(p, entrance, s.position))) continue;
        best = {entrance, hi, s.position};
        found = true;
    }
    if (found) hit = best;
    return found;
}
} // namespace fixed_portal
