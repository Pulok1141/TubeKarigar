"""Every language in one place. The voices are the service's own list, saved in voices.json (see tools/voices.py).
To add a language: add one line here. Nothing else needs to change."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Language:
    name: str
    native: str
    hello: str              # “Hello, this is my voice”: spoken when a voice is tried out
    font: str = "segoe"     # see fonts.py; another font is used when a text needs it
    first: tuple = ()       # voices to offer first
    spaces: bool = True     # False: words are written without spaces between them
    right_to_left: bool = False


L = Language
LANGUAGES: dict[str, Language] = {
    "af": L("Afrikaans", "Afrikaans", "Hallo, dit is my stem."),
    "sq": L("Albanian", "Shqip", "Përshëndetje, ky është zëri im."),
    "am": L("Amharic", "አማርኛ", "ሰላም፣ ይህ የእኔ ድምፅ ነው።", "ebrima"),
    "ar": L("Arabic", "العربية", "مرحبًا، هذا هو صوتي.", first=("ar-EG-SalmaNeural", "ar-EG-ShakirNeural"), right_to_left=True),
    "az": L("Azerbaijani", "Azərbaycanca", "Salam, bu mənim səsimdir."),
    "bn": L("Bangla", "বাংলা", "হ্যালো, এটা আমার কণ্ঠ।", "siliguri", ("bn-BD-NabanitaNeural", "bn-BD-PradeepNeural")),
    "bs": L("Bosnian", "Bosanski", "Zdravo, ovo je moj glas."),
    "bg": L("Bulgarian", "Български", "Здравейте, това е моят глас."),
    "my": L("Burmese", "မြန်မာ", "မင်္ဂလာပါ၊ ဒါက ကျွန်တော့်အသံပါ။", "myanmar", spaces=False),
    "ca": L("Catalan", "Català", "Hola, aquesta és la meva veu."),
    "zh": L("Chinese", "中文", "你好，这是我的声音。", "yahei", ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"), spaces=False),
    "hr": L("Croatian", "Hrvatski", "Bok, ovo je moj glas."),
    "cs": L("Czech", "Čeština", "Dobrý den, tohle je můj hlas."),
    "da": L("Danish", "Dansk", "Hej, dette er min stemme.", first=("da-DK-JeppeNeural",)),
    "nl": L("Dutch", "Nederlands", "Hallo, dit is mijn stem.", first=("nl-NL-FennaNeural", "nl-NL-MaartenNeural")),
    "en": L("English", "English", "Hello, this is my voice.", "siliguri", ("en-US-AvaMultilingual", "en-US-AndrewMultilingual", "en-US-EmmaMultilingual", "en-US-BrianMultilingual", "en-US-")),
    "et": L("Estonian", "Eesti", "Tere, see on minu hääl."),
    "fil": L("Filipino", "Filipino", "Kumusta, ito ang boses ko."),
    "fi": L("Finnish", "Suomi", "Hei, tämä on minun ääneni."),
    "fr": L("French", "Français", "Bonjour, voici ma voix.", first=("fr-FR-",)),
    "gl": L("Galician", "Galego", "Ola, esta é a miña voz."),
    "ka": L("Georgian", "ქართული", "გამარჯობა, ეს ჩემი ხმაა."),
    "de": L("German", "Deutsch", "Hallo, das ist meine Stimme.", first=("de-DE-",)),
    "el": L("Greek", "Ελληνικά", "Γεια σας, αυτή είναι η φωνή μου.", first=("el-GR-NestorasNeural",)),
    "gu": L("Gujarati", "ગુજરાતી", "નમસ્તે, આ મારો અવાજ છે.", "nirmala"),
    "he": L("Hebrew", "עברית", "שלום, זה הקול שלי.", right_to_left=True),
    "hi": L("Hindi", "हिन्दी", "नमस्ते, यह मेरी आवाज़ है।", "nirmala", ("hi-IN-SwaraNeural",)),
    "hu": L("Hungarian", "Magyar", "Üdvözlöm, ez az én hangom."),
    "is": L("Icelandic", "Íslenska", "Halló, þetta er röddin mín."),
    "id": L("Indonesian", "Bahasa Indonesia", "Halo, ini suara saya."),
    "iu": L("Inuktitut", "ᐃᓄᒃᑎᑐᑦ", "ᐊᐃ", "gadugi"),
    "ga": L("Irish", "Gaeilge", "Dia duit, seo é mo ghlór."),
    "it": L("Italian", "Italiano", "Ciao, questa è la mia voce."),
    "ja": L("Japanese", "日本語", "こんにちは、これが私の声です。", "yugothic", spaces=False),
    "jv": L("Javanese", "Basa Jawa", "Halo, iki swaraku."),
    "kn": L("Kannada", "ಕನ್ನಡ", "ನಮಸ್ಕಾರ, ಇದು ನನ್ನ ಧ್ವನಿ.", "nirmala"),
    "kk": L("Kazakh", "Қазақша", "Сәлеметсіз бе, бұл менің дауысым."),
    "km": L("Khmer", "ខ្មែរ", "សួស្តី នេះជាសំឡេងរបស់ខ្ញុំ។", "leelawadee", spaces=False),
    "ko": L("Korean", "한국어", "안녕하세요, 이것이 제 목소리입니다.", "malgun"),
    "lo": L("Lao", "ລາວ", "ສະບາຍດີ ນີ້ແມ່ນສຽງຂອງຂ້ອຍ", "leelawadee", spaces=False),
    "lv": L("Latvian", "Latviešu", "Sveiki, šī ir mana balss."),
    "lt": L("Lithuanian", "Lietuvių", "Sveiki, tai mano balsas."),
    "mk": L("Macedonian", "Македонски", "Здраво, ова е мојот глас."),
    "ms": L("Malay", "Bahasa Melayu", "Helo, ini suara saya."),
    "ml": L("Malayalam", "മലയാളം", "നമസ്കാരം, ഇത് എന്റെ ശബ്ദമാണ്.", "nirmala"),
    "mt": L("Maltese", "Malti", "Bonġu, din hija l-vuċi tiegħi."),
    "mr": L("Marathi", "मराठी", "नमस्कार, हा माझा आवाज आहे.", "nirmala"),
    "mn": L("Mongolian", "Монгол", "Сайн байна уу, энэ бол миний хоолой."),
    "ne": L("Nepali", "नेपाली", "नमस्ते, यो मेरो आवाज हो।", "nirmala"),
    "nb": L("Norwegian", "Norsk", "Hei, dette er stemmen min."),
    "ps": L("Pashto", "پښتو", "سلام، دا زما غږ دی.", right_to_left=True),
    "fa": L("Persian", "فارسی", "سلام، این صدای من است.", right_to_left=True),
    "pl": L("Polish", "Polski", "Cześć, to jest mój głos."),
    "pt": L("Portuguese", "Português", "Olá, esta é a minha voz.", first=("pt-BR-",)),
    "ro": L("Romanian", "Română", "Bună, aceasta este vocea mea."),
    "ru": L("Russian", "Русский", "Здравствуйте, это мой голос.", first=("ru-RU-SvetlanaNeural",)),
    "sr": L("Serbian", "Српски", "Здраво, ово је мој глас."),
    "si": L("Sinhala", "සිංහල", "ආයුබෝවන්, මේ මගේ හඬයි.", "nirmala"),
    "sk": L("Slovak", "Slovenčina", "Dobrý deň, toto je môj hlas."),
    "sl": L("Slovenian", "Slovenščina", "Pozdravljeni, to je moj glas."),
    "so": L("Somali", "Soomaali", "Salaan, kani waa codkayga."),
    "es": L("Spanish", "Español", "Hola, esta es mi voz.", first=("es-MX-DaliaNeural", "es-MX-JorgeNeural", "es-ES-")),
    "su": L("Sundanese", "Basa Sunda", "Halo, ieu sora abdi."),
    "sw": L("Swahili", "Kiswahili", "Habari, hii ni sauti yangu."),
    "sv": L("Swedish", "Svenska", "Hej, det här är min röst."),
    "ta": L("Tamil", "தமிழ்", "வணக்கம், இது என் குரல்.", "nirmala", ("ta-IN-",)),
    "te": L("Telugu", "తెలుగు", "నమస్కారం, ఇది నా గొంతు.", "nirmala"),
    "th": L("Thai", "ไทย", "สวัสดี นี่คือเสียงของฉัน", "leelawadee", spaces=False),
    "tr": L("Turkish", "Türkçe", "Merhaba, bu benim sesim."),
    "uk": L("Ukrainian", "Українська", "Вітаю, це мій голос."),
    "ur": L("Urdu", "اردو", "ہیلو، یہ میری آواز ہے۔", first=("ur-PK-",), right_to_left=True),
    "uz": L("Uzbek", "Oʻzbekcha", "Salom, bu mening ovozim."),
    "vi": L("Vietnamese", "Tiếng Việt", "Xin chào, đây là giọng nói của tôi."),
    "cy": L("Welsh", "Cymraeg", "Helo, dyma fy llais i."),
    "zu": L("Zulu", "isiZulu", "Sawubona, leli yizwi lami."),
}


def _voices() -> dict[str, dict]:
    """Every natural voice, the best known ones of each language first."""
    rows = json.loads(Path(__file__).with_name("voices.json").read_text("utf-8"))
    out = {}
    for code, language in LANGUAGES.items():
        mine = [r for r in rows if r["id"].split("-")[0] == code]
        mine.sort(key=lambda r: next((i for i, p in enumerate(language.first) if r["id"].startswith(p)), 99))
        for r in mine:
            out[r["id"]] = {"name": r["name"].replace("Expressive", " (expressive)") + (" (newest)" if "Multilingual" in r["id"] else ""), "language": code, "engine": "edge", "label": f"{r['gender']}, {r['place']}"}
    return out


VOICES = _voices()


def get(code: str) -> Language:
    return LANGUAGES.get(code) or LANGUAGES["en"]


def joiner(code: str) -> str:
    return " " if get(code).spaces else ""

# Other names that people type when they search for a language.
ALSO = {"bn": "Bengali", "my": "Myanmar", "zh": "Mandarin Cantonese Putonghua", "fil": "Tagalog Pilipino", "es": "Castilian Espanol", "nb": "Bokmal Norsk", "fa": "Farsi Dari", "si": "Sinhalese", "ps": "Pashtu Pushto",
        "ga": "Gaelic", "he": "Ivrit", "km": "Cambodian", "el": "Hellenic", "ca": "Valencian", "sw": "Kiswahili", "zu": "isiZulu", "nl": "Flemish", "ms": "Bahasa", "id": "Bahasa", "iu": "Inuit", "de": "Deutsch"}
EDITION = {"nb": "no", "fil": "tl"}  # Wikipedia uses another short name for these


# ---------------------------------------------------------------- which language is this text in, judged by its letters (the page uses static/guess.js)

_LETTERS = {"BENGALI": ("bn",), "DEVANAGARI": ("hi", "mr", "ne"), "ARABIC": ("ar", "ur", "ps", "fa"), "CYRILLIC": ("ru", "uk", "kk", "mk", "sr", "mn", "bg"), "GREEK": ("el",), "HEBREW": ("he",), "THAI": ("th",), "LAO": ("lo",),
            "KHMER": ("km",), "MYANMAR": ("my",), "GEORGIAN": ("ka",), "TAMIL": ("ta",), "TELUGU": ("te",), "KANNADA": ("kn",), "MALAYALAM": ("ml",), "GUJARATI": ("gu",), "SINHALA": ("si",), "ETHIOPIC": ("am",),
            "HANGUL": ("ko",), "HIRAGANA": ("ja",), "KATAKANA": ("ja",), "CJK": ("zh", "ja"), "CANADIAN": ("iu",)}
_CLUES = [("mr", r"ळ|आहे"), ("ne", r"छ[।\s]|हुन्छ|गर्न|(^|\s)यो\s"), ("ur", r"[ٹڈڑےں]"), ("ps", r"[ټډړږښځڅګېۍ]"), ("fa", r"[پچژگکی]"), ("kk", r"[әғқңұһ]"), ("uk", r"[іїєґ]"), ("mk", r"[ѓќѕ]|(?s:(?=.*[јљњџ])(?=.*\sе\s))"), ("sr", r"[ђћџљњј]"),
          ("mn", r"[өү]|(^|\s)(байна|энэ|бол|нь)(\s|[.,])"), ("ru", r"[ыэё]"), ("bg", r"ъ|\s(е|са|това|се)\s"), ("ja", r"[ぁ-ヿ]")]


def language_of(text: str, now: str) -> str:
    """`now` is kept whenever it can be written with these letters."""
    counted: dict[str, int] = {}
    for c in text[:1500]:
        if c.isalpha():
            script = unicodedata.name(c, "?").split()[0]
            counted[script] = counted.get(script, 0) + 1
    foreign = {s: n for s, n in counted.items() if s in _LETTERS}
    if sum(foreign.values()) > max(1, sum(counted.values()) * 0.25):  # names like iPhone turn up in every language
        fits = _LETTERS["HIRAGANA" if foreign.get("HIRAGANA", 0) + foreign.get("KATAKANA", 0) > sum(foreign.values()) * 0.1 else max(foreign, key=foreign.get)]
        return now if now in fits else next((l for l, clue in _CLUES if l in fits and re.search(clue, text, re.I)), fits[0])
    return "en" if now != "sr" and any(now in f for f in _LETTERS.values()) and counted else now
