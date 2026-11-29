#!/usr/bin/env python3
"""Run the actual 1x-to-2x mirror's address shader against an arm64 host pixel oracle."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdk", type=Path, help="patched SDK source checkout")
    parser.add_argument("--glslc", help="also compile the original GLSL to SPIR-V")
    args = parser.parse_args()

    source = (args.sdk / "src/graphics/vulkan/command_processor.cpp").read_text()
    mirror = source.split("bool VulkanCommandProcessor::Fh1SynchronizeResolve(", 1)[1]
    shader = mirror.split('R"glsl(', 1)[1].split(')glsl"', 1)[0]
    scalar = shader[shader.index("uint sourceByteOffset"):]
    # The scalar GLSL operations in this kernel are also valid C++ unsigned operations.
    scalar = scalar.replace("void main()", "void Dispatch()")
    # Exercise the same push-constant selection as the driver, with local mock CVar values.
    selection = mirror[mirror.index("  uint32_t copy_mode ="):mirror.index("  const uint32_t constants[]")]
    harness = Path(__file__).with_suffix(".cpp")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "mirror_shader.inc").write_text(scalar)
        (work / "mirror_selection.inc").write_text(selection)
        executable = work / "test_macos_resolve_copy"
        subprocess.run(["xcrun", "clang++", "-std=c++17", "-arch", "arm64", "-O2",
                        "-I", str(work), str(harness), "-o", str(executable)], check=True)
        subprocess.run([executable], check=True)
        if args.glslc:
            full = work / "mirror.comp"
            full.write_text(shader)
            subprocess.run([args.glslc, "-fshader-stage=compute", str(full),
                            "-o", str(work / "mirror.spv")], check=True)
            print("Full mirror GLSL compiled to SPIR-V")


if __name__ == "__main__":
    main()
