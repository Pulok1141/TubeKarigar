"""What the voice is given to say. The screen shows “−20 °C”, “৳500” or “1971 সালে”; the voice needs words for them.

Measured on 26 December 2026: most natural voices skip some signs without a word. SIGNS holds only what the first voice of
a language skipped; an empty place means that the voice says the sign itself."""
from __future__ import annotations

import re
import unicodedata

from .languages import joiner
from .text import nfc, speak_bn

# minus | to (from 5 to 10) | and | percent | degrees Celsius | dollars | euros | kilometres. “^” goes before the number.
SIGNS = {k: (v.split("|") + [""] * 8)[:8] for k, v in {
    "af": "minus|tot|en||grade Celsius|dollar|euro|kilometer",
    "am": "|እስከ|እና||ዲግሪ ሴልሺየስ|ዶላር|ዩሮ|ኪሎ ሜትር",
    "ar": "|إلى",
    "az": "mənfi||və||dərəcə Selsi|dollar|avro",
    "bg": "минус|до|||градуса по Целзий",
    "bn": "মাইনাস|থেকে|এবং|শতাংশ|ডিগ্রি সেলসিয়াস|ডলার|ইউরো|কিলোমিটার",
    "bs": "minus|do|i|posto|stepeni Celzijusa|dolara|eura|kilometara",
    "ca": "menys||i",
    "cs": "minus|až",
    "cy": "minws|i",
    "da": "minus|til",
    "de": "minus|bis",
    "el": "μείον|έως",
    "es": "|a",
    "et": "miinus|kuni||||dollarit|eurot|kilomeetrit",
    "fa": "منفی|تا|و|||دلار|یورو",
    "fi": "miinus",
    "fil": "negatibo|hanggang",
    "fr": "|à",
    "ga": "lúide|go dtí||||||ciliméadar",
    "gl": "menos|a|e|por cento|graos Celsius|||quilómetros",
    "gu": "માઈનસ|થી|અને",
    "he": "מינוס|עד",
    "hi": "माइनस|से|और||डिग्री सेल्सियस",
    "hr": "minus|do|i||stupnjeva Celzijevih",
    "hu": "mínusz||és||Celsius-fok",
    "id": "minus|sampai|dan||derajat Celsius",
    "is": "mínus|til|og|prósent|gráður|dollarar|evrur|kílómetrar",
    "it": "|a",
    "jv": "minus|nganti",
    "ka": "მინუს||და|პროცენტი|გრადუსი|დოლარი|ევრო|კილომეტრი",
    "kk": "минус||және|пайыз|градус|доллар|еуро|километр",
    "km": "ដក|ដល់|និង|ភាគរយ|អង្សាសេ|ដុល្លារ|អឺរ៉ូ|គីឡូម៉ែត្រ",
    "kn": "ಮೈನಸ್||ಮತ್ತು||ಡಿಗ್ರಿ ಸೆಲ್ಸಿಯಸ್|||ಕಿಲೋಮೀಟರ್",
    "lo": "ລົບ|ຫາ|ແລະ||ອົງສາ|ໂດລາ|ເອີໂຣ|ກິໂລແມັດ",
    "lt": "minus|iki|||laipsnių Celsijaus",
    "lv": "mīnus|līdz|||grādi",
    "mk": "минус|до|и|проценти|степени|долари|евра|километри",
    "ml": "മൈനസ്|||||||കിലോമീറ്റർ",
    "mn": "хасах||ба|хувь|градус|доллар|евро|километр",
    "mr": "उणे|ते|आणि||अंश सेल्सिअस",
    "ms": "negatif|hingga|dan||darjah Celsius",
    "mt": "minus|sa||||||kilometri",
    "my": "အနုတ်|မှ|နှင့်|ရာခိုင်နှုန်း|ဒီဂရီ|ဒေါ်လာ|ယူရို|ကီလိုမီတာ",
    "nb": "minus",
    "ne": "माइनस|देखि|र|प्रतिशत|डिग्री सेल्सियस|डलर|युरो|किलोमिटर",
    "nl": "min|tot",
    "pl": "minus||i",
    "ps": "منفي|تر|او|سلنه|درجې|ډالر|یورو|کیلومتره",
    "pt": "|a",
    "ro": "minus|la|și||grade Celsius",
    "ru": "минус|до",
    "si": "සෘණ||සහ|||^ඩොලර්|^යුරෝ|කිලෝමීටර්",
    "sk": "mínus|až",
    "sl": "minus|do|in|odstotkov|stopinj Celzija|||kilometrov",
    "so": "|ilaa|iyo|^boqolkiiba||doolar|yuuro|kiiloomitir",
    "sq": "minus|deri|dhe|për qind|gradë Celsius|dollarë|euro|kilometra",
    "sr": "минус|до|и|посто|степени|долара|евра|километара",
    "su": "minus|nepi ka|jeung|persén|darajat Celsius|dolar|euro|kilométer",
    "sv": "minus",
    "sw": "hasi|hadi|na",
    "ta": "மைனஸ்||மற்றும்||டிகிரி செல்சியஸ்",
    "te": "మైనస్|నుండి|మరియు||డిగ్రీల సెల్సియస్",
    "th": "ลบ|ถึง|และ||องศาเซลเซียส",
    "tr": "eksi||ve|^yüzde|derece",
    "uk": "мінус|до|і||градусів Цельсія",
    "ur": "منفی|سے|اور||ڈگری سینٹی گریڈ",
    "uz": "minus||va|foiz|daraja|dollar|yevro|kilometr",
    "vi": "âm|đến|||độ C",
}.items()}

