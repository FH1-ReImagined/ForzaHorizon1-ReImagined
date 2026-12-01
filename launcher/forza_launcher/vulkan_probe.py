"""The Vulkan devices of this PC and the API version their driver reports (#672).

Runs in a process of its own (gpu.vulkan_devices starts it: `forza-launcher --vulkan-devices FILE`, or this
file with Python), so a broken graphics driver can't take the launcher down with it. It creates a Vulkan
instance through the system loader or the game's macOS Vulkan loader, asks each physical device for its
properties and writes them to FILE as JSON: {"devices": [{"name", "vendor_id", "device_id", "type", "api",
"driver"}]}. Standard library only: it also runs as a plain script.
"""
import ctypes
import json
import os
import sys
from pathlib import Path

VK_API_1_0 = 1 << 22
VK_API_1_3 = VK_API_1_0 | (3 << 12)
VK_INCOMPLETE = 5
PORTABILITY_EXTENSION = b"VK_KHR_portability_enumeration"
VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR = 1
PROPERTIES_SIZE = 4096   # VkPhysicalDeviceProperties is 824 bytes; only its first fields are read


class _AppInfo(ctypes.Structure):
    _fields_ = [("sType", ctypes.c_uint32), ("pNext", ctypes.c_void_p), ("pApplicationName", ctypes.c_char_p),
                ("applicationVersion", ctypes.c_uint32), ("pEngineName", ctypes.c_char_p),
                ("engineVersion", ctypes.c_uint32), ("apiVersion", ctypes.c_uint32)]


class _InstanceInfo(ctypes.Structure):
    _fields_ = [("sType", ctypes.c_uint32), ("pNext", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                ("pApplicationInfo", ctypes.POINTER(_AppInfo)), ("enabledLayerCount", ctypes.c_uint32),
                ("ppEnabledLayerNames", ctypes.c_void_p), ("enabledExtensionCount", ctypes.c_uint32),
                ("ppEnabledExtensionNames", ctypes.POINTER(ctypes.c_char_p))]


class _ExtensionProperties(ctypes.Structure):
    _fields_ = [("extensionName", ctypes.c_char * 256), ("specVersion", ctypes.c_uint32)]


def api_text(version: int) -> str:
    """VK_API_VERSION_MAJOR.MINOR.PATCH of a packed version."""
    return f"{(version >> 22) & 0x7F}.{(version >> 12) & 0x3FF}.{version & 0xFFF}"


def _loader(vulkan_root=None):
    if sys.platform == "win32":
        return ctypes.WinDLL("vulkan-1.dll")
    if sys.platform == "darwin":
        if vulkan_root is None:
            raise OSError("The macOS Vulkan runtime is not installed")
        root = Path(vulkan_root).resolve()
        # Match ReIGlue's ConfigureMacOSVulkanEnvironment, including explicit driver overrides.
        for key in ("VK_DRIVER_FILES", "VK_ICD_FILENAMES"):
            if not os.environ.get(key):
                os.environ[key] = str(root / "share/vulkan/icd.d/MoltenVK_icd.json")
        return ctypes.CDLL(str(root / "lib/libvulkan.1.dylib"))
    try:
        return ctypes.CDLL("libvulkan.so.1")
    except OSError:
        return ctypes.CDLL("libvulkan.so")


def _enumerate(fn, owner, element):
    # VK_INCOMPLETE means the result grew between the count and the fill.
    while True:
        count = ctypes.c_uint32()
        result = fn(owner, ctypes.byref(count), None)
        if result != 0:
            raise OSError(f"{fn.__name__} returned {result}")
        items = (element * count.value)()
        result = fn(owner, ctypes.byref(count), items)
        if result == VK_INCOMPLETE:
            continue
        if result != 0:
            raise OSError(f"{fn.__name__} returned {result}")
        return items[:count.value]


def devices(vulkan_root=None) -> list:
    vk = _loader(vulkan_root)
    vk.vkCreateInstance.restype = ctypes.c_int32
    vk.vkCreateInstance.argtypes = [ctypes.POINTER(_InstanceInfo), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    vk.vkEnumeratePhysicalDevices.restype = ctypes.c_int32
    vk.vkEnumeratePhysicalDevices.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
    vk.vkGetPhysicalDeviceProperties.restype = None
    vk.vkGetPhysicalDeviceProperties.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    vk.vkDestroyInstance.restype = None
    vk.vkDestroyInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    app = _AppInfo(0, None, b"forza-launcher", 1, b"forza-launcher", 1, VK_API_1_0)
    info = _InstanceInfo(1, None, 0, ctypes.pointer(app), 0, None, 0, None)
    if sys.platform == "darwin":
        # MoltenVK caps the reported device API at the requested version. Match ReIGlue.
        app.apiVersion = VK_API_1_3
        extensions = vk.vkEnumerateInstanceExtensionProperties
        extensions.restype = ctypes.c_int32
        extensions.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32),
                               ctypes.POINTER(_ExtensionProperties)]
        available = _enumerate(extensions, None, _ExtensionProperties)
        if not any(ext.extensionName == PORTABILITY_EXTENSION for ext in available):
            raise OSError("The Vulkan loader lacks VK_KHR_portability_enumeration")
        names = (ctypes.c_char_p * 1)(PORTABILITY_EXTENSION)
        info.ppEnabledExtensionNames = names
        info.enabledExtensionCount = 1
        info.flags = VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR
    instance = ctypes.c_void_p()
    result = vk.vkCreateInstance(ctypes.byref(info), None, ctypes.byref(instance))
    if result != 0:
        raise OSError(f"vkCreateInstance returned {result}")
    try:
        out = []
        if sys.platform == "darwin":
            handles = _enumerate(vk.vkEnumeratePhysicalDevices, instance, ctypes.c_void_p)
        else:
            count = ctypes.c_uint32(0)
            if vk.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), None) < 0:
                raise OSError("vkEnumeratePhysicalDevices failed")
            handles = (ctypes.c_void_p * max(count.value, 1))()
            if vk.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), handles) < 0:
                raise OSError("vkEnumeratePhysicalDevices failed")
            handles = handles[:count.value]
        for handle in handles:
            props = ctypes.create_string_buffer(PROPERTIES_SIZE)
            vk.vkGetPhysicalDeviceProperties(handle, props)
            api, driver, vendor, device, kind = (int.from_bytes(props.raw[o:o + 4], "little") for o in range(0, 20, 4))
            name = props.raw[20:276].split(b"\0", 1)[0].decode("utf-8", "replace")
            out.append({"name": name, "vendor_id": vendor, "device_id": device, "type": kind,
                        "api": api_text(api), "driver": driver})
        return out
    finally:
        vk.vkDestroyInstance(instance, None)


def main(argv) -> int:
    try:
        data = {"devices": devices(argv[1] if len(argv) > 1 else None)}
    except Exception as e:   # no loader, no driver, no device: the launcher reads "unknown"
        data = {"error": f"{type(e).__name__}: {e}"}
    text = json.dumps(data)
    if argv:
        with open(argv[0], "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
