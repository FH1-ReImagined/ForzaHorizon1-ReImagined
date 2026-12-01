"""Read completed Creator Camera shots and export their presentation timing to MP4."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from .gallery import _linked


@dataclass(frozen=True)
class Clip:
    path: Path
    width: int
    height: int
    duration_ms: int
    frames_ms: tuple
    modified: float

    def frame(self, i):
        return self.path / f"frame-{i:06d}.ppm"


def read_clip(path):
    manifest = path / "shot.json"
    if _linked(path) or _linked(manifest) or manifest.stat().st_size > 32768:
        raise ValueError("Unsupported shot manifest")
    data = json.loads(manifest.read_bytes())
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("Unknown shot format")
    width, height, duration = (data.get(k) for k in ("width", "height", "duration_ms"))
    stamps = data.get("frames_ms")
    if (any(type(n) is not int for n in (width, height, duration)) or
            not (0 < width <= 1280 and 0 < height <= 720 and 0 < duration <= 31000) or
            not isinstance(stamps, list) or not 1 <= len(stamps) <= 720 or
            any(type(n) is not int for n in stamps) or stamps[0] != 0 or
            any(a >= b for a, b in zip(stamps, stamps[1:])) or stamps[-1] >= duration):
        raise ValueError("Invalid shot dimensions or frame timing")
    return Clip(path, width, height, duration, tuple(stamps), manifest.stat().st_mtime)


def discover(root):
    shots, unreadable = [], 0
    if root.is_dir() and not _linked(root):
        for path in root.glob("shot-*"):
            if _linked(path) or not (path / "shot.json").is_file():
                continue
            try:
                shots.append(read_clip(path))
            except (ValueError, OSError):
                unreadable += 1
    return sorted(shots, key=lambda clip: clip.modified, reverse=True), unreadable


def encoder(cfg):
    for candidate in (cfg.d.get("clip_ffmpeg"), cfg.d.get("custom_radio", {}).get("ffmpeg"),
                      shutil.which("ffmpeg")):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def export_mp4(clip, destination, ffmpeg, cancelled=lambda: False):
    destination = Path(destination).resolve()
    if destination.suffix.lower() != ".mp4" or destination.is_relative_to(clip.path.parent.resolve()):
        raise ValueError("Choose an MP4 destination outside the recorded shots folder.")
    # Source names are generated locally; manifest content never becomes an FFmpeg argument.
    lines = ["ffconcat version 1.0"]
    for i, end in enumerate((*clip.frames_ms[1:], clip.duration_ms)):
        image = clip.frame(i)
        if _linked(image) or not image.is_file():
            raise ValueError(f"Missing or linked recorded frame {i + 1}")
        name = image.resolve().as_posix().replace("'", "'\\''")
        # The image demuxer defaults to 25 Hz. Keep the recorder's millisecond
        # timestamps until the single conversion to the output frame rate.
        lines.extend((f"file '{name}'", "option framerate 1000", f"duration {(end - clip.frames_ms[i]) / 1000:.3f}"))
    lines.extend((f"file '{name}'", "option framerate 1000"))
    # Both files are private temporaries. A failed/cancelled encode preserves any old export.
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        manifest, output = Path(tmp) / "frames.ffconcat", Path(tmp) / "video.mp4"
        manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd = [str(ffmpeg), "-nostdin", "-v", "error", "-xerror", "-f", "concat", "-safe", "0",
               "-protocol_whitelist", "file", "-i", str(manifest), "-an", "-vf",
               "fps=24,pad=ceil(iw/2)*2:ceil(ih/2)*2", "-t", f"{max(1/24, clip.duration_ms / 1000):.3f}",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)]
        with tempfile.TemporaryFile() as errors, subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=errors,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            try:
                while process.poll() is None:
                    if cancelled():
                        raise InterruptedError("Export cancelled.")
                    time.sleep(.05)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            if process.returncode:
                errors.seek(0)
                raise ValueError("FFmpeg could not export the shot: " +
                                 errors.read(1024).decode(errors="replace"))
        if cancelled():
            raise InterruptedError("Export cancelled.")
        if not output.is_file() or not output.stat().st_size:
            raise ValueError("FFmpeg produced an empty video.")
        os.replace(output, destination)
    return destination
