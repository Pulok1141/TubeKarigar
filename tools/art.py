"""Build the drawings, the scenery and the word lists of the cartoon films. Run it only when they change:

    uv pip install --target build/dev resvg-py pillow
    python tools/art.py build/dev build/art-cache

Drawings: Microsoft Fluent Emoji (MIT). Words: Unicode CLDR annotations (Unicode License V3). Scenery: drawn below."""
from __future__ import annotations

import collections
import io
import json
import math
import random
import re
import sys
import tarfile
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, sys.argv[1])
ROOT, CACHE = Path(__file__).resolve().parent.parent, Path(sys.argv[2])
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402
import resvg_py  # noqa: E402
from PIL import Image  # noqa: E402

from tubekarigar import cartoon  # noqa: E402
from tubekarigar.languages import LANGUAGES  # noqa: E402

OUT = ROOT / "tubekarigar" / "static" / "art"
REPO = "microsoft/fluentui-emoji"
COMMIT = "1ffb34c752ecf5d402f04cfb4b392c77f57c54bc"
WORDS = "https://registry.npmjs.org/cldr-annotations-full/-/cldr-annotations-full-49.1.0.tgz"

# ---------------------------------------------------------------- which drawings

LEAVE_OUT = set("""♣️ ♦️ ♥️ ♠️ 🃏 🀄 🎴 🪬 🧿 🎗️ 🎦 🎰 🔫 🚬 🖕 💩 🔪 ⚰️ ⚱️ 🩲 👙 🩸 🫦 🪠 🚽 🧻 🫃 🏩 💒 🪦 🗾 🧌 🏴 📛 🈁 🩱 🥃 🍾 🍶
🌚 🌛 🌜 🌝 🌑 🌒 🌓 🌔 🌖 🌗 🌘 ⏲️ 🏣 🏤 🚏 🚉 🛗 📃 📄 📑 🔖 📇 🗃️ 🗄️ 📋 📙 📘 📗 📒 📓 📔 📕 📪 📫 📭 📬 📤 📥 📨 📩 📧 🔕 🔇 🔈 🔉 🖲️ 🗜️ 💽 📀 📟 📠 🗒️ 🔏 🔐 🔓 👝 👚 👡 🩳 🥻 🩴 💴 💶 💷 📖 🚐 🚍 🚘 🚔 🚖 🚝 🚟 🚃 🚈 🛤️ 🚞""".split())
FACES = set("😀 😃 😄 😂 🤣 😊 😍 🥰 😘 😋 😎 🤩 🥳 🤔 😐 😴 😢 😭 😡 😠 😱 😨 😰 😮 😲 🤯 🥶 🥵 🤒 🤕 🤢 🤧 😷 🤠 🤓 🧐 😇 🤗 🤫 🥺 😅 😆 😉 😌 😔 😞 😟 🥱 👻 👽 🤖 💀 🤡 👹 😈 ❤️ 💔 💕 💯 💥 💢 💦 💨 💫 💬 💭 💤 💣 💋 🕳️ 💘 🙈".split())
PEOPLE = set("""👶 🧒 👦 👧 🧑 👨 👩 🧓 👴 👵 👮 🕵️ 💂 🥷 👷 🤴 👸 👳 🧕 🤵 👰 🤰 👼 🎅 🦸 🦹 🧙 🧚 🧛 🧜 🧝 🧞 🧟 🚶 🧍 🧎 🏃 💃 🕺 🧖 🧗 🤺 🏇 ⛷️ 🏂 🏌️ 🏄 🚣 🏊 ⛹️ 🏋️ 🚴 🚵 🤸 🤹 🧘 🛌 🛀 👥 🫂 👣
🧑‍⚕️ 🧑‍🎓 🧑‍🏫 🧑‍⚖️ 🧑‍🌾 🧑‍🍳 🧑‍🔧 🧑‍🏭 🧑‍💼 🧑‍🔬 🧑‍💻 🧑‍🎤 🧑‍🎨 🧑‍✈️ 🧑‍🚀 🧑‍🚒 👩‍🍼 🧑‍🦽 🧑‍🦯 🙋 🤷 🙅 🙆 🙇 🤦
👋 👍 👎 👏 🙌 🤝 🙏 💪 ✍️ ✌️ 👌 ✊ 👊 🤞 👉 👀 👁️ 👂 👃 👅 👄 🦷 🦴 🧠 🫀 🫁 🦵 🦶 🤳""".split())
SIGNS = set("❓ ❗ ✅ ❌ ⚠️ ♻️ ♾️ ☮️ ☯️ ♿ 🛜 ➕ ➖ ⛔ 🚫 💲 🆕 🆘 📶 ⚛️".split())
CLOCKS = set("🕐🕑🕒🕓🕔🕕🕖🕗🕘🕙🕚🕛🕜🕝🕞🕟🕠🕡🕢🕣🕤🕥🕦🕧")

