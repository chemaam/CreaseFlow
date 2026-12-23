// SPDX-License-Identifier: GPL-3.0-or-later
// The lines that decide where the edge loops go. Ridges are hard: they become mesh edges and a loop must run on
// them. Cavities are soft: they only turn the flow of the faces next to them.
#ifndef CREASEFLOW_GUIDES_H
#define CREASEFLOW_GUIDES_H

#include <AutoRemesher/Vector3>
#include <algorithm>
#include <cstddef>
#include <set>
#include <utility>
#include <vector>

namespace AutoRemesher {

using Polyline = std::vector<Vector3>;
using Segment = std::pair<Vector3, Vector3>;

// Distance from a point to the closest segment; optionally the direction of that segment and the closest point on it.
double distanceToSegments(const std::vector<Segment>& segments, const Vector3& point,
    Vector3* direction = nullptr, Vector3* closest = nullptr);

class Guides {
public:
    Guides() = default;
    Guides(std::vector<Polyline> ridges, const std::vector<Polyline>& cavities);

    // Trace the ridges that lie on this piece along its mesh edges, moving those vertices onto the line.
    // Edges sharper than `sharpDegrees` that already lie on a ridge are used as they are.
    void embedRidges(std::vector<Vector3>* vertices, const std::vector<std::vector<size_t>>& triangles,
        double sharpDegrees);

    // Whether the point lies on a ridge line, give or take `tolerance`.
    bool isOnRidge(const Vector3& point, double tolerance) const
    {
        return distanceToSegments(m_ridgeLines, point) <= tolerance;
    }

    bool isRidgeEdge(size_t a, size_t b) const
    {
        return !m_ridgeEdges.empty() && m_ridgeEdges.count({ std::min(a, b), std::max(a, b) }) != 0;
    }
    const std::vector<Segment>& ridgeSegments() const { return m_ridgeSegments; }
    const std::vector<Segment>& cavitySegments() const { return m_cavitySegments; }

private:
    std::vector<Polyline> m_ridges;
    std::vector<Segment> m_ridgeLines, m_ridgeSegments, m_cavitySegments;
    std::set<std::pair<size_t, size_t>> m_ridgeEdges;
};

}

#endif
