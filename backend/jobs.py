"""Session ownership and bounded cooperative cancellation."""
import hashlib
import os
import re
import sqlite3
from pathlib import Path
from threading import Event, Lock

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "session_owners.sqlite"
LIMIT = max(1, int(os.getenv("QUERYLAB_WORKERS", "2")))
_lock = Lock()
_jobs = {}

class JobCancelled(Exception):
    pass

def owner_key(session):
    return hashlib.sha256(session.encode()).hexdigest()

def claim(session, thread_id, graph):
    with sqlite3.connect(DB) as db:
        db.execute("CREATE TABLE IF NOT EXISTS owners (thread_id TEXT PRIMARY KEY, owner TEXT NOT NULL, graph TEXT NOT NULL)")
        db.execute("INSERT INTO owners VALUES (?, ?, ?)", (thread_id, owner_key(session), graph))

def owns(session, thread_id, graph):
    with sqlite3.connect(DB) as db:
        db.execute("CREATE TABLE IF NOT EXISTS owners (thread_id TEXT PRIMARY KEY, owner TEXT NOT NULL, graph TEXT NOT NULL)")
        return db.execute("SELECT 1 FROM owners WHERE thread_id=? AND owner=? AND graph=?", (thread_id, owner_key(session), graph)).fetchone() is not None

def start(session, job_id, thread_id):
    with _lock:
        key = (session, job_id)
        if len(_jobs) >= LIMIT or key in _jobs:
            return False
        _jobs[key] = (thread_id, Event())
        return True

def finish(session, job_id):
    with _lock:
        _jobs.pop((session, job_id), None)

def cancel(session, job_id):
    with _lock:
        job = _jobs.get((session, job_id))
        if job:
            job[1].set()
        return job is not None

def check(config):
    tid = config.get("configurable", {}).get("thread_id")
    with _lock:
        if any(t == tid and flag.is_set() for t, flag in _jobs.values()):
            raise JobCancelled("Generation stopped.")

def blog_dir(base, thread_id):
    with sqlite3.connect(DB) as db:
        db.execute("CREATE TABLE IF NOT EXISTS owners (thread_id TEXT PRIMARY KEY, owner TEXT NOT NULL, graph TEXT NOT NULL)")
        row = db.execute("SELECT owner FROM owners WHERE thread_id=? AND graph='blog'", (thread_id,)).fetchone()
    return base / row[0] if row else base
