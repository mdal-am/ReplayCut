import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import av
import imageio_ffmpeg

from .config import DATA

PLATFORMS = ("youtube.com", "youtu.be", "twitch.tv", "kick.com")
LOCAL_FORMATS = "mov,matroska,webm,avi,mpegts,mpeg,flv,ogg,asf,mp3,wav,aac"
_binary_lock = threading.Lock()


def ffmpeg():
    system = shutil.which("ffmpeg")
    if system:
        return system
    with _binary_lock:
        name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        binary = DATA / "tools" / name
        if not binary.exists():
            binary.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), binary)
        return str(binary)


def source_kind(url, live=False):
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    if u.username or u.password or not host or any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError("Enter a valid source URL.")
    if (
        u.scheme == "https"
        and u.port in (None, 443)
        and any(host == p or host.endswith("." + p) for p in PLATFORMS)
    ):
        return "platform"
    if live and (
        (u.scheme in ("https", "http") and u.path.lower().endswith(".m3u8"))
        or u.scheme in ("rtmp", "rtmps")
    ):
        return "stream"
    raise ValueError(
        "Use a YouTube, Twitch or Kick video link."
        if not live
        else "Use a channel link, HLS playlist (.m3u8), or RTMP source."
    )


def concise_error(value):
    value = re.sub(r"https?://\S+|rtmps?://\S+", "[source]", str(value))
    return " ".join(value.split())[-700:]


def command(args, check=lambda: None, cwd=None, capture=False, timeout=1800):
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryFile(dir=DATA) as err, tempfile.TemporaryFile(dir=DATA) as out:
        proc = subprocess.Popen(
            [str(x) for x in args],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=out if capture else subprocess.DEVNULL,
            stderr=err,
        )
        try:
            while True:
                check()
                try:
                    proc.wait(timeout=0.35)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > deadline:
                        raise RuntimeError("Media operation timed out.")
            if proc.returncode:
                err.seek(max(0, err.tell() - 3500))
                raise RuntimeError(
                    concise_error(err.read().decode("utf-8", "replace")) or "Media operation failed."
                )
            if capture:
                out.seek(0)
                return out.read()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def yt_args():
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-playlist",
        "--no-progress",
        "--no-warnings",
        "--socket-timeout",
        "20",
        "--retries",
        "3",
        "--js-runtimes",
        "node",
        "--ffmpeg-location",
        str(Path(ffmpeg()).parent),
    ]


def resolve(url, live, check):
    if source_kind(url, live) == "stream":
        return {"url": url, "title": urlsplit(url).hostname, "http_headers": {}}
    args = yt_args() + ["-J", "--skip-download"]
    if live:
        args += [
            "-f",
            "best[protocol^=m3u8][height<=720]/bv[protocol^=m3u8][height<=720]+ba[protocol^=m3u8]/best[protocol^=m3u8]/best",
        ]
    else:
        args += ["-S", "res:1080"]
    raw = command(args + ["--", url], check, capture=True, timeout=180)
    info = json.loads(raw)
    if info.get("_type") in ("playlist", "multi_video"):
        raise ValueError("Paste an individual video or a live channel.")
    if live and not info.get("is_live"):
        raise ValueError("This channel is offline or this is a recording. Use Video link for a recording.")
    if not live and info.get("is_live"):
        raise ValueError("This broadcast is live. Open Live stream to start continuous monitoring.")
    return info


def download(url, directory, check, report):
    info = resolve(url, False, check)
    title = str(info.get("title") or "Linked video")[:200]
    last_report = 0

    def download_status():
        nonlocal last_report
        check()
        now = time.monotonic()
        if now - last_report < 2:
            return
        last_report = now
        if shutil.disk_usage(directory).free < 256 * 1024**2:
            raise RuntimeError("Disk space is low. Free space and retry this import.")
        size = 0
        for part in directory.glob("source.*"):
            try:
                size += part.stat().st_size
            except FileNotFoundError:
                continue
        report(title, f"Importing media · {size / 1024**2:.1f} MB on disk")

    # Reuse resolved formats and signed URLs, and keep partial downloads resumable.
    manifest = directory / "download.json"
    manifest.write_text(json.dumps(info), encoding="utf-8")
    try:
        command(
            yt_args()
            + [
                "--load-info-json",
                manifest,
                "-S",
                "res:1080",
                "--merge-output-format",
                "mkv",
                "-o",
                str(directory / "source.%(ext)s"),
            ],
            download_status,
            timeout=86400,
        )
        files = [
            p
            for p in directory.glob("source.*")
            if p.stem == "source" and p.suffix in (".mkv", ".webm", ".mp4", ".mov", ".flv", ".ts")
        ]
        if len(files) != 1:
            raise RuntimeError("The extractor did not produce one complete video.")
        return files[0], title
    finally:
        manifest.unlink(missing_ok=True)


def info(path):
    with av.open(
        str(path), options={"protocol_whitelist": "file,pipe", "format_whitelist": LOCAL_FORMATS}
    ) as media:
        if not media.streams.video:
            raise ValueError("The source has no video track.")
        video = media.streams.video[0]
        duration = (media.duration or 0) / av.time_base
        if duration <= 0 and video.duration:
            duration = float(video.duration * video.time_base)
        if duration < 0.15:
            raise ValueError("Could not read the video duration.")
        return duration, bool(media.streams.audio)


def local_input(path, start=0):
    return [
        "-ss",
        f"{start:.4f}",
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        LOCAL_FORMATS,
        "-i",
        path,
    ]


def ff(args, **kwargs):
    return command([ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args], **kwargs)


def proxy(source, start, length, target, check):
    ff(
        [
            *local_input(source, start),
            "-t",
            str(length),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            "fps=4,scale=512:288:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-b:v",
            "260k",
            "-maxrate",
            "350k",
            "-bufsize",
            "700k",
            "-pix_fmt",
            "yuv420p",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "aac",
            "-b:a",
            "40k",
            target,
        ],
        check=check,
    )


def join(parts, target, check):
    # All filenames originate in the capture worker, never from a submitted playlist.
    manifest = target.parent / "join.txt"
    manifest.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="ascii")
    ff(
        [
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            manifest.name,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            target.name,
        ],
        cwd=target.parent,
        check=check,
    )


@contextlib.contextmanager
def temp_dir(parent):
    with tempfile.TemporaryDirectory(dir=parent, prefix="working-") as name:
        yield Path(name)