# Everyday words that the lists give to many drawings or to none. English also serves the picture words of every script.
SAY = {
    "en": """money 💰 rich 💰 dollar 💵 coin 🪙 bank 🏦 price 🏷️ sell 🛒 buy 🛍️ market 🛒 shop 🏪 store 🏪 business 💼 office 🏢 job 💼 company 🏢 idea 💡 invention 💡 time ⏳ clock ⏰ hour ⏳ minute ⏱️ morning 🌅 dawn 🌅 sunrise 🌅 evening 🌇 sunset 🌇
night 🌙 midnight 🌙 day ☀️ sun ☀️ sunlight ☀️ moon 🌕 star ⭐ sky ☁️ cloud ☁️ rain 🌧️ rainy 🌧️ storm ⛈️ thunder ⛈️ lightning ⚡ snow ❄️ ice 🧊 winter ❄️ summer 🏖️ spring 🌸 autumn 🍂 wind 🌬️ hot 🔥 heat 🔥 fire 🔥 water 💧 drop 💧 drops 💧 river 🏞️ lake 🏞️ sea 🌊 ocean 🌊 wave 🌊 beach 🏖️ island 🏝️
earth 🌍 world 🌍 planet 🪐 globe 🌍 country 🗺️ map 🗺️ travel 🧳 trip 🧳 journey 🧭 road 🛣️ street 🏙️ city 🏙️ town 🏘️ village 🏘️ house 🏠 home 🏡 building 🏢 bridge 🌉 school 🏫 student 🧑‍🎓 teacher 🧑‍🏫 learn 📚 study 📚 lesson 📚 book 📚 read 📚 story 📚 write ✍️ letter ✉️ news 📰 history 📜 king 👑 queen 👸 crown 👑 castle 🏰
science 🔬 scientist 🧑‍🔬 brain 🧠 mind 🧠 memory 🧠 think 🤔 thought 💭 question ❓ why ❓ answer 💬 talk 💬 speak 💬 say 💬 voice 🎤 sing 🎤 song 🎵 music 🎵 dance 💃 film 🎬 movie 🎬 picture 🖼️ photo 📷 camera 📷 phone 📱 mobile 📱 computer 💻 internet 🛜 machine ⚙️ engine ⚙️ robot 🤖 battery 🔋 electricity ⚡ energy ⚡ power ⚡ light 💡 lamp 💡
love ❤️ heart ❤️ happy 😄 joy 😄 smile 😊 laugh 😂 funny 😂 sad 😢 cry 😭 tears 😢 angry 😡 fear 😱 afraid 😱 scary 😱 surprise 😲 tired 😴 sleep 😴 dream 💤 friend 🤝 friends 🤝 people 👥 crowd 👥 family 👥 man 👨 woman 👩 boy 👦 girl 👧 child 🧒 children 🧒 kid 🧒 kids 🧒 baby 👶 mother 👩‍🍼 father 👨 grandmother 👵 grandfather 👴 old 🧓
doctor 🧑‍⚕️ medicine 💊 hospital 🏥 health 🩺 sick 🤒 pain 🤕 body 🧍 eye 👁️ ear 👂 hand 👋 strong 💪 run 🏃 walk 🚶 swim 🏊 work 👷 worker 👷 farmer 🧑‍🌾 farm 🚜 field 🌾 rice 🍚 bread 🍞 food 🍽️ eat 🍽️ cook 🧑‍🍳 kitchen 🍳 fruit 🍎 vegetable 🥕 meat 🍖 egg 🥚 milk 🥛 coffee ☕ tea 🍵 drink 🥤 sugar 🍬 salt 🧂
tree 🌳 forest 🌲 wood 🪵 flower 🌸 garden 🌻 plant 🌱 seed 🌱 grow 🌱 grass 🌿 leaf 🍃 leaves 🍃 animal 🐾 dog 🐕 cat 🐈 kitten 🐱 puppy 🐶 bird 🐦 birds 🐦 fish 🐟 bee 🐝 bees 🐝 butterfly 🦋 horse 🐎 cow 🐄 sheep 🐑 lion 🦁 tiger 🐅 bear 🐻 wolf 🐺 fox 🦊 snake 🐍 mouse 🐁 monkey 🐒 whale 🐋
car 🚗 bus 🚌 truck 🚚 train 🚆 tram 🚋 bicycle 🚲 bike 🚲 boat ⛵ boats ⛵ ship 🚢 ferry ⛴️ plane ✈️ airplane ✈️ rocket 🚀 space 🌌 mountain ⛰️ mountains ⛰️ hill ⛰️ hills ⛰️ volcano 🌋 desert 🏜️ stone 🪨 rock 🪨 gold 🥇 diamond 💎 treasure 💎 gift 🎁 party 🎉 birthday 🎂 win 🏆 winner 🏆 success 🏆 champion 🏆 goal 🎯 target 🎯 game 🎮 play 🎮 football ⚽ ball ⚽
danger ⚠️ warning ⚠️ stop 🛑 key 🔑 secret 🤫 lock 🔒 door 🚪 window 🪟 bench 🪑 chair 🪑 table 🍽️ bed 🛏️ umbrella ☂️ hat 🎩 shoe 👟 clothes 👕 trash 🗑️ garbage 🗑️ recycle ♻️ nature 🌳 magic 🪄 ghost 👻 monster 👹 war 🛡️ soldier 🪖 peace 🕊️ law ⚖️ justice ⚖️ vote 🗳️ religion 🙏 pray 🙏 god 🙏 bird's 🐦 dinosaur 🦕 alien 👽 astronaut 🧑‍🚀 telescope 🔭
growth 📈 increase 📈 decrease 📉 chart 📊 data 📊 number 🧮 mathematics 🧮 percent 📊 build 🏗️ factory 🏭 smoke 🏭 pollution 🏭 plastic 🗑️ virus 🦠 bacteria 🦠 dna 🧬 atom ⚛️ chemistry 🧪 experiment 🧪 email ✉️ video 🎬 youtube 🎬 television 📺 radio 📻 speed 🏎️ fast 🏎️ slow 🐢 lazy 🦥 black_hole 🌌 blood ❤️ glass 🥛 fishing 🎣 fisherman 🎣 fishermen 🎣 hole 🕳️ universe 🌌 rice_field 🌾 rice_fields 🌾 paddy 🌾 galaxy 🌌 honey 🍯 shopping 🛍️ win 🏆 build 🏗️ grow 🌱 write ✍️ read 📚 fall 🍂 bear 🐻 duck 🦆 hands 👋""",
    "bn": """টাকা 💰 অর্থ 💰 ব্যাংক 🏦 বাজার 🛒 দোকান 🏪 ব্যবসা 💼 কাজ 👷 চাকরি 💼 বুদ্ধি 💡 সময় ⏳ ঘণ্টা ⏳ সকাল 🌅 ভোর 🌅 সন্ধ্যা 🌇 রাত 🌙 দিন ☀️ সূর্য ☀️ রোদ ☀️ চাঁদ 🌕 তারা ⭐ আকাশ ☁️ মেঘ ☁️ বৃষ্টি 🌧️ ঝড় ⛈️ বিদ্যুৎ ⚡ বরফ 🧊 শীত ❄️ গরম 🔥 আগুন 🔥 পানি 💧 জল 💧 নদী 🏞️ সাগর 🌊 সমুদ্র 🌊 ঢেউ 🌊 দ্বীপ 🏝️ পৃথিবী 🌍 বিশ্ব 🌍 দেশ 🗺️
পথ 🛣️ রাস্তা 🛣️ শহর 🏙️ গ্রাম 🏘️ বাড়ি 🏠 ঘর 🏠 স্কুল 🏫 ছাত্র 🧑‍🎓 শিক্ষক 🧑‍🏫 বই 📚 পড়া 📚 গল্প 📚 লেখা ✍️ চিঠি ✉️ খবর 📰 ইতিহাস 📜 রাজা 👑 রানি 👸 বিজ্ঞান 🔬 মস্তিষ্ক 🧠 মন 💭 প্রশ্ন ❓ কেন ❓ কথা 💬 গান 🎵 নাচ 💃 ছবি 🖼️ ফোন 📱 কম্পিউটার 💻 ভালোবাসা ❤️ হৃদয় ❤️ খুশি 😄 হাসি 😊 কান্না 😢 রাগ 😡 ভয় 😱 ঘুম 😴 স্বপ্ন 💤 বন্ধু 🤝 মানুষ 👥 পরিবার 👥 মা 👩‍🍼 বাবা 👨 শিশু 🧒 বাচ্চা 🧒 জাল 🎣 জেলে 🎣 ছেলে 👦 মেয়ে 👧 দাদি 👵 দাদা 👴
ডাক্তার 🧑‍⚕️ ওষুধ 💊 হাসপাতাল 🏥 চোখ 👁️ হাত 👋 কৃষক 🧑‍🌾 মাঠ 🌾 ধান 🌾 ভাত 🍚 রুটি 🍞 খাবার 🍽️ রান্না 🧑‍🍳 ফল 🍎 মাছ 🐟 ডিম 🥚 দুধ 🥛 চা 🍵 কফি ☕ গাছ 🌳 বন 🌲 জঙ্গল 🌲 ফুল 🌸 পাতা 🍃 পাখি 🐦 কুকুর 🐕 বিড়াল 🐈 গরু 🐄 বাঘ 🐅 হাতি 🐘 সাপ 🐍 মৌমাছি 🐝 প্রজাপতি 🦋 গাড়ি 🚗 বাস 🚌 ট্রেন 🚆 সাইকেল 🚲 নৌকা ⛵ জাহাজ 🚢 বিমান ✈️ রকেট 🚀 মহাকাশ 🌌 পাহাড় ⛰️ পর্বত ⛰️ মরুভূমি 🏜️ পাথর 🪨 সোনা 🥇 উপহার 🎁 উৎসব 🎉 জয় 🏆 খেলা ⚽ ফুটবল ⚽ দরজা 🚪 চাবি 🔑 ছাতা ☂️ সেতু 🌉 যুদ্ধ 🛡️ শান্তি 🕊️""",
}
# Words that name a drawing by accident
NOT = {"en": set("""a an the and or but if of in on at to for from by with as is are was were be been am do does did has have had will would can could may might must shall should not no yes it its this that these those there here he she they we you i me my your his her their our who
what when where how which while then than so too very more most much many few less least all some any each every both other another one two three four five six seven eight nine ten first second third last next new good great best better bad right left up down out off over under back front open close closed
nothing bright lost save saved plan rise raise hundred thousand million glass times year years years' week month today tomorrow yesterday course sort such same own else ever yet able try tried help helped tell told ask asked wait feel felt leave left live lived life move moved bring brought
change changed follow happen happened become became show shown hear heard believe carry carries send sent pay paid meet met lose win cut hit push pull break broke build built grow grew add read write free simple special different important possible real sure whole early late near far deep wide thick thin fine kind main
come came go goes went make made take took get got give put set let see saw seen look find found know keep turn turned begin began start end ends ended call called use used need want like just only also even still again always never often sometimes together alone big small little long short high low
point hold place thing things part side way kind lot face faces person mark button symbol sign sports activity object tool vehicle weather traditional japanese hand hands finger gesture body direction animal animals nature food drink black white red blue green yellow brown orange purple pink gray grey dark
half full empty heavy hard easy soft wild free true false real fun cool nice wow ok okay hello hi bye please thank thanks sorry fall falls falling rise rising lift stand sit cross check note board match date fan bar can bow tie bat saw bear seal crane fly duck mean pound ring band beat rest rock
clear close ground plain sort type mind minds matter matters age ages number numbers name names line lines word words box case""".split()),
       "bn": set("তার তারা এক একটি এই সেই কি কী না হয় করে করা বড় ছোট নতুন পুরনো ভালো খারাপ প্রথম সব আর ও থেকে মুখ ব্যক্তি চিহ্ন বোতাম".split()),
       "es": set("no sí uno una un el la los las de del en y o cara persona botón símbolo mano más muy todo".split()), "fr": set("non oui un une le la les de des en et ou visage personne bouton symbole main plus tout sur".split()),
       "de": set("nein ja ein eine der die das und oder gesicht person symbol hand mehr alles gut neu".split()), "pt": set("não sim um uma o a os as de do da em e ou rosto pessoa símbolo mão mais tudo".split()),
       "it": set("no sì un una il la le di del in e o faccina persona simbolo mano più tutto".split()), "hi": set("नहीं हाँ एक यह वह का की के में और या चेहरा व्यक्ति चिह्न बटन हाथ बड़ा छोटा नया".split()),
       "ar": set("لا نعم واحد هذا هذه من في على و أو وجه شخص رمز زر يد كبير صغير جديد".split()), "id": set("tidak ya satu ini itu di dan atau wajah orang simbol tangan besar kecil baru".split()),
       "ru": set("нет да один это в на и или лицо человек символ кнопка рука большой новый".split()), "ja": set("顔 人 記号 ボタン 手 大きい 新しい".split()), "zh": set("脸 人 符号 按钮 手 大 小 新 不 是".split())}


