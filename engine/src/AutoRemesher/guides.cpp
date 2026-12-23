// SPDX-License-Identifier: GPL-3.0-or-later
#include "guides.h"
#include <algorithm>
#include <cmath>
#include <functional>
#include <limits>
#include <map>
#include <queue>

namespace AutoRemesher {

double distanceToSegments(const std::vector<Segment>& segments, const Vector3& point,
    Vector3* direction, Vector3* closest)
{
    double best = std::numeric_limits<double>::max();
    for (const auto& segment : segments) {
        const Vector3 along = segment.second - segment.first;
        const double t = Vector3::dotProduct(point - segment.first, along) / std::max(1e-300, along.lengthSquared());
        const Vector3 on = segment.first + along * std::max(0.0, std::min(1.0, t));
        const double distance2 = (point - on).lengthSquared();
        if (distance2 < best) {
            best = distance2;
            if (direction)
                *direction = along;
            if (closest)
                *closest = on;
        }
    }
    return std::sqrt(best);
}

static void appendSegments(const Polyline& line, std::vector<Segment>* segments)
{
    for (size_t i = 0; i + 1 < line.size(); ++i)
        segments->push_back({ line[i], line[i + 1] });
}

Guides::Guides(std::vector<Polyline> ridges, const std::vector<Polyline>& cavities)
    : m_ridges(std::move(ridges))
{
    for (const auto& line : m_ridges)
        appendSegments(line, &m_ridgeLines);
    for (const auto& line : cavities)
        appendSegments(line, &m_cavitySegments);
}

// The line's corners and a point every few edges, so a traced path cannot take a short cut between them.
static Polyline wayPoints(const Polyline& line, double spacing)
{
    Polyline result { line.front() };
    double walked = 0.0;
    for (size_t i = 0; i + 1 < line.size(); ++i) {
        const Vector3 along = line[i + 1] - line[i];
        const double length = along.length();
        if (length <= 0.0)
            continue;
        double at = spacing - walked;
        for (; at < length; at += spacing)
            result.push_back(line[i] + along * (at / length));
        walked = length - (at - spacing);
        const bool last = i + 2 == line.size();
        if (last || Vector3::dotProduct(along.normalized(), (line[i + 2] - line[i + 1]).normalized()) < 0.85) {
            result.push_back(line[i + 1]);
            walked = 0.0;
        }
    }
    return result;
}

void Guides::embedRidges(std::vector<Vector3>* vertices, const std::vector<std::vector<size_t>>& triangles,
    double sharpDegrees)
{
    m_ridgeEdges.clear();
    m_ridgeSegments.clear();
    if (m_ridges.empty() || triangles.empty())
        return;
    const std::vector<Vector3> original = *vertices;
    std::vector<std::set<size_t>> neighbors(original.size());
    std::vector<Vector3> normals(original.size());
    std::map<std::pair<size_t, size_t>, Vector3> firstNormal;
    std::vector<std::pair<size_t, size_t>> steepEdges;
    std::set<size_t> sharpVertices;
    std::set<std::pair<size_t, size_t>> sharpEdges;
    const double sharpCosine = std::cos(sharpDegrees * std::acos(-1.0) / 180.0);
    double edgeLength = 0.0;
    for (const auto& t : triangles) {
        const Vector3 normal = Vector3::crossProduct(original[t[1]] - original[t[0]], original[t[2]] - original[t[0]]);
        for (size_t i = 0; i < 3; ++i) {
            const size_t a = t[i], b = t[(i + 1) % 3];
            neighbors[a].insert(b);
            neighbors[b].insert(a);
            normals[a] += normal;
            edgeLength += (original[a] - original[b]).length();
            const std::pair<size_t, size_t> edge { std::min(a, b), std::max(a, b) };
            const auto seen = firstNormal.insert({ edge, normal.normalized() });
            if (!seen.second && Vector3::dotProduct(seen.first->second, normal.normalized()) <= sharpCosine) {
                steepEdges.push_back(edge);
            }
        }
    }
    edgeLength /= 3.0 * triangles.size();
    for (const auto& edge : steepEdges) // the others are chips of a scan, or have no room for a loop of their own
        if (isOnRidge(original[edge.first], 0.02 * edgeLength) && isOnRidge(original[edge.second], 0.02 * edgeLength)) {
            sharpEdges.insert(edge);
            sharpVertices.insert({ edge.first, edge.second });
        }
    for (auto& normal : normals)
        normal.normalize();

    const auto closestVertex = [&](const Vector3& point) {
        size_t sharp = original.size();
        for (const size_t i : sharpVertices)
            if (sharp == original.size() || (original[i] - point).lengthSquared() < (original[sharp] - point).lengthSquared())
                sharp = i;
        if (sharp != original.size() && (original[sharp] - point).length() < 1.2 * edgeLength)
            return sharp;
        size_t best = 0;
        for (size_t i = 1; i < original.size(); ++i)
            if ((original[i] - point).lengthSquared() < (original[best] - point).lengthSquared())
                best = i;
        return best;
    };

    std::map<size_t, Vector3> pinned;
    for (const auto& ridge : m_ridges) {
        if (ridge.size() < 2)
            continue;
        std::vector<size_t> stops;
        bool elsewhere = false; // the line belongs to another piece
        for (const auto& point : wayPoints(ridge, 4.0 * edgeLength)) {
            stops.push_back(closestVertex(point));
            elsewhere = elsewhere || (original[stops.back()] - point).length() > 2.0 * edgeLength;
        }
        if (elsewhere)
            continue;
        std::vector<Segment> segments;
        appendSegments(ridge, &segments);

        for (size_t k = 0; k + 1 < stops.size(); ++k) {
            const size_t from = stops[k], to = stops[k + 1];
            if (from == to)
                continue;
            // Shortest path that stays close to the line
            std::map<size_t, double> cost { { from, 0.0 } };
            std::map<size_t, size_t> previous;
            std::priority_queue<std::pair<double, size_t>, std::vector<std::pair<double, size_t>>, std::greater<std::pair<double, size_t>>> queue;
            queue.push({ 0.0, from });
            while (!queue.empty() && queue.top().second != to) {
                const auto top = queue.top();
                queue.pop();
                if (top.first > cost[top.second])
                    continue;
                for (const size_t next : neighbors[top.second]) {
                    const double off = distanceToSegments(segments, original[next]) / edgeLength;
                    if (off > 1.2 && next != to)
                        continue;
                    const bool sharp = sharpEdges.count({ std::min(next, top.second), std::max(next, top.second) }) != 0;
                    const double total = top.first
                        + (original[next] - original[top.second]).length() * (1.0 + 6.0 * off * off) * (sharp ? 0.2 : 1.0);
                    const auto known = cost.find(next);
                    if (known == cost.end() || total < known->second) {
                        cost[next] = total;
                        previous[next] = top.second;
                        queue.push({ total, next });
                    }
                }
            }
            if (queue.empty())
                continue; // no way along the line here: this stretch stays unconstrained
            for (size_t at = to;; at = previous[at]) {
                if (!pinned.count(at) && !sharpVertices.count(at)) {
                    Vector3 on;
                    distanceToSegments(segments, original[at], nullptr, &on);
                    pinned[at] = on;
                }
                if (at == from)
                    break;
                m_ridgeEdges.insert({ std::min(at, previous[at]), std::max(at, previous[at]) });
            }
        }
    }

    // Let the vertices around the lines follow along the surface, so no triangle is squashed.
    for (const auto& pin : pinned)
        (*vertices)[pin.first] = pin.second;
    std::set<size_t> around;
    for (const auto& pin : pinned)
        for (const size_t a : neighbors[pin.first]) {
            around.insert(a);
            around.insert(neighbors[a].begin(), neighbors[a].end());
        }
    for (int iteration = 0; iteration < 6; ++iteration) {
        const std::vector<Vector3> before = *vertices;
        for (const size_t i : around) {
            if (pinned.count(i) || sharpVertices.count(i))
                continue;
            Vector3 move;
            for (const size_t j : neighbors[i])
                move += before[j];
            move = move / static_cast<double>(neighbors[i].size()) - before[i];
            (*vertices)[i] = before[i] + (move - normals[i] * Vector3::dotProduct(move, normals[i])) * 0.5;
        }
    }
    for (const auto& edge : m_ridgeEdges)
        m_ridgeSegments.push_back({ (*vertices)[edge.first], (*vertices)[edge.second] });
}

}
