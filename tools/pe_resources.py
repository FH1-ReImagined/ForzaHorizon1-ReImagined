"""The resources of a Windows PE file (an .exe or .dll), read on any OS with the standard library:
which application manifests (RT_MANIFEST) and icons it carries (#1040, #418).
  python tools/pe_resources.py FILE   prints one line per resource and every manifest's text"""
import struct
import sys
from pathlib import Path
from typing import List, NamedTuple, Union

RT_ICON, RT_GROUP_ICON, RT_VERSION, RT_MANIFEST = 3, 14, 16, 24


class Resource(NamedTuple):
    type: Union[int, str]
    name: Union[int, str]
    language: int
    data: bytes


def resources(image: bytes) -> List[Resource]:
    """Every resource of the PE image, from its resource directory (data directory 2)."""
    if image[:2] != b"MZ":
        raise ValueError("not a PE file (no MZ header)")
    pe = struct.unpack_from("<I", image, 0x3C)[0]
    if image[pe:pe + 4] != b"PE\0\0":
        raise ValueError("not a PE file (no PE signature)")
    sections, = struct.unpack_from("<H", image, pe + 6)
    optional_size, = struct.unpack_from("<H", image, pe + 20)
    optional = pe + 24
    magic, = struct.unpack_from("<H", image, optional)
    directories = optional + (112 if magic == 0x20B else 96)   # PE32+ or PE32
    rva, _size = struct.unpack_from("<II", image, directories + 2 * 8)
    if not rva:
        return []
    table = []
    for i in range(sections):
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", image, optional + optional_size + 40 * i + 8)
        table.append((vaddr, max(vsize, raw_size), raw_ptr))

    def offset(addr: int) -> int:
        for vaddr, size, raw_ptr in table:
            if vaddr <= addr < vaddr + size:
                return addr - vaddr + raw_ptr
        raise ValueError(f"RVA {addr:#x} is in no section")

    base = offset(rva)

    def entries(directory: int):
        named, ids = struct.unpack_from("<HH", image, base + directory + 12)
        for i in range(named + ids):
            name, target = struct.unpack_from("<II", image, base + directory + 16 + 8 * i)
            if name & 0x80000000:
                at = base + (name & 0x7FFFFFFF)
                length, = struct.unpack_from("<H", image, at)
                key: Union[int, str] = image[at + 2:at + 2 + 2 * length].decode("utf-16-le")
            else:
                key = name
            yield key, target

    found = []
    for rtype, names in entries(0):
        for name, languages in entries(names & 0x7FFFFFFF):
            for language, leaf in entries(languages & 0x7FFFFFFF):
                data_rva, size = struct.unpack_from("<II", image, base + leaf)
                at = offset(data_rva)
                found.append(Resource(rtype, name, language, image[at:at + size]))
    return found


def manifests(path: Union[str, Path]) -> List[Resource]:
    """The RT_MANIFEST resources of the file at path."""
    return [r for r in resources(Path(path).read_bytes()) if r.type == RT_MANIFEST]


if __name__ == "__main__":
    for r in resources(Path(sys.argv[1]).read_bytes()):
        print(f"type {r.type} name {r.name} language {r.language:#06x} {len(r.data)} bytes")
        if r.type == RT_MANIFEST:
            print(r.data.decode("utf-8", "replace"))