_NUM = r"\d(?:[\d.,]*\d)?"
# “$20 million” is said “20 million dollars”: the size comes before the money
SIZES = ("mil|mll|bil|mrd|mld|мил|млн|млрд|сая|тэрбум|მილ|მლნ|হাজার|লাখ|লক্ষ|কোটি|মিলি|বিলি|लाख|करोड|हजार|अर्ब|मिलि|میلی|ملی|ሚሊ|ቢሊ|ລ້ານ|លាន|သန်း|මිලි|බිලි")
KM = r"km|км|কিমি|कि\.?मी\.?"


def _value(n: str) -> float:
    parts = re.split("[.,]", n)
    return float(".".join(parts)) if len(parts) == 2 and len(parts[1]) != 3 else float("".join(parts))


def _upwards(text: str, a: int, b: int) -> bool:
    """“5–10” is from five to ten. “3–1” is a score, and “017–4456” a telephone number."""
    first, last = re.search(rf"[\d.,–—-]*$", text[:a])[0], re.match(r"[\d.,–—-]*", text[b:])[0].rstrip(".,")
    try:
        return max(len(first), len(last)) < 8 and not re.match("[0০].", first) and _value(first) < _value(last)
    except ValueError:  # more than two numbers in a row, like a date
        return False


def own_list(text: str) -> list[tuple[str, str]]:
    """The user's own list, one on each line: “Worcester = Wooster”. The longest names come first."""
    out = {}
    for line in str(text or "").splitlines()[:300]:
        written, eq, sound = line.partition("=")
        written, sound = " ".join(nfc(written).split())[:60], " ".join(nfc(sound).split())[:120]
        if eq and written and any(c.isalnum() for c in sound):
            out[written] = sound
    return sorted(out.items(), key=lambda p: (-len(p[0]), p[0]))


def _letter(c: str) -> bool:
    return c != "" and unicodedata.category(c)[0] in "LMN"


