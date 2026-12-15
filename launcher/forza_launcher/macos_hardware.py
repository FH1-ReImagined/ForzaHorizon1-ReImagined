"""Hardware shared by the Mac CPU and GPU on Apple Silicon."""
import subprocess
from functools import lru_cache


@lru_cache(maxsize=1)
def sysctl_values() -> dict:
    """Read the immutable hardware fields once per launcher process."""
    try:
        result = subprocess.run(
            ["/usr/sbin/sysctl", "machdep.cpu.brand_string", "hw.physicalcpu",
             "hw.logicalcpu", "hw.memsize", "hw.model"],
            capture_output=True, text=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    values = {}
    for line in result.stdout.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            values[key.strip()] = value.strip()
    return values


def apple_chip(values: dict) -> str:
    brand = values.get("machdep.cpu.brand_string", "")
    return brand if brand.startswith("Apple ") else ""
