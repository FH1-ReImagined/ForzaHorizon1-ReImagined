// The shader prebuild's pipeline list (patch 0113, docs/shader_prebuild.md). No game files, GPU or
// Vulkan SDK required. Description is a copy of the SDK's VulkanPipelineCache::PipelineDescription
// declarations (packed bit fields, enums of uint32_t): ToDescription must produce exactly the bytes
// of the descriptions the game stored, in this compiler's layout (58 bytes with Clang/GCC, 60 with
// MSVC and clang-cl), from the same compiler-independent list.
//
// Also the Direct3D 12 store records that tools/pipeline_list.py's d3d12-* commands read and write
// (#1074): a copy of the SDK's d3d12::PipelineCache::PipelineDescription (private there, and its header
// needs the Windows SDK) must be 64 bytes, its stored record 72, with the shader hashes where the tool
// reads them. Run with the SDK's source folder as the argument (CI does), it also checks that the SDK
// declares the same fields, versions and file headers, and that tools/pipeline_list.py (read from the
// current folder, the repository root) uses the same numbers.
#include <rex/graphics/pipeline_prebuild_file.h>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <regex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
using namespace rex::graphics::pipeline_prebuild_file;
#define CHECK(x) do { if (!(x)) throw std::runtime_error("line " + std::to_string(__LINE__) + ": " #x); } while (false)