def _edits(text: str, language: str, own) -> list[tuple[int, int, str]]:
    """What has to change: (from, to, the words in that place). The first rule that wants a place gets it."""
    found: list[tuple[int, int, str]] = []

    def add(pattern: str, words, allowed=lambda m: True, flags=0) -> None:
        for m in re.finditer(pattern, text, flags):
            a, b = m.span()
            if allowed(m) and not any(a < y and x < b for x, y, _ in found):
                found.append((a, b, words(m) if callable(words) else words))

    spaced = joiner(language) == " "
    for written, sound in own:  # “NASA’s” and “NASA-র” keep their ending
        add(re.escape(written), lambda m, sound=sound: sound, flags=re.I,
            allowed=lambda m: not spaced or not (_letter(text[m.start() - 1:m.start()]) or _letter(text[m.end():m.end() + 1])))
    minus, to, and_, percent, degree, dollar, euro, km = SIGNS.get(language) or [""] * 8
    for sign, name in (("$", dollar), ("€", euro), ("৳", "টাকা" if language == "bn" else "")):
        if name:
            s = re.escape(sign)
            put = lambda m, name=name: f"{name[1:]} {m[1] or m[2]}" if name[0] == "^" else f"{m[1] or m[2]} {name}"
            add(rf"{s}\s?({_NUM}(?:\s(?:{SIZES})[^\s.,;:!?।)”\"]*)?)|({_NUM})\s?{s}", put, flags=re.I)
    if percent[:1] == "^":
        add(rf"({_NUM})\s?[%٪]", lambda m: f"{percent[1:]} {m[1]}")
    elif percent:
        add(r"(?<=\d)\s?[%٪]", f" {percent}")
    if to:
        add(r"(?<=\d)\s?[–—-]\s?(?=\d)", f" {to} ", lambda m: _upwards(text, *m.span()))
    if minus:
        add(r"(?:(?<=[\s(“\"])|^)[−–-](?=[$€৳]?\d)" if spaced else r"(?<![\dA-Za-z])[−–-](?=\d)", f"{minus} ", lambda m: not re.search(r"\d\s*$", text[:m.start()]))
    if degree:
        add(r"(?<=\d)\s?(?:°\s?C|℃)(?!\w)", f" {degree}")
    if and_:
        add(r"(?<![A-Za-z])&|&(?![A-Za-z])", f" {and_} ")
    if km:
        add(rf"(?<=\d)\s?(?:{KM})(?![\w/²³])", f" {km}")
    return sorted(found)


def aloud(words: list[str], language: str, own=()) -> list[tuple[int, str]]:
    """How the written words are said: (how many written words, what is spoken for them)."""
    gap, text, spans = joiner(language), "", []
    for w in words:
        spans.append((len(text), len(text) + len(w)))
        text += w + gap
    text = text[:len(text) - len(gap)] if gap else text
    edits, out, i = _edits(text, language, own), [], 0
    while i < len(words):
        j, (start, end) = i, spans[i]
        while any(a < end and b > end + len(gap) for a, b, _ in edits if j + 1 < len(words)):  # this change reaches into the next word
            j += 1
            end = spans[j][1]
        said, at = "", start
        for a, b, new in edits:
            if a < end and b > start:
                said += text[at:max(a, at)] + new
                at = b
        said += text[at:end]
        tail = said[len(said.rstrip()):]
        said = " ".join(said.split())
        if language == "bn":
            parts = said.split()
            follow = [*parts[1:], words[j + 1] if j + 1 < len(words) else ""]
            said = " ".join(speak_bn(w, nxt, spell=False) for w, nxt in zip(parts, follow))
        out.append((j - i + 1, (said or text[start:end].strip()) + (tail if not gap else "")))
        i = j + 1
    return out


def share(groups: list[tuple[int, str]], times: list[tuple[float, float]], words: list[str]) -> list[tuple[float, float]]:
    """Give the time of each spoken group back to the written words in it."""
    out, i = [], 0
    for (n, _), (s, e) in zip(groups, times):
        size = [max(1, len(w)) for w in words[i:i + n]]
        for k in range(n):
            out.append((round(s + (e - s) * sum(size[:k]) / sum(size), 3), round(s + (e - s) * sum(size[:k + 1]) / sum(size), 3)))
        i += n
    return out

