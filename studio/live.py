import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import detect, media, render, store

SEGMENT = 4
STRIDE = 16


def playlist_segments(path):
    try:
        lines = path.read_text(encoding="utf8").splitlines()
    except FileNotFoundError:
        return []
    result = []
    for i, line in enumerate(lines[:-1]):
        if line.startswith("#EXTINF:") and re.fullmatch(r"s\d+\.ts", lines[i + 1]):
            result.append((path.parent / lines[i + 1], float(line[8:].split(",")[0])))
    return result


def stream_inputs(details):
    tracks = details.get("requested_formats") or [details]
    args = []
    for track in tracks:
        url = track["url"]
        if not url.startswith(("http://", "https://", "rtmp://", "rtmps://")):
            raise ValueError("This stream transport is unsupported.")
        args += ["-rw_timeout", "20000000"]
        headers = "".join(
            f"{k}: {v}\r\n"
            for k, v in track.get("http_headers", details.get("http_headers", {})).items()
            if k.lower() in {"user-agent", "referer", "origin", "cookie", "authorization"}
            and "\r" not in v
            and "\n" not in v
        )
        if headers and url.startswith(("http://", "https://")):
            args += ["-headers", headers]
        args += ["-i", url]
    # YouTube can return independently signed HLS tracks for video and audio.
    args += ["-map", "0:v:0", "-map", "1:a:0" if len(tracks) > 1 else "0:a:0?"]
    return args


def capture(jid, url, root, events, halt, check):
    elapsed = 0
    attempts = 0
    epoch = 0
    try:
        while not halt.is_set():
            check()
            location = root / f"connection-{epoch:04}"
            location.mkdir()
            epoch += 1
            seen = -1
            proc = None
            try:
                details = media.resolve(url, True, check)
                store.update(
                    jid,
                    title=str(details.get("title") or "Live stream")[:200],
                    detail="Connected · filling the rolling buffer",
                )
                args = [
                    media.ffmpeg(),
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-nostdin",
                    *stream_inputs(details),
                ]
                args += [
                    "-vf",
                    "scale='min(1280,iw)':-2:force_divisible_by=2",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-threads",
                    "2",
                    "-crf",
                    "22",
                    "-pix_fmt",
                    "yuv420p",
                    "-force_key_frames",
                    "expr:gte(t,n_forced*4)",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-b:a",
                    "112k",
                    "-f",
                    "hls",
                    "-hls_time",
                    str(SEGMENT),
                    "-hls_list_size",
                    "45",
                    "-hls_flags",
                    "temp_file+independent_segments",
                    "-hls_segment_filename",
                    "s%08d.ts",
                    "window.m3u8",
                ]
                with (location / "capture.log").open("wb") as log:
                    proc = subprocess.Popen(
                        args, cwd=location, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log
                    )
                    last_packet = time.monotonic()
                    while not halt.is_set():
                        check()
                        done = proc.poll() is not None
                        for path, span in playlist_segments(location / "window.m3u8"):
                            seq = int(path.stem[1:])
                            if seq <= seen:
                                continue
                            if seq != seen + 1:
                                raise RuntimeError(
                                    "Capture fell behind the source playlist. Check disk and CPU speed."
                                )
                            seen = seq
                            events.put_nowait(("piece", (path, elapsed, elapsed + span)))
                            elapsed += span
                            last_packet = time.monotonic()
                        if done:
                            if proc.returncode or seen < 0:
                                raise RuntimeError("The stream connection closed before a clean end.")
                            events.put_nowait(("end", None))
                            return
                        if time.monotonic() - last_packet > 55:
                            raise RuntimeError("Timed out waiting for media segments.")
                        if shutil.disk_usage(root).free < 256 * 1024 * 1024:
                            raise OSError(
                                "Disk space is low. Capture stopped and buffered footage was kept."
                            )
                        halt.wait(0.4)
            except (OSError, queue.Full):
                raise
            except Exception as exc:
                check()
                if halt.is_set():
                    return
                attempts = 1 if seen >= 10 else attempts + 1
                if attempts > 3:
                    raise RuntimeError(f"Stream unavailable after reconnects. {exc}") from exc
                events.put_nowait(("break", None))
                store.update(
                    jid,
                    detail=f"Connection interrupted · reconnecting ({attempts}/3). {media.concise_error(exc)}",
                )
                halt.wait(2**attempts)
            finally:
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
    except Exception as exc:
        # The consumer drains preceding pieces before surfacing this failure.
        while not halt.is_set():
            try:
                error = (
                    RuntimeError(
                        "Live analysis fell ten minutes behind capture. Buffered segments were retained."
                    )
                    if isinstance(exc, queue.Full)
                    else exc
                )
                events.put(("error", error), timeout=0.5)
                break
            except queue.Full:
                continue