namespace {
enum class E : uint32_t {};  // stands for the SDK's enum types (all with uint32_t underneath)
union RenderPassKey {
  struct {
    E msaa_samples : 2;
    uint32_t depth_and_color_used : 5;
    E depth_format : 1;
    E color_0_view_format : 4;
    E color_1_view_format : 4;
    E color_2_view_format : 4;
    E color_3_view_format : 4;
    uint32_t color_rts_use_transfer_formats : 1;
  };
  uint32_t key = 0;
};
#pragma pack(push, 1)
struct RenderTarget {
  E src_color_blend_factor : 4;
  E dst_color_blend_factor : 4;
  E color_blend_op : 3;
  E src_alpha_blend_factor : 4;
  E dst_alpha_blend_factor : 4;
  E alpha_blend_op : 3;
  uint32_t color_write_mask : 4;
};
struct Description {
  uint64_t vertex_shader_hash;
  uint64_t vertex_shader_modification;
  uint64_t pixel_shader_hash;
  uint64_t pixel_shader_modification;
  RenderPassKey render_pass_key;
  E geometry_shader : 2;
  E primitive_topology : 3;
  uint32_t primitive_restart : 1;
  E tessellation_mode : 2;
  uint32_t depth_clamp_enable : 1;
  E polygon_mode : 2;
  uint32_t cull_front : 1;
  uint32_t cull_back : 1;
  uint32_t front_face_clockwise : 1;
  uint32_t rasterizer_discard : 1;
  uint32_t depth_write_enable : 1;
  E depth_compare_op : 3;
  uint32_t stencil_test_enable : 1;
  E stencil_front_fail_op : 3;
  E stencil_front_pass_op : 3;
  E stencil_front_depth_fail_op : 3;
  E stencil_front_compare_op : 3;
  E stencil_back_fail_op : 3;
  E stencil_back_pass_op : 3;
  E stencil_back_depth_fail_op : 3;
  E stencil_back_compare_op : 3;
  uint32_t sample_rate_shading : 1;
  RenderTarget render_targets[4];
};
#pragma pack(pop)

std::vector<uint8_t> Hex(const char* s) {
  std::vector<uint8_t> out;
  for (; s[0] && s[1]; s += 2) out.push_back(uint8_t(std::stoi(std::string(s, 2), nullptr, 16)));
  return out;
}

// A pipeline the game stored on Linux (RADV): depth test, stencil, alpha blending into render
// target 0. Its fields in list order, and its stored description in both layouts
// (tools/pipeline_list.py encode_description).
Entry Sample() {
  Entry e;
  e.vertex_shader_hash = 0x9B5EE39E84345522;
  e.vertex_shader_modification = 0x3;
  e.pixel_shader_hash = 0x8CDF6BDE45CB52DD;
  e.pixel_shader_modification = 0x0000400000000003;
  e.flags = kPartitionMain;
  const uint8_t fields[kFieldCount] = {
      1, 3, 1, 0, 0, 0, 0, 0,                                      // render pass key
      0, 3, 0, 0, 0, 0, 0, 1, 1, 0, 0, 7, 1, 0, 0, 0, 2, 0, 0, 0, 2, 0,  // state
      6, 7, 0, 6, 7, 0, 7,                                         // render target 0
  };
  std::memcpy(e.fields.data(), fields, kFieldCount);
  return e;
}
const char* kClangBytes =
    "225534849ee35e9b0300000000000000dd52cb45de6bdf8c03000000004000008d0000000c300f40000476b0c3"
    "01000000000000000000000000";
const char* kMsvcBytes =
    "225534849ee35e9b0300000000000000dd52cb45de6bdf8c03000000004000008d0000000c300f400004000076"
    "b0c301000000000000000000000000";

// The bytes tools/pipeline_list.py writes for [Sample()] (fbo, versions 20260228/20261018): the
// Python and C++ encoders must agree (launcher/test_shader_prebuild.py checks the same bytes).
const char* kListBytes =
    "5845504c010000000000000028022620181026203a0000000100000060000000b180d814877653ac22553484"
    "9ee35e9b0300000000000000dd52cb45de6bdf8c030000000040000001000000010301000000000000030000"
    "0000000101000007010000000200000002000607000607000700000000000000000000000000000000000000"
    "00000000";

const Versions kVersions{0x20260228, 0x20261018};

void TestDescriptionLayout() {
  Description d;
  std::memset(static_cast<void*>(&d), 0, sizeof(d));
  ToDescription(Sample(), d);
  const auto expected = Hex(sizeof(Description) == 58 ? kClangBytes : kMsvcBytes);
  CHECK(sizeof(Description) == 58 || sizeof(Description) == 60);
  CHECK(expected.size() == sizeof(Description));
  CHECK(std::memcmp(&d, expected.data(), sizeof(d)) == 0);
  std::cout << "description layout: " << sizeof(Description) << " bytes, as stored by the game\n";
}

void TestRoundTrip() {
  std::vector<Entry> entries{Sample()};
  Entry b = Sample();
  b.pixel_shader_hash = 0;
  b.flags = kPartitionUi | kPartitionScene;
  entries.push_back(b);
  const auto bytes = Encode(entries, 0, kVersions);
  CHECK(bytes.size() == kHeaderSize + 2 * kRecordSize);
  const ParseResult r = Parse(bytes.data(), bytes.size(), 0, kVersions);
  CHECK(r.status == Status::kOk);
  CHECK(r.entries.size() == 2 && r.invalid == 0);
  CHECK(r.entries[0].fields == entries[0].fields);
  CHECK(r.entries[0].pixel_shader_modification == 0x0000400000000003);
  CHECK(r.entries[1].pixel_shader_hash == 0 && r.entries[1].flags == (kPartitionUi | kPartitionScene));
  // The Python encoder's bytes.
  const auto python = Hex(kListBytes);
  CHECK(python == Encode({Sample()}, 0, kVersions));
  const ParseResult p = Parse(python.data(), python.size(), 0, kVersions);
  CHECK(p.status == Status::kOk && p.entries.size() == 1 && p.entries[0].fields == Sample().fields);
}

void TestRefused() {
  const auto good = Encode({Sample()}, 0, kVersions);
  CHECK(Parse(good.data(), good.size(), 1, kVersions).status == Status::kOtherApi);
  CHECK(Parse(good.data(), good.size(), 0, {0x20260228, 0x20261019}).status ==
        Status::kOtherVersions);
  CHECK(Parse(good.data(), good.size(), 0, {0x20260301, 0x20261018}).status ==
        Status::kOtherVersions);
  auto damaged = good;
  damaged[kHeaderSize + 40] ^= 1;
  CHECK(Parse(damaged.data(), damaged.size(), 0, kVersions).status == Status::kDamaged);
  CHECK(Parse(good.data(), good.size() - 1, 0, kVersions).status == Status::kDamaged);
  CHECK(Parse(good.data(), 12, 0, kVersions).status == Status::kDamaged);
  auto magic = good;
  magic[0] = 'Y';
  CHECK(Parse(magic.data(), magic.size(), 0, kVersions).status == Status::kDamaged);

  // Values outside an enum, an unknown flag or no vertex shader: the record is skipped.
  std::vector<Entry> entries;
  for (int i = 0; i < 5; ++i) entries.push_back(Sample());
  entries[0].fields[kRtSrcColorBlendFactor] = 15;  // 4 bits, 15 blend factors
  entries[1].fields[kPolygonMode] = 3;
  entries[2].flags |= 1u << 20;
  entries[3].vertex_shader_hash = 0;
  entries[4].fields[kFirstRenderTargetField + 3 * kRenderTargetFieldCount + 2] = 5;  // RT 3 op
  entries.push_back(Sample());
  const auto bytes = Encode(entries, 0, kVersions);
  const ParseResult r = Parse(bytes.data(), bytes.size(), 0, kVersions);
  CHECK(r.status == Status::kOk && r.entries.size() == 1 && r.invalid == 5);
}

void TestSelect() {
  Entry main = Sample();  // main
  Entry ui = Sample();
  ui.flags = kPartitionUi;
  ui.vertex_shader_hash = 2;
  Entry both = Sample();
  both.flags = kPartitionMain | kPartitionScene;
  both.vertex_shader_hash = 3;
  Entry s8 = Sample();  // the render pass key keeps the guest's D24S8 on every device
  s8.vertex_shader_hash = 4;
  s8.fields[kDepthFormat] = 0;
  Entry raster = Sample();
  raster.vertex_shader_hash = 6;
  raster.pixel_shader_modification |= UINT64_C(1) << 63;
  const std::vector<Entry> list{main, ui, both, s8, raster, main};

  Target target;
  target.unused_modification_bits = UINT64_C(1) << 63;
  SelectResult r = Select(list, target);
  // main once, both, s8; the raster variant is never used here; ui is another partition.
  CHECK(r.entries.size() == 3 && r.other_partition == 1 && r.unused_variant == 1);
  CHECK(r.entries[0].vertex_shader_hash == main.vertex_shader_hash);
  CHECK(r.entries[2].vertex_shader_hash == 4 && r.entries[2].fields[kDepthFormat] == 0);
  for (const Entry& e : r.entries) CHECK(e.flags == 0);

  // A scaled raster uses both variants.
  target.unused_modification_bits = 0;
  r = Select(list, target);
  CHECK(r.entries.size() == 4 && r.unused_variant == 0);

  Target scene;
  scene.partition = kPartitionScene;
  r = Select(list, scene);
  CHECK(r.entries.size() == 1 && r.entries[0].vertex_shader_hash == 3);
  Target ui_target;
  ui_target.partition = kPartitionUi;
  r = Select(list, ui_target);
  CHECK(r.entries.size() == 1 && r.entries[0].vertex_shader_hash == 2);
}

// d3d12::PipelineCache's PipelineRenderTarget, PipelineDescription and PipelineStoredDescription
// (REXPACKEDSTRUCT: packed), with E for its enums (all uint32_t underneath; checked below).
namespace d3d12 {
#pragma pack(push, 1)
struct RenderTarget {
  uint32_t used : 1;
  E format : 4;
  E src_blend : 4;
  E dest_blend : 4;
  E blend_op : 3;
  E src_blend_alpha : 4;
  E dest_blend_alpha : 4;
  E blend_op_alpha : 3;
  uint32_t write_mask : 4;
};
struct Description {
  uint64_t vertex_shader_hash;
  uint64_t vertex_shader_modification;
  uint64_t pixel_shader_hash;
  uint64_t pixel_shader_modification;
  int32_t depth_bias;
  float depth_bias_slope_scaled;
  E strip_cut_index : 2;
  uint32_t primitive_topology_type_or_tessellation_mode : 2;
  E geometry_shader : 2;
  uint32_t fill_mode_wireframe : 1;
  E cull_mode : 2;
  uint32_t front_counter_clockwise : 1;
  uint32_t depth_clip : 1;
  E host_msaa_samples : 2;
  E depth_format : 1;
  E depth_func : 3;
  uint32_t depth_write : 1;
  uint32_t stencil_enable : 1;
  uint32_t stencil_read_mask : 8;
  uint32_t stencil_write_mask : 8;
  E stencil_front_fail_op : 3;
  E stencil_front_depth_fail_op : 3;
  E stencil_front_pass_op : 3;
  E stencil_front_func : 3;
  E stencil_back_fail_op : 3;
  E stencil_back_depth_fail_op : 3;
  E stencil_back_pass_op : 3;
  E stencil_back_func : 3;
  RenderTarget render_targets[4];
};
struct StoredDescription {
  uint64_t description_hash;
  Description description;
};
#pragma pack(pop)
// pipeline_list.py D3D12_RECORD, D3D12_VS_AT and D3D12_PS_AT.
static_assert(sizeof(RenderTarget) == 4);
static_assert(sizeof(Description) == 64);
static_assert(sizeof(StoredDescription) == 72);
static_assert(offsetof(StoredDescription, description) + offsetof(Description, vertex_shader_hash) == 8);
static_assert(offsetof(StoredDescription, description) + offsetof(Description, pixel_shader_hash) == 24);

std::string ReadFile(const std::string& path) {
  std::ifstream f(path, std::ios::binary);
  if (!f) throw std::runtime_error("cannot read " + path);
  std::ostringstream out;
  out << f.rdbuf();
  return out.str();
}

// The declarations of a REXPACKEDSTRUCT(name, { ... }) block: one per line, comments and spaces
// around them removed.
std::vector<std::string> Block(const std::string& text, const std::string& name) {
  const std::string open = "REXPACKEDSTRUCT(" + name + ", {";
  const size_t begin = text.find(open);
  if (begin == std::string::npos) throw std::runtime_error("no " + name + " in the SDK header");
  const size_t end = text.find("});", begin);
  std::istringstream lines(text.substr(begin + open.size(), end - begin - open.size()));
  std::vector<std::string> out;
  for (std::string line; std::getline(lines, line);) {
    line = line.substr(0, line.find("//"));
    line = std::regex_replace(line, std::regex("^\\s+|\\s+$"), "");
    if (!line.empty()) out.push_back(line);
  }
  return out;
}

uint32_t Number(const std::string& text, const std::string& pattern, const std::string& what) {
  std::smatch m;
  if (!std::regex_search(text, m, std::regex(pattern))) throw std::runtime_error("no " + what);
  return uint32_t(std::stoul(m[1].str(), nullptr, 0));
}

void TestD3D12Layout() {
  StoredDescription r;
  std::memset(static_cast<void*>(&r), 0, sizeof(r));
  r.description.host_msaa_samples = E(2);
  r.description.stencil_back_func = E(7);
  r.description.render_targets[3].write_mask = 0xF;
  const auto* b = reinterpret_cast<const uint8_t*>(&r);
  CHECK(((b[49] >> 3) & 3) == 2);  // pipeline_list.py D3D12_STATE_AT=48, D3D12_MSAA_SHIFT=11
#if defined(_WIN32)
  // clang-cl (MSVC layout), the only compiler Direct3D 12 is built with: the second state word is a
  // u32 of its own (record bytes 52-55).
  CHECK(b[55] == 0xE0);
#else
  // GCC and Clang pack the 27 bits of the first state word and the 32 of the second back to back. The
  // size is the same, but no Direct3D 12 build uses this layout.
  CHECK(b[55] == 0x07);
#endif
  CHECK(b[71] == 0x78);  // write_mask: bits 27-30 of render target 3
  std::cout << "Direct3D 12 store record: " << sizeof(StoredDescription) << " bytes\n";
}

void TestD3D12AgainstSdk(const std::string& sdk) {
  const std::string header = ReadFile(sdk + "/include/rex/graphics/d3d12/pipeline_cache.h");
  const std::vector<std::string> description{
      "uint64_t vertex_shader_hash;", "uint64_t vertex_shader_modification;",
      "uint64_t pixel_shader_hash;", "uint64_t pixel_shader_modification;", "int32_t depth_bias;",
      "float depth_bias_slope_scaled;", "PipelineStripCutIndex strip_cut_index : 2;",
      "uint32_t primitive_topology_type_or_tessellation_mode : 2;",
      "PipelineGeometryShader geometry_shader : 2;", "uint32_t fill_mode_wireframe : 1;",
      "PipelineCullMode cull_mode : 2;", "uint32_t front_counter_clockwise : 1;",
      "uint32_t depth_clip : 1;", "xenos::MsaaSamples host_msaa_samples : 2;",
      "xenos::DepthRenderTargetFormat depth_format : 1;", "xenos::CompareFunction depth_func : 3;",
      "uint32_t depth_write : 1;", "uint32_t stencil_enable : 1;", "uint32_t stencil_read_mask : 8;",
      "uint32_t stencil_write_mask : 8;", "xenos::StencilOp stencil_front_fail_op : 3;",
      "xenos::StencilOp stencil_front_depth_fail_op : 3;", "xenos::StencilOp stencil_front_pass_op : 3;",
      "xenos::CompareFunction stencil_front_func : 3;", "xenos::StencilOp stencil_back_fail_op : 3;",
      "xenos::StencilOp stencil_back_depth_fail_op : 3;", "xenos::StencilOp stencil_back_pass_op : 3;",
      "xenos::CompareFunction stencil_back_func : 3;",
      "PipelineRenderTarget render_targets[xenos::kMaxColorRenderTargets];",
      "static constexpr uint32_t kVersion = 0x20210425;"};
  CHECK(Block(header, "PipelineDescription") == description);
  const std::vector<std::string> render_target{
      "uint32_t used : 1;", "xenos::ColorRenderTargetFormat format : 4;",
      "PipelineBlendFactor src_blend : 4;", "PipelineBlendFactor dest_blend : 4;",
      "xenos::BlendOp blend_op : 3;", "PipelineBlendFactor src_blend_alpha : 4;",
      "PipelineBlendFactor dest_blend_alpha : 4;", "xenos::BlendOp blend_op_alpha : 3;",
      "uint32_t write_mask : 4;"};
  CHECK(Block(header, "PipelineRenderTarget") == render_target);
  CHECK(Block(header, "PipelineStoredDescription") ==
        (std::vector<std::string>{"uint64_t description_hash;", "PipelineDescription description;"}));
  CHECK(Block(header, "ShaderStoredHeader") ==
        (std::vector<std::string>{"uint64_t ucode_data_hash;", "uint32_t ucode_dword_count : 31;",
                                  "xenos::ShaderType type : 1;",
                                  "static constexpr uint32_t kVersion = 0x20201219;"}));
  for (const char* e : {"PipelineStripCutIndex", "PipelineGeometryShader", "PipelineCullMode",
                        "PipelineBlendFactor"}) {
    CHECK(header.find(std::string("enum class ") + e + " : uint32_t {") != std::string::npos);
  }
  const std::string xenos = ReadFile(sdk + "/include/rex/graphics/xenos.h");
  for (const char* e : {"MsaaSamples", "DepthRenderTargetFormat", "CompareFunction", "StencilOp",
                        "ColorRenderTargetFormat", "BlendOp", "ShaderType"}) {
    CHECK(xenos.find(std::string("enum class ") + e + " : uint32_t {") != std::string::npos);
  }
  CHECK(xenos.find("constexpr uint32_t kMaxColorRenderTargets = 4;") != std::string::npos);
  const std::string dxbc = ReadFile(sdk + "/include/rex/graphics/pipeline/shader/dxbc_translator.h");
  const uint32_t modification =
      Number(dxbc, "static constexpr uint32_t kVersion = (0x[0-9A-Fa-f]+);", "Modification::kVersion");
  const std::regex any_version("kVersion = 0x");
  CHECK(std::distance(std::sregex_iterator(dxbc.begin(), dxbc.end(), any_version), std::sregex_iterator()) == 1);
  // The file header: 'XEPS', 'DXRO' or 'DXRT', max(description, modification) byte-swapped.
  const std::string cpp = ReadFile(sdk + "/src/graphics/d3d12/pipeline_cache.cpp");
  for (const char* line :
       {"\"{:08X}.{}.d3d12.xpso\", title_id, edram_rov_used ? \"rov\" : \"rtv\"",
        "const uint32_t pipeline_storage_magic = 0x53504558;",
        "edram_rov_used ? 0x4F525844 : 0x54525844;",
        "std::max(PipelineDescription::kVersion, DxbcShaderTranslator::Modification::kVersion)",
        "const uint32_t shader_storage_magic = 0x48534558;",
        "sizeof(PipelineStoredDescription)"}) {
    if (cpp.find(line) == std::string::npos) throw std::runtime_error(std::string("SDK lacks: ") + line);
  }
  // tools/pipeline_list.py's numbers.
  const std::string tool = ReadFile("tools/pipeline_list.py");
  CHECK(Number(tool, "\\nD3D12_DESCRIPTION_VERSION = (0x[0-9A-Fa-f]+)", "D3D12_DESCRIPTION_VERSION") ==
        0x20210425);
  CHECK(Number(tool, "\\nD3D12_MODIFICATION_VERSION = (0x[0-9A-Fa-f]+)", "D3D12_MODIFICATION_VERSION") ==
        modification);
  CHECK(Number(tool, "\\nD3D12_RECORD = ([0-9]+)", "D3D12_RECORD") == sizeof(StoredDescription));
  CHECK(Number(tool, "\\nD3D12_HEADER = ([0-9]+)", "D3D12_HEADER") == 12);
  CHECK(Number(tool, "\\nXSH_VERSION = (0x[0-9A-Fa-f]+)", "XSH_VERSION") == 0x20201219);
  CHECK(Number(tool, "\\nXSH_MAGIC = (0x[0-9A-Fa-f]+)", "XSH_MAGIC") == 0x48534558);
  CHECK(Number(tool, "\\nXPSO_MAGIC = (0x[0-9A-Fa-f]+)", "XPSO_MAGIC") == 0x53504558);
  CHECK(Number(tool, "\"rov\": (0x[0-9A-Fa-f]+)", "rov magic") == 0x4F525844);
  CHECK(Number(tool, "\"rtv\": (0x[0-9A-Fa-f]+)", "rtv magic") == 0x54525844);
  std::cout << "Direct3D 12 store: the SDK's declarations and versions match pipeline_list.py (modification "
            << std::hex << modification << std::dec << ")\n";
}
}  // namespace d3d12
}  // namespace

int main(int argc, char** argv) {
  try {
    TestDescriptionLayout();
    TestRoundTrip();
    TestRefused();
    TestSelect();
    d3d12::TestD3D12Layout();
    if (argc > 1) d3d12::TestD3D12AgainstSdk(argv[1]);
  } catch (const std::exception& e) {
    std::cerr << "FAILED: " << e.what() << "\n";
    return 1;
  }
  std::cout << "pipeline prebuild list: all checks passed\n";
  return 0;
}
