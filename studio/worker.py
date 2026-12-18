import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from . import detect, live, media, render, store, workspace
from .config import DATA, Options


class Stopped(Exception):
    pass


def batch(job, opts, root, check):
    jid = job["id"]
    if job["kind"] == "link":
        source_marker = root / "ingested.json"
        if source_marker.exists():
            source = root / json.loads(source_marker.read_text())["file"]
        else:
            store.update(jid, state="importing", detail="Resolving the link and downloading the source")

            def report(name, details):
                store.update(jid, title=name, detail=details)

            source, title = media.download(job["source"], root, check, report)
            temp = source_marker.with_suffix(".part")
            temp.write_text(json.dumps({"file": source.name}))
            os.replace(temp, source_marker)
            store.update(jid, title=title[:200])
    else:
        source = root / job["source"]
    duration, _ = media.info(source)
    window = max(120, opts.maximum * 2)
    stride = window - opts.maximum
    offset = 0.0
    all_moments = []
    with media.temp_dir(root) as scratch:
        while offset < duration:
            check()
            length = min(window, duration - offset)
            store.update(
                jid,
                state="analyzing",
                progress=5 + 75 * offset / duration,
                detail=f"Analyzing {int(offset)}–{int(offset + length)}s of {int(duration)}s · {opts.engine}",
            )
            saved = root / f"analysis-{int(offset)}.json"
            if not saved.exists():
                proxy = scratch / "analysis.mp4"
                media.proxy(source, offset, length, proxy, check)
                results = detect.analyze(proxy, opts, offset, check)
                tmp = saved.with_suffix(".part")
                tmp.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, saved)
            all_moments.extend(json.loads(saved.read_text(encoding="utf-8")))
            if offset + length >= duration - 0.01:
                break
            offset += stride
    selected = detect.distinct(all_moments, min(3, opts.limit) if opts.best else opts.limit)
    for i, m in enumerate(selected):
        check()
        store.update(
            jid,
            state="rendering",
            detail=f"Exporting clip {i + 1} of {len(selected)}",
            progress=80 + 19 * i / len(selected),
        )
        render.publish(jid, source, 0, m, opts, check)
    if not selected:
        return "No moments met your score and category settings."
    return "1 clip saved" if len(selected) == 1 else f"{len(selected)} clips saved"


class Workers:
    def __init__(self):
        self.halt = threading.Event()
        self.slots = {"batch": 2, "live": 2}
        self.pools = {
            k: ThreadPoolExecutor(max_workers=n, thread_name_prefix=k) for k, n in self.slots.items()
        }
        self.pending = {k: {} for k in self.slots}
        self.thread = threading.Thread(target=self.schedule, daemon=True)

    def schedule(self):
        while not self.halt.is_set():
            for kind, sql in (("live", "kind='live'"), ("batch", "kind!='live'")):
                running = self.pending[kind]
                for jid in list(running):
                    if running[jid].done():
                        running.pop(jid)
                free = self.slots[kind] - len(running)
                if free:
                    for row in store.rows(
                        f"SELECT * FROM jobs WHERE state='queued' AND {sql} ORDER BY created LIMIT ?",
                        (free,),
                    ):
                        with store.db() as c:
                            claimed = c.execute(
                                "UPDATE jobs SET state='starting',detail='Starting worker' WHERE id=? AND state='queued' AND stop=0",
                                (row["id"],),
                            )
                            if not claimed.rowcount:
                                continue
                        running[row["id"]] = self.pools[kind].submit(self.process, row)
            self.halt.wait(0.45)

    def process(self, job):
        jid = job["id"]
        workspace.owner.set(job["owner"])

        def check():
            if self.halt.is_set():
                raise InterruptedError("Studio is shutting down.")
            if store.job(jid)["stop"]:
                raise Stopped()

        try:
            check()
            root = DATA / "projects" / jid
            root.mkdir(parents=True, exist_ok=True)
            opts = Options.model_validate_json(job["opts"])
            if job["kind"] == "live":
                store.update(jid, state="monitoring", detail="Connecting to stream")
                buf = root / "buffer"
                buf.mkdir(exist_ok=True)
                live.monitor(job, opts, buf, check)
                detail = "Stream ended · all buffered windows analyzed"
            else:
                detail = batch(job, opts, root, check)
            store.update(jid, state="completed", detail=detail, progress=100)
        except Stopped:
            store.update(jid, state="stopped", detail="Stopped · saved clips are available")
        except InterruptedError:
            store.update(
                jid,
                state="interrupted" if job["kind"] == "live" else "queued",
                detail="Studio closed during processing",
            )
        except Exception as exc:
            store.update(jid, state="failed", detail=media.concise_error(exc) or type(exc).__name__)

    def start(self):
        self.thread.start()

    def close(self):
        self.halt.set()
        self.thread.join(timeout=2)
        for pool in self.pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
