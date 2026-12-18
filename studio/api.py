import json
import os
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import av
import cv2
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import media, render, store, workspace
from .config import DATA, ROOT, Options
from .worker import Workers


@asynccontextmanager
async def lifespan(app):
    store.initialize()
    app.state.workers = Workers()
    app.state.workers.start()
    yield
    app.state.workers.close()


app = FastAPI(title="ReplayCut Studio", lifespan=lifespan, docs_url=None, redoc_url=None)
hosts = ["localhost", "127.0.0.1", "[::1]"]
if workspace.accounts and os.getenv("REPLAYCUT_HOST"):
    hosts.append(os.environ["REPLAYCUT_HOST"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)


@app.middleware("http")
async def local_browser(request: Request, call_next):
    account = workspace.authenticate(request.headers.get("authorization", ""))
    if account is None:
        return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="ReplayCut"'})
    workspace.owner.set(account)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if request.headers.get("x-replaycut") != "studio" or (
            origin and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "Use the local ReplayCut Studio window."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


class LinkJob(BaseModel):
    url: str = Field(min_length=8, max_length=4096)
    kind: Literal["link", "live"]
    options: Options = Field(default_factory=Options)


class CloudKey(BaseModel):
    key: str = Field(max_length=200)
    model: str = Field(min_length=1, max_length=90, pattern=r"^[a-zA-Z0-9._-]+$")


class Caption(BaseModel):
    start: float = Field(ge=0, le=125)
    end: float = Field(gt=0, le=125)
    text: str = Field(min_length=1, max_length=500)


class Edit(BaseModel):
    title: str = Field(min_length=1, max_length=140)
    revision: str = Field(max_length=40)
    start: float = Field(ge=0, le=125)
    end: float = Field(gt=0, le=125)
    ratio: Literal["9:16", "16:9", "1:1"]
    framing: Literal["fit", "track"]
    captions: Literal["studio", "minimal", "pop", "off"]
    font: Literal["Arial", "Calibri", "Verdana", "Georgia", "Trebuchet MS"] = "Arial"
    color: str = Field("#ffdb6d", pattern=r"^#[a-fA-F0-9]{6}$")
    cues: list[Caption] = Field(max_length=500)


def ensure_engine(opts):
    if opts.engine == "gemini" and not workspace.engine()[0]:
        raise HTTPException(422, "Connect Gemini in Engine settings before creating this project.")


@app.get("/api/studio")
def dashboard(since: str = ""):
    key, model = workspace.engine()
    revision = store.revision
    current = {"cloud": bool(key), "model": model, "revision": revision}
    if since == revision:
        return current
    return {**store.dashboard(), **current}


@app.put("/api/engine")
def set_engine(settings: CloudKey):
    workspace.configure(settings.key, settings.model)
    return {"connected": bool(workspace.engine()[0])}


@app.post("/api/jobs", status_code=201)
def link_job(data: LinkJob):
    url = data.url.strip()
    try:
        source_type = media.source_kind(url, data.kind == "live")
        if (
            workspace.accounts
            and source_type == "stream"
            and urlsplit(url).hostname not in os.getenv("REPLAYCUT_STREAM_HOSTS", "").split(",")
        ):
            raise ValueError("This direct stream host is not enabled for this service.")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    ensure_engine(data.options)
    jid = store.new_id()
    store.add_job(jid, data.kind, urlsplit(url).hostname or "Video link", url, data.options)
    return {"id": jid}


@app.post("/api/uploads", status_code=201)
async def upload(request: Request, name: str, options: str = "{}"):
    try:
        opts = Options.model_validate_json(options)
    except ValidationError as exc:
        raise HTTPException(422, "Invalid clip settings. Check the length and score.") from exc
    ensure_engine(opts)
    ext = Path(name).suffix.lower()
    if ext not in (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".flv", ".ts", ".mpeg", ".mpg", ".wmv"):
        raise HTTPException(422, "Choose an MP4, MOV, MKV, WebM or another supported video file.")
    jid = store.new_id()
    root = DATA / "projects" / jid
    root.mkdir(parents=True)
    target = root / ("upload" + ext)
    cap = min(50 * 1024**3, shutil.disk_usage(root).free - 256 * 1024**2)
    received = 0
    try:
        if int(request.headers.get("content-length", 0)) > cap:
            raise HTTPException(413, "The upload exceeds 50 GB or available disk space.")
        with target.open("wb") as f:
            async for chunk in request.stream():
                received += len(chunk)
                if received > cap:
                    raise HTTPException(413, "Not enough space to store the full upload.")
                f.write(chunk)
        try:
            media.info(target)
        except (ValueError, av.error.FFmpegError) as exc:
            raise HTTPException(422, "The file could not be read as a complete video.") from exc
        store.add_job(jid, "upload", Path(name).name[:200], target.name, opts)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return {"id": jid}


@app.post("/api/jobs/{jid}/stop")
def stop(jid: str):
    with store.LOCK:
        job = store.owned_job(jid)
        if not job:
            raise HTTPException(404, "Project not found.")
        if job["state"] == "queued":
            store.update(jid, state="stopped", stop=1, detail="Stopped before processing began")
        elif job["state"] not in store.TERMINAL:
            store.update(jid, stop=1, detail="Stopping the worker")
    return {"ok": True}


@app.post("/api/jobs/{jid}/retry")
def retry(jid: str):
    with store.LOCK:
        job = store.owned_job(jid)
        if not job or job["state"] not in ("failed", "stopped", "interrupted"):
            raise HTTPException(409, "Only interrupted, failed or stopped projects can be retried.")
        opts = Options.model_validate_json(job["opts"])
        ensure_engine(opts)
        if job["kind"] == "live":
            new = store.new_id()
            store.add_job(new, "live", job["title"], job["source"], opts)
            return {"id": new}
        store.update(jid, state="queued", stop=0, detail="Retry queued · existing analysis will be reused")
    return {"id": jid}


@app.delete("/api/jobs/{jid}")
def remove_project(jid: str):
    with render.EDIT_LOCK, store.LOCK:
        job = store.owned_job(jid)
        if not job or job["state"] not in store.TERMINAL:
            raise HTTPException(409, "Finish or stop this project before removing it.")
        items = store.rows("SELECT id FROM clips WHERE job=?", (jid,))
        paths = [DATA / "projects" / jid] + [DATA / "clips" / c["id"] for c in items]
        with store.db() as c:
            c.execute("DELETE FROM clips WHERE job=?", (jid,))
            c.execute("DELETE FROM jobs WHERE id=?", (jid,))
    for folder in paths:
        shutil.rmtree(folder, ignore_errors=True)
    return {"ok": True}


@app.get("/api/jobs/{jid}/frame")
def live_frame(jid: str):
    if not re.fullmatch(r"[0-9a-f]{32}", jid) or not store.owned_job(jid):
        raise HTTPException(404)
    parts = sorted((DATA / "projects" / jid / "buffer").glob("connection-*/s*.ts"), reverse=True)
    for part in parts[:2]:
        try:
            with av.open(str(part)) as f:
                frame = next(f.decode(video=0)).to_ndarray(format="bgr24")
            _, jpeg = cv2.imencode(
                ".jpg", cv2.resize(frame, (480, max(2, round(480 * frame.shape[0] / frame.shape[1]))))
            )
            return Response(jpeg.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except (OSError, StopIteration, av.error.FFmpegError):
            continue
    raise HTTPException(404, "Waiting for the first segment.")


def get_clip(cid):
    data = store.rows(
        "SELECT clips.* FROM clips JOIN jobs ON clips.job=jobs.id WHERE clips.id=? AND jobs.owner=?",
        (cid, workspace.owner.get()),
    )
    if not data:
        raise HTTPException(404, "Clip not found.")
    return data[0]


@app.get("/api/clips/{cid}/{asset}")
def clip_file(cid: str, asset: Literal["video", "download", "captions", "cover"]):
    clip = get_clip(cid)
    meta = json.loads(clip["meta"])
    if asset == "download" and not meta.get("approved", True):
        raise HTTPException(409, "Approve the clip after previewing it.")
    name, mime = {
        "video": ("clip.mp4", "video/mp4"),
        "download": ("clip.mp4", "video/mp4"),
        "cover": ("cover.jpg", "image/jpeg"),
        "captions": ("captions.srt", "application/x-subrip"),
    }[asset]
    path = DATA / "clips" / cid / meta["revision"] / name
    filename = None
    if asset in ("download", "captions"):
        filename = (re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", meta["title"]).strip()[:90] or "ReplayCut") + Path(
            name
        ).suffix
    return FileResponse(path, media_type=mime, filename=filename, headers={"Cache-Control": "no-cache"})


@app.post("/api/clips/{cid}/approve")
def approve_clip(cid: str, revision: str):
    with render.EDIT_LOCK:
        meta = json.loads(get_clip(cid)["meta"])
        if meta["revision"] != revision:
            raise HTTPException(409, "The clip has changed. Preview the latest edit first.")
        meta["approved"] = True
        with store.db() as c:
            c.execute("UPDATE clips SET meta=? WHERE id=?", (json.dumps(meta), cid))
    return {"ok": True}


@app.put("/api/clips/{cid}")
def edit_clip(cid: str, changes: Edit):
    with render.EDIT_LOCK:
        try:
            render.edit(get_clip(cid), changes)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(500, media.concise_error(exc)) from exc
    return {"ok": True}


def update_music(cid, revision, volume, track):
    with render.EDIT_LOCK:
        clip = get_clip(cid)
        meta = json.loads(clip["meta"])
        if meta["revision"] != revision:
            raise HTTPException(409, "Reopen this clip to edit its latest version.")
        meta.update(music=volume, revision=store.new_id(), approved=meta.get("approval", "auto") == "auto")
        try:
            render.save_revision(clip, meta, track)
        except RuntimeError as exc:
            raise HTTPException(
                422, "Could not mix the audio. Choose a readable MP3, M4A, AAC or WAV file."
            ) from exc
    return {"ok": True}


@app.put("/api/clips/{cid}/music")
async def music(cid: str, revision: str, volume: int, request: Request):
    get_clip(cid)
    if not 0 <= volume <= 50:
        raise HTTPException(422, "Choose a track level between 0 and 50%.")
    if not volume:
        return await run_in_threadpool(update_music, cid, revision, 0, None)
    with media.temp_dir(DATA) as temp:
        track = temp / "audio"
        with track.open("wb") as out:
            async for chunk in request.stream():
                if out.tell() + len(chunk) > 50 * 1024 * 1024:
                    raise HTTPException(413, "Choose a background track smaller than 50 MB.")
                out.write(chunk)
        if not track.stat().st_size:
            raise HTTPException(422, "Select a background music file.")
        return await run_in_threadpool(update_music, cid, revision, volume, track)


@app.delete("/api/clips/{cid}")
def delete_clip(cid: str):
    with render.EDIT_LOCK:
        get_clip(cid)
        with store.db() as c:
            c.execute("DELETE FROM clips WHERE id=?", (cid,))
        shutil.rmtree(DATA / "clips" / cid, ignore_errors=True)
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="studio")
