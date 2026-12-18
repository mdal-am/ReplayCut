import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from .config import DATA
from .workspace import owner

LOCK = threading.RLock()
revision = uuid.uuid4().hex
TERMINAL = {"completed", "failed", "stopped", "interrupted"}


@contextmanager
def db():
    global revision
    with LOCK:
        c = sqlite3.connect(DATA / "studio.sqlite3", timeout=15)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
            if c.total_changes:
                revision = uuid.uuid4().hex
        finally:
            c.close()


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT, title TEXT, source TEXT, opts TEXT,
                state TEXT, detail TEXT, progress REAL DEFAULT 0, created REAL,
                stop INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS clips(
                id TEXT PRIMARY KEY, job TEXT, start REAL, end REAL, meta TEXT, created REAL);
            CREATE INDEX IF NOT EXISTS by_job ON clips(job);
        """)
        if "owner" not in {r[1] for r in c.execute("PRAGMA table_info(jobs)")}:
            c.execute("ALTER TABLE jobs ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        c.execute("CREATE INDEX IF NOT EXISTS by_owner ON jobs(owner,created)")
        c.execute(
            "UPDATE jobs SET state='interrupted',detail='Studio closed during capture. Start a new monitor to reconnect.' WHERE kind='live' AND state NOT IN ('completed','stopped','interrupted','failed')"
        )
        c.execute(
            "UPDATE jobs SET state='stopped',detail='Stopped before restart.' WHERE stop=1 AND state NOT IN ('completed','stopped','interrupted','failed')"
        )
        c.execute(
            "UPDATE jobs SET state='queued', detail='Resuming from saved analysis.' WHERE kind!='live' AND state NOT IN ('completed','stopped','interrupted','failed')"
        )


def new_id():
    return uuid.uuid4().hex


def add_job(jid, kind, title, source, opts):
    with db() as c:
        c.execute(
            "INSERT INTO jobs(id,kind,title,source,opts,state,detail,created,owner) VALUES(?,?,?,?,?,'queued','Waiting for worker',?,?)",
            (jid, kind, title, source, opts.model_dump_json(), time.time(), owner.get()),
        )


def update(jid, **fields):
    if not fields or fields.keys() - {"state", "detail", "progress", "title", "stop"}:
        raise ValueError("Invalid project update")
    with db() as c:
        c.execute(
            "UPDATE jobs SET " + ",".join(f"{key}=?" for key in fields) + " WHERE id=?",
            (*fields.values(), jid),
        )


def rows(sql, params=()):
    with db() as c:
        return [dict(r) for r in c.execute(sql, params)]


def job(jid):
    return next(iter(rows("SELECT * FROM jobs WHERE id=?", (jid,))), None)


def owned_job(jid):
    return next(iter(rows("SELECT * FROM jobs WHERE id=? AND owner=?", (jid, owner.get()))), None)


def clips():
    data = rows(
        "SELECT clips.* FROM clips JOIN jobs ON clips.job=jobs.id WHERE jobs.owner=? ORDER BY clips.created DESC",
        (owner.get(),),
    )
    for item in data:
        item["meta"] = json.loads(item["meta"])
    return data


def add_clip(cid, jid, start, end, meta):
    with db() as c:
        c.execute(
            "INSERT INTO clips VALUES(?,?,?,?,?,?)",
            (cid, jid, start, end, json.dumps(meta, ensure_ascii=False), time.time()),
        )


def dashboard():
    return {
        "jobs": rows(
            "SELECT id,kind,title,state,detail,progress,created,stop FROM jobs WHERE owner=? ORDER BY created DESC",
            (owner.get(),),
        ),
        "clips": clips(),
    }
