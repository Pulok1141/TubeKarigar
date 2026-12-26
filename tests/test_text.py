import unicodedata

import pytest

from tubekarigar import text, voice


@pytest.mark.parametrize("word, following, said", [
    ("৬০%", "", "ষাট শতাংশ"), ("60%", "", "ষাট শতাংশ"), ("৳৫০০", "", "পাঁচশো টাকা"), ("১০টি", "", "দশটি"), ("৩.৫", "", "তিন দশমিক পাঁচ"),
    ("২,৫০,০০০", "", "দুই লাখ পঞ্চাশ হাজার"), ("১৯৭১", "সালে", "উনিশশো একাত্তর"), ("১৯৭১", "টাকা", "এক হাজার নয়শো একাত্তর"),
    ("২০২৬", "সালের", "দুই হাজার ছাব্বিশ"), ("০১৭", "", "শূন্য এক সাত"), ("GPS", "", "জি পি এস"), ("YouTube", "", "ইউটিউব"), ("১৯৯৭,", "", "এক হাজার নয়শো সাতানব্বই,"),
    ("100", "", "একশো"), ("১০০০০০০০", "", "এক কোটি"), ("০", "", "শূন্য")])
def test_numbers_become_words(word, following, said):
    assert text.speak_bn(word, following) == unicodedata.normalize("NFC", said)


def test_every_number_is_spoken_without_digits_or_latin():
    for n in [*range(0, 1200), 99_999, 100_000, 12_345_678, 10_00_00_000, 99_99_99_99_999]:
        said = text.speak_bn(str(n))
        assert said and not any(c.isdigit() or c.isascii() and c.isalpha() for c in said), (n, said)
    assert len(set(text.BN_NUMBERS)) == 100


def test_sentences_split_on_dari_but_not_inside_numbers():
    assert text.split_sentences("এক। দাম ৩.৫ টাকা! কেন? শেষ") == ["এক।", "দাম ৩.৫ টাকা!", "কেন?", "শেষ"]


def test_a_lone_dash_stays_with_its_word():
    assert text.split_words("ক — খ") == ["ক —", "খ"]


def test_offline_text_uses_only_letters_the_voice_knows():
    out = voice.offline_text(" ".join(text.spoken_words("নয়টি GPS, ৭৯% “বাড়ি”।", "bn")))
    assert "\u09af\u09bc" not in out and "\u09df" in out  # one-character য়
    assert not any(c.isdigit() for c in out) and not any("a" <= c.lower() <= "z" for c in out) and "“" not in out


def test_words_get_the_time_of_what_was_said():
    words = ["দাম", "৬০%", "ও", "টাকা।"]
    got = voice.align(words, [(0.1, 0.3, "দাম"), (0.4, 0.8, "৬০%"), (1.2, 1.6, "টাকা")], 2.0)
    assert got[0] == (0.1, 0.3) and got[1] == (0.4, 0.8) and got[3] == (1.2, 1.6)
    assert got[2] == (0.8, 1.2)  # the word that was not reported fills the gap


def test_times_never_run_backwards_even_with_broken_events():
    got = voice.align(["ক", "খ", "গ"], [(5, 9, "ক"), (1, 2, "খ")], 3.0)
    assert all(a <= b for a, b in got) and all(x[0] <= y[0] for x, y in zip(got, got[1:])) and got[-1][1] <= 3.0
    assert len(voice.align(["ক", "খ"], [], 1.0)) == 2


def test_words_said_in_one_breath_share_its_time():
    got = voice.align(["In", "1997,", "UNESCO"], [(0.1, 1.5, "In 1997"), (1.6, 2.2, "UNESCO")], 2.4)
    assert got[0][0] == 0.1 and got[0][1] == got[1][0] and got[1][1] == 1.5 and got[2] == (1.6, 2.2)
    assert 0.1 < got[0][1] - got[0][0] < 0.4  # the year takes most of it


# ---------------------------------------------------------------- every language

from tubekarigar import captions, fonts  # noqa: E402
from tubekarigar.languages import LANGUAGES, VOICES, get, joiner  # noqa: E402

ALL = list(LANGUAGES)


def test_the_language_list_is_complete():
    assert len(LANGUAGES) >= 75 and len({v.name for v in LANGUAGES.values()}) == len(LANGUAGES)
    assert {v["language"] for v in VOICES.values()} == set(LANGUAGES)
    assert next(k for k, v in VOICES.items() if v["language"] == "bn") == "bn-BD-NabanitaNeural"


