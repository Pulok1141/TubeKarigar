"""The dashboard. Listens only on this computer."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from flask import Flask, Response, abort, jsonify, render_template, request, send_file, send_from_directory

from . import APP_NAME, __author__, __version__, config, health, net, own, painter, thumb, voice, writer, youtube
from .bot import Bot
from .jobs import ID_RE, Job, Worker, clean_work_files, jobs_dir, list_jobs
from .languages import ALSO, LANGUAGES
from .maker import SHOWS, chosen, finished_script, look_options, make, order, pages, topic_options, version
from .services import GROUPS, SERVICES, clean_fields, run_test
from .text import write_script
from .util import ASSETS, DATA, Problem, log, read_json

FILES = {"final.mp4": "video/mp4", "audio.mp3": "audio/mpeg", "poster.jpg": "image/jpeg", "thumbnail.jpg": "image/jpeg", "captions.srt": "application/x-subrip", "credits.txt": "text/plain"}


def create_app(worker: Worker | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # room for a text of two hours
    app.json.ensure_ascii = False
    worker = worker or Worker(make)
    app.extensions["worker"] = worker
    publisher = app.extensions["publisher"] = youtube.Publisher()
    bot = app.extensions["bot"] = Bot(worker, publisher)
    state = {"health": None}
    health_lock, writing = threading.Lock(), threading.Lock()

    # -- safety: only this computer, only this page
    @app.before_request
    def guard():
        host = request.host.rpartition(":")[0] if ":" in request.host else request.host
        if host not in ("127.0.0.1", "localhost"):
            abort(403)
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("X-TubeKarigar") != "1":
                abort(403)
            origin = request.headers.get("Origin")
            if origin and origin != f"http://{request.host}":
                abort(403)

    @app.after_request
    def headers(r: Response):
        r.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                                "media-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; "
                                                "form-action 'none'; frame-ancestors 'none'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.path.startswith("/api/") or request.path == "/":
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.errorhandler(Problem)
    def problem(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(Exception)
    def unexpected(e):
        code = getattr(e, "code", None)
        if isinstance(code, int):
            return jsonify(error={403: "Not allowed.", 404: "Not found.", 413: "That is too large."}.get(code, "That did not work.")), code
        log.exception("request failed: %s", request.path)
        return jsonify(error="Something unexpected went wrong. Details are in data/logs/app.log."), 500

    def body() -> dict:
        d = request.get_json(silent=True)
        return d if isinstance(d, dict) else {}

    def job_or_404(jid: str) -> Job:
        job = Job.load(jid)
        if not job:
            abort(404)
        return job

    # -- pages and files
    @app.get("/")
    def home():
        return render_template("index.html", version=__version__)

    @app.get("/fonts/<name>")
    def fonts(name):
        if not name.endswith(".ttf"):
            abort(404)
        return send_from_directory(ASSETS / "fonts", name, max_age=86400 * 30)

    @app.get("/media/<jid>/<name>")
    def media(jid, name):
        if not ID_RE.fullmatch(jid) or name not in FILES:
            abort(404)
        path = jobs_dir() / jid / name
        if not path.exists():
            abort(404)
        download = request.args.get("save") == "1"
        return send_file(path, mimetype=FILES[name], conditional=True, max_age=0, as_attachment=download,
                         download_name=f"{jid}-{name}" if download else None)

    @app.get("/media/<jid>/pictures/<name>")
    def picture(jid, name):
        if not ID_RE.fullmatch(jid) or not name.endswith(("_s.jpg", "_m.jpg")) or not name[:-6].isalnum():
            abort(404)
        return send_from_directory(jobs_dir() / jid / "pictures", name, max_age=86400)

    # -- reading
    @app.get("/api/ping")
    def ping():
        return jsonify(app=APP_NAME, version=__version__)

    def summary(s: dict) -> dict:
        return {k: s.get(k) for k in ("id", "title", "language", "format", "kind", "created", "finished", "status", "error", "steps", "progress")} | {
            "ready": (jobs_dir() / s["id"] / "final.mp4").exists() and s["status"] == "review",
            "upload": youtube.shown(jobs_dir() / s["id"])}

    @app.get("/api/state")
    def everything():
        c = config.load()
        groups = []
        for g in GROUPS:
            items = [{"id": s.id, "name": s.name, "why": s.why, "link": s.link, "steps": [[x, ""] if isinstance(x, str) else x for x in s.steps],
                      "recommended": s.recommended, "note": s.note, "saved": s.id in c["keys"], "test": c["tests"].get(s.id),
                      "fields": [{"name": f.name, "label": f.label, "secret": f.secret, "kind": f.kind, "options": f.options, "now": c["keys"].get(s.id, {}).get(f.name) if f.kind == "choice" else None} for f in s.fields]}
                     for s in SERVICES.values() if s.group == g["id"]]
            groups.append({**g, "services": items})
        limits = {k: v for k, v in (c.get("limits") or {}).items() if time.time() - v["seen"] < 86400}
        return jsonify(app=APP_NAME, version=__version__, author=__author__, settings=c["settings"], groups=groups, limits=limits,
                       jobs=[summary(s) for s in reversed(list_jobs())], current=worker.current,
                       writers=writer.ready(), painter=painter.ready(), clip_keys=bool(config.keys("pixabay") or config.keys("pexels")),
                       offline={"ready": voice.offline_ready(), **voice.install_state}, channel=(c.get("accounts") or {}).get("youtube"), sign_in=youtube.sign_in.state, bot=bot.shown())

    @app.get("/api/choices")
    def choices():
        """What never changes while the app runs, so the page asks only once."""
        return jsonify(languages=[{"id": k, "name": v.name, "native": v.native, "hello": v.hello, "also": ALSO.get(k, ""), "rtl": v.right_to_left, "spaces": v.spaces} for k, v in LANGUAGES.items()],
                       voices=[{"id": k, "name": v["name"], "language": v["language"], "label": v["label"], "offline": v["engine"] == "offline"} for k, v in voice.VOICES.items()],
                       kinds=[{"id": k, "name": v[0]} for k, v in writer.KINDS.items()], lengths=writer.LENGTHS, chat_most=writer.CHAT_MOST,
                       shows=[{"id": k, "name": v} for k, v in SHOWS.items()], looks=[{"id": k, "name": v[0]} for k, v in painter.LOOKS.items()], keyless=painter.KEYLESS)

    @app.get("/media/samples/<name>")
    def sample_file(name):
        if not name.endswith(".mp3") or not name[:-4].isalnum():
            abort(404)
        return send_from_directory(DATA / "cache" / "samples", name, max_age=86400)

    @app.get("/api/health")
    def check():
        with health_lock:
            if state["health"] is None or request.args.get("again") == "1":
                state["health"] = health.run()
            return jsonify(checks=state["health"], disk=health.disk())

    @app.get("/api/jobs/<jid>")
    def one_job(jid):
        job = job_or_404(jid)
        d = job.dir
        pics = read_json(d / "pictures.json") or {}
        script = read_json(d / "script.json") or {}
        spoken = read_json(d / "voice.json") or {}
        return jsonify(**summary(job.state), shots=pics.get("shots") or [], drawn=pics.get("drawn", 0), ai=pics.get("ai", 0), trouble=pics.get("trouble") or {},
                       checks=read_json(d / "checks.json") if job.state["status"] == "review" else None,
                       claims=script.get("check_claims") or [], sources=script.get("sources") or [], writer=script.get("writer"), audio=(d / "audio.mp3").exists(),
                       text=write_script(script.get("scenes") or []) if job.state["kind"] != "words" else (job.state.get("options") or {}).get("text", ""), own=(job.state.get("options") or {}).get("own") or [],
                       voice={k: spoken.get(k) for k in ("name", "label", "duration", "timing", "tried")} if spoken else None)

    # -- changing
    @app.post("/api/keys/<sid>")
    def save_key(sid):
        s = SERVICES.get(sid) or abort(404)
        sent, now = body(), config.keys(sid)
        if now and any(f.kind == "choice" for f in s.fields):  # only another choice: the saved key stays
            sent = {**now, **{k: v for k, v in sent.items() if str(v or "").strip()}}
        fields = clean_fields(s, sent)
        result = run_test(s, fields)
        saved = result["state"] != "bad_key"  # a wrong key is never kept, and never replaces a working one
        if saved:
            if sid == "youtube" and config.keys(sid).get("client_id") not in (None, fields["client_id"]):
                youtube.forget()  # the channel was connected through the other file
            config.save_keys(sid, fields, result)
            if sid == "telegram":
                bot.wake.set()
        return jsonify(saved=saved, **result)

    @app.post("/api/keys/<sid>/test")
    def test_key(sid):
        s = SERVICES.get(sid) or abort(404)
        fields = config.keys(sid)
        if not fields:
            raise Problem("There is no saved key to test.")
        result = run_test(s, fields)
        config.save_test(sid, result)
        return jsonify(saved=True, **result)

    @app.delete("/api/keys/<sid>")
    def remove_key(sid):
        if sid not in SERVICES:
            abort(404)
        if sid == "youtube":
            youtube.forget()
        if sid == "telegram":
            bot.forget()
        config.delete_keys(sid)
        return jsonify(ok=True)

    @app.post("/api/settings")
    def settings():
        try:
            return jsonify(settings=config.update_settings(body()))
        except ValueError as e:
            raise Problem(str(e)) from None

    @app.post("/api/videos")
    def create_video():
        return jsonify(id=order(worker, body()).id)

    @app.post("/api/script")
    def script():
        """Write a script to read and change before the video is made."""
        b = body()
        fmt, wanted, _ = chosen({**b, "mode": "topic"})
        o = {**topic_options(b, fmt), **look_options(b)}
        if not writing.acquire(blocking=False):
            raise Problem("A script is already being written. Give it a moment.")
        try:
            d = writer.write(o["topic"], voice.VOICES[wanted]["language"], o["seconds"], o["kind"], wishes=o["wishes"])
        finally:
            writing.release()
        return jsonify(title=d["title"], text=write_script(d["scenes"]), claims=d["check_claims"], sources=d["sources"], writer=d["writer"])

    @app.post("/api/own")
    def own_file():
        """One photo or video of your own, copied into the folder of this app. It is never sent anywhere."""
        request.max_content_length = own.FILM + 1
        return jsonify(own.keep(request.stream, request.args.get("name", ""), request.args.get("film") == "1"))

    @app.post("/api/chat/request")
    def chat_request():
        """The request for your own ChatGPT, Claude or Gemini. No key is needed."""
        b = body()
        fmt, wanted, _ = chosen({**b, "mode": "topic"})
        o = {**topic_options(b, fmt, own_chat=True), **look_options(b)}
        return jsonify(**writer.chat_request(o["topic"], voice.VOICES[wanted]["language"], o["seconds"], o["kind"], o["wishes"]))

    @app.post("/api/chat/answer")
    def chat_answer():
        """What that chat answered, as a script to read and change."""
        b = body()
        _, wanted, _ = chosen({**b, "mode": "topic"})
        d = writer.from_chat(str(b.get("answer") or ""), voice.VOICES[wanted]["language"], pages(b.get("facts")))
        return jsonify(title=d["title"], text=write_script(d["scenes"]), claims=d["check_claims"], sources=d["sources"], writer=d["writer"])

    @app.post("/api/voices/<vid>/sample")
    def sample(vid):
        if vid not in voice.VOICES:
            abort(404)
        return jsonify(url=f"/media/samples/{voice.sample(vid, str(body().get('text') or '')[:400]).name}")

    @app.post("/api/jobs/<jid>/version")
    def another_version(jid):
        """The same video in the other shape or in another language."""
        return jsonify(id=version(worker, job_or_404(jid), body()).id)

    @app.post("/api/jobs/<jid>/translation")
    def translation(jid):
        """The request with which your own ChatGPT, Claude or Gemini translates this video."""
        _, wanted, _ = chosen({"voice": body().get("voice"), "mode": "words"})
        return jsonify(request=writer.translation_for_chat(finished_script(job_or_404(jid)), voice.VOICES[wanted]["language"]))

    @app.post("/api/jobs/<jid>/retry")
    def retry(jid):
        job = job_or_404(jid)
        if worker.busy(jid):
            raise Problem("This video is already being made.")
        if publisher.busy(jid) or youtube.state(job.dir).get("video"):
            raise Problem("This video is on YouTube already. To change it, press “Change the words” and make a new one.")
        if body().get("again") == "pictures" and job.state["status"] == "review":  # look again for shots that got a drawn background
            job.forget("pictures")
            youtube.pictures_changed(job.dir)
            for name in ("Pixabay", "Pexels", "Wikimedia Commons", "Openverse"):
                net.breaker.worked(name)
        elif job.state["status"] not in ("failed", "stopped"):
            raise Problem("There is nothing to continue here.")
        worker.submit(job)
        return jsonify(ok=True)

    @app.post("/api/jobs/<jid>/stop")
    def stop(jid):
        job_or_404(jid)
        worker.cancel(jid)
        return jsonify(ok=True)

    @app.post("/api/jobs/<jid>/folder")
    def folder(jid):
        job = job_or_404(jid)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(job.dir)])
        return jsonify(ok=True)

    # -- Telegram
    @app.post("/api/telegram/pair")
    def pair():
        return jsonify(bot=bot.pair())

    @app.delete("/api/telegram")
    def unpair():
        bot.forget()
        return jsonify(ok=True)

    # -- YouTube
    @app.post("/api/youtube/connect")
    def connect():
        return jsonify(url=youtube.sign_in.start())

    @app.delete("/api/youtube")
    def disconnect():
        if publisher.current:
            raise Problem("A video is being uploaded. Wait for it, or stop it first.")
        youtube.forget()
        youtube.sign_in.state = {"status": "idle", "error": "", "url": ""}
        return jsonify(ok=True)

    def finished_or_problem(jid: str) -> Job:
        job = job_or_404(jid)
        if job.state["status"] != "review" or not (job.dir / "final.mp4").exists():
            raise Problem("This video is not finished yet.")
        return job

    @app.get("/api/jobs/<jid>/upload")
    def upload_form(jid):
        job = finished_or_problem(jid)
        first, saved = youtube.suggested(job), youtube.state(job.dir).get("details") or {}
        thumb.ready(job)
        return jsonify(long=youtube.long(job.dir), answers={**first, **saved, **({"cut": False} if "description" in saved else {})}, categories=list(youtube.CATEGORIES.items()), privacy=list(youtube.PRIVACY.items()), styles=list(thumb.STYLES.items()),
                       thumbnail=read_json(job.dir / "thumbnail.json"), shots=len((read_json(job.dir / "pictures.json") or {}).get("shots") or []))

    @app.post("/api/jobs/<jid>/upload")
    def upload(jid):
        publisher.approve(finished_or_problem(jid), body())
        return jsonify(ok=True)

    @app.post("/api/jobs/<jid>/upload/<what>")
    def upload_more(jid, what):
        job = finished_or_problem(jid)
        if what == "continue":
            publisher.carry_on(job)
        elif what == "stop":
            publisher.cancel(jid)
        elif what in ("look", "privacy"):
            if not youtube.state(job.dir).get("video"):
                raise Problem("This video is not on YouTube yet.")
            youtube.look(job.dir) if what == "look" else youtube.set_privacy(job.dir, body().get("privacy"))
        else:
            abort(404)
        return jsonify(upload=youtube.shown(job.dir))

    @app.post("/api/jobs/<jid>/thumbnail")
    def thumbnail(jid):
        job, b = finished_or_problem(jid), body()
        thumb.make(job, str(b.get("text") or ""), b.get("shot"), b.get("style") or "bold")
        return jsonify(thumbnail=read_json(job.dir / "thumbnail.json"))

    @app.post("/api/voices/offline")
    def offline():
        if voice.offline_ready():
            raise Problem("The offline voice is already installed.")
        if not voice.install_offline("bn"):
            raise Problem("The download is already running.")
        state["health"] = None
        return jsonify(ok=True)

    @app.post("/api/clean")
    def clean():
        return jsonify(freed=clean_work_files({worker.current} if worker.current else set()), disk=health.disk())

    return app


def log_to_file() -> None:
    import logging
    from logging.handlers import RotatingFileHandler
    from .util import RedactingFormatter
    (DATA / "logs").mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(DATA / "logs" / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    if os.environ.get("TUBEKARIGAR_DEBUG"):
        root.addHandler(logging.StreamHandler())
