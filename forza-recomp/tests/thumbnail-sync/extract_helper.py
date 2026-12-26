"""Compile the production helper with controlled timer/clock services, without a game/SDK."""
import sys
from pathlib import Path

source = Path(sys.argv[1]).read_text()
body = source[source.index("constexpr auto kWindow"):]
services = [
    ("std::thread([this]", "StartWorker([this]", 1),
    ("std::condition_variable wake;", "ControlledWake wake;", 1),
    ("std::chrono::steady_clock::now()", "FakeNow()", 3),
]
for original, fake, count in services:
    if body.count(original) != count:
        raise ValueError(f"production timer/clock service changed: {original}")
    body = body.replace(original, fake)
Path(sys.argv[2]).write_text(body)
