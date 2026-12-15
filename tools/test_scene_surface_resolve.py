#!/usr/bin/env python3
"""The scene surface's banded resolve (ReIGlue 0690) against the tiles' resolves, bit for bit.

R1 of the native renderer draws the world scene once into one 1280x720 image with N samples and
makes its resolves in bands, each band a tile's resolve: the stock dump shader writes the band's
samples into the EDRAM buffer (its first tile not wrapped: the shader wraps only the EDRAM
address), then the stock copy shader copies it with the tile's EDRAM layout. This test runs both
ways on any Vulkan device (lavapipe will do) on the same random and edge samples:

  tiles: each band's samples in a tile-shaped render target (1280x512, the tiled frame's colour at
         EDRAM tile 0 and depth at 1024), dumped and copied as the tiled frame's resolve of it;
  bands: all of them in one 1280x720 image, dumped and copied by the band table of
         rex/graphics/fh1_scene_pass.h (compiled here from the SDK checkout),

colour (R16G16B16A16_SFLOAT samples: random float16 bits, NaN, infinities, denormals, negative and
values past 7e3's range) to the 7e3 scene's 2:10:10:10 destination with exp bias -2, and depth
(D32_SFLOAT_S8_UINT: random and edge depths, random stencil) to its 24:8 float destination. Both
destinations must be equal byte for byte, every pixel of the 1280x720 destination must have been
written by each path, and neither may be close to constant. The EDRAM buffer starts with a
different fill in each path (0xAB for the tiles, 0x5A for the bands), so a copy that reads a word
its own dump did not write makes the outputs differ.

4x is the real comparison: the tiled frame's three tiles (colour at EDRAM 0, depth at 1024, each
resolved from its own 1280x256 target) against the three bands of one image. At 2x there is no
tiled frame of this scene to reproduce (R1 resolves 2x in one band): the reference is a stock 2x
1280x720 render target at the one-pass scene's own bases, colour 0 and depth 720 (which wraps past
tile 2047), against the band at base 0. So 2x depth checks the band's placement and the wrap; 2x
colour has the same placement in both paths and is a smoke run of the 2x shaders only.

The band table is the plugin's; the band's resolve registers (destination base, rows, range, EDRAM
layout) are not rebuilt from the plugin here but by this script (pack_*): the SDK's unit test
fh1.scene_band checks the plugin's own against the game's recorded tile resolves.

The copy shaders are the SDK's own SPIR-V (src/graphics/shaders/vulkan_spirv). The dump shaders
are built by the plugin at run time (VulkanRenderTargetCache::GetDumpPipeline), so they are not in
the SDK's sources. tools/tests/scene-surface-resolve holds the four the scene surface uses (7e3
colour and D24FS8 depth, 4x and 2x), as the plugin built them in a capture run (dump_modules.json
says which); with no --dump-spirv-4x / --dump-spirv-2x the test uses that folder for both. A
folder with a dump_modules.json is checked first: every module's sha256, and the sha256 of the
SDK sources that generate the modules (GetDumpPipeline's body, the SPIR-V builder and translator
helpers it calls, the glslang commit) against those of the capture's SDK. If any source differs,
the modules may no longer be what the plugin builds: the run stops and new ones must be captured.
--dump-spirv-4x / --dump-spirv-2x may also name a folder of the modules Mesa wrote with
MESA_SPIRV_DUMP_PATH during a game run with a fresh driver cache; in any folder the ones named
xe_edram_dump_* are picked out by what they read (multisampled colour or depth and stencil) and
the samples they decode.

--control wrap (the band's first tile wrapped into the EDRAM, as a dump that wrapped the source
too would need), --control select (the colour average of sample 0 only) and --control rows (each
band's dump one tile row short, so its copy reads the fill there) must make it fail. Each control
knows which outputs it must change: wrap both colour and depth wherever a band's first tile lies
past the EDRAM (4x: the third band), select the colour wherever the table's colour select is not
sample 0 (4x and 2x), rows every output (colour and depth, 4x and 2x); every other output must
stay equal. A control run passes ("CONTROL
SEEN") only when every output it must change differs, every other is equal, and at least one
output it must change was run: `--control wrap` with only 2x has nothing to observe and fails.

Each run prints the SDK checkout's commit, the seed, and the file name and sha256 of every dump
module it picked, so a result names what it ran.

A required local check for a change to the scene surface's resolve (no workflow runs it: it needs
a Vulkan device). With a ReIGlue checkout (a git clone at the commit tools/build_rexglue_sdk.sh
pins; no build needed):

  VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json python3 tools/test_scene_surface_resolve.py \\
      --sdk <ReIGlue checkout> [--control wrap|select|rows]

VK_ICD_FILENAMES picks the device (the first one the loader lists is used; the line "device:"
names it). When the check of the committed modules fails, or for a change to the dump shaders
themselves: on Linux, run the game once at 4x and once at 2x with FORZA_TEST_SCENE_SURFACE=4 or 2,
--scene_msaa=off, MESA_SPIRV_DUMP_PATH=<folder> and a fresh driver cache (XDG_CACHE_HOME), give
the folders with --dump-spirv-4x <4x folder> --dump-spirv-2x <2x folder>, and add --record "<what
was run>" to replace the committed modules and dump_modules.json with the picked ones (the
sources' sha256 then come from --sdk, which must be the capture's SDK).

Needs the Python vulkan package, glslc (the fill shader) and a C++17 compiler (the band table).
"""

from pathlib import Path
import argparse
import hashlib
import json
import os
import random
import struct
import subprocess
import sys
import tempfile

