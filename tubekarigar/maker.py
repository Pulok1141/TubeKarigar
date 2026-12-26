"""The whole journey of one video, step by step."""
from __future__ import annotations

import shutil
import threading
from pathlib import Path

from . import cartoon, clips, config, health, own, painter, pictures, render, voice, writer
from .captions import plan_shots
from .jobs import Job, list_jobs
from .text import MOST_LETTERS, nfc, parse_script, split_sentences, tidy
from .util import DATA, Problem, file_digest, log, read_json, write_json


SHOWS = {"photos": "Photos", "clips": "Moving clips", "mixed": "Both", "ai": "AI pictures", "cartoon": "Cartoon"}  # what fills the screen


def music_file() -> Path | None:
    """Your own free-to-use track, if you put one in data/music."""
    folder = DATA / "music"
    found = sorted(p for p in folder.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg", ".flac")) if folder.exists() else []
    return found[0] if found else None


def look_options(b: dict) -> dict:
    """What should be seen, checked: photos, moving clips, both, or pictures made by an AI in a chosen look."""
    show, look = b.get("show") or "photos", b.get("look") or "photo"
    if show not in SHOWS or look not in painter.LOOKS:
        raise Problem("Choose what the video should show.")
    return {"show": show, "look": look, "wishes": " ".join(tidy(str(b.get("wishes") or "")).split())[:600]}


def topic_options(b: dict, fmt: str, own_chat: bool = False) -> dict:
    """What the page sent for “write it for me”, checked. Raises Problem with plain words. own_chat: somebody's own ChatGPT writes it, so no key is needed."""
    topic = " ".join(tidy(str(b.get("topic") or "")).split())
    if not any(c.isalnum() for c in topic):
        raise Problem("Type a topic first.")
    if len(topic) > 400:
        raise Problem("That topic is long. Shorten it to one or two sentences, or use “My own words” instead.")
    kind, seconds = b.get("kind") or "explain", b.get("seconds") or writer.LENGTHS[fmt][1]
    if kind not in writer.KINDS or seconds not in writer.LENGTHS[fmt]:
        raise Problem("Choose a kind of video and a length.")
    if own_chat and seconds > writer.CHAT_MOST:
        raise Problem(f"A chat can write up to {writer.CHAT_MOST // 60} minutes in one answer. Choose a shorter length, or use a free writing key.")
    if not own_chat and not writer.ready():
        raise Problem("To write about a topic, add one free writing key under Setup first. Or paste your own words: that needs no key.")
    return {"topic": topic, "kind": kind, "seconds": seconds}


def pages(found) -> list[dict]:
    """The articles a script was written from, as the page sent them back."""
    return [{"title": str(s.get("title"))[:200], "page": str(s.get("page"))[:400]} for s in found if isinstance(s, dict) and str(s.get("page")).startswith("https://")][:40] if isinstance(found, list) else []


def words_options(b: dict, language: str) -> dict:
    """What the page sent for “my own words”, checked."""
    text = tidy(str(b.get("text") or ""))
    if len(text) > MOST_LETTERS:
        raise Problem(f"That is {len(text):,} letters. The most for one video is {MOST_LETTERS:,}, about two hours. Make two videos from it.")
    if not parse_script(text, language):
        raise Problem("Write or paste the words for your video first.")
    return {"title": " ".join(tidy(str(b.get("title") or "")).split())[:100], "text": text,
            "pictures": " ".join(tidy(str(b.get("pictures") or "")).split())[:200],
            "claims": [str(c)[:200] for c in b.get("claims") or [] if isinstance(c, str)][:30],
            "sources": pages(b.get("sources"))}


def new_video(fmt: str, wanted: str, kind: str, options: dict) -> Job:
    """The voice decides the language. kind: “topic” (the script is written for you) or “words” (your own text)."""
    language = voice.VOICES[wanted]["language"]
    if kind == "words" and not options["title"]:
        first = split_sentences(options["text"].split("]\n")[-1].lstrip("# "))[0]
        options["title"] = first if len(first) <= 70 else first[:67].rstrip() + "…"
    return Job.create(options.get("title") or options["topic"], language, fmt, kind, {**options, "voice": wanted})


def chosen(b: dict) -> tuple[str, str, str]:
    fmt, wanted, mode = b.get("format", "short"), str(b.get("voice")), b.get("mode")
    if fmt not in ("short", "long") or wanted not in voice.VOICES or mode not in ("topic", "words"):
        raise Problem("Choose a shape and a voice first.")
    return fmt, wanted, mode


_ordering = threading.Lock()


def order(worker, b: dict) -> Job:
    """Start one video, asked for on the page or in the paired chat."""
    fmt, wanted, mode = chosen(b)
    language = voice.VOICES[wanted]["language"]
    options = {**(topic_options(b, fmt) if mode == "topic" else words_options(b, language)), **look_options(b), "own": own.chosen(b.get("own"))}
    job = _begin(worker, lambda: new_video(fmt, wanted, mode, options))
    config.update_settings({"video_language": language, **({} if wanted.startswith("offline") else {"voices": {language: wanted}})})
    return job


def _begin(worker, create) -> Job:
    if health.disk()["free"] < health.NONE * 1e9:
        raise Problem("There is too little disk space to make a video. Free up some space, or press “Clean up” under Setup.")
    with _ordering:  # two quick clicks, or two open tabs, still make one video
        if any(s["status"] in ("queued", "running") for s in list_jobs()):
            raise Problem("A video is already being made. Wait for it, or stop it first.")
        job = create()
        worker.submit(job)
    return job


def finished_script(job: Job) -> dict:
    script = read_json(job.dir / "script.json")
    if job.state["status"] != "review" or not script or not script.get("scenes"):
        raise Problem("This video is not finished yet.")
    return {**script, "title": job.state["title"], "language": job.state["language"]}


def version(worker, before: Job, b: dict) -> Job:
    """A finished video once more, in the other shape or in another language: same words, same pictures, no new questions.
    answer: the translation from your own chat. Without it a writing key translates."""
    script, old = finished_script(before), before.state["options"]
    fmt, wanted, _ = chosen({"format": b.get("format") or before.state["format"], "voice": b.get("voice") or old.get("voice"), "mode": "words"})
    language = voice.VOICES[wanted]["language"]
    try:
        mine = own.chosen(old.get("own"))
    except Problem:
        raise Problem("One of your own files of this video is not here any more. Press “Change the words” and choose your files again.") from None
    if language != before.state["language"]:
        if b.get("answer"):
            script = {**writer.translated_by_chat(str(b["answer"]), script, language, not mine), "language": language}
        elif not writer.ready():
            raise Problem("To translate it, add one free writing key under Setup, or use your own chat.")
    elif fmt == before.state["format"]:
        raise Problem("Choose the other shape or another language.")

    def create() -> Job:
        job = Job.create(script["title"], language, fmt, "version", {**{k: old[k] for k in ("kind", "show", "look", "wishes") if k in old}, "own": mine, "voice": wanted, "of": before.id})
        write_json(job.dir / "original.json", script)
        return job
    return _begin(worker, create)


def own_words(options: dict, language: str, check) -> dict:
    """Your text as scenes. Picture searches come from your [marks], your picture words, a writing key, or the title."""
    scenes = parse_script(options["text"], language)
    wished = [w.strip() for w in options["pictures"].replace("،", ",").replace("、", ",").split(",") if w.strip()]
    if language != "en":  # photo sites know English words best
        wished = [e for w in wished for e in ([w] if w.isascii() else pictures.articles(w, language)[:1] or [w])]
    bare = [s for s in scenes if not s["search"]]
    found: list[list[str]] = []
    if bare and writer.ready() and not options.get("own"):  # where nothing was asked for, your own files are shown
        try:
            found = writer.picture_words(bare, options["title"], check)
        except Problem as e:
            log.info("no picture words from a writer: %s", e)
    for i, s in enumerate(bare):
        turned = wished[i % len(wished):] + wished[:i % len(wished)] if wished else []  # every scene starts with another wish
        s["search"] = [*turned, *(found[i] if found else [])]
    title = options["title"]
    names = pictures.articles(title, language)
    for s in scenes:  # last resort: what the title is about, then the title itself
        s["spare"] = [q for q in dict.fromkeys([*names, title]) if q not in s["search"]]
    return {"title": options["title"], "scenes": scenes, "check_claims": options.get("claims") or [], "sources": options.get("sources") or [], "writer": None}


def _quietly(work, *args) -> None:
    try:
        work(*args)
    except BaseException as e:  # only a head start: the real step does the work again and explains any problem
        log.info("%s ended early: %s", work.__name__, type(e).__name__)


def make(job: Job, check) -> None:
    over = threading.Event()
    try:
        _make(job, check, over)
    finally:
        over.set()  # a search still running in the background ends with its video, and never holds up the next one


def _make(job: Job, check, over: threading.Event) -> None:
    folder, fmt, language, options = job.dir, job.state["format"], job.state["language"], job.state["options"]

    def tick(step: str):
        return lambda done, total, text="": job.progress(step, done, total, text)

    # 1. script
    def write_script():
        if job.state["kind"] == "topic":
            d = writer.write(options["topic"], language, options["seconds"], options["kind"], check, tick("script"), keep=folder / "chapters", wishes=options.get("wishes", ""))
            job.update(title=d["title"])
        elif job.state["kind"] == "words":
            d = own_words(options, language, check)
        elif job.state["kind"] == "version":
            d = read_json(folder / "original.json")
            if d["language"] != language:
                d = writer.translate(d, language, not options.get("own"), check, tick("script"), keep=folder / "chapters")
                job.update(title=d["title"])
        else:
            raise Problem("This video was started by an older version. Please start a new one.")
        write_json(folder / "script.json", {**d, "language": language})
        return f"{len(d['scenes'])} scenes" + (f", written by {d['writer']}" if d.get("writer") else "")
    job.step("script", [job.state["kind"], language, {k: v for k, v in options.items() if k not in ("voice", "show", "look")}], ["script.json"], write_script)
    check()
    script = read_json(folder / "script.json")
    if not script or not script.get("scenes"):
        job.forget("script")
        raise Problem("The script file was damaged. Press Continue to make it again.")
    scenes = script["scenes"]
    says = [nfc(s["say"]) for s in scenes]

    # 2. voice
    def speak():
        r = voice.speak_scenes(folder, scenes, language, fmt, options.get("voice", ""), check, tick("voice"))
        voice.release_offline()
        return f"{r['name']}, {r['duration']:.0f} seconds"
    def still_wanted():
        check()
        if over.is_set():
            raise Problem("The video has ended.")
    show, look, wishes = options.get("show", "photos"), options.get("look", "photo"), options.get("wishes", "")
    early = threading.Thread(target=_quietly, args=(pictures.warm_up, scenes, fmt, still_wanted), name="early-search", daemon=True)
    files = options.get("own") or []
    if job.state["steps"]["pictures"]["status"] != "done" and show in ("photos", "mixed") and not files:
        early.start()
    job.step("voice", [says, language, fmt, options.get("voice"), voice.own_words(language)], ["voice.wav", "voice.json"], speak)
    check()
    spoken = read_json(folder / "voice.json")

    # 3. pictures
    shots = plan_shots(spoken, fmt)
    while early.ident and early.is_alive():
        check()
        early.join(0.25)

    def find():
        mine, note = own.place(files, scenes, shots, show == "cartoon", check, tick("pictures")), ""
        if show == "cartoon":
            r = cartoon.find(folder, scenes, spoken, shots, fmt, script["title"], script.get("sources"), check, tick("pictures"), mine)
            return (f"{len(mine)} of your own, " if mine else "") + f"{len(r) - len(mine)} cartoon scene{'s' if len(r) - len(mine) != 1 else ''}"
        ready = {}
        if show in ("clips", "mixed"):
            ready = clips.find(scenes, shots, show == "mixed", fmt, check, tick("pictures"), mine)
        elif show == "ai":
            ready, note = painter.find(scenes, shots, script["title"], look, wishes, fmt, check, tick("pictures"), mine)
        r = pictures.choose(folder, scenes, shots, fmt, check, tick("pictures"), script.get("sources"), {**ready, **mine}, note)
        found = [s for s in r if s["picture"]["licence"] != pictures.YOURS]
        n, moving, ai = (sum(1 for s in found if test(s)) for test in (lambda s: s["picture"]["licence"] == "Own work", lambda s: "clip" in s, lambda s: s["picture"]["licence"] == pictures.MADE_WITH_AI))
        parts = [(len(r) - len(found), "own picture"), (moving, "moving clip"), (ai, "AI picture"), (len(found) - n - moving - ai, "photo"), (n, "drawn background")]
        return ", ".join(f"{k} {what}{'s' if k != 1 else ''}" for k, what in parts if k)
    how = [] if show == "photos" else [show, *([look, wishes, painter.ready()] if show == "ai" else [cartoon.VERSION, spoken["scenes"], script["title"]] if show == "cartoon" else [])]
    how += [[o["file"] for o in files]] if files else []
    job.step("pictures", [shots, [[s.get("search"), s.get("spare")] for s in scenes], fmt, *how], ["pictures.json", "credits.txt"], find)
    check()
    chosen = read_json(folder / "pictures.json")["shots"]

    # 4. render, then look at the result
    need = spoken["duration"] * 1_600_000 + 500_000_000  # the shots, the sound and the finished file, side by side for a moment
    if (free := shutil.disk_usage(DATA).free) < need and job.state["steps"]["render"]["status"] != "done":
        raise Problem(f"This video needs about {need / 1e9:.1f} GB of free space, and there are {free / 1e9:.1f} GB. Make some room, for example with “Clean up” under Setup, then press Continue.")
    music = music_file()

    def build():
        r = render.render(folder, scenes, spoken, chosen, fmt, music, check, tick("render"))
        job.progress("render", len(chosen), len(chosen), "check")
        checks = render.inspect(folder, spoken, chosen, fmt, [s.get("key") or "" for s in scenes])
        bad = [c["name"] for c in checks if not c["ok"]]
        return f"{len(chosen)} shots" + (f", look at: {', '.join(bad)}" if bad else ", all checks passed") + \
               (f", {r['reused']} reused" if r["reused"] else "")
    job.step("render", [render.VERSION, chosen, spoken, [s.get("key") for s in scenes], fmt, file_digest(music) if music else None],
             ["final.mp4", "audio.mp3", "captions.srt", "poster.jpg", "checks.json"], build)
