"""What the voice is given to say, and where it breathes."""
import numpy as np
import pytest

from tubekarigar import languages, voice
from tubekarigar.aloud import SIGNS, aloud, own_list, share
from tubekarigar.text import nfc, split_words
from tubekarigar.util import Problem


def say(text, language, own=""):
    words = split_words(text, language)
    groups = aloud(words, language, own_list(own))
    assert sum(n for n, _ in groups) == len(words)  # every written word keeps its place on the screen
    assert all(s.strip() for _, s in groups)
    return languages.joiner(language).join(s for _, s in groups)


@pytest.mark.parametrize("language, written, said", [
    ("bn", "১৯৭১ সালে, দাম ৳৫০০, −২০ °C।", "উনিশশো একাত্তর সালে, দাম পাঁচশো টাকা, মাইনাস বিশ ডিগ্রি সেলসিয়াস।"),
    ("bn", "৳৩.৫ কোটি, ৫–১০ কিমি, ১০%", "তিন দশমিক পাঁচ কোটি টাকা, পাঁচ থেকে দশ কিলোমিটার, দশ শতাংশ"),
    ("bn", "Tesla-র গাড়ি", "Tesla-র গাড়ি"),  # the natural voices know Latin words
    ("hi", "−20 °C, 5–10 km और A & B", "माइनस 20 डिग्री सेल्सियस, 5 से 10 km और A और B"),
    ("de", "Von 5 – 10 Uhr, 1914-1918, −3 Grad", "Von 5 bis 10 Uhr, 1914 bis 1918, minus 3 Grad"),
    ("de", "3–1 am 2024-12-26, Tel. 017-4456, U-Bahn", "3–1 am 2024-12-26, Tel. 017-4456, U-Bahn"),  # scores, dates and numbers stay
    ("af", "$20 miljoen & 3 km, 10 km/h", "20 miljoen dollar en 3 kilometer, 10 km/h"),
    ("tr", "10% indirim", "yüzde 10 indirim"),
    ("en", "In 1985, −20 °C & $2.5 million, 5–10%", "In 1985, −20 °C & $2.5 million, 5–10%"),  # this voice reads them itself
])
def test_signs_become_words(language, written, said):
    assert say(written, language) == nfc(said)


@pytest.mark.parametrize("code", languages.LANGUAGES)
def test_every_language_keeps_every_word(code):
    hello = languages.get(code).hello
    say(f"{hello} −20 °C, 5–10 km & 10%. $20 €20 – {hello} ৳5 A&B (−3)", code)
    assert say(hello, code) == " ".join(hello.split())
    assert len(SIGNS.get(code, [""] * 8)) == 8


def test_your_own_way_to_say_a_name():
    own = "Worcester = Wooster\nNew Delhi = Noo Dellee\nNASA = Nassa\nbroken line\n= x\nempty ="
    assert say("NASA's man in New Delhi, (worcester).", "en", own) == "Nassa's man in Noo Dellee, (Wooster)."
    assert say("Worcestershire and NASAL", "en", own) == "Worcestershire and NASAL"
    assert say("大阪は大きい", "ja", "大阪 = おおさか").startswith("おおさか")
    assert say("NASA-র কাজ", "bn", "NASA = নাসা") == nfc("নাসা-র কাজ")


def test_words_said_together_share_their_time():
    assert share([(1, "a"), (2, "Noo Dellee")], [(0, 1), (1, 2)], ["a", "New", "Delhi"]) == [(0, 1), (1, 1.375), (1.375, 2)]


def sound(*parts):
    """Seconds of tone (positive) and of silence (negative)."""
    t = [np.sin(np.arange(int(p * voice.RATE)) * 0.05) * 9000 if p > 0 else np.zeros(int(-p * voice.RATE)) for p in parts]
    return np.concatenate(t).astype("<i2")


def test_a_second_of_silence_becomes_a_breath():
    words, times = ["One.", "Two,", "three", "four."], [(0, .5), (1.5, 2), (2.6, 3), (3.5, 4)]
    pcm = sound(.5, -1, .5, -.6, .4, -.5, .5)
    new, moved = voice.breathe(pcm, times, words, "long")
    pause = [round(b[0] - a[1], 2) for a, b in zip(moved, moved[1:])]
    assert 0.33 < pause[0] < 0.7 and pause[1] == pytest.approx(0.24, abs=.02) and pause[2] == pytest.approx(0.16, abs=.02)
    assert np.count_nonzero(new) == np.count_nonzero(pcm)  # no sound was cut
    assert len(new) / voice.RATE == pytest.approx(moved[-1][1], abs=.02)


def test_natural_pauses_and_music_like_sound_stay():
    words, times = ["One.", "Two."], [(0, .5), (.8, 1.3)]
    pcm = sound(.5, -.3, .5)
    new, moved = voice.breathe(pcm, times, words, "long")
    assert len(new) == len(pcm) and moved == times
    pcm = sound(2)  # no silence at all
    assert len(voice.breathe(pcm, [(0, .5), (1.5, 2)], words, "short")[0]) == len(pcm)


def test_a_child_never_stands_in_for_an_adult():
    kids = {v for v, d in languages.VOICES.items() if d["label"].startswith("child")}
    assert "en-US-AnaNeural" in kids
    for v, d in languages.VOICES.items():
        if v not in kids:
            assert not kids & set(voice.order(d["language"], v)), v


@pytest.mark.parametrize("wanted, asked", [("offline-bn", ["offline-bn"]), ("bn-BD-NabanitaNeural", ["bn-BD-NabanitaNeural"])])
def test_the_chosen_voice_is_asked_first_also_the_offline_one(tmp_path, monkeypatch, wanted, asked):
    heard = []

    def speaks(say, name, *a):
        heard.append(name)
        return sound(1, -0.2), [], "exact"
    monkeypatch.setattr(voice, "ENGINES", {"edge": speaks, "offline": speaks})
    monkeypatch.setattr(voice, "_join", lambda folder, scenes, parts, name, *a: {"voice": name})
    assert voice.speak_scenes(tmp_path, [{"say": "নদী বয়ে যায়।"}], "bn", "short", wanted, lambda: None, lambda *a: None)["voice"] == wanted
    assert heard == asked


def test_an_offline_voice_that_fails_hands_over(tmp_path, monkeypatch):
    def fails(*a):
        raise Problem("not installed")
    monkeypatch.setattr(voice, "ENGINES", {"edge": lambda *a: (sound(1, -0.2), [], "exact"), "offline": fails})
    monkeypatch.setattr(voice, "_join", lambda folder, scenes, parts, name, *a: {"voice": name})
    assert voice.speak_scenes(tmp_path, [{"say": "নদী বয়ে যায়।"}], "bn", "short", "offline-bn", lambda: None, lambda *a: None)["voice"].startswith("bn-")