import vulkan as v

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--sdk", required=True, type=Path, help="ReIGlue checkout with 0690")
parser.add_argument("--dump-spirv-4x", type=Path, help="SPIR-V modules of a 4x capture run")
parser.add_argument("--dump-spirv-2x", type=Path, help="SPIR-V modules of a 2x capture run")
parser.add_argument("--record", metavar="DESCRIPTION", help="replace the committed dump modules with the ones picked from the two capture folders")
parser.add_argument("--control", choices=["wrap", "select", "rows"])
parser.add_argument("--glslc", default="glslc")
parser.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
parser.add_argument("--seed", type=int, default=690)
args = parser.parse_args()
COMMITTED = Path(__file__).resolve().parent / "tests" / "scene-surface-resolve"
if args.record and not (args.dump_spirv_4x and args.dump_spirv_2x):
    parser.error("--record needs --dump-spirv-4x and --dump-spirv-2x")
if not args.dump_spirv_4x and not args.dump_spirv_2x:
    args.dump_spirv_4x = args.dump_spirv_2x = COMMITTED
sample_counts = [n for n, d in ((4, args.dump_spirv_4x), (2, args.dump_spirv_2x)) if d]
temporary = tempfile.TemporaryDirectory()
temp = Path(temporary.name)
_sdk_commit = subprocess.run(["git", "-C", str(args.sdk), "describe", "--always", "--abbrev=40", "--dirty"], capture_output=True, text=True)
print("sdk %s: %s; seed %d" % (args.sdk, _sdk_commit.stdout.strip() or "not a git checkout", args.seed), flush=True)

# --- the committed dump modules and the SDK sources that generate them --------------------------
# (path, first line's text, the text that ends the part); None: the whole file.
DUMP_SOURCES = [
    ("src/graphics/vulkan/render_target_cache.cpp", "VkPipeline VulkanRenderTargetCache::GetDumpPipeline(", "\n}\n"),
    ("include/rex/graphics/vulkan/render_target_cache.h", "  union DumpPipelineKey {", "kDumpPushConstantCount,"),
    ("include/rex/graphics/pipeline/shader/spirv_builder.h", None, None),
    ("src/graphics/pipeline/shader/spirv_builder.cpp", None, None),
    ("include/rex/graphics/pipeline/shader/spirv_translator.h", None, None),
    ("src/graphics/pipeline/shader/spirv_translator_rb.cpp", None, None),
    ("include/rex/graphics/util/draw.h", None, None),
]
DUMP_MODULE_NAMES = {(4, False): "dump_color_7e3_4x.spv", (4, True): "dump_depth_d24fs8_4x.spv",
                     (2, False): "dump_color_7e3_2x.spv", (2, True): "dump_depth_d24fs8_2x.spv"}


def dump_source_digests():
    digests = {}
    for path, start, end in DUMP_SOURCES:
        text = (args.sdk / path).read_bytes()
        key = path
        if start:
            first = text.index(start.encode())
            text = text[first : text.index(end.encode(), first) + len(end)]
            key = "%s: %s" % (path, start.strip())
        digests[key] = hashlib.sha256(text).hexdigest()
    glslang = subprocess.run(["git", "-C", str(args.sdk), "rev-parse", "HEAD:thirdparty/glslang"], capture_output=True, text=True)
    digests["thirdparty/glslang (submodule commit)"] = glslang.stdout.strip() if glslang.returncode == 0 else None
    return digests


def check_committed(folder):
    manifest_path = folder / "dump_modules.json"
    if not manifest_path.exists():
        return
    manifest = json.loads(manifest_path.read_text())
    for name, digest in manifest["modules"].items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            sys.exit("%s: %s is not the module dump_modules.json names (sha256)" % (folder, name))
    now = dump_source_digests()
    changed = []
    for key, digest in manifest["sources"].items():
        if now.get(key) is None:
            print("%s: %s not checked (no git checkout)" % (folder, key), flush=True)
        elif now[key] != digest:
            changed.append(key)
    if changed:
        sys.exit(
            "%s: the SDK sources that build the dump shaders differ from the capture's (%s): the committed modules may"
            " not be what this SDK's plugin builds; capture new ones (see the top of this file)" % (folder, "; ".join(changed))
        )
    print("%s: committed dump modules of %s; the SDK sources that build them are the capture's" % (folder, manifest["captured"]), flush=True)


