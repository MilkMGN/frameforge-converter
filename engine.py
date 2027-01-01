"""FrameForge conversion engine. All paths are local; no shell or network."""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

SPEEDS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
CODECS = {"H.264 / x264": "libx264", "H.265 / x265": "libx265", "Copy / remux": "copy"}
CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

@dataclass(frozen=True)
class Profile:
    codec: str = "H.264 / x264"
    mode: str = "Lossless"
    crf: int = 18
    speed: str = "veryslow"

    def __post_init__(self):
        if self.codec not in CODECS or self.mode not in ("Lossless", "CRF"):
            raise ValueError("Unsupported codec or quality mode")
        if not isinstance(self.crf, int) or not 0 <= self.crf <= 51:
            raise ValueError("CRF must be 0–51")
        if self.speed not in SPEEDS:
            raise ValueError("Unsupported encoder speed")

BUILTINS = {
    "Archival • x264 lossless": Profile(),
    "High quality • x264 CRF 16": Profile(mode="CRF", crf=16, speed="slow"),
    "Very high • x264 CRF 18": Profile(mode="CRF", crf=18, speed="slow"),
    "Balanced • x264 CRF 21": Profile(mode="CRF", crf=21, speed="medium"),
    "Compact • x264 CRF 24": Profile(mode="CRF", crf=24, speed="slow"),
    "HEVC • x265 lossless": Profile("H.265 / x265"),
    "HEVC • x265 CRF 18": Profile("H.265 / x265", "CRF", 18, "slow"),
    "Remux • original streams": Profile("Copy / remux"),
}

def config_dir():
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home())) / "FrameForge"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "frameforge"

def load_settings(path):
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            return {}
        presets = {}
        raw = obj.get("presets", {})
        if isinstance(raw, dict):
            for name, value in raw.items():
                try:
                    if name and name not in BUILTINS:
                        presets[name] = Profile(**value)
                except (ValueError, TypeError):
                    pass
        return {"presets": presets, "ffmpeg": str(obj.get("ffmpeg") or ""), "output": str(obj.get("output") or "")}
    except (OSError, ValueError, TypeError):
        return {}

def save_settings(path, presets, ffmpeg="", output=""):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"presets": {name: asdict(profile) for name, profile in presets.items()}, "ffmpeg": ffmpeg, "output": output}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        json.dump(payload, f, ensure_ascii=False, indent=2)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)

def find_tools(selected=""):
    exe = str(Path(selected).expanduser()) if selected else shutil.which("ffmpeg")
    if not exe or not Path(exe).is_file():
        raise FileNotFoundError("FFmpeg not found. Install FFmpeg or select its executable in Settings.")
    probe = Path(exe).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not probe.is_file():
        raise FileNotFoundError("ffprobe must be installed next to ffmpeg.")
    return str(Path(exe).resolve()), str(probe.resolve())

def output_path(source, profile, directory=None):
    source = Path(source)
    tag = {"libx264":"x264", "libx265":"x265", "copy":"remux"}[CODECS[profile.codec]]
    quality = "" if tag == "remux" else ("-lossless" if profile.mode == "Lossless" else f"-crf{profile.crf}")
    return (Path(directory) if directory else source.parent) / f"{source.stem}.{tag}{quality}.mkv"

def timing_options(ffmpeg):
    # FFmpeg 4.x has -vsync only; newer builds may remove it entirely.
    result = subprocess.run([ffmpeg, '-hide_banner', '-h', 'full'], capture_output=True,
                            text=True, encoding='utf-8', errors='replace', timeout=15, creationflags=CREATE_FLAGS)
    help_text = result.stdout + result.stderr
    if re.search(r'^\s*-fps_mode\b', help_text, re.MULTILINE):
        return ['-fps_mode:V', 'passthrough']
    if re.search(r'^\s*-vsync\b', help_text, re.MULTILINE):
        return ['-vsync', '0']
    raise RuntimeError('FFmpeg does not advertise a frame timing preservation option.')

def build_command(ffmpeg, source, target, profile, timing=None):
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-xerror", "-y", "-noautorotate", "-i", str(source),
           "-map", "0", "-map_metadata", "0", "-map_chapters", "0", "-c", "copy"]
    codec = CODECS[profile.codec]
    if codec != "copy":
        cmd += ["-c:V", codec, "-preset", profile.speed, "-pix_fmt:V", "+"] + (timing if timing is not None else ["-fps_mode:V", "passthrough"])
        if profile.mode == "Lossless":
            cmd += ["-qp", "0"] if codec == "libx264" else ["-x265-params", "lossless=1"]
        else:
            cmd += ["-crf", str(profile.crf)]
    return cmd + ["-progress", "pipe:1", "-nostats", str(target)]

def probe_duration(probe, source):
    result = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(source)],
                            capture_output=True, text=True, timeout=30, creationflags=CREATE_FLAGS)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    try:
        return max(0.0, float(json.loads(result.stdout)["format"]["duration"]))
    except (KeyError, TypeError, ValueError):
        return 0.0

def publish_without_overwrite(temp, target):
    # Exclusive reservation works on SMB and Windows, where hard links may be unavailable.
    # os.replace only replaces the zero-length placeholder we reserved, not an existing file.
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
    os.close(fd)
    try:
        os.replace(temp, target)
    except BaseException:
        Path(target).unlink(missing_ok=True)
        raise

def convert(ffmpeg, probe, source, target, profile, cancel, on_progress=lambda p,s:None, on_log=lambda line:None):
    source, target = Path(source).absolute(), Path(target).absolute()
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.resolve() == target.resolve() or target.exists():
        raise FileExistsError(f"Output already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"Output folder not found: {target.parent}")
    if cancel.is_set():
        return False
    duration = probe_duration(probe, source)
    if cancel.is_set():
        return False
    fd, name = tempfile.mkstemp(prefix=".frameforge-", suffix=".mkv", dir=target.parent)
    os.close(fd)
    temp = Path(name)
    proc = None
    ended = threading.Event()
    tail = []
    def watch():
        while not ended.wait(.1):
            if cancel.is_set() and proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                except OSError:
                    pass
                return
    try:
        timing = timing_options(ffmpeg) if CODECS[profile.codec] != 'copy' else []
        if cancel.is_set():
            return False
        proc = subprocess.Popen(build_command(ffmpeg, source, temp, profile, timing), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                creationflags=CREATE_FLAGS, bufsize=1)
        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        progress, speed = 0.0, ""
        assert proc.stdout is not None
        with proc.stdout:
            for raw in proc.stdout:
                line = raw.strip()
                if line.startswith("out_time_us="):
                    try:
                        progress = min(99.9, max(0, float(line.split("=",1)[1]) / 1e6 / duration * 100)) if duration else 0
                    except ValueError:
                        pass
                elif line.startswith("speed="):
                    speed = line.split("=",1)[1].strip()
                elif line.startswith("progress="):
                    on_progress(progress, speed)
                elif line and not re.match(r"^(frame|fps|stream_.*_q|bitrate|total_size|out_time_ms|out_time|dup_frames|drop_frames)=", line):
                    on_log(line)
                    tail.append(line)
                    tail = tail[-12:]
        rc = proc.wait()
        if cancel.is_set():
            return False
        if rc != 0:
            raise RuntimeError("FFmpeg failed:\n" + "\n".join(tail))
        if temp.stat().st_size == 0:
            raise RuntimeError("FFmpeg returned an empty file")
        publish_without_overwrite(temp, target)
        on_progress(100, speed)
        return True
    finally:
        ended.set()
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        temp.unlink(missing_ok=True)