def clean(t: str) -> str:
    return cartoon.plain(t)


def long_enough(word: str) -> bool:
    """One letter says nothing, but 猫 is a whole cat."""
    return len(word) >= 2 or "\u3400" <= word <= "\u9fff"


def groups(notes: dict) -> dict[str, set[str]]:
    """Every word of a list with all its drawings."""
    out: dict[str, set[str]] = collections.defaultdict(set)
    for glyph, n in notes.items():
        for k in [*(n.get("default") or []), *(n.get("tts") or [])]:
            out[clean(k)].add(glyph.replace("\ufe0f", ""))
    return out


def translated(notes: dict, english: dict) -> dict[str, str]:
    """“mar” sits on the same drawings as “sea”, so it means sea and gets the drawing chosen for it above."""
    said = SAY["en"].split()
    wanted = {clean(w): g for w, g in zip(said[::2], said[1::2])}
    theirs = groups(english)
    where = collections.defaultdict(set)
    for w in wanted:
        for g in theirs.get(w, ()):
            where[g].add(w)
    out = {}
    for w, mine in groups(notes).items():
        best, how = "", 0.0
        for e in {e for g in mine for e in where.get(g, ())}:
            same = len(mine & theirs[e])
            fit = same / len(mine | theirs[e])
            if same >= 2 and fit > how or same == 1 and mine == theirs[e] and how < 0.3:
                best, how = e, fit if same > 1 else 0.3
        if how >= 0.22:
            out[w] = wanted[best]
    return out


