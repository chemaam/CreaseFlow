// SPDX-License-Identifier: GPL-3.0-or-later
// creaseflow_engine IN.obj OUT.obj --triangles N [--ridges R.txt] [--cavities C.txt] [--detail D.txt --reach R] [--sharp DEGREES]
// Ridge and cavity files hold one line per row: x y z x y z ...
// Exit code: 0 done, 2 failed with "error: reason" on stderr.
#include <AutoRemesher/AutoRemesher>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <fstream>
#include <sstream>
#include <string>

using AutoRemesher::Vector3;

// Triangles per quad side in the intermediate mesh. With 1, ridges closer than a quad share vertices and get mixed up;
// above 2 only the time grows.
static const double kDetail = 2.0;

static int fail(const std::string& reason)
{
    std::fprintf(stderr, "\nerror: %s\n", reason.c_str());
    return 2;
}

static bool readLines(const char* path, std::vector<AutoRemesher::Polyline>* lines)
{
    std::ifstream in(path);
    if (!in)
        return false;
    for (std::string row; std::getline(in, row);) {
        std::istringstream s(row);
        AutoRemesher::Polyline line;
        double x, y, z;
        while (s >> x >> y >> z)
            line.push_back(Vector3(x, y, z));
        if (line.size() > 1)
            lines->push_back(line);
    }
    return true;
}

static int run(int argc, char** argv)
{
    if (argc < 3)
        return fail("usage: creaseflow_engine IN.obj OUT.obj --triangles N [--ridges R.txt] [--cavities C.txt] [--detail D.txt --reach R] [--sharp DEGREES]");
    int triangles = 0;
    double sharp = 60.0, reach = 0.0;
    std::vector<std::pair<Vector3, double>> detail;
    std::vector<AutoRemesher::Polyline> ridges, cavities;
    for (int i = 3; i < argc; i += 2) {
        const std::string option = argv[i];
        if (i + 1 >= argc)
            return fail("missing value for " + option);
        if (option == "--triangles")
            triangles = std::atoi(argv[i + 1]);
        else if (option == "--sharp")
            sharp = std::atof(argv[i + 1]);
        else if (option == "--reach")
            reach = std::atof(argv[i + 1]);
        else if (option == "--detail") {
            std::ifstream points(argv[i + 1]);
            if (!points)
                return fail("cannot read " + std::string(argv[i + 1]));
            for (double x, y, z, size; points >> x >> y >> z >> size;)
                detail.push_back({ Vector3(x, y, z), size });
        } else if (option == "--ridges" || option == "--cavities") {
            if (!readLines(argv[i + 1], option == "--ridges" ? &ridges : &cavities))
                return fail("cannot read " + std::string(argv[i + 1]));
        } else
            return fail("unknown option " + option);
    }
    if (triangles <= 0)
        return fail("--triangles must be positive");
    if (!detail.empty() && reach <= 0)
        return fail("--detail needs a positive --reach");

    std::vector<Vector3> vertices;
    std::vector<std::vector<size_t>> faces;
    std::ifstream in(argv[1]);
    for (std::string line; std::getline(in, line);) {
        std::istringstream s(line);
        std::string kind;
        s >> kind;
        if (kind == "v") {
            double x, y, z;
            if (!(s >> x >> y >> z))
                return fail("bad vertex in the input mesh");
            vertices.push_back(Vector3(x, y, z));
        } else if (kind == "f") {
            size_t a, b, c;
            if (!(s >> a >> b >> c) || !a || !b || !c || a > vertices.size() || b > vertices.size() || c > vertices.size())
                return fail("bad face in the input mesh");
            const Vector3 cross = Vector3::crossProduct(vertices[b - 1] - vertices[a - 1], vertices[c - 1] - vertices[a - 1]);
            if (cross.lengthSquared() > 0)
                faces.push_back({ a - 1, b - 1, c - 1 });
        }
    }
    if (faces.empty())
        return fail("the mesh has no usable faces");

    AutoRemesher::AutoRemesher remesher(vertices, faces);
    remesher.setSharpEdgeDegrees(sharp);
    AutoRemesher::Guides guides(ridges, cavities);
    guides.setDetail(std::move(detail), reach);
    remesher.setGuides(guides);
    remesher.setScaling(kDetail);
    remesher.setTargetTriangleCount(static_cast<size_t>(triangles * kDetail * kDetail));
    if (!remesher.remesh() || remesher.remeshedQuads().empty())
        return fail("no quads could be extracted");

    FILE* out = std::fopen(argv[2], "wb");
    if (!out)
        return fail("cannot write the result");
    for (const auto& p : remesher.remeshedVertices())
        std::fprintf(out, "v %.10g %.10g %.10g\n", p.x(), p.y(), p.z());
    for (const auto& face : remesher.remeshedQuads()) {
        std::fputc('f', out);
        for (size_t i : face)
            std::fprintf(out, " %zu", i + 1);
        std::fputc('\n', out);
    }
    return std::fclose(out) ? fail("cannot write the result") : 0;
}

int main(int argc, char** argv)
{
    try {
        return run(argc, argv);
    } catch (const std::exception& e) {
        return fail(e.what());
    }
}
