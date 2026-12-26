"""Tries the app as a person would: is it answering, is it healthy, does it make a real video?

    python tools/try_app.py [minutes of speech]      0 makes one short video"""
import sys
import time

import requests

HERE, HEAD = "http://127.0.0.1:8765", {"X-TubeKarigar": "1"}
SAY = ["Coffee smells better than it tastes, and there is a simple reason.", "Roasting creates more than eight hundred aroma molecules, and your nose catches them all.",
       "Your tongue only knows five basic tastes. So the best part of your cup is the part you breathe in."]


def main(minutes: float) -> None:
    for _ in range(90):
        try:
            assert requests.get(f"{HERE}/api/ping", timeout=2).json()["app"] == "TubeKarigar"
            break
        except (requests.RequestException, ValueError):
            time.sleep(1)
    else:
        raise SystemExit("The app did not answer within 90 seconds.")
    voice = next(v["id"] for v in requests.get(f"{HERE}/api/choices", timeout=30).json()["voices"] if v["language"] == "en")
    text = "[coffee beans, espresso, coffee cup]\n" + "\n\n".join(SAY)
    if minutes:
        parts = int(minutes * 60 / 5.2)
        looks = ["coffee beans", "espresso", "coffee plantation", "café", "coffee cup", "coffee roasting", "tea garden", "market"]
        text = "\n\n".join((f"[{looks[i // 6 % len(looks)]}]\n" if i % 6 == 0 else "") + f"Part {i + 1}. {SAY[i % 3]}" for i in range(parts))
    began = time.time()
    r = requests.post(f"{HERE}/api/videos", headers=HEAD, timeout=60, json={"mode": "words", "format": "long" if minutes else "short", "voice": voice, "title": "Why coffee smells so good", "text": text}).json()
    assert "id" in r, r
    said = None
    while (j := requests.get(f"{HERE}/api/jobs/{r['id']}", timeout=60).json())["status"] in ("queued", "running"):
        now = j.get("progress")
        if now != said and int(time.time() - began) % 20 < 2:
            print(f"{time.time() - began:5.0f} s", now, flush=True)
            said = now
        if time.time() - began > 3600 * 1.6:
            print(f"::error::{minutes:g} minutes: still at {now} after {time.time() - began:.0f} s")
            raise SystemExit(1)
        time.sleep(2)
    bad = [f"{c['name']}: {c['text']}" for c in j.get("checks") or [] if not c["ok"]]
    good = j["status"] not in ("failed", "stopped") and not bad
    print(f"::{'notice' if good else 'error'}::{minutes:g} minutes: {j['status']} after {time.time() - began:.0f} s", "| voice:", j["steps"]["voice"].get("note"), "| pictures:", j["steps"]["pictures"].get("note"), "| failed checks:", bad, "|", j.get("error") or "no error")
    raise SystemExit(0 if good else 1)


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 0)