def choose_words(lang: str, notes: dict, chosen: dict[str, str], english: dict) -> dict[str, str]:
    """For every word the drawings that show it, the best first."""
    found: dict[str, dict[str, float]] = collections.defaultdict(dict)
    names: set[str] = set()

    def add(word: str, glyph: str, score: float) -> None:
        if long_enough(word) and word not in NOT.get(lang, ()):
            found[word][glyph] = max(score, found[word].get(glyph, 0))

    for glyph in chosen:
        n = notes.get(glyph) or notes.get(glyph.replace("\ufe0f", ""))
        if not n:
            continue
        tts = clean((n.get("tts") or [""])[0])
        add(tts, glyph, 10)
        names.add(tts)
        parts = tts.split()
        for k in n.get("default") or []:
            k = clean(k)
            add(k, glyph, 6 if k in parts else 3)
    out: dict[str, list[str]] = {}
    for w, by in found.items():
        best = sorted(by.items(), key=lambda e: -e[1])
        top = best[0][1]
        same = [g for g, s in best if s == top]
        if top == 3 and len(by) > 3 or top == 6 and len(by) > 9:  # “vehicle” or “food” says too little
            continue
        out[w] = same[:3]
    if lang != "en":
        out.update({w: [g] for w, g in translated(notes, english).items() if long_enough(w) and w not in NOT.get(lang, ())})
    said = SAY.get(lang, "").split()
    for w, g in zip(said[::2], said[1::2]):
        out[clean(w.replace("_", " "))] = [g]
    return {w: " ".join(chosen[g] for g in gs if g in chosen) for w, gs in sorted(out.items()) if any(g in chosen for g in gs)}


# ---------------------------------------------------------------- the scenery

WIDE = 2400  # every strip repeats without a seam


def ridge(seed: int, top: float, high: float, waves=((1, 1.0), (2, 0.5), (3, 0.35), (5, 0.16))) -> list[tuple[float, float]]:
    r = random.Random(seed)
    turn = [r.uniform(0, math.tau) for _ in waves]
    total = sum(a for _, a in waves)
    return [(x, top + high * (0.5 - sum(a * math.sin(math.tau * k * x / WIDE + t) for (k, a), t in zip(waves, turn)) / total / 1.4)) for x in range(0, WIDE + 1, 20)]


def land(points: list, tall: int, fill: str) -> str:
    return f'<path d="M0 {tall} L' + " L".join(f"{x:.0f} {y:.1f}" for x, y in points) + f' L{WIDE} {tall} Z" fill="{fill}"/>'


