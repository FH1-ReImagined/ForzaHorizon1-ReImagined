// Check portable geometry specialization using the SDK's actual shader modification layout.
#include "fh1_geometry_prebuild.h"

#include <cstdint>
#include <cstdio>
#include <cstdlib>

namespace {

using rex::graphics::vulkan::SpecializePrebuildGeometry;
using Modification = rex::graphics::SpirvShaderTranslator::Modification;

enum class Geometry { kNone, kPointList, kRectangleList, kQuadList };
enum class Topology { kPointList, kLineList, kLineStrip, kTriangleList, kTriangleStrip,
                      kTriangleFan, kLineListWithAdjacency, kPatchList };

struct Description {
  Geometry geometry_shader;
  Topology primitive_topology;
  bool primitive_restart = false;
  unsigned tessellation_mode = 0;
  uint64_t vertex_shader_modification = 1;
  uint64_t pixel_shader_modification = UINT64_C(0x400000000001);
  uint64_t pixel_shader_hash = 1;
  bool operator==(const Description&) const = default;
};

struct Policy {
  bool point, rectangle, quad;
  bool IsExpandingPointSpritesInVS() const { return point; }
  bool IsExpandingRectangleListsInVS() const { return rectangle; }
  bool IsConvertingQuadListsToTriangleLists() const { return quad; }
};

#define CHECK(value) do { if (!(value)) { \
  std::fprintf(stderr, "geometry prebuild failed at %d: %s\n", __LINE__, #value); \
  std::exit(1); \
} } while (false)

constexpr Policy kFallback{true, true, true};

void CheckUnchanged(Description source, Policy policy) {
  auto output = source;
  CHECK(!SpecializePrebuildGeometry(output, policy));
  CHECK(output == source);
}

}  // namespace

int main() {
  // Each source/output topology and VS type also occurs in the shipped list/player cache.
  Description point{Geometry::kPointList, Topology::kPointList};
  Description rectangle{Geometry::kRectangleList, Topology::kTriangleList};
  Description quad{Geometry::kQuadList, Topology::kLineListWithAdjacency};
  for (bool generate_parameters : {false, true}) {
    for (bool writes_size : {false, true}) {
      auto input = point;
      Modification vs(input.vertex_shader_modification);
      vs.vertex.output_point_parameters = writes_size;
      vs.vertex.fh1_dirt_seam = 1;
      vs.vertex.fh1_dirt_seam_interpolator = 3;
      Modification ps(input.pixel_shader_modification);
      ps.pixel.param_gen_enable = generate_parameters;
      ps.pixel.param_gen_point = generate_parameters;
      ps.pixel.param_gen_interpolator = generate_parameters ? 4 : 0;
      const uint64_t expected_ps = ps.value;
      ps.pixel.fh1_dirt_seam = 1;
      ps.pixel.fh1_dirt_seam_interpolator = 3;
      input.vertex_shader_modification = vs.value;
      input.pixel_shader_modification = ps.value;
      CHECK(SpecializePrebuildGeometry(input, kFallback));
      CHECK(input.geometry_shader == Geometry::kNone);
      CHECK(input.primitive_topology == Topology::kTriangleStrip && input.primitive_restart);
      CHECK(input.vertex_shader_modification ==
            (generate_parameters ? UINT64_C(0x900010001) : UINT64_C(0x900000001)));
      CHECK(input.pixel_shader_modification == expected_ps);
      CheckUnchanged(input, kFallback);
    }
  }
  auto depth_point = point;
  depth_point.pixel_shader_hash = depth_point.pixel_shader_modification = 0;
  depth_point.vertex_shader_modification |= 1u << 16;  // Guest writes a point size.
  CHECK(SpecializePrebuildGeometry(depth_point, kFallback));
  CHECK(depth_point.vertex_shader_modification == UINT64_C(0x900000001));
  CHECK(depth_point.pixel_shader_modification == 0);

  auto r = rectangle;
  CHECK(SpecializePrebuildGeometry(r, Policy{false, true, false}));
  CHECK(r.geometry_shader == Geometry::kNone);
  CHECK(r.primitive_topology == Topology::kTriangleStrip && r.primitive_restart);
  CHECK(r.vertex_shader_modification == UINT64_C(0xA00000001));
  CHECK(r.pixel_shader_modification == rectangle.pixel_shader_modification);
  CheckUnchanged(r, kFallback);

  auto q = quad;
  CHECK(SpecializePrebuildGeometry(q, Policy{false, false, true}));
  CHECK(q.geometry_shader == Geometry::kNone);
  CHECK(q.primitive_topology == Topology::kTriangleList && !q.primitive_restart);
  CHECK(q.vertex_shader_modification == quad.vertex_shader_modification);
  CHECK(q.pixel_shader_modification == quad.pixel_shader_modification);
  CheckUnchanged(q, kFallback);

  CheckUnchanged(point, {false, true, true});
  CheckUnchanged(rectangle, {true, false, true});
  CheckUnchanged(quad, {true, true, false});
  CheckUnchanged({Geometry::kNone, Topology::kTriangleList}, kFallback);
  for (auto source : {point, rectangle, quad}) {
    auto invalid = source;
    invalid.primitive_topology = Topology::kPatchList;
    CheckUnchanged(invalid, kFallback);
    invalid = source;
    invalid.primitive_restart = true;
    CheckUnchanged(invalid, kFallback);
    invalid = source;
    invalid.tessellation_mode = 1;
    CheckUnchanged(invalid, kFallback);
    invalid = source;
    invalid.vertex_shader_modification |= UINT64_C(9) << 32;
    CheckUnchanged(invalid, kFallback);
    invalid = source;
    invalid.pixel_shader_hash = 0;
    CheckUnchanged(invalid, kFallback);
  }
  std::puts("Mac geometry prebuild: all checks passed");
}
