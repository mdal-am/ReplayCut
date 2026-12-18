import json
import math
import os
import shutil
import threading
import uuid

import cv2
import numpy as np

from . import media, store
from .config import DATA

EDIT_LOCK = threading.RLock()
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (960, 960)}


def stamp(t, ass=False):
    n = round(max(0, t) * (100 if ass else 1000))
    unit = 100 if ass else 1000
    s, frac = divmod(n, unit)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}.{frac:02}" if ass else f"{h:02}:{m:02}:{s:02},{frac:03}"


def subtitles(folder, meta, w, h):
    cues = meta["cues"]
    style = meta["captions"]
    font = meta.get("font", "Arial")
    rgb = meta.get("color", "#ffdb6d")
    accent = "&H00" + rgb[5:7] + rgb[3:5] + rgb[1:3]
    (folder / "captions.srt").write_text(
        "\n\n".join(
            f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}" for i, c in enumerate(cues, 1)
        ),
        encoding="utf-8",
    )
    size = round(min(w, h) * (0.060 if style == "pop" else 0.045))
    color = accent if style == "pop" else "&H00FFFFFF"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Main,{font},{size},{color},&H0000FFFF,&H00131317,&H80000000,-1,0,0,0,100,100,0,0,1,{2 if style == "minimal" else 3},1,2,{w // 15},{w // 15},{h // 9},1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    lines = []
    for c in cues:
        words = c["text"].replace("\\", "＼").replace("{", "(").replace("}", ")").replace("\n", " ")
        if style == "studio":
            keywords = {t.casefold().lstrip("#") for t in meta.get("tags", [])}
            words = " ".join(
                ("{\\c" + accent + "&}" + word + "{\\r}")
                if word.strip(".,!?").casefold() in keywords
                else word
                for word in words.split()
            )
        animation = r"{\fscx92\fscy92\t(0,90,\fscx100\fscy100)}" if style == "pop" else ""
        lines.append(
            f"Dialogue: 0,{stamp(c['start'], True)},{stamp(c['end'], True)},Main,,0,0,0,,{animation}{words}"
        )
    (folder / "captions.ass").write_text(header + "\n".join(lines), encoding="utf-8-sig")


def tracked_center(path, start, duration, check):
    cap = cv2.VideoCapture(str(path))
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    points, previous = [], None
    center = 0.5
    try:
        for i in range(0, math.ceil(duration), 2):
            check()
            cap.set(cv2.CAP_PROP_POS_MSEC, (start + i) * 1000)
            ok, frame = cap.read()
            if not ok:
                break
            thumb = cv2.resize(frame, (320, max(50, round(frame.shape[0] * 320 / frame.shape[1]))))
            gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)
            delta = cv2.absdiff(gray, previous) if previous is not None else np.zeros_like(gray)
            faces = detector.detectMultiScale(gray, 1.12, 4, minSize=(18, 18))
            if len(faces):

                def activity(face, delta=delta, center=center):
                    x, y, w, h = map(int, face)
                    mouth = delta[y + h * 2 // 3 : y + h, x : x + w]
                    return w * (1 + min(1, mouth.mean() / 45)) / (1 + abs((x + w / 2) / 320 - center))

                x, _, w, _ = max(faces, key=activity)
                target = (x + w / 2) / 320
            elif delta.mean() > 6:
                weights = delta.sum(axis=0).astype(float)
                target = float(np.average(np.arange(320), weights=weights)) / 320
            else:
                target = center
            center = target if not points else 0.55 * center + 0.45 * target
            previous = gray
            points.append(round(center, 3))
    finally:
        cap.release()
    if not points:
        return "0.5"
    # Piecewise linear pan between samples, using bounded terms instead of deep nested conditions.
    return str(points[0]) + "".join(
        f"+({b - a:.3f})*clip((t-{2 * i})/2,0,1)"
        for i, (a, b) in enumerate(zip(points, points[1:]))
        if abs(a - b) > 0.002
    )


def encode(master, folder, meta, check):
    start, end = meta["trim"]
    w, h = SIZES[meta["ratio"]]
    subtitles(folder, meta, w, h)
    if meta["framing"] == "fit":
        vf = (
            f"[0:v]split=2[bg][fg];[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"gblur=sigma=24,eq=brightness=-0.13[back];[fg]scale={w}:{h}:force_original_aspect_ratio=decrease:"
            "force_divisible_by=2[front];[back][front]overlay=(W-w)/2:(H-h)/2"
        )
    else:
        center = tracked_center(master, start, end - start, check)
        vf = (
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,"
            f"crop={w}:{h}:x='clip(iw*({center})-ow/2,0,iw-ow)':y=(ih-oh)/2"
        )
    vf += ",setsar=1"
    if meta["cues"] and meta["captions"] != "off":
        vf += ",ass=captions.ass"
    inputs = media.local_input(master, start)
    filters = vf + "[out]"
    normalize = "loudnorm=I=-16:TP=-1.5:LRA=11"
    audio = ["-map", "0:a:0?", "-af", normalize]
    if meta.get("music"):
        inputs.extend(["-stream_loop", "-1", *media.local_input(folder / "music.m4a")])
        filters += f";[1:a]volume={meta['music'] / 100}[bed]"
        if media.info(master)[1]:
            filters += f";[0:a]{normalize}[voice];[voice][bed]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.88[mix]"
            audio = ["-map", "[mix]"]
        else:
            audio = ["-map", "[bed]"]
    media.ff(
        [
            *inputs,
            "-t",
            str(end - start),
            "-filter_complex_threads",
            "2",
            "-filter_complex",
            filters,
            "-map",
            "[out]",
            *audio,
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-ar",
            "48000",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "clip.mp4",
        ],
        cwd=folder,
        check=check,
    )
    media.ff(
        [
            "-ss",
            str(min(1, (end - start) / 2)),
            "-i",
            "clip.mp4",
            "-frames:v",
            "1",
            "-vf",
            "scale=320:-2",
            "cover.jpg",
        ],
        cwd=folder,
        check=check,
    )


def publish(jid, source, offset, m, opts, check):
    cid = uuid.uuid5(uuid.NAMESPACE_URL, f"{jid}/{m['start']}/{m['end']}").hex
    if store.rows("SELECT id FROM clips WHERE id=?", (cid,)):
        return
    parent = DATA / "clips"
    parent.mkdir(exist_ok=True)
    final = parent / cid
    with media.temp_dir(parent) as temp:
        master = temp / "master.mp4"
        length = m["end"] - m["start"]
        media.ff(
            [
                *media.local_input(source, max(0, m["start"] - offset)),
                "-t",
                str(length),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-vf",
                "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                "-c:v",
                "libx264",
                "-threads",
                "3",
                "-preset",
                "veryfast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                master,
            ],
            check=check,
        )
        meta = dict(
            m,
            ratio=opts.ratio,
            framing=opts.framing,
            captions=opts.captions,
            trim=[0, round(length, 3)],
            revision="first",
            approved=opts.approval == "auto",
            font=opts.font,
            color=opts.color,
            approval=opts.approval,
        )
        revision = temp / meta["revision"]
        revision.mkdir()
        encode(master, revision, meta, check)
        final.mkdir(exist_ok=True)
        os.replace(master, final / master.name)
        if (final / "first").exists():
            shutil.rmtree(final / "first")
        os.replace(revision, final / "first")
        store.add_clip(cid, jid, m["start"], m["end"], meta)


def edit(clip, changes):
    meta = json.loads(clip["meta"])
    rev = meta["revision"]
    if changes.revision != rev:
        raise ValueError("This clip changed. Reopen it and apply your edit again.")
    total = clip["end"] - clip["start"]
    if changes.end > total + 0.02 or changes.end - changes.start < 0.2:
        raise ValueError("Choose a trim range inside the original highlight.")
    cues = sorted([c.model_dump() for c in changes.cues], key=lambda c: c["start"])
    if any(c["end"] > changes.end - changes.start + 0.05 or c["end"] <= c["start"] for c in cues):
        raise ValueError("Caption times must fall within the edited clip.")
    changed = dict(
        meta,
        title=changes.title,
        trim=[changes.start, changes.end],
        ratio=changes.ratio,
        framing=changes.framing,
        font=changes.font,
        color=changes.color,
        approved=meta.get("approval", "auto") == "auto",
        captions=changes.captions,
        cues=cues,
        revision=store.new_id(),
    )
    save_revision(clip, changed)


def save_revision(clip, changed, music_file=None):
    cid = clip["id"]
    folder = DATA / "clips" / cid
    rev = json.loads(clip["meta"])["revision"]
    target = folder / changed["revision"]
    target.mkdir()
    try:
        if music_file:
            media.ff(
                [
                    *media.local_input(music_file),
                    "-vn",
                    "-t",
                    "125",
                    "-map",
                    "0:a:0",
                    "-ac",
                    "2",
                    "-ar",
                    "48000",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "160k",
                    target / "music.m4a",
                ],
                timeout=120,
            )
        elif changed.get("music"):
            shutil.copyfile(folder / rev / "music.m4a", target / "music.m4a")
        encode(folder / "master.mp4", target, changed, lambda: None)
        with store.db() as c:
            c.execute("UPDATE clips SET meta=? WHERE id=?", (json.dumps(changed), cid))
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    shutil.rmtree(folder / rev, ignore_errors=True)