def at(points: list, x: float) -> float:
    return points[int(x // 20) % (len(points) - 1)][1]


def shade(name: str, a: str, b: str, end: float = 1) -> str:
    return f'<linearGradient id="{name}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{a}"/><stop offset="{end}" stop-color="{b}"/></linearGradient>'


def around(x: float, wide: float, part) -> str:
    """Draw a thing, and once more on the other side when it hangs over the edge, so that the strip repeats."""
    return "".join(part(p) for p in (x, x - WIDE, x + WIDE) if -wide < p < WIDE + wide)


def tree(x: float, y: float, s: float, leaf: str, deep: str, trunk: str) -> str:
    return (f'<rect x="{x - 6 * s:.1f}" y="{y - 52 * s:.1f}" width="{12 * s:.1f}" height="{60 * s:.1f}" rx="{5 * s:.1f}" fill="{trunk}"/>'
            f'<circle cx="{x:.1f}" cy="{y - 88 * s:.1f}" r="{48 * s:.1f}" fill="{deep}"/><circle cx="{x - 28 * s:.1f}" cy="{y - 72 * s:.1f}" r="{32 * s:.1f}" fill="{deep}"/>'
            f'<circle cx="{x - 8 * s:.1f}" cy="{y - 98 * s:.1f}" r="{38 * s:.1f}" fill="{leaf}"/><circle cx="{x + 24 * s:.1f}" cy="{y - 74 * s:.1f}" r="{28 * s:.1f}" fill="{leaf}"/>')


def pine(x: float, y: float, s: float, a: str, b: str, snow: bool = False) -> str:
    out = f'<rect x="{x - 6 * s:.1f}" y="{y - 20 * s:.1f}" width="{12 * s:.1f}" height="{30 * s:.1f}" fill="#6b4430"/>'
    for i, (w, h) in enumerate(((58, 0), (46, 46), (33, 90))):
        top, base = y - (92 + h) * s, y - (12 + h) * s
        out += f'<path d="M{x:.1f} {top:.1f} L{x + w * s:.1f} {base:.1f} L{x - w * s:.1f} {base:.1f} Z" fill="{a}"/><path d="M{x:.1f} {top:.1f} L{x + w * s:.1f} {base:.1f} L{x + 6 * s:.1f} {base:.1f} Z" fill="{b}"/>'
        if snow:
            out += f'<path d="M{x:.1f} {top:.1f} L{x + w * 0.42 * s:.1f} {top + 34 * s:.1f} L{x - w * 0.42 * s:.1f} {top + 34 * s:.1f} Z" fill="#fff"/>'
    return out


def hills(seed, tall, top, high, a, b, things=None) -> str:
    p = ridge(seed, top, high)
    r = random.Random(seed + 50)
    body = "" if not things else things(p, r)
    return shade("g", a, b), body + land(p, tall, "url(#g)")


def trees(many, s, leaf, deep, trunk="#7a4a2e"):
    def part(p, r):
        out = ""
        for i in range(many):
            x, k = (i + r.uniform(0.15, 0.85)) * WIDE / many, s * r.uniform(0.7, 1.15)
            out += around(x, 90 * k, lambda q: tree(q, at(p, x) + 8, k, leaf, deep, trunk))
        return out
    return part


def pines(many, s, a, b, snow=False):
    def part(p, r):
        out = ""
        for i in range(many):
            x, k = (i + r.uniform(0.1, 0.9)) * WIDE / many, s * r.uniform(0.65, 1.2)
            out += around(x, 70 * k, lambda q: pine(q, at(p, x) + 10, k, a, b, snow))
        return out
    return part


def peaks(seed, tall, a, b, cap, many=7) -> str:
    r = random.Random(seed)
    out = ""
    for i in sorted(range(many), key=lambda _: r.random()):
        x, w, h = (i + r.uniform(0.2, 0.8)) * WIDE / many, r.uniform(300, 420), r.uniform(0.62, 0.95) * tall
        top = tall - h

        def one(q, w=w, h=h, top=top):
            zig = [(-0.30, 0.30), (-0.17, 0.24), (-0.07, 0.33), (0.05, 0.25), (0.16, 0.34), (0.30, 0.30)]
            snowcap = " L".join(f"{q + w * dx:.1f} {top + h * dy:.1f}" for dx, dy in zig)
            return (f'<path d="M{q:.1f} {top:.1f} L{q + w:.1f} {tall} L{q - w:.1f} {tall} Z" fill="url(#g)"/><path d="M{q:.1f} {top:.1f} L{q + w:.1f} {tall} L{q + w * 0.12:.1f} {tall} L{q + w * 0.05:.1f} {top + h * 0.4:.1f} Z" fill="#000" opacity=".10"/>'
                    f'<path d="M{q:.1f} {top:.1f} L{snowcap} Z" fill="{cap}"/>')
        out += around(x, w, one)
    return shade("g", a, b), out


def skyline(seed, tall, colours, light, dark, low=0.35, chance=0.6) -> str:
    r = random.Random(seed)
    out, x = "", 0
    while x < WIDE - 60:
        w = min(r.randrange(90, 200, 10), WIDE - x)
        if WIDE - x - w < 80:
            w = WIDE - x
        h, c = r.uniform(low, 0.96) * tall, r.choice(colours)
        y = tall - h
        out += f'<rect x="{x}" y="{y:.0f}" width="{w}" height="{h:.0f}" fill="{c}"/><rect x="{x + w * 0.72:.0f}" y="{y:.0f}" width="{w * 0.28:.0f}" height="{h:.0f}" fill="#000" opacity=".08"/>'
        if r.random() < 0.3:
            out += f'<rect x="{x + w / 2 - 3:.0f}" y="{y - 46:.0f}" width="6" height="46" fill="{c}"/>'
        cols = max(2, int((w - 24) // 30))
        gap = (w - cols * 16) / (cols + 1)
        for row in range(int((h - 30) // 38)):
            for col in range(cols):
                out += f'<rect x="{x + gap + col * (16 + gap):.0f}" y="{y + 24 + row * 38:.0f}" width="16" height="22" rx="3" fill="{light if r.random() < chance else dark}"/>'
        x += w
    return "", out


def road(tall, a, b, dash) -> str:
    return shade("g", a, b), f'<rect y="26" width="{WIDE}" height="{tall}" fill="url(#g)"/><rect y="0" width="{WIDE}" height="30" fill="#c9cede"/><rect y="24" width="{WIDE}" height="8" fill="#8d93ad"/>' + "".join(
        f'<rect x="{x + 30}" y="112" width="110" height="14" rx="7" fill="{dash}"/>' for x in range(0, WIDE, 200))


def waves(tall, a, b, crest, high=26, many=12, shift=0) -> str:
    step = WIDE / many
    d = f"M{-step + shift:.1f} {high}" + "".join(f" q{step / 4:.1f} {-high} {step / 2:.1f} 0 t{step / 2:.1f} 0" for _ in range(many + 2))
    return shade("g", a, b), f'<path d="{d} V{tall} H{-step} Z" fill="url(#g)"/><path d="{d}" fill="none" stroke="{crest}" stroke-width="7" opacity=".55"/>'


def seabed(tall, near) -> str:
    p = ridge(8 if near else 3, 90 if near else 40, 80)
    r = random.Random(4 + near)
    out = ""
    for i in range(16 if near else 12):
        x, h, c = (i + r.uniform(0.1, 0.9)) * WIDE / (16 if near else 12), r.uniform(80, 170), r.choice(["#1fa37a", "#27b98a", "#e2577a", "#f08a4b"] if near else ["#0f5f8f", "#12709f"])
        for k in range(3):
            q = x + (k - 1) * 20
            out += around(q, 60, lambda s: f'<path d="M{s:.0f} {at(p, x) + 14:.0f} q{-26 + 9 * k} {-h / 3:.0f} 0 {-h * 0.6:.0f} t0 {-h * 0.4:.0f}" fill="none" stroke="{c}" stroke-width="{15 - 2 * k}" stroke-linecap="round"/>')
    return shade("g", *(("#e8c98a", "#a97e45") if near else ("#0b5583", "#083f69"))), out + land(p, tall, "url(#g)")


def crops(tall) -> str:
    p = ridge(5, 26, 34, ((1, 1.0), (2, 0.4)))
    r = random.Random(3)
    out = "".join(f'<path d="M{x} {at(p, x) + 8:.0f} q-3 -26 -{r.randrange(2, 12)} -{r.randrange(34, 62)}" stroke="#f3c64f" stroke-width="7" fill="none" stroke-linecap="round"/>' for x in range(14, WIDE - 10, 15))
    return shade("g", "#e9b93f", "#b98322"), out + land(p, tall, "url(#g)") + "".join(f'<path d="M0 {y} q600 -26 1200 0 t1200 0" stroke="#a87420" stroke-width="8" fill="none" opacity=".35"/>' for y in range(110, tall, 60))


def meadow(tall, a, b, dots) -> str:
    p = ridge(12, 22, 30, ((1, 1.0), (3, 0.4)))
    r = random.Random(9)
    out = "".join(f'<path d="M{x} {at(p, x) + 6:.0f} l-7 -24 M{x} {at(p, x) + 6:.0f} l0 -30 M{x} {at(p, x) + 6:.0f} l8 -22" stroke="{a}" stroke-width="6" stroke-linecap="round"/>' for x in range(20, WIDE - 10, 74))
    out += land(p, tall, "url(#g)")
    for _ in range(46):
        x, y, c = r.uniform(20, WIDE - 20), r.uniform(80, tall - 30), r.choice(dots)
        out += f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r.uniform(5, 9):.1f}" fill="{c}"/>'
    return shade("g", a, b), out


def craters(tall, a, b) -> str:
    p = ridge(21, 26, 40)
    r = random.Random(2)
    out = land(p, tall, "url(#g)")
    for i in range(26):
        x, y, w = (i + r.random()) * WIDE / 26, r.uniform(90, tall - 40), r.uniform(24, 70)
        out += around(x, w, lambda q: f'<ellipse cx="{q:.0f}" cy="{y:.0f}" rx="{w:.0f}" ry="{w * 0.32:.0f}" fill="#000" opacity=".16"/><ellipse cx="{q:.0f}" cy="{y + 5:.0f}" rx="{w * 0.86:.0f}" ry="{w * 0.24:.0f}" fill="#fff" opacity=".10"/>')
    return shade("g", a, b), out


def table(tall) -> str:
    out = f'<rect width="{WIDE}" height="{tall}" fill="url(#g)"/><rect width="{WIDE}" height="26" fill="#f0b97c"/><rect y="26" width="{WIDE}" height="10" fill="#000" opacity=".12"/>'
    r = random.Random(1)
    return shade("g", "#d9945a", "#9c5f34"), out + "".join(f'<path d="M{x} {y} q{w / 2} {r.choice([-9, 9])} {w} 0" stroke="#8a5129" stroke-width="5" fill="none" opacity=".35" stroke-linecap="round"/>'
                                                          for x, y, w in ((r.randrange(20, WIDE - 460), r.randrange(60, tall - 20), r.randrange(160, 420)) for _ in range(46)))


def wall(tall) -> str:
    """Shelves, frames and a window behind the table."""
    out = ""
    for x in range(0, WIDE, 800):
        out += (f'<rect x="{x + 70}" y="20" width="270" height="330" rx="18" fill="#fffaf0"/><rect x="{x + 88}" y="38" width="234" height="294" rx="10" fill="#9fd8ff"/><circle cx="{x + 262}" cy="100" r="30" fill="#ffe27a"/>'
                f'<path d="M{x + 88} 268 q70 -60 130 -16 t104 -22 V332 H{x + 88} Z" fill="#8fd08a"/><rect x="{x + 199}" y="38" width="12" height="294" fill="#fffaf0"/><rect x="{x + 88}" y="180" width="234" height="12" fill="#fffaf0"/>'
                f'<rect x="{x + 470}" y="250" width="270" height="20" rx="8" fill="#c98a55"/>')
        for i, c in enumerate(["#e2526b", "#3f8fd2", "#f2b134", "#4bb08a", "#8a6ad0", "#e2526b", "#3f8fd2"]):
            out += f'<rect x="{x + 490 + i * 28}" y="{250 - 92 - (i * 37) % 30}" width="24" height="{92 + (i * 37) % 30}" rx="4" fill="{c}"/>'
        out += f'<rect x="{x + 700}" y="196" width="34" height="54" rx="8" fill="#e98b6d"/><circle cx="{x + 717}" cy="178" r="26" fill="#5bb85a"/>'
    return "", out


def boards(tall) -> str:
    return shade("g", "#a01832", "#3d0713"), f'<rect width="{WIDE}" height="{tall}" fill="url(#g)"/><rect width="{WIDE}" height="14" fill="#ffd27a" opacity=".85"/>' + "".join(
        f'<path d="M{x} 14 V{tall}" stroke="#2a040c" stroke-width="5" opacity=".35"/>' for x in range(60, WIDE, 120))


def curtain(tall) -> str:
    out = ""
    for x in range(0, WIDE, 120):
        out += f'<path d="M{x} 0 H{x + 120} V{tall - 40} q-60 60 -120 0 Z" fill="url(#g)"/><path d="M{x + 12} 0 V{tall - 26}" stroke="#ff8a9a" stroke-width="10" opacity=".20"/><path d="M{x + 104} 0 V{tall - 26}" stroke="#000" stroke-width="16" opacity=".20"/>'
    return shade("g", "#5a0a1b", "#c5203f"), out


def circuit(tall) -> str:
    r = random.Random(6)
    out = f'<rect width="{WIDE}" height="{tall}" fill="url(#g)"/><rect width="{WIDE}" height="8" fill="#5fe3ff"/>'
    for i in range(24):
        x, y, h = i * 100 + 30, r.randrange(50, 130), r.randrange(50, 150)
        out += f'<path d="M{x} 8 V{y} l30 30 V{y + 30 + h}" stroke="#3fc6ea" stroke-width="6" fill="none" opacity=".5"/><circle cx="{x + 30}" cy="{y + 36 + h}" r="10" fill="#8ff0ff" opacity=".8"/>'
    return shade("g", "#0f4a6b", "#06202f"), out


GREENS, NIGHT, DUSK = ("#6cc665", "#4aa552"), ("#24407c", "#1b3063"), ("#5b2a63", "#451d52")
STRIPS = {  # name: (height, (definitions, drawing))
    "hills-far": (420, hills(1, 420, 60, 190, "#a9dba0", "#86c985")), "hills-near": (420, hills(2, 420, 150, 130, "#7fcb78", "#5cb562", trees(13, 0.95, *GREENS))),
    "grass": (800, meadow(800, "#58b85a", "#2f8a45", ["#ffe27a", "#ffffff", "#ff9bb0"])), "crops": (800, crops(800)),
    "night-far": (420, hills(1, 420, 60, 190, "#2a3a78", "#1f2d62")), "night-near": (420, hills(2, 420, 150, 130, "#1b2a5c", "#142149", trees(13, 0.95, *NIGHT, "#1a1f45"))), "night-grass": (800, meadow(800, "#1d3b5c", "#0e1f38", ["#ffe27a", "#8fb4ff"])),
    "dusk-far": (420, hills(1, 420, 60, 190, "#a6406f", "#7d2f66")), "dusk-near": (420, hills(2, 420, 150, 130, "#55245f", "#3b1849", trees(13, 0.95, *DUSK, "#2b1238"))), "dusk-grass": (800, meadow(800, "#3a1846", "#1e0b2a", ["#ffb25a", "#ff7d8a"])),
    "peaks": (560, peaks(4, 560, "#8ea6c6", "#6f8bb3", "#ffffff")), "pines": (420, hills(6, 420, 170, 90, "#3f9b5a", "#2f8049", pines(24, 1.0, "#2f8a55", "#236b43"))),
    "snow-peaks": (560, peaks(9, 560, "#a9c6e6", "#86abd6", "#ffffff")), "snow-near": (420, hills(6, 420, 170, 90, "#eef6ff", "#cfe2f5", pines(20, 1.0, "#3f8f7a", "#2f7364", True))), "snow": (800, hills(12, 800, 18, 26, "#ffffff", "#c9dcf0")),
    "dunes-far": (420, hills(7, 420, 90, 190, "#f0b469", "#dd9748")), "dunes-near": (420, hills(11, 420, 170, 130, "#e8a552", "#cf8436")), "sand": (800, hills(12, 800, 18, 30, "#f3c47c", "#b9782f")),
    "city-far": (520, skyline(3, 520, ["#b7cdec", "#a7c0e4", "#c5d8f2"], "#dcebfb", "#cadbf2")), "city-near": (440, skyline(8, 440, ["#7f97d6", "#6d86c9", "#e08a6e", "#5fa9a3", "#d9a656"], "#fff3c9", "#ffffff", 0.3)), "road": (800, road(800, "#565c78", "#2c3047", "#ffd95e")),
    "lights-far": (520, skyline(3, 520, ["#2b2f6b", "#32367a", "#24285e"], "#ffd98a", "#3b4088", 0.35, 0.35)), "lights-near": (440, skyline(8, 440, ["#1a1c45", "#20224f", "#17183b"], "#ffcf6b", "#2b2e66", 0.3, 0.5)), "night-road": (800, road(800, "#2a2c48", "#12132a", "#ffd95e")),
    "sea-far": (420, waves(420, "#3f9be6", "#2577c9", "#d7f0ff", 18, 16)), "sea-mid": (420, waves(420, "#2f86d9", "#1b62b5", "#c4e8ff", 24, 12, 70)), "sea-near": (800, waves(800, "#2272c6", "#0b346f", "#bfe6ff", 30, 10, 20)),
    "dusk-sea-far": (420, waves(420, "#c2506f", "#7f3265", "#ffd9b0", 18, 16)), "dusk-sea-mid": (420, waves(420, "#97396a", "#5f2654", "#ffc9a0", 24, 12, 70)), "dusk-sea-near": (800, waves(800, "#662a5a", "#260d2f", "#ffb98f", 30, 10, 20)),
    "night-sea-far": (420, waves(420, "#22337a", "#182561", "#aebcff", 18, 16)), "night-sea-mid": (420, waves(420, "#1b2a68", "#121c4b", "#93a6ff", 24, 12, 70)), "night-sea-near": (800, waves(800, "#131f52", "#060a20", "#7f93f5", 30, 10, 20)),
    "bed-far": (420, seabed(420, False)), "bed": (900, seabed(900, True)), "moon": (800, craters(800, "#a79bd0", "#4a3f78")), "moon-far": (420, hills(7, 420, 130, 170, "#5d4f96", "#453a78")),
    "wall": (420, wall(420)), "table": (800, table(800)), "curtain": (420, curtain(420)), "boards": (800, boards(800)), "circuit": (800, circuit(800)),
}


def paint(svg: str, w: int, h: int) -> Image.Image:
    return Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(svg_string=svg, width=w, height=h)))).convert("RGBA")


def host(svg: str) -> str:
    """The robot without its eyes and mouth: those move while it speaks."""
    out = re.sub(r'<rect x="(?:7|18\.5|9|20\.5)" y="12"[^>]*/>', "", svg)
    out = re.sub(r'<path d="M18\.5282 26H13\.4718[^>]*/>', "", out)
    assert len(svg) - len(out) > 500, "The robot's drawing has changed."
    return out


def three_faces(drawn: dict[str, bytes]) -> Image.Image:
    """“People” is only a dark shadow in the collection. Three friendly faces say it better."""
    out = Image.new("RGBA", (512, 512))
    for glyph, size, x, y in (("👩", 300, 0, 110), ("👨", 300, 212, 110), ("🧒", 290, 111, 215)):
        face = paint(drawn[glyph].decode(), size, size)
        out.alpha_composite(face, (x, y))
    return out


# ---------------------------------------------------------------- everything together

def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    s = requests.Session()

    def get(url: str, name: str) -> bytes:
        f = CACHE / name
        if not f.exists():
            for t in range(4):
                r = s.get(url, timeout=60)
                if r.ok:
                    break
            r.raise_for_status()
            f.write_bytes(r.content)
        return f.read_bytes()

    tree_ = json.loads(get(f"https://api.github.com/repos/{REPO}/git/trees/{COMMIT}?recursive=1", "tree.json"))
    paths = [f["path"] for f in tree_["tree"] if f["type"] == "blob"]
    raw = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/"
    fetch = lambda p: get(raw + urllib.parse.quote(p), re.sub(r"[^\w.]+", "_", p))
    with ThreadPoolExecutor(12) as pool:
        about = [p for p in paths if p.endswith("metadata.json")]
        metas = {p.split("/")[1]: json.loads(b) for p, b in zip(about, pool.map(fetch, about))}
        pick = {}
        for folder, d in metas.items():
            g, group = d["glyph"], d["group"]
            ok = {"Smileys & Emotion": g in FACES, "People & Body": g in PEOPLE, "Symbols": g in SIGNS, "Flags": False}.get(group, True)
            if ok and g not in LEAVE_OUT and g.strip("\ufe0f") not in CLOCKS:
                file = next((p for p in paths if p.startswith((f"assets/{folder}/Color/", f"assets/{folder}/Default/Color/"))), None)
                if file:
                    pick[g] = file
        drawn = dict(zip(pick, pool.map(fetch, pick.values())))
    chosen = {g: "-".join(f"{ord(c):x}" for c in g if c != "\ufe0f") for g in pick}
    missing = sorted({g for t in SAY.values() for g in t.split()[1::2]} | cartoon.known_glyphs(), key=str)
    print(len(chosen), "drawings; named here but not there:", " ".join(g for g in missing if g not in chosen))
    things = OUT / "things"
    things.mkdir(parents=True, exist_ok=True)
    for old in things.glob("*.webp"):
        if old.stem not in {*chosen.values(), "host"}:
            old.unlink()

    def one(g: str, b: str) -> None:
        to = things / f"{chosen.get(g, g)}.webp"
        if not to.exists():
            (three_faces(drawn) if g == "👥" else paint(b, 512, 512)).save(to, "WEBP", quality=84, method=4)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, [*drawn, "host"], [*(b.decode() for b in drawn.values()), host(drawn["🤖"].decode())]))
    (OUT / "scenery").mkdir(exist_ok=True)
    for name, (tall, (defs, body)) in STRIPS.items():
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDE} {tall}" width="{WIDE}" height="{tall}"><defs>{defs}</defs>{body}</svg>'
        paint(svg, WIDE, tall).save(OUT / "scenery" / f"{name}.webp", "WEBP", quality=86, method=4)
    (OUT / "words").mkdir(exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(get(WORDS, "cldr.tgz"))) as tar:
        english = json.load(tar.extractfile("package/annotations/en/annotations.json"))["annotations"]["annotations"]
        for lang in LANGUAGES:
            try:
                f = tar.extractfile(f"package/annotations/{ {'nb': 'no'}.get(lang, lang)}/annotations.json")
            except KeyError:
                print("no word list for", lang)
                continue
            notes = json.load(f)["annotations"]["annotations"]
            words = choose_words(lang, notes, chosen, english)
            (OUT / "words" / f"{lang}.json").write_text(json.dumps(words, ensure_ascii=False, separators=(",", ":")), "utf-8", newline="\n")
    (OUT / "LICENCES.txt").write_text(f"Drawings in “things”: Microsoft Fluent Emoji, https://github.com/{REPO}\n\n" + get(raw + "LICENSE", "LICENSE").decode() + "\n\nWord lists in “words”, made from Unicode CLDR annotations 49.1:\n\n"
                                      + get("https://raw.githubusercontent.com/unicode-org/cldr-json/main/LICENSE", "CLDR").decode() + "\n\nScenery: part of TubeKarigar, MIT licence.\n", "utf-8", newline="\n")
    for d in ("things", "scenery", "words"):
        fs = list((OUT / d).iterdir())
        print(d, len(fs), "files", sum(f.stat().st_size for f in fs) // 1024, "KB")


if __name__ == "__main__":
    main()
