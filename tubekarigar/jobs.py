"""One folder and one job.json per video, and a single worker that makes one video at a time."""
from __future__ import annotations

import queue
import re
import shutil
import threading
import time
from pathlib import Path

from .util import DATA, Problem, digest, keep_awake, log, read_json, redact, write_json

STEPS = ("script", "voice", "pictures", "render")
ID_RE = re.compile(r"\d{8}-\d{6}-[a-z0-9]{4}")


class Cancelled(Exception):
    pass


def jobs_dir() -> Path:
    return DATA / "jobs"


class Job:
    """The state of one video. Every change is saved at once."""

    def __init__(self, folder: Path, state: dict):
        self.dir, self.state, self._lock = folder, state, threading.RLock()

    # -- creating and loading
    @classmethod
    def create(cls, title: str, language: str, fmt: str, kind: str, options: dict | None = None) -> "Job":
        import secrets as _s
        while True:
            jid = time.strftime("%Y%m%d-%H%M%S-") + "".join(_s.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(4))
            folder = jobs_dir() / jid
            try:
                folder.mkdir(parents=True)
                break
            except FileExistsError:
                continue
        job = cls(folder, {
            "id": jid, "title": title, "language": language, "format": fmt, "kind": kind,
            "options": options or {}, "created": time.time(), "status": "queued", "error": None,
            "steps": {s: {"status": "waiting"} for s in STEPS}, "progress": None})
        job.save()
        return job

    @classmethod
    def load(cls, jid: str) -> "Job | None":
        if not ID_RE.fullmatch(jid or ""):
            return None
        state = read_json(jobs_dir() / jid / "job.json")
        return cls(jobs_dir() / jid, state) if isinstance(state, dict) and state.get("id") == jid else None

    @property
    def id(self) -> str:
        return self.state["id"]

    def save(self) -> None:
        with self._lock:
            write_json(self.dir / "job.json", self.state)

    def update(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)
            self.save()

    def progress(self, step: str, done: int, total: int, text: str = "") -> None:
        self.update(progress={"step": step, "done": done, "total": total, "text": text})

    def forget(self, name: str) -> None:
        """Do this step again next time, even with the same inputs."""
        with self._lock:
            self.state["steps"][name] = {"status": "waiting"}
            self.save()

    # -- steps that remember their result
    def step(self, name: str, inputs, outputs: list[str], fn) -> bool:
        """Run fn unless this step already finished with the same inputs. Returns True if it ran."""
        h = digest(name, inputs)
        st = self.state["steps"][name]
        if st.get("status") == "done" and st.get("hash") == h and all((self.dir / o).exists() for o in outputs):
            return False
        started = time.time()
        with self._lock:
            self.state["steps"][name] = {"status": "running", "started": started}
            self.state["progress"] = {"step": name, "done": 0, "total": 0, "text": ""}
            self.save()
        try:
            note = fn()
        except BaseException as e:
            with self._lock:  # a stopped step simply waits to be continued
                self.state["steps"][name] = {"status": "waiting" if isinstance(e, Cancelled) else "failed"}
                self.save()
            raise
        missing = [o for o in outputs if not (self.dir / o).exists()]
        if missing:
            raise Problem(f"The {name} step finished without making {missing[0]}.")
        with self._lock:
            self.state["steps"][name] = {"status": "done", "hash": h, "seconds": round(time.time() - started, 1),
                                         "note": note or ""}
            self.save()
        return True


class Worker:
    """Runs jobs one after another in a background thread."""

    def __init__(self, make):
        self.make, self.q = make, queue.Queue()
        self.current: str | None = None
        self._cancel: set[str] = set()
        self._queued: set[str] = set()
        self._live: dict[str, Job] = {}
        self._lock = threading.RLock()
        self._stop = False
        self.finished = []  # called with the job after each video, good or bad
        self._thread = threading.Thread(target=self._loop, name="video-worker", daemon=True)

    def start(self) -> None:
        for state in list_jobs():  # continue what a restart interrupted, oldest first
            if state["status"] in ("queued", "running") and (job := Job.load(state["id"])):
                self.submit(job)
        self._thread.start()

    def stop(self) -> None:
        self._stop = True
        self.q.put(None)

    def submit(self, job: Job) -> None:
        with self._lock:
            if job.id in self._queued or job.id == self.current:
                return
            self._cancel.discard(job.id)
            self._queued.add(job.id)
            self._live[job.id] = job
            job.update(status="queued", error=None)
            self.q.put(job.id)

    def cancel(self, jid: str) -> None:
        with self._lock:
            if jid in self._queued or jid == self.current:
                self._cancel.add(jid)
                if jid in self._queued and jid != self.current:
                    self._queued.discard(jid)
                    self._live[jid].update(status="stopped", progress=None)

    def busy(self, jid: str) -> bool:
        with self._lock:
            return jid == self.current or jid in self._queued

    def check(self, jid: str) -> None:
        if jid in self._cancel or self._stop:
            raise Cancelled

    def _loop(self) -> None:
        while not self._stop:
            jid = self.q.get()
            if jid is None:
                return
            with self._lock:
                if jid not in self._queued:
                    continue
                self._queued.discard(jid)
                self.current, job = jid, self._live[jid]
            try:
                job.update(status="running", error=None)
                with keep_awake():
                    self.make(job, lambda: self.check(jid))
                job.update(status="review", progress=None, finished=time.time())
            except Cancelled:
                if not self._stop:  # closing the app keeps the job "running", so it continues next time
                    job.update(status="stopped", progress=None)
            except Problem as e:
                job.update(status="failed", error=redact(e), progress=None)
            except Exception as e:
                log.exception("job %s failed", jid)
                job.update(status="failed", progress=None,
                           error=f"Something unexpected went wrong ({type(e).__name__}). Details are in data/logs/app.log.")
            finally:
                with self._lock:
                    self.current = None
                    self._cancel.discard(jid)
                    self._live.pop(jid, None)
            if job.state["status"] in ("review", "failed"):
                for tell in self.finished:
                    try:
                        tell(job)
                    except Exception:
                        log.exception("a message about a video could not be sent")


def list_jobs() -> list[dict]:
    out = []
    if jobs_dir().exists():
        for d in sorted(jobs_dir().iterdir()):
            if ID_RE.fullmatch(d.name) and isinstance(s := read_json(d / "job.json"), dict) and s.get("id") == d.name and "steps" in s and "status" in s:
                out.append(s)
    return out


# ---------------------------------------------------------------- disk space

WORK_FOLDERS = ("shots", "work", "voice")


def clean_work_files(keep: set[str]) -> int:
    """Delete rebuildable working files of finished videos. Videos, scripts, pictures and credits stay."""
    freed = 0
    from .util import folder_size
    for s in list_jobs():
        if s["status"] != "review" or s["id"] in keep:
            continue
        for name in WORK_FOLDERS:
            p = jobs_dir() / s["id"] / name
            if p.is_dir():
                size = folder_size(p)
                shutil.rmtree(p, ignore_errors=True)
                freed += size - folder_size(p)
    from . import own
    return freed + own.clean()
