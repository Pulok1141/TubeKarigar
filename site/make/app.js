// The page of the web edition: the form, the progress and the finished video.
import { R, LANG, VOICES, aloud, joiner, ownList, parseScript, writeScript, splitWords, sentences, spoken, tidy } from "./text.js";
import { articles } from "./pictures.js";
import { write, models, pictureWords, chatRequest, fromChat, translate, translationForChat, translatedByChat } from "./write.js";
import { makeFilm, speak, canRecord, onDisk, pattern, drawEvent, fonts, playable, cartoonOf } from "./film.js";

const $ = (s) => document.querySelector(s), panel = $("#panel"), live = $("#live"), head = $("#work h1"), lead = $("#work .lead"), screen = $("#screen");
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) { if (v === undefined || v === null || v === false) continue; if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else if (k in n && k !== "list" && k !== "form") n[k] = v; else n.setAttribute(k, v === true ? "" : v); }
  n.append(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false));
  return n;
}
const say = (t) => { live.textContent = ""; setTimeout(() => { live.textContent = t; }, 60); };
const store = { get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } }, set(k, v) { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window: nothing is remembered */ } } };

const homes = [navigator.language, ...(navigator.languages || [])].map((l) => l.split("-")[0]).map((l) => ({ no: "nb", nn: "nb", tl: "fil" })[l] || l).filter((l) => LANG[l]), home = homes[0] || "en";
const F = { mode: "words", format: "short", language: home, voice: "", topic: "", kind: "explain", short: 45, long: 120, title: "", text: "", pictures: "", claims: [], sources: [], facts: [], chat: null, show: "photos", look: "photo", wishes: "", ...store.get("tubekarigar") };
if (!LANG[F.language]) F.language = "en";
if (!R.shows.some((s) => s[0] === F.show)) F.show = "photos";
if (!R.looks.some((s) => s[0] === F.look)) F.look = "photo";
const TONGUES = R.languages.map(([id, name, native]) => ({ id, name, native, also: R.also[id] || "" }));
let own = [], chosen = false, busy = null, film = null, sound = null;
const MOST = onDisk() ? 30000 : 9000;
const set = (o) => { Object.assign(F, o); store.set("tubekarigar", F); };
const key = () => store.get("tubekarigar-key") || "";
const names = () => (store.get("tubekarigar-names") || {})[F.language] || "";
const voicesOf = (l) => VOICES.filter((v) => v.language === l);
const voice = () => (voicesOf(F.language).some((v) => v.id === F.voice) ? F.voice : voicesOf(F.language)[0].id);
const minutes = (s) => (s < 90 ? `${Math.max(1, Math.round(s))} seconds` : `${(s / 60).toFixed(1).replace(".0", "")} minutes`);
const words = () => F.text.replace(/^\s*(\[.*\]|#.*)\s*$/gm, "").replace(/\s+/g, " ").trim();
const seconds = () => words().length / ({ zh: 4.4, ja: 6.2, ko: 7 }[F.language] || 14.5);

// ---------------------------------------------------------------- the preview

let moving = 0;
async function preview() {
  const c = $("#film"), me = ++moving;
  if (!c || busy) return;
  await fonts();
  const [w, h] = R.shape[F.format], text = words() || F.topic || LANG[F.language].hello, x = c.getContext("2d");
  screen.dataset.shape = F.format;
  c.width = w / 2; c.height = h / 2;
  x.scale(0.5, 0.5);
  const all = splitWords(text, F.language), some = all.slice(0, LANG[F.language].spaces ? (F.format === "short" ? 4 : 7) : 8);
  const line = () => { if (some.length) drawEvent(x, { s: 0, e: 9, words: some, now: Math.min(1, some.length - 1) }, 1, F.language, F.format); };
  let scene = null;
  if (F.show === "cartoon") try { scene = await cartoonOf(all.slice(0, 12), F.title || F.topic, F.language, F.format); } catch { /* the drawn background does as well */ }
  if (me !== moving || busy) return;
  if (!scene) { x.drawImage(pattern(0, w, h), 0, 0); return line(); }
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches, begun = performance.now();
  const step = () => {
    if (me !== moving || busy || !c.isConnected) return;
    scene(x, still ? 60 : ((performance.now() - begun) / 1000) * 30); line();
    if (!still && performance.now() - begun < 12000) setTimeout(() => requestAnimationFrame(step), 25); // twelve seconds are enough to see how it moves
  };
  step();
}

// ---------------------------------------------------------------- the form

const radio = (name, value, text, after) => el("label", {}, el("input", { type: "radio", name, value, id: `${name}-${value}`, checked: F[name] === value, onchange: () => { set({ [name]: value }); after(); } }), text);
const pick = (id, label, options, value, change) => el("label", {}, el("span", {}, label), el("select", { id, onchange: (e) => change(e.target.value) }, options.map(([v, t]) => el("option", { value: v, selected: v === value }, t))));

function problem(near, text) {
  $("#problem")?.remove();
  near.after(el("p", { id: "problem", class: "note", role: "alert" }, text));
}

/** The finished film takes the place of the drawing. A new one needs it back. */
const canvas = () => $("#film") || (screen.replaceChildren(el("canvas", { id: "film", role: "img", "aria-label": "Preview of your video" })), $("#film"));

function form(focus) {
  busy = null;
  delete document.body.dataset.busy; delete document.body.dataset.ready;
  canvas();
  head.textContent = "Make a video about anything";
  lead.textContent = "It is made right here, by this phone or computer. Your photos and the finished video never leave it.";
  if (!canRecord()) {
    panel.replaceChildren(el("div", { class: "card" }, el("p", {}, "This browser cannot make videos. It needs a newer one:"), el("ul", {}, el("li", {}, "Android: Chrome, Edge or Samsung Internet"), el("li", {}, "iPhone and iPad: Safari on iOS 16.4 or newer"), el("li", {}, "Computer: Chrome, Edge or Safari")),
      el("p", {}, "On a Windows PC you can also use the ", el("a", { href: "/#start" }, "Windows app"), ".")));
    return;
  }
  const topic = F.mode === "topic", again = (id) => () => { form(id); }, tally = el("p", { class: "hint", id: "tally" }), note = el("p", { class: "hint", id: "changed" });
  const count = () => {
    const n = words().length, sec = seconds();
    tally.textContent = !n ? `From one sentence to ${MOST.toLocaleString("en")} letters, about ${Math.round(MOST / 14.5 / 60)} minutes.` : n > MOST ? `${n.toLocaleString("en")} letters. This device can make ${MOST.toLocaleString("en")} at most: use two videos, or the Windows app.`
      : `${n.toLocaleString("en")} letters, about ${minutes(sec)} long.${F.format === "short" && sec > 175 ? " A Short can be 3 minutes at most: choose Normal." : ""}`;
  };
  let later;
  const follow = (e) => { // the language follows the letters, unless it was chosen for this very text
    if (e.target.value.trim().length < 2) chosen = false;
    const to = chosen ? F.language : languageOf(e.target.value, F.language, homes);
    if (to === F.language || !LANG[to]) return;
    hush();
    set({ language: to, voice: "" });
    tongues.update({ value: to });
    speakers.update({ value: voice(), options: voiceEntries(TONGUES, VOICES, to) });
    $("#names").value = names();
    for (const id of ["#words", "#topic", "#title"]) if ($(id)) Object.assign($(id), { lang: to, dir: LANG[to].rtl ? "rtl" : "auto" });
    note.textContent = `Changed to ${LANG[to].name}, the language of your words.`;
    say(note.textContent);
  };
  const typed = (name) => (e) => { set({ [name]: e.target.value }); if (name !== "title" && name !== "pictures") follow(e); count(); clearTimeout(later); later = setTimeout(preview, 250); };
  const flow = { lang: F.language, dir: LANG[F.language].rtl ? "rtl" : "auto" };
  const listen = el("button", { type: "button", id: "listen", onclick: () => hear(listen) }, "Listen");
  const files = el("input", { type: "file", id: "own", accept: "image/*,video/*", multiple: true, class: "sr", tabIndex: -1, onchange: () => take([...files.files].slice(0, 200)) });

  const wishes = (label, placeholder) => el("label", {}, el("span", {}, label), el("textarea", { id: "wishes", rows: 3, style: "min-height:124px", maxLength: 600, value: F.wishes, dir: "auto", placeholder, oninput: (e) => set({ wishes: e.target.value }) }));
  const tongues = finder({ id: "language", label: "Language", hint: `Search ${TONGUES.length} languages or a country`, options: languageEntries(TONGUES, VOICES), value: F.language,
    onchange: (v) => { hush(); set({ language: v, voice: "" }); chosen = Boolean(F.text || F.topic); form("#language"); } });
  const speakers = finder({ id: "voice", label: "Voice", hint: "Search a name, woman, man or a country", options: voiceEntries(TONGUES, VOICES, F.language), value: voice(),
    onchange: (v) => { // a voice of another language brings its language along
      hush();
      const to = VOICES.find((x) => x.id === v).language, moved = to !== F.language;
      set({ voice: v, language: to });
      if (moved) { chosen = Boolean(F.text || F.topic); form("#voice"); }
    } });

  const about = topic ? [
    el("label", {}, el("span", {}, "What is it about?"), el("textarea", { id: "topic", rows: 3, style: "min-height:96px", maxLength: 400, value: F.topic, ...flow, oninput: typed("topic"), placeholder: "Anything: how black holes form, five ways to save money, three days in Istanbul…" })),
    el("div", { class: "pair" }, pick("kind", "Kind of video", R.kinds.map(([k, name]) => [k, name]), F.kind, (v) => { set({ kind: v }); if (v === "own") $("#wishes").focus(); }),
      pick("length", "Length", R.lengths[F.format].filter((s) => s <= (onDisk() ? 1800 : 600)).map((s) => [String(s), s < 120 ? `${s} seconds` : `${s / 60} minutes`]), String(F[F.format]), (v) => { set({ [F.format]: Number(v) }); form("#length"); })),
    wishes("Your own idea for it", "Optional: who it is for, how it should feel, what must be in it. For example: funny, for teenagers, a grandmother tells it"),
  ] : [
    el("label", {}, el("span", {}, "Title"), el("input", { type: "text", id: "title", maxLength: 100, value: F.title, ...flow, oninput: typed("title"), placeholder: "Empty: your first sentence is used" })),
    el("label", {}, el("span", {}, "The words to speak"), el("textarea", { id: "words", rows: 8, value: F.text, ...flow, "aria-describedby": "tally", oninput: typed("text"), placeholder: "Paste or write anything: a story, a lesson, news, a poem, an advert for your shop…" })),
    tally,
    F.claims.length ? el("div", { class: "note" }, el("b", {}, "Facts to check yourself"), el("ul", { lang: F.language, dir: "auto" }, F.claims.map((c) => el("li", {}, c)))) : null,
    el("label", {}, el("span", {}, "Show pictures of"), el("input", { type: "text", id: "pictures", maxLength: 200, value: F.pictures, oninput: typed("pictures"), placeholder: "In English works best: coffee beans, busy café" })),
    el("div", {}, el("div", { class: "row" }, el("button", { type: "button", id: "photos", onclick: () => files.click() }, own.length ? (own.length === 1 ? "1 file of yours" : `${own.length} files of yours`) : "Use my own photos or videos"), own.length ? el("button", { type: "button", onclick: () => { own = []; form("#photos"); } }, "Remove them") : null, files)),
    el("details", {}, el("summary", {}, "Choose pictures and headings for each part"), el("p", { class: "hint" }, "Put these on a line of their own, above the part they belong to:"),
      el("p", {}, el("code", {}, "[old boat, river]"), " shows these pictures from here on"), el("p", {}, el("code", {}, "# Life on the river"), " shows these words at the top of the screen")),
  ];
  const hand = key() ? el("p", { class: "hint" }, "Written with your own Gemini key. ", el("button", { type: "button", class: "link", onclick: () => { store.set("tubekarigar-key", null); form("#key"); } }, "Remove the key"))
      : el("div", { class: "note keys" }, el("p", {}, el("b", {}, "Two free ways to get the script. "), "Add a free Google Gemini key once, in about two minutes and without a bank card, and every script needs one press. Or let your own chat write it, below."),
        el("div", { class: "row" }, el("a", { class: "button", href: "https://aistudio.google.com/apikey", target: "_blank", rel: "noopener" }, "Create my free Gemini key"), el("button", { type: "button", id: "paste-key", onclick: pasteKey }, "Paste my key")),
        el("input", { type: "password", id: "key", autocomplete: "off", "aria-label": "Gemini key", placeholder: "Or paste the key into this box", oninput: (e) => { if (e.target.value.trim().length >= 30) addKey(); } }),
        el("p", { class: "hint" }, "The key stays in this browser and is sent to Google only."));
  const chat = ownChat({ open: F.chat ?? !key(), toggled: (open) => set({ chat: open }), limit: wanted() > R.chatMost ? `A chat can write up to ${R.chatMost / 60} minutes in one answer. Choose a shorter length for this way.` : "",
      request: async () => { if (!spoken(F.topic)) throw new Error("Type a topic first."); const r = await chatRequest({ topic: F.topic.trim(), language: F.language, seconds: wanted(), kind: F.kind, wishes: F.wishes.trim() }); set({ facts: r.facts }); return r.text; },
      answer: async (answer) => written(fromChat(answer, F.language, F.facts)) });
  const rename = el("details", {}, el("summary", {}, "Does the voice say a name wrong?"), el("p", { class: "hint" }, "Write it the way it sounds, one on each line. The screen keeps your spelling, and Listen lets you check it."),
    el("textarea", { id: "names", rows: 3, style: "min-height:96px", maxLength: 12000, value: names(), dir: "auto", "aria-label": "How names should sound", placeholder: "Worcester = Wooster",
      oninput: (e) => store.set("tubekarigar-names", { ...store.get("tubekarigar-names"), [F.language]: e.target.value }) }));
  const go = el("button", { type: "submit", class: "go" }, topic ? "Write the script" : "Make the video");
  panel.replaceChildren(el("form", { class: "card", onsubmit: (e) => { e.preventDefault(); topic ? script(go) : start(go); } },
    el("fieldset", {}, el("legend", { class: "sr" }, "How to begin"), el("div", { class: "switch" }, radio("mode", "topic", "Write it for me", again("#topic")), radio("mode", "words", "My own words", again("#words")))),
    ...about.filter(Boolean),
    el("fieldset", {}, el("legend", {}, "Shape"), el("div", { class: "switch" }, radio("format", "short", "Short", again()), radio("format", "long", "Normal", again()))),
    el("div", { class: "pair roomy" }, tongues, el("div", { class: "beside", style: "align-items:end" }, speakers, listen)),
    note,
    el("fieldset", {}, el("legend", {}, "What to show"), el("div", { class: "switch many" }, R.shows.map(([k, name]) => radio("show", k, name, again(`#show-${k}`))))),
    F.show !== "ai" ? null : pick("look", "Look of the pictures", R.looks.map(([k, name]) => [k, name]), F.look, (v) => set({ look: v })),
    topic || F.show !== "ai" || !key() ? null : wishes("What the pictures should be like", "Optional: the hero is a small red robot, always at night, rainy streets"),
    F.show !== "ai" ? null : el("p", { class: "note" }, `A free AI makes ${R.keyless} pictures for one video, about one a minute, with the small mark of pollinations.ai. The other shots show photos. Its rules ask you to check the licence before you earn money with them.`),
    !["clips", "mixed"].includes(F.show) ? null : el("p", { class: "hint" }, "Free clips come from Wikimedia Commons and NASA. Where none fits your words, a photo is shown."),
    F.show !== "cartoon" ? null : el("p", { class: "hint" }, "Drawn and moved right here, without a key. Each drawing pops in when its word is spoken."),
    rename,
    topic ? hand : null,
    topic && !key() ? null : el("div", { class: "row" }, go, topic ? null : backButton()),
    topic ? chat : null), keptRow());
  count();
  preview();
  if (focus) $(focus)?.focus({ preventScroll: true });
}

/** The visitor's own photos, turned upright and made small enough for a phone's memory, and own videos as they are. Other files are left out. */
async function take(files) {
  const button = $("#photos"), good = [];
  button.disabled = true;
  for (const [n, f] of files.entries()) {
    button.textContent = `Opening file ${n + 1} of ${files.length}…`;
    if (f.type.startsWith("video/") || /\.(mp4|mov|m4v|webm|mkv)$/i.test(f.name)) { if (await playable(f)) good.push({ film: f }); continue; }
    try {
      const image = await createImageBitmap(f, { imageOrientation: "from-image" }), k = Math.min(1, 2600 / Math.max(image.width, image.height)), c = el("canvas", { width: Math.round(image.width * k), height: Math.round(image.height * k) });
      c.getContext("2d").drawImage(image, 0, 0, c.width, c.height);
      image.close();
      const blob = await new Promise((ok) => { c.toBlob(ok, "image/jpeg", 0.92); });
      if (blob) good.push({ blob });
      c.width = c.height = 0;
    } catch { /* not a photo that this browser can open */ }
  }
  own = good;
  form("#photos");
  const lost = files.length - own.length;
  if (lost) problem($("#photos").parentElement, `${lost === 1 ? "One file" : `${lost} files`} could not be opened here and ${lost === 1 ? "is" : "are"} left out.`);
}

function hush() { sound?.pause(); sound = null; const b = $("#listen"); if (b) b.textContent = "Listen"; }
async function hear(button) {
  if (sound) return hush();
  button.disabled = true; button.textContent = "Wait…";
  try {
    const l = F.language, line = splitWords((F.mode === "words" && sentences(words())[0]?.slice(0, 300)) || LANG[l].hello, l);
    const r = await speak(aloud(line, l, ownList(names())).map((g) => g[1]).join(joiner(l)), voice(), F.format === "short" ? 6 : 0);
    sound = new Audio(URL.createObjectURL(new Blob([r.bytes], { type: "audio/mpeg" })));
    sound.onended = hush;
    await sound.play();
    button.textContent = "Stop";
  } catch (e) { hush(); problem(button.closest(".pair"), e.name === "NotAllowedError" ? "Tap Listen once more to hear it." : e.message); }
  button.disabled = false;
}

async function addKey() {
  const button = $("#paste-key"), box = $("#key"), k = box.value.trim();
  if (k.length < 20) return problem(box, "This is not a Gemini key. Press “Create my free Gemini key”, copy the key there and paste it here.");
  if (button.disabled) return;
  button.disabled = true; button.textContent = "Testing…";
  try { await models(k); store.set("tubekarigar-key", k); form("#topic"); say("The key works."); } catch (e) { button.disabled = false; button.textContent = "Paste my key"; box.select(); problem(box, e.message); }
}
async function pasteKey() {
  try { $("#key").value = (await navigator.clipboard.readText()).trim(); } catch { $("#key").focus(); return problem($("#key"), "This browser did not allow pasting by button. Tap the box, hold it and choose Paste, or press Ctrl and V."); }
  addKey();
}

const wanted = () => (R.lengths[F.format].includes(F[F.format]) ? F[F.format] : R.lengths[F.format][0]);
function written(s) {
  set({ mode: "words", title: s.title, text: writeScript(s.scenes), claims: s.claims, sources: s.sources, pictures: "", first: null });
  form("#words");
  say("The script is ready. Change anything you like, then make the video.");
}

async function script(button) {
  if (!spoken(F.topic)) return problem(button.parentElement, "Type a topic first.");
  if (!key()) return problem(button.parentElement, "Add your free Gemini key above first. Or choose “My own words”, which needs no key.");
  const stop = new AbortController();
  button.disabled = true;
  try {
    const s = await write({ topic: F.topic.trim(), language: F.language, seconds: wanted(), kind: F.kind, wishes: F.wishes.trim(), key: key(), signal: stop.signal, tell: (t) => { button.textContent = t; say(t); } });
    written(s);
  } catch (e) { button.disabled = false; button.textContent = "Write the script"; problem(button.parentElement, e.message); }
}

// ---------------------------------------------------------------- making it

const STEPS = { voice: ["Voice", "Recording the voice"], pictures: ["Pictures", "Getting the pictures"], film: ["Video", "Making the video"] };

async function start(button) {
  hush();
  const scenes = parseScript(F.text, F.language), n = words().length;
  if (!scenes.length) return problem(button.parentElement, "Write or paste the words for your video first.");
  if (n > MOST) return problem(button.parentElement, `That is ${n.toLocaleString("en")} letters. This device can make ${MOST.toLocaleString("en")} at most.`);
  button.disabled = true;
  const stop = new AbortController(), t0 = performance.now(), language = F.language, format = F.format, title = F.title.trim() || scenes[0].say.slice(0, 70);
  const bars = Object.fromEntries(Object.entries(STEPS).map(([k, [name]]) => [k, { li: el("li", {}), text: el("span", {}, el("b", {}, name), el("small", {})), bar: el("progress", { max: 1, value: 0, "aria-label": name }) }]));
  for (const b of Object.values(bars)) b.li.append(b.text, b.bar);
  const cancel = el("button", { type: "button", onclick: () => { cancel.disabled = true; cancel.textContent = "Stopping…"; stop.abort(new Error("stopped")); } }, "Stop");
  busy = stop;
  canvas();
  delete document.body.dataset.ready;
  document.body.dataset.busy = "";
  head.textContent = title; lead.textContent = "Keep this page open and in front until it is ready.";
  panel.replaceChildren(el("div", { class: "card" }, el("ol", { class: "steps" }, Object.values(bars).map((b) => b.li)), el("div", { class: "row" }, cancel)), keptRow());
  screen.dataset.shape = format;
  head.focus({ preventScroll: true });
  scrollTo({ top: 0 });
  let was = "", lock = null;
  const wake = async () => { try { if (document.visibilityState === "visible") lock = await navigator.wakeLock?.request("screen"); } catch { /* the screen may dim, the film goes on */ } };
  document.addEventListener("visibilitychange", wake);
  const leave = (e) => e.preventDefault();
  addEventListener("beforeunload", leave);
  const tell = (step, done, total, what) => {
    const b = bars[step];
    b.bar.value = total ? done / total : 0;
    b.text.lastChild.textContent = step === "film" ? `${Math.round((100 * done) / total)}%` : what === "photo" ? `${done} of ${total}` : what === "clip" ? `Clips, ${done} of ${total}` : what ? `AI pictures, ${done} of ${total}` : `${done} of ${total}`;
    if (done >= total && what !== "clip" && what !== "AI picture") { b.li.dataset.done = ""; delete b.li.dataset.now; } else b.li.dataset.now = "";
    if (step !== was) { was = step; say(STEPS[step][1]); }
  };
  try {
    await wake();
    await hints(scenes, title, language, stop.signal);
    film = await makeFilm({ scenes, language, voice: voice(), names: ownList(names()), format, own, sources: F.sources, show: F.show, look: F.look, wishes: F.wishes, key: key(), title, canvas: canvas(), tell, signal: stop.signal });
    film.title = title; film.scenes = scenes; film.wanted = VOICES.find((v) => v.id === voice()); film.took = (performance.now() - t0) / 1000;
    busy = null;
    ready(film);
  } catch (e) {
    busy = null;
    form();
    if (e.message !== "stopped") { console.error(e); problem($("#panel .row:last-child"), e.message || "Something went wrong. Please try again."); }
    else say("Stopped.");
  } finally {
    document.removeEventListener("visibilitychange", wake);
    removeEventListener("beforeunload", leave);
    lock?.release().catch(() => {});
  }
}

/** What each scene should show: the marks in the text, the wishes of the visitor, a writing key, and last of all the title. */
async function hints(scenes, title, language, signal) {
  const wishes = [];
  for (const w of F.pictures.split(/[,،、，;]/).map((s) => s.trim()).filter(Boolean)) wishes.push(...(language === "en" || /^[\x20-\x7e]+$/.test(w) ? [w] : (await articles(w, language, signal)).slice(0, 1).concat(w).slice(0, 1)));
  const bare = scenes.filter((s) => !s.search.length);
  let found = [];
  if (bare.length && key() && !own.length) try { found = await pictureWords(bare.slice(0, 60), title, key(), signal); } catch { signal.throwIfAborted(); }
  bare.forEach((s, i) => { const k = i % (wishes.length || 1); s.search = [...wishes.slice(k), ...wishes.slice(0, k), ...(found[i] || [])]; });
  if (F.show === "cartoon" || (own.length && !scenes.some((s) => s.search.length))) return;
  const names = await articles(title, language, signal);
  for (const s of scenes) s.spare = [...new Set([...names, title])].filter((q) => !s.search.includes(q));
}

// ---------------------------------------------------------------- the finished video

const fileName = (t) => (tidy(t).replace(/[\\/:*?"<>|#%{}]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 60) || "video");

/** Finished films that nobody has saved yet stay here while the next version is made. */
let kept = [], saved = false;
const keptRow = () => (kept.length ? el("div", { class: "card kept" }, el("p", {}, "Still here, but not saved yet:"), el("button", { type: "button", class: "link", onclick: (e) => { for (const k of kept) k.letGo(); kept = []; e.target.closest(".kept").remove(); } }, kept.length > 1 ? "I do not need them" : "I do not need it"), kept.map((k) => el("a", { class: "button", href: k.url, download: `${k.name}.mp4`, lang: k.language, onclick: (e) => { kept = kept.filter((x) => x !== k); e.target.textContent = `Saved: ${k.title}`; } }, `Save “${k.title}”, ${k.tall ? "tall" : "wide"}`))) : "");

/** A translation takes the place of your words in the form. This brings them back, and keeps the translation for the way back. */
const nowInForm = () => ({ title: F.title, text: F.text, pictures: F.pictures, claims: F.claims, language: F.language, voice: F.voice });
const backButton = (leave) => (LANG[F.first?.language] && F.first.language !== F.language ? el("button", { type: "button", onclick: () => { leave?.(); set({ ...F.first, first: nowInForm() }); form("#words"); } }, `Back to the words in ${LANG[F.first.language].name}`) : null);

/** The same words and pictures in the other shape, or in another language. */
function again(f, keep) {
  const now = () => ({ title: f.title, scenes: f.scenes, claims: F.claims }), more = !own.length;
  const go = (button, changes) => { keep(); set(changes); return start(button); };
  const speak = (d, language, button) => {
    if (d.scenes.reduce((a, s) => a + s.say.length + 1, 0) > MOST) throw new Error(`In ${LANG[language].name} it is longer than this device can make. Use the Windows app, or make two videos.`);
    return go(button, { first: F.first?.original ? F.first : { ...nowInForm(), original: true }, title: d.title, text: writeScript(d.scenes), pictures: "", claims: d.claims, language, voice: "" });
  };
  const value = [F.elsewhere, ...homes, "en", "es", "hi"].find((l) => LANG[l] && l !== F.language), here = el("button", { type: "button" });
  return onceMore({ tall: f.height > f.width, seconds: f.duration, value, can: Boolean(key()), languages: languageEntries(TONGUES, VOICES).filter((l) => l.value !== F.language),
    shape: (b) => go(b, { format: F.format === "short" ? "long" : "short" }),
    translate: async (l, b) => { set({ elsewhere: l }); return speak(await translate(now(), l, { more, key: key(), tell: (t) => { b.textContent = t; say(t); } }), l, b); },
    request: async (l) => { set({ elsewhere: l }); return translationForChat(now(), l); },
    answer: async (l, text) => speak(translatedByChat(text, now(), l, more), l, here) });
}

function ready(f) {
  document.body.dataset.ready = ""; delete document.body.dataset.busy;
  const name = fileName(f.title), file = new File([f.blob], `${name}.mp4`, { type: "video/mp4" }), url = URL.createObjectURL(file), about = `${f.title}\n\n${f.credits}`.trim();
  const letGo = () => { URL.revokeObjectURL(url); f.letGo(); }, leave = () => { if (saved) setTimeout(letGo, 6e5) /* the browser may still be asking where to save it */; else kept.push({ url, letGo, name, title: f.title, language: F.language, tall: f.height > f.width }); };
  const text = el("textarea", { class: "small", readOnly: true, value: about, "aria-label": "Description with credits", lang: F.language, dir: "auto" });
  const share = navigator.canShare?.({ files: [file] }) ? el("button", { type: "button", onclick: async () => { try { await navigator.share({ files: [file], title: f.title }); } catch (e) { if (e.name !== "AbortError") problem(share.parentElement, "Sharing did not work here. Save the video instead."); } } }, "Share or upload") : null;
  const copy = el("button", { type: "button", onclick: async () => { try { await navigator.clipboard.writeText(about); copy.textContent = "Copied"; } catch { text.select(); } setTimeout(() => { copy.textContent = "Copy the description"; }, 1800); } }, "Copy the description");
  screen.replaceChildren(el("video", { id: "result", src: url, controls: true, playsInline: true, width: f.width, height: f.height }));
  head.textContent = "Your video is ready";
  lead.textContent = `${minutes(f.duration)} long, ${f.width}×${f.height}, ${(f.blob.size / 1e6).toFixed(1)} MB. Save it before you close this page.`;
  panel.replaceChildren(el("div", { class: "card" },
    el("div", { class: "row" }, el("a", { class: "button go", href: url, download: `${name}.mp4`, onclick: () => { saved = true; } }, "Save the video"), share),
    f.voice.id !== f.wanted.id ? el("p", { class: "note" }, `${f.wanted.name} did not answer today, so ${f.voice.name} speaks in this video.`) : null,
    f.ai ? el("p", { class: "note" }, `${f.ai} ${f.ai > 1 ? "pictures were" : "picture was"} made with AI. When you upload it and they look real, answer “Yes” to YouTube's question about altered or synthetic content.`) : null,
    F.show !== "photos" && !own.length ? el("p", { class: "hint" }, [f.clips && `${f.clips} moving clips`, f.ai && `${f.ai} AI pictures`, f.cartoon ? `${f.cartoon} cartoon scenes` : `${f.shots - f.clips - f.ai - f.drawn} photos`].filter(Boolean).join(", ") + "." + (["clips", "mixed"].includes(F.show) && !f.clips ? " No free clip fitted these words. Simple things have the most clips: rain, river, traffic, sea, animals. Your own videos work too." : "") + (F.show === "ai" && f.trouble ? ` ${f.trouble}` : "")) : null,
    f.drawn ? el("p", { class: "note" }, `${f.drawn} of ${f.shots} pictures are drawn backgrounds, because no free photo fitted. Simple English words under “Show pictures of” help most, or use your own photos and videos.`) : null,
    F.claims.length ? el("div", { class: "note" }, el("b", {}, "Check these facts before you publish"), el("ul", { lang: F.language, dir: "auto" }, F.claims.map((c) => el("li", {}, c)))) : null,
    el("label", {}, el("span", {}, "Description for YouTube, with the credits"), text),
    el("div", { class: "row" }, copy, el("a", { class: "button", href: URL.createObjectURL(new Blob([f.srt], { type: "application/x-subrip" })), download: `${name}.srt` }, "Save the subtitles")),
    again(f, leave),
    el("div", { class: "row" }, el("button", { type: "button", onclick: () => { leave(); form("#words"); } }, "Change the words"),
      backButton(leave),
      el("button", { type: "button", onclick: () => { leave(); own = []; set({ first: null, title: "", text: "", topic: "", pictures: "", claims: [], sources: [] }); form(); } }, "Make another"))), keptRow());
  saved = false;
  head.focus({ preventScroll: true });
  scrollTo({ top: 0 });
  say("Your video is ready.");
}

form();
if (["localhost", "127.0.0.1"].includes(location.hostname)) Object.assign(globalThis, { F, set, form, film: () => film }); // for testing on this computer