def monitor(job, opts, root, check):
    events = queue.Queue(maxsize=150)
    halt = threading.Event()
    jid = job["id"]
    active = threading.Thread(
        target=capture, args=(jid, job["source"], root, events, halt, check), daemon=True
    )
    active.start()
    parts = []
    frontier = 0
    history = []
    first = True
    encoder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-export")
    pending = []

    def flush(done=False):
        while pending and (done or pending[0].done() or len(pending) >= 8):
            pending.pop(0).result()

    def export(saved, begin, moment):
        render.publish(jid, saved, begin, moment, opts, check)
        saved.with_suffix(".json").unlink(missing_ok=True)
        saved.unlink(missing_ok=True)

    def enqueue(source, begin, moment):
        # Keep the detection and a snapshot until the export has been committed.
        flush()
        saved = root / (store.new_id() + ".mp4")
        try:
            os.link(source, saved)
        except OSError:
            shutil.copyfile(source, saved)
        saved.with_suffix(".json").write_text(
            json.dumps({"offset": begin, "moment": moment}), encoding="utf-8"
        )
        pending.append(encoder.submit(export, saved, begin, moment))

    def scan(final=False):
        nonlocal frontier, first, history
        if not parts:
            return
        begin, end = parts[0][1], parts[-1][2]
        ready = end if final else end - opts.after
        if not final and (
            ready - frontier < STRIDE or end - begin < max(opts.minimum, opts.before + opts.after + 4)
        ):
            return
        if ready <= frontier + 0.1 or end - begin < 1:
            return
        check()
        location = parts[0][0].parent
        source, proxy = location / "analysis.mp4", location / "proxy.mp4"
        store.update(
            jid,
            state="monitoring",
            detail=f"Analyzing {int(begin)}–{int(end)}s · {events.qsize() * SEGMENT}s queued",
            progress=end,
        )
        media.join([p[0] for p in parts], source, check)
        media.proxy(source, 0, end - begin, proxy, check)
        moments = detect.analyze(proxy, opts, begin, check)
        eligible = []
        for m in moments:
            if (first or m["peak"] >= frontier) and m["peak"] <= ready:
                # Expand to the requested pre/post roll within the chosen maximum.
                left = max(begin, min(m["start"], m["peak"] - opts.before))
                right = min(end, max(m["end"], m["peak"] + opts.after))
                if right - left <= opts.maximum:
                    shift = m["start"] - left
                    m["cues"] = [dict(c, start=c["start"] + shift, end=c["end"] + shift) for c in m["cues"]]
                    m.update(start=left, end=right)
                eligible.append(m)
        history = [m for m in history if m["end"] + 90 >= begin]
        for m in detect.distinct(eligible, 1 if opts.best else opts.limit, history, cooldown=4):
            enqueue(source, begin, m)
            history.append(m)
        source.unlink(missing_ok=True)
        proxy.unlink(missing_ok=True)
        frontier, first = ready, False
        context_length = (
            opts.maximum
            if opts.engine == "gemini"
            else min(opts.maximum, max(opts.before + 5, opts.minimum))
        )
        while len(parts) > 1 and parts[0][2] < frontier - context_length:
            parts.pop(0)[0].unlink(missing_ok=True)
        store.update(jid, detail=f"Watching · analyzed through {int(ready)}s", progress=ready)

    clean_end = False
    try:
        while True:
            check()
            flush()
            try:
                event, value = events.get(timeout=0.5)
            except queue.Empty:
                continue
            if event == "piece":
                parts.append(value)
                scan()
            else:
                scan(final=True)
                if event == "error":
                    raise value
                for p, _, _ in parts:
                    p.unlink(missing_ok=True)
                parts.clear()
                first = True
                if event == "end":
                    store.update(jid, detail="Stream ended · finishing saved highlights")
                    flush(done=True)
                    clean_end = True
                    return
    finally:
        halt.set()
        active.join(timeout=3)
        encoder.shutdown(wait=True)
        if clean_end:
            shutil.rmtree(root, ignore_errors=True)