def record_committed(picked):
    COMMITTED.mkdir(parents=True, exist_ok=True)
    modules = {}
    for (samples, is_depth), code in sorted(picked.items()):
        name = DUMP_MODULE_NAMES[(samples, is_depth)]
        (COMMITTED / name).write_bytes(code)
        modules[name] = hashlib.sha256(code).hexdigest()
    manifest = {"captured": "%s (SDK %s)" % (args.record, _sdk_commit.stdout.strip()), "modules": modules, "sources": dump_source_digests()}
    (COMMITTED / "dump_modules.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("recorded the dump modules in %s" % COMMITTED, flush=True)


W, H = 1280, 720
EDRAM_BYTES = 2048 * 80 * 16 * 4

# --- the band table, from the SDK's header -----------------------------------------------------
helper = temp / "bands.cpp"
helper.write_text(
    r"""
#include <rex/graphics/fh1_scene_pass.h>
#include <cstdio>
#include <initializer_list>
using namespace rex::graphics::fh1_scene_pass;
int main() {
  std::printf("{");
  for (unsigned n : {2u, 4u}) {
    Band b[3];
    unsigned count = GetBands(n, 720, b);
    std::printf("\"%u\": {\"pitch\": %u, \"select\": %u, \"depth_select\": %u, \"msaa\": %u, \"bands\": [",
                n, PitchTiles(n), ColorSampleSelect(n), kDepthSampleSelect, GuestMsaa(n));
    for (unsigned i = 0; i < count; ++i)
      std::printf("%s[%u, %u, %u, %u, %u]", i ? ", " : "", b[i].first_row, b[i].rows,
                  b[i].first_tile, b[i].edram_base, b[i].rows_tiles);
    std::printf("]}%s", n == 2 ? ", " : "");
  }
  std::printf("}\n");
}
"""
)
subprocess.run([args.cxx, "-std=c++17", "-I", str(args.sdk / "include"), str(helper), "-o", str(temp / "bands")], check=True)
TABLE = json.loads(subprocess.run([str(temp / "bands")], check=True, capture_output=True, text=True).stdout)


# --- SPIR-V ------------------------------------------------------------------------------------
def sdk_spirv(name):
    text = (args.sdk / "src/graphics/shaders/vulkan_spirv" / (name + ".h")).read_text()
    body = text[text.index("{", text.index(name + "[]")) + 1 : text.index("};", text.index(name + "[]"))]
    words = [int(w, 16) for w in body.replace("\n", " ").split(",") if w.strip()]
    return struct.pack("<%dI" % len(words), *words)


def spirv_strings(code):
    # The module's names, its multisampled image types, its 32-bit constants, and the source
    # sample count its sample index code is for (GetDumpPipeline): 4x builds the index with
    # OpBitFieldInsert(x & 1, y, 1, 1); 2x selects between two constant indices on y & 1 != 0;
    # 0 when neither is found.
    words = struct.unpack("<%dI" % (len(code) // 4), code)
    names, i = {}, 5
    ms_images, image_sampled_uint = 0, False
    constants, constant_ids, inotequal, instructions = set(), {}, set(), []
    int_types = set()
    while i < len(words):
        op, count = words[i] & 0xFFFF, words[i] >> 16
        if count == 0:
            break
        operands = words[i + 1 : i + count]
        if op == 5:  # OpName
            raw = struct.pack("<%dI" % (count - 2), *operands[1:])
            names[operands[0]] = raw.split(b"\0")[0].decode(errors="replace")
        elif op == 21:  # OpTypeInt: result, width, signedness
            int_types.add(operands[0])
        elif op == 25:  # OpTypeImage: result, sampled type, dim, depth, arrayed, MS, sampled, format
            ms_images += operands[5] == 1
            image_sampled_uint |= operands[5] == 1 and operands[1] in int_types
        elif op == 43 and len(operands) == 3:  # OpConstant
            constants.add(operands[2])
            constant_ids[operands[1]] = operands[2]
        elif op == 171:  # OpINotEqual: type, result, a, b
            inotequal.add(operands[1])
        instructions.append((op, operands))
        i += count
    samples = 0
    for op, operands in instructions:
        if op == 201 and constant_ids.get(operands[4]) == 1 and constant_ids.get(operands[5]) == 1:
            samples |= 4  # OpBitFieldInsert: type, result, base, insert, offset 1, count 1
        elif op == 169 and operands[2] in inotequal and operands[3] in constant_ids and operands[4] in constant_ids:
            samples |= 2  # OpSelect: type, result, condition, constant, constant
    return set(names.values()), ms_images, constants, samples if samples in (2, 4) else 0, image_sampled_uint


def find_dump_shaders(folder, samples):
    # The scene surface's dump shaders in a capture run's modules: the multisampled ones whose
    # sample index code is for `samples`, the 7e3 colour one and the D24FS8 depth one. A run also
    # builds dumps of the game's other multisampled targets (4x and 2x, other formats), so the
    # sample count and the format are both read from the code.
    found = {}
    for path in sorted(folder.iterdir()):
        code = path.read_bytes()
        if len(code) < 20 or struct.unpack("<I", code[:4])[0] != 0x07230203:
            continue
        names, ms_images, constants, code_samples, sampled_uint = spirv_strings(code)
        if "xe_edram_dump_source" not in names or not ms_images or code_samples != samples:
            continue
        is_depth = "xe_edram_dump_stencil" in names
        # The 7e3 packing clamps to 31.875 (0x41FF0000); the 20e4 depth conversion uses 2^-15
        # (0x38000000), D24S8's unorm one 2^24 - 1 (0x4B7FFFFF) instead.
        if (0x38000000 if is_depth else 0x41FF0000) not in constants:
            continue
        found.setdefault(is_depth, {})[code] = (path.name, sampled_uint)
    for is_depth in (False, True):
        if len(found.get(is_depth, {})) != 1:
            sys.exit("%s: %d %dx %s dump shaders, need exactly one" % (folder, len(found.get(is_depth, {})), samples, "D24FS8 depth" if is_depth else "7e3 colour"))
    # The colour source view the dump samples: the plugin's transfer view, integer for the
    # formats it moves as integers, the float16 view for 7e3 (GetColorOwnershipTransferVulkanFormat).
    global dump_view
    dump_view = "uint" if next(iter(found[False].values()))[1] else "float"
    picked = {k: next(iter(v)) for k, v in found.items()}
    for is_depth, code in sorted(picked.items()):
        print(
            "%dx %s dump shader: %s sha256 %s"
            % (samples, "depth" if is_depth else "colour", found[is_depth][code][0], hashlib.sha256(code).hexdigest()),
            flush=True,
        )
    return picked


FILL_GLSL = r"""
#version 450
#extension GL_ARB_shader_stencil_export : require
layout(push_constant) uniform Push { uint row_offset; uint samples; uint is_depth; } pc;
layout(set = 0, binding = 0, std430) readonly buffer Data { uvec4 data[]; };
layout(location = 0) out uvec4 color;
void main() {
  uint x = uint(gl_FragCoord.x), y = uint(gl_FragCoord.y) + pc.row_offset;
  uvec4 value = data[(y * 1280u + x) * pc.samples + uint(gl_SampleID)];
  if (pc.is_depth != 0u) {
    gl_FragDepth = uintBitsToFloat(value.x);
    gl_FragStencilRefARB = int(value.y & 0xFFu);
  } else {
    color = value;
  }
}
"""
VERT_GLSL = r"""
#version 450
void main() {
  vec2 p = vec2(float((gl_VertexIndex << 1) & 2), float(gl_VertexIndex & 2));
  gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""
(temp / "fill.frag").write_text(FILL_GLSL)
(temp / "fill.vert").write_text(VERT_GLSL)
for stage in ("frag", "vert"):
    subprocess.run([args.glslc, "-o", str(temp / ("fill.%s.spv" % stage)), str(temp / ("fill." + stage))], check=True)


# --- device ------------------------------------------------------------------------------------
inst = v.vkCreateInstance(v.VkInstanceCreateInfo(pApplicationInfo=v.VkApplicationInfo(apiVersion=v.VK_MAKE_VERSION(1, 2, 0))), None)
phy = v.vkEnumeratePhysicalDevices(inst)[0]
props = v.vkGetPhysicalDeviceProperties(phy)
print("device:", props.deviceName, flush=True)
family = next(i for i, p in enumerate(v.vkGetPhysicalDeviceQueueFamilyProperties(phy)) if p.queueFlags & v.VK_QUEUE_GRAPHICS_BIT)
features = v.VkPhysicalDeviceFeatures(sampleRateShading=v.VK_TRUE, shaderStorageImageMultisample=v.VK_FALSE)
dev = v.vkCreateDevice(
    phy,
    v.VkDeviceCreateInfo(
        queueCreateInfoCount=1,
        pQueueCreateInfos=[v.VkDeviceQueueCreateInfo(queueFamilyIndex=family, queueCount=1, pQueuePriorities=[1.0])],
        enabledExtensionCount=1,
        ppEnabledExtensionNames=["VK_EXT_shader_stencil_export"],
        pEnabledFeatures=features,
    ),
    None,
)
q = v.vkGetDeviceQueue(dev, family, 0)
mem_props = v.vkGetPhysicalDeviceMemoryProperties(phy)


def memory_type(bits, flags):
    for i in range(mem_props.memoryTypeCount):
        if bits & (1 << i) and mem_props.memoryTypes[i].propertyFlags & flags == flags:
            return i
    raise RuntimeError("no memory type")


def make_buffer(size):
    b = v.vkCreateBuffer(dev, v.VkBufferCreateInfo(size=size, usage=v.VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, sharingMode=v.VK_SHARING_MODE_EXCLUSIVE), None)
    req = v.vkGetBufferMemoryRequirements(dev, b)
    m = v.vkAllocateMemory(dev, v.VkMemoryAllocateInfo(allocationSize=req.size, memoryTypeIndex=memory_type(req.memoryTypeBits, v.VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | v.VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)), None)
    v.vkBindBufferMemory(dev, b, m, 0)
    return b, m, v.vkMapMemory(dev, m, 0, size, 0)


def make_image(width, height, samples, depth):
    fmt = v.VK_FORMAT_D32_SFLOAT_S8_UINT if depth else v.VK_FORMAT_R16G16B16A16_SFLOAT
    usage = v.VK_IMAGE_USAGE_SAMPLED_BIT | (v.VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT if depth else v.VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT)
    image = v.vkCreateImage(
        dev,
        v.VkImageCreateInfo(
            flags=0 if depth else v.VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT,
            imageType=v.VK_IMAGE_TYPE_2D, format=fmt, extent=v.VkExtent3D(width, height, 1), mipLevels=1, arrayLayers=1,
            samples=samples, tiling=v.VK_IMAGE_TILING_OPTIMAL, usage=usage, sharingMode=v.VK_SHARING_MODE_EXCLUSIVE,
            initialLayout=v.VK_IMAGE_LAYOUT_UNDEFINED,
        ),
        None,
    )
    req = v.vkGetImageMemoryRequirements(dev, image)
    m = v.vkAllocateMemory(dev, v.VkMemoryAllocateInfo(allocationSize=req.size, memoryTypeIndex=memory_type(req.memoryTypeBits, 0)), None)
    v.vkBindImageMemory(dev, image, m, 0)

    def view(view_format, aspect):
        return v.vkCreateImageView(dev, v.VkImageViewCreateInfo(image=image, viewType=v.VK_IMAGE_VIEW_TYPE_2D, format=view_format, subresourceRange=v.VkImageSubresourceRange(aspectMask=aspect, levelCount=1, layerCount=1)), None)

    if depth:
        views = {
            "attachment": view(fmt, v.VK_IMAGE_ASPECT_DEPTH_BIT | v.VK_IMAGE_ASPECT_STENCIL_BIT),
            "depth": view(fmt, v.VK_IMAGE_ASPECT_DEPTH_BIT),
            "stencil": view(fmt, v.VK_IMAGE_ASPECT_STENCIL_BIT),
        }
    else:
        # The integer view (the fill writes float16 bits through it) and the float16 one.
        views = {"attachment": view(v.VK_FORMAT_R16G16B16A16_UINT, v.VK_IMAGE_ASPECT_COLOR_BIT), "uint": None}
        views["uint"] = views["attachment"]
        views["float"] = view(fmt, v.VK_IMAGE_ASPECT_COLOR_BIT)
    return {"image": image, "memory": m, "views": views, "depth": depth, "width": width, "height": height}


pool = v.vkCreateCommandPool(dev, v.VkCommandPoolCreateInfo(queueFamilyIndex=family, flags=v.VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT), None)
cmd = v.vkAllocateCommandBuffers(dev, v.VkCommandBufferAllocateInfo(commandPool=pool, level=v.VK_COMMAND_BUFFER_LEVEL_PRIMARY, commandBufferCount=1))[0]
descriptor_pool = v.vkCreateDescriptorPool(
    dev,
    v.VkDescriptorPoolCreateInfo(
        flags=v.VK_DESCRIPTOR_POOL_CREATE_FREE_DESCRIPTOR_SET_BIT, maxSets=64, poolSizeCount=2,
        pPoolSizes=[v.VkDescriptorPoolSize(type=v.VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, descriptorCount=64), v.VkDescriptorPoolSize(type=v.VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, descriptorCount=64)],
    ),
    None,
)


def set_layout(types):
    return v.vkCreateDescriptorSetLayout(dev, v.VkDescriptorSetLayoutCreateInfo(bindingCount=len(types), pBindings=[v.VkDescriptorSetLayoutBinding(binding=i, descriptorType=t, descriptorCount=1, stageFlags=v.VK_SHADER_STAGE_COMPUTE_BIT | v.VK_SHADER_STAGE_FRAGMENT_BIT) for i, t in enumerate(types)]), None)


SB, SI = v.VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, v.VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE
layout_buffer = set_layout([SB])
layout_color_source = set_layout([SI])
layout_depth_source = set_layout([SI, SI])


def pipeline_layout(sets, push_bytes, stage):
    return v.vkCreatePipelineLayout(dev, v.VkPipelineLayoutCreateInfo(setLayoutCount=len(sets), pSetLayouts=sets, pushConstantRangeCount=1, pPushConstantRanges=[v.VkPushConstantRange(stageFlags=stage, offset=0, size=push_bytes)]), None)


def module(code):
    return v.vkCreateShaderModule(dev, v.VkShaderModuleCreateInfo(codeSize=len(code), pCode=code), None)


def compute(code, layout):
    stage = v.VkPipelineShaderStageCreateInfo(stage=v.VK_SHADER_STAGE_COMPUTE_BIT, module=module(code), pName="main")
    return v.vkCreateComputePipelines(dev, None, 1, [v.VkComputePipelineCreateInfo(stage=stage, layout=layout, basePipelineIndex=-1)], None)[0]


# VK_WHOLE_SIZE is ~0 as a 64-bit size (the vulkan package defines it as -1).
WHOLE_SIZE = (1 << 64) - 1


def descriptor_set(layout, writes):
    s = v.vkAllocateDescriptorSets(dev, v.VkDescriptorSetAllocateInfo(descriptorPool=descriptor_pool, descriptorSetCount=1, pSetLayouts=[layout]))[0]
    w = []
    for i, (kind, obj) in enumerate(writes):
        if kind == SB:
            w.append(v.VkWriteDescriptorSet(dstSet=s, dstBinding=i, descriptorCount=1, descriptorType=SB, pBufferInfo=[v.VkDescriptorBufferInfo(buffer=obj, offset=0, range=WHOLE_SIZE)]))
        else:
            w.append(v.VkWriteDescriptorSet(dstSet=s, dstBinding=i, descriptorCount=1, descriptorType=SI, pImageInfo=[v.VkDescriptorImageInfo(imageView=obj, imageLayout=v.VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL)]))
    v.vkUpdateDescriptorSets(dev, len(w), w, 0, None)
    return s


dump_layout_color = pipeline_layout([layout_buffer, layout_color_source], 8, v.VK_SHADER_STAGE_COMPUTE_BIT)
dump_layout_depth = pipeline_layout([layout_buffer, layout_depth_source], 8, v.VK_SHADER_STAGE_COMPUTE_BIT)
copy_layout = pipeline_layout([layout_buffer, layout_buffer], 20, v.VK_SHADER_STAGE_COMPUTE_BIT)
fill_layout = pipeline_layout([layout_buffer], 12, v.VK_SHADER_STAGE_FRAGMENT_BIT)
copy_full_32 = compute(sdk_spirv("resolve_full_32bpp_cs"), copy_layout)
copy_fast_32 = {4: compute(sdk_spirv("resolve_fast_32bpp_4xmsaa_cs"), copy_layout), 2: compute(sdk_spirv("resolve_fast_32bpp_1x2xmsaa_cs"), copy_layout)}

edram = make_buffer(EDRAM_BYTES)
DEST_BYTES = 1280 * 736 * 4


def submit(record):
    v.vkResetCommandBuffer(cmd, 0)
    v.vkBeginCommandBuffer(cmd, v.VkCommandBufferBeginInfo())
    record()
    v.vkEndCommandBuffer(cmd)
    v.vkQueueSubmit(q, 1, [v.VkSubmitInfo(commandBufferCount=1, pCommandBuffers=[cmd])], None)
    v.vkQueueWaitIdle(q)


def barrier_all():
    v.vkCmdPipelineBarrier(cmd, v.VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, v.VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, [v.VkMemoryBarrier(srcAccessMask=v.VK_ACCESS_MEMORY_WRITE_BIT, dstAccessMask=v.VK_ACCESS_MEMORY_READ_BIT | v.VK_ACCESS_MEMORY_WRITE_BIT)], 0, None, 0, None)


def image_barrier(img, old, new):
    aspect = v.VK_IMAGE_ASPECT_DEPTH_BIT | v.VK_IMAGE_ASPECT_STENCIL_BIT if img["depth"] else v.VK_IMAGE_ASPECT_COLOR_BIT
    v.vkCmdPipelineBarrier(cmd, v.VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, v.VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, None, 0, None, 1, [
        v.VkImageMemoryBarrier(srcAccessMask=v.VK_ACCESS_MEMORY_WRITE_BIT, dstAccessMask=v.VK_ACCESS_MEMORY_READ_BIT | v.VK_ACCESS_MEMORY_WRITE_BIT, oldLayout=old, newLayout=new,
                               srcQueueFamilyIndex=v.VK_QUEUE_FAMILY_IGNORED, dstQueueFamilyIndex=v.VK_QUEUE_FAMILY_IGNORED, image=img["image"],
                               subresourceRange=v.VkImageSubresourceRange(aspectMask=aspect, levelCount=1, layerCount=1))])


# --- filling a multisampled image from per-sample data -------------------------------------------
fill_pipelines = {}


def fill_pipeline(samples, depth):
    key = (samples, depth)
    if key in fill_pipelines:
        return fill_pipelines[key]
    if depth:
        attachment = v.VkAttachmentDescription(format=v.VK_FORMAT_D32_SFLOAT_S8_UINT, samples=samples, loadOp=v.VK_ATTACHMENT_LOAD_OP_DONT_CARE, storeOp=v.VK_ATTACHMENT_STORE_OP_STORE,
                                               stencilLoadOp=v.VK_ATTACHMENT_LOAD_OP_DONT_CARE, stencilStoreOp=v.VK_ATTACHMENT_STORE_OP_STORE,
                                               initialLayout=v.VK_IMAGE_LAYOUT_UNDEFINED, finalLayout=v.VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL)
        subpass = v.VkSubpassDescription(pipelineBindPoint=v.VK_PIPELINE_BIND_POINT_GRAPHICS, pDepthStencilAttachment=[v.VkAttachmentReference(attachment=0, layout=v.VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL)])
    else:
        attachment = v.VkAttachmentDescription(format=v.VK_FORMAT_R16G16B16A16_UINT, samples=samples, loadOp=v.VK_ATTACHMENT_LOAD_OP_DONT_CARE, storeOp=v.VK_ATTACHMENT_STORE_OP_STORE,
                                               stencilLoadOp=v.VK_ATTACHMENT_LOAD_OP_DONT_CARE, stencilStoreOp=v.VK_ATTACHMENT_STORE_OP_DONT_CARE,
                                               initialLayout=v.VK_IMAGE_LAYOUT_UNDEFINED, finalLayout=v.VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL)
        subpass = v.VkSubpassDescription(pipelineBindPoint=v.VK_PIPELINE_BIND_POINT_GRAPHICS, colorAttachmentCount=1, pColorAttachments=[v.VkAttachmentReference(attachment=0, layout=v.VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL)])
    render_pass = v.vkCreateRenderPass(dev, v.VkRenderPassCreateInfo(attachmentCount=1, pAttachments=[attachment], subpassCount=1, pSubpasses=[subpass]), None)
    stages = [
        v.VkPipelineShaderStageCreateInfo(stage=v.VK_SHADER_STAGE_VERTEX_BIT, module=module((temp / "fill.vert.spv").read_bytes()), pName="main"),
        v.VkPipelineShaderStageCreateInfo(stage=v.VK_SHADER_STAGE_FRAGMENT_BIT, module=module((temp / "fill.frag.spv").read_bytes()), pName="main"),
    ]
    stencil_op = v.VkStencilOpState(failOp=v.VK_STENCIL_OP_REPLACE, passOp=v.VK_STENCIL_OP_REPLACE, depthFailOp=v.VK_STENCIL_OP_REPLACE, compareOp=v.VK_COMPARE_OP_ALWAYS, compareMask=0xFF, writeMask=0xFF, reference=0)
    pipeline = v.vkCreateGraphicsPipelines(dev, None, 1, [v.VkGraphicsPipelineCreateInfo(
        stageCount=2, pStages=stages, pVertexInputState=v.VkPipelineVertexInputStateCreateInfo(),
        pInputAssemblyState=v.VkPipelineInputAssemblyStateCreateInfo(topology=v.VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST),
        pViewportState=v.VkPipelineViewportStateCreateInfo(viewportCount=1, scissorCount=1),
        pRasterizationState=v.VkPipelineRasterizationStateCreateInfo(polygonMode=v.VK_POLYGON_MODE_FILL, cullMode=v.VK_CULL_MODE_NONE, lineWidth=1.0),
        pMultisampleState=v.VkPipelineMultisampleStateCreateInfo(rasterizationSamples=samples, sampleShadingEnable=v.VK_TRUE, minSampleShading=1.0),
        pDepthStencilState=v.VkPipelineDepthStencilStateCreateInfo(depthTestEnable=v.VK_TRUE, depthWriteEnable=v.VK_TRUE, depthCompareOp=v.VK_COMPARE_OP_ALWAYS, stencilTestEnable=v.VK_TRUE, front=stencil_op, back=stencil_op) if depth else None,
        pColorBlendState=None if depth else v.VkPipelineColorBlendStateCreateInfo(attachmentCount=1, pAttachments=[v.VkPipelineColorBlendAttachmentState(colorWriteMask=0xF)]),
        pDynamicState=v.VkPipelineDynamicStateCreateInfo(dynamicStateCount=2, pDynamicStates=[v.VK_DYNAMIC_STATE_VIEWPORT, v.VK_DYNAMIC_STATE_SCISSOR]),
        layout=fill_layout, renderPass=render_pass, subpass=0, basePipelineIndex=-1)], None)[0]
    fill_pipelines[key] = (render_pass, pipeline)
    return fill_pipelines[key]


def fill(img, samples, data_buffer, row_offset):
    render_pass, pipeline = fill_pipeline(samples, img["depth"])
    fb = v.vkCreateFramebuffer(dev, v.VkFramebufferCreateInfo(renderPass=render_pass, attachmentCount=1, pAttachments=[img["views"]["attachment"]], width=img["width"], height=img["height"], layers=1), None)
    data_set = descriptor_set(layout_buffer, [(SB, data_buffer)])

    def record():
        v.vkCmdBeginRenderPass(cmd, v.VkRenderPassBeginInfo(renderPass=render_pass, framebuffer=fb, renderArea=v.VkRect2D(extent=v.VkExtent2D(img["width"], img["height"]))), v.VK_SUBPASS_CONTENTS_INLINE)
        v.vkCmdBindPipeline(cmd, v.VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline)
        v.vkCmdBindDescriptorSets(cmd, v.VK_PIPELINE_BIND_POINT_GRAPHICS, fill_layout, 0, 1, [data_set], 0, None)
        rows = min(img["height"], H - row_offset)
        v.vkCmdSetViewport(cmd, 0, 1, [v.VkViewport(0, 0, img["width"], img["height"], 0.0, 1.0)])
        v.vkCmdSetScissor(cmd, 0, 1, [v.VkRect2D(extent=v.VkExtent2D(img["width"], rows))])
        v.vkCmdPushConstants(cmd, fill_layout, v.VK_SHADER_STAGE_FRAGMENT_BIT, 0, 12, v.ffi.new("uint32_t[]", [row_offset, samples, int(img["depth"])]))
        v.vkCmdDraw(cmd, 3, 1, 0, 0)
        v.vkCmdEndRenderPass(cmd)
        final = v.VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL if img["depth"] else v.VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL
        image_barrier(img, final, v.VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL)

    submit(record)
    v.vkDestroyFramebuffer(dev, fb, None)


# --- the stock dump and copy, with the plugin's constants ----------------------------------------
def pack_edram_info(pitch, msaa, is_depth, base, fmt):
    return pitch | (msaa << 10) | (is_depth << 12) | (base << 13) | (fmt << 24)


def pack_coordinate_info(width):
    return (width // 8) << 5 | (1 << 16) | (1 << 19)  # offsets 0, width, scale 1x1


def pack_dest_info(dest_format, exp_bias):
    return 2 | (dest_format << 7) | ((exp_bias & 0x3F) << 16)  # endian 8in32


def pack_dest_coordinate_info(offset_y_div_8, select):
    return (1280 // 32) | ((736 // 32) << 10) | (0 << 20) | (offset_y_div_8 << 24) | (select << 28)


def tiled_offset_2d(x, y, pitch, bpb_log2):
    # texture_util::GetTiledOffset2D
    pitch = (pitch + 31) & ~31
    macro = ((x >> 5) + (y >> 5) * (pitch >> 5)) << (bpb_log2 + 7)
    micro = ((x & 7) + ((y & 0xE) << 2)) << bpb_log2
    offset = macro + ((micro & ~0xF) << 1) + (micro & 0xF) + ((y & 1) << 4)
    return ((offset & ~0x1FF) << 3) + ((y & 16) << 7) + ((offset & 0x1C0) << 2) + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6) + (offset & 0x3F)


def dump_and_copy(img, dump_pipeline, first_tile, source_base, rows_tiles, pitch, edram_base, msaa, select, row0, rows, dest):
    is_depth = img["depth"]
    layout = dump_layout_depth if is_depth else dump_layout_color
    source = descriptor_set(layout_depth_source, [(SI, img["views"]["depth"]), (SI, img["views"]["stencil"])]) if is_depth else descriptor_set(layout_color_source, [(SI, img["views"][dump_view])])
    edram_set = descriptor_set(layout_buffer, [(SB, edram[0])])
    dest_set = descriptor_set(layout_buffer, [(SB, dest[0])])
    y_mask = 31
    dest_base = tiled_offset_2d(0, row0 & ~y_mask, 1280, 2)
    constants = [
        pack_edram_info(pitch, msaa, int(is_depth), edram_base, 1 if is_depth else 3),
        pack_coordinate_info(W),
        pack_dest_info(23 if is_depth else 7, 0 if is_depth else -2),
        pack_dest_coordinate_info((row0 & y_mask) >> 3, select),
        dest_base,
    ]
    copy = copy_fast_32[4 if msaa == 2 else 2] if is_depth else copy_full_32
    group_x = (W + 63) >> 6 if is_depth else (W + 31) >> 5
    group_y = (rows + 7) >> 3

    def record():
        v.vkCmdBindPipeline(cmd, v.VK_PIPELINE_BIND_POINT_COMPUTE, dump_pipeline)
        v.vkCmdBindDescriptorSets(cmd, v.VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 2, [edram_set, source], 0, None)
        v.vkCmdPushConstants(cmd, layout, v.VK_SHADER_STAGE_COMPUTE_BIT, 0, 8, v.ffi.new("uint32_t[]", [pitch | (pitch << 10), first_tile | (source_base << 12)]))
        v.vkCmdDispatch(cmd, (80 * pitch + 7) // 8, (16 * rows_tiles + 15) // 16, 1)
        barrier_all()
        v.vkCmdBindPipeline(cmd, v.VK_PIPELINE_BIND_POINT_COMPUTE, copy)
        v.vkCmdBindDescriptorSets(cmd, v.VK_PIPELINE_BIND_POINT_COMPUTE, copy_layout, 0, 2, [edram_set, dest_set], 0, None)
        v.vkCmdPushConstants(cmd, copy_layout, v.VK_SHADER_STAGE_COMPUTE_BIT, 0, 20, v.ffi.new("uint32_t[]", constants))
        v.vkCmdDispatch(cmd, group_x, group_y, 1)
        barrier_all()

    submit(record)
    v.vkFreeDescriptorSets(dev, descriptor_pool, 3, [source, edram_set, dest_set])


def half_bits(rng):
    r = rng.random()
    if r < 0.05:
        return rng.choice([0x7C00, 0xFC00, 0x7E00, 0x7C01, 0xFE00, 0x0001, 0x8001, 0x03FF, 0x0000, 0x8000, 0x4FF8, 0x5000, 0x7BFF, 0x3C00])
    if r < 0.6:
        return rng.randrange(0, 0x5000) | (0x8000 if rng.random() < 0.1 else 0)  # mostly in 7e3's range
    return rng.randrange(0, 0x10000)


def depth_bits(rng):
    r = rng.random()
    if r < 0.05:
        return struct.unpack("<I", struct.pack("<f", rng.choice([0.0, 1.0, 0.5, 2.0 ** -20, 2.0 ** -126, 0.99999994, 0.25])))[0]
    return struct.unpack("<I", struct.pack("<f", rng.random()))[0]


def run(samples, control):
    rng = random.Random(args.seed * 10 + samples)
    table = TABLE[str(samples)]
    pitch, msaa = table["pitch"], table["msaa"]
    count = W * H * samples
    color_data = make_buffer(count * 16)
    depth_data = make_buffer(count * 16)
    color_words, depth_words = [], []
    for _ in range(count):
        color_words += [half_bits(rng), half_bits(rng), half_bits(rng), half_bits(rng)]
        depth_words += [depth_bits(rng), rng.randrange(256), 0, 0]
    color_data[2][:] = struct.pack("<%dI" % len(color_words), *color_words)
    depth_data[2][:] = struct.pack("<%dI" % len(depth_words), *depth_words)
    results = {}
    for is_depth in (False, True):
        data = depth_data if is_depth else color_data
        outputs = {}
        for path in ("tiles", "bands"):
            dest = make_buffer(DEST_BYTES)
            dest[2][:] = b"\xcd" * DEST_BYTES
            # A different fill per path: a copy that reads a word its dump did not write differs.
            edram[2][:] = (b"\xab" if path == "tiles" else b"\x5a") * EDRAM_BYTES
            for b_index, (row0, rows, first_tile, edram_base, rows_tiles) in enumerate(table["bands"]):
                select = table["depth_select"] if is_depth else table["select"]
                if path == "tiles":
                    # The tiled frame: this band's samples in its own tile render target, at the
                    # tiled frame's bases, resolved from there.
                    img = make_image(W, 512 if samples == 4 else H, samples, is_depth)
                    fill(img, samples, data[0], row0)
                    if samples == 4:
                        base = 1024 if is_depth else 0  # the tiled frame's bases
                    else:
                        base = 720 if is_depth else 0  # the one-pass scene's bases
                    dump_and_copy(img, dump_shader(is_depth, samples), base, base, rows_tiles, pitch, base, msaa, select, row0, rows, dest)
                else:
                    if b_index == 0:
                        img = make_image(W, H, samples, is_depth)
                        fill(img, samples, data[0], 0)
                        band_image = img
                    img = band_image
                    tile = first_tile
                    if control == "wrap":
                        tile = edram_base
                    band_select = select
                    if control == "select" and not is_depth:
                        band_select = 0
                    band_rows_tiles = rows_tiles - 1 if control == "rows" else rows_tiles
                    dump_and_copy(img, dump_shader(is_depth, samples), tile, 0, band_rows_tiles, pitch, edram_base, msaa, band_select, row0, rows, dest)
            outputs[path] = bytes(dest[2][:])
        same = outputs["tiles"] == outputs["bands"]
        diff = 0 if same else sum(1 for a, b in zip(outputs["tiles"][::4], outputs["bands"][::4]) if a != b)
        # Neither path may pass by writing nothing (both left at 0xCD) or a constant.
        unwritten = {path: sum(1 for offset in PIXEL_OFFSETS if out[offset : offset + 4] == b"\xcd" * 4) for path, out in outputs.items()}
        distinct = {path: len(set(struct.unpack("<%dI" % (len(out) // 4), out))) for path, out in outputs.items()}
        sound = all(n == 0 for n in unwritten.values()) and all(n >= MIN_DISTINCT_WORDS for n in distinct.values())
        results["depth" if is_depth else "colour"] = (same and sound, sound, diff)
        print(
            "%dx %s: %s (pixels not written: tiles %d, bands %d; distinct words: tiles %d, bands %d; %d words differ)%s"
            % (samples, "depth" if is_depth else "colour", "equal" if same else "DIFFERENT", unwritten["tiles"], unwritten["bands"], distinct["tiles"], distinct["bands"], diff, "" if sound else " NOT WRITTEN"),
            flush=True,
        )
    return results


# The destination offset of every pixel of the 1280x720 resolve (32 bits a pixel, tiled, pitch 1280).
PIXEL_OFFSETS = [tiled_offset_2d(x, y, W, 2) for y in range(H) for x in range(W)]
assert max(PIXEL_OFFSETS) + 4 <= DEST_BYTES
MIN_DISTINCT_WORDS = 10000  # random samples give hundreds of thousands
dump_view = None  # set by find_dump_shaders from the colour dump's source image type
dump_choice = {}


def dump_shader(is_depth, samples):
    return dump_choice[(is_depth, samples)]


def control_changes(control, samples, kind):
    """Whether the control must change this output (else it must leave it equal)."""
    table = TABLE[str(samples)]
    if control == "wrap":
        return any(first_tile != edram_base for _, _, first_tile, edram_base, _ in table["bands"])
    if control == "select":
        return kind == "colour" and table["select"] != 0
    if control == "rows":
        return True
    return False


failures = 0
observed = 0  # outputs the control must change, run
picked_modules = {}
for folder in {args.dump_spirv_4x, args.dump_spirv_2x} - {None}:
    if not args.record:
        check_committed(folder)
for samples in sample_counts:
    folder = args.dump_spirv_4x if samples == 4 else args.dump_spirv_2x
    for is_depth, code in find_dump_shaders(folder, samples).items():
        picked_modules[(samples, is_depth)] = code
        dump_choice[(is_depth, samples)] = compute(code, dump_layout_depth if is_depth else dump_layout_color)
    results = run(samples, args.control)
    if not all(sound for same, sound, diff in results.values()):
        # Coverage first: an output left at its initial value (or a constant) proves nothing, in
        # a plain run or a control run.
        print("%dx: a path left destination pixels unwritten or wrote a constant: the test proves nothing" % samples, flush=True)
        failures += 1
        continue
    for kind, (same, sound, diff) in results.items():
        if not args.control:
            failures += not same
            continue
        must_change = control_changes(args.control, samples, kind)
        observed += must_change
        ok = (not same) if must_change else same
        print(
            "control %s at %dx %s: %s, %s"
            % (args.control, samples, kind, "must differ" if must_change else "must stay equal", "DIFFERENT" if not same else "equal")
            + ("" if ok else " (WRONG)"),
            flush=True,
        )
        failures += not ok
if args.control:
    if not observed:
        print("control %s: no output it must change was run (sample counts %s)" % (args.control, sample_counts), flush=True)
        failures += 1
    print("CONTROL SEEN" if not failures else "CONTROL NOT SEEN")
else:
    print("ALL EQUAL" if not failures else "FAILED")
if args.record:
    if failures or args.control:
        print("not recorded: only a plain run that passes records its modules", flush=True)
        failures += 1
    else:
        record_committed(picked_modules)
sys.exit(1 if failures else 0)