@pytest.mark.parametrize("code", ALL)
def test_every_language_can_be_split_drawn_and_timed(code):
    line = text.nfc(get(code).hello)
    said = f"{line} 1997 60% {line}" if get(code).spaces else f"{line}1997{line}"
    words = text.split_words(said, code)
    assert joiner(code).join(words).replace(" ", "") == said.replace(" ", "")  # no letter is lost or moved
    times = voice.align(words, [], 6.0, joiner(code))
    spoken = {"language": code, "duration": 6.5, "scenes": [{"start": 0, "end": 6, "words": [{"t": w, "s": a, "e": b} for w, (a, b) in zip(words, times)]}]}
    look = captions.Look.of(spoken, [line])
    if fonts.load(get(code).font):  # the fonts come with Windows
        assert not look.missing, (look.font.family, look.missing)
    for fmt in ("short", "long"):
        st = captions.STYLE[fmt]
        events = captions.events(spoken, [line], fmt, look)
        assert sum(e["kind"] == "cap" for e in events) == len(words)
        for g in captions.chunks(spoken["scenes"][0]["words"], fmt, look):
            t = [w["t"] for w in g]
            cut, shrink = look.lines(t, st["cap"], st["wide"])
            assert max(look.wide(t[:cut], st["cap"]), look.wide(t[cut:], st["cap"])) * shrink <= st["wide"] + 1  # always inside the picture
        assert look.font.family in captions.ass_for_shot(events, 0, 6.5, fmt, look)
    assert "-->" in captions.srt(spoken)
    assert text.written_in(line, code) == 1.0


@pytest.mark.parametrize("said, parts", [
    ("Dr. Smith paid 3.5 dollars in the U.S. today. He left!", 2), ("你好。这是我的声音！好吗？", 3), ("こんにちは。元気ですか？", 2), ("ሰላም። ደህና ነኝ።", 2),
    ("كيف حالك؟ أنا بخير.", 2), ("یہ پہلا ہے۔ یہ دوسرا ہے۔", 2), ("यह पहला है। यह दूसरा है।", 2), ("សួស្តី។ អរគុណ។", 2), ("မင်္ဂလာပါ။ ကျေးဇူးပါ။", 2), ("See example.com now. It works.", 2),
    ("He said: “Go!” Then he went.", 2), ("Wait... what? Yes.", 2), ("No full stop at all", 1)])
def test_sentences_in_many_languages(said, parts):
    got = text.split_sentences(said)
    assert len(got) == parts and "".join(got).replace(" ", "") == text.nfc(said).replace(" ", ""), got


def test_your_own_words_become_scenes():
    raw = "[old boat, river]\r\n# Life 🌊 here\r\nBoats **leave** at dawn.  They come back.\n\n---\n\n🎉\n\n[market]\nThe market opens.\n# Night\n\nIt closes."
    got = text.parse_script(raw, "en")
    assert [s["say"] for s in got] == ["Boats leave at dawn. They come back.", "The market opens.", "It closes."]
    assert [s["key"] for s in got] == ["Life here", "", "Night"] and [s["search"] for s in got] == [["old boat", "river"], ["market"], ["market"]]
    assert text.parse_script(text.write_script(got), "en") == got


@pytest.mark.parametrize("junk", ["", "   \n\n ", "🎉🎉", "[boat]", "# Title only", "... !!! ---", "\x00\x07", "[]", "#"])
def test_text_without_words_gives_no_scene(junk):
    assert text.parse_script(junk, "en") == []


@pytest.mark.parametrize("code, letter", [("en", "word "), ("th", "ป่า"), ("zh", "树"), ("bn", "কথা ")])
def test_endless_sentences_are_cut_into_speakable_parts(code, letter):
    got = text.parse_script(letter * 600, code)
    assert len(got) > 3 and all(len(s["say"]) <= 520 for s in got)
    assert "".join(s["say"] for s in got).replace(" ", "") == text.nfc(letter * 600).replace(" ", "")


def test_word_splitting_works_without_windows(monkeypatch):
    monkeypatch.setattr(text, "_splitter", lambda: None)
    for code in ("th", "zh", "ja", "km", "lo", "my"):
        line = text.nfc(get(code).hello)
        assert "".join(text.split_words(line, code)).replace(" ", "") == line.replace(" ", "")


def test_letters_of_a_word_are_never_wider_than_the_screen():
    look = captions.Look("de", "x")
    cut, shrink = look.lines(["Donaudampfschifffahrtsgesellschaftskapitänsmütze" * 2], 73, 900)
    assert cut == 0 and 0.1 < shrink < 1


def test_github_runs_every_test_file():
    from pathlib import Path
    here = Path(__file__).parent
    listed = (here.parent / ".github" / "workflows" / "tests.yml").read_text("utf-8")
    assert [p.name for p in here.glob("test_*.py") if f"tests/{p.name}" not in listed] == []
