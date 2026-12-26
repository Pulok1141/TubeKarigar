"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/** Build an element. Text always goes in as text, never as HTML. */
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "class") n.className = v;
    else if (k === "vars") for (const [a, b] of Object.entries(v)) n.style.setProperty(a, b);
    else if (k in n && k !== "list") n[k] = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  n.append(...kids.flat().filter((x) => x != null && x !== false));
  return n;
}

async function api(path, body, method) {
  const opt = { headers: { "X-TubeKarigar": "1" }, method: method || (body === undefined ? "GET" : "POST") };
  if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opt);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || "That did not work."), { shown: true });
  return d;
}

let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 5500);
}

/** A problem is written beside the button it belongs to, and stays there until the next try. */
function problem(button, text) {
  const host = button.closest(".actions") || button;
  const old = host.nextElementSibling;
  if (old && old.classList.contains("problem")) old.remove();
  if (!text) return;
  if (!button.isConnected) { toast(text); return; }
  host.after(el("p", { class: "problem", role: "alert" }, text, /Setup/.test(text) && $("#view-setup").hidden ? el("a", { href: "#setup" }, "Open Setup") : null));
}

/** Run an action from a button: it cannot be pressed twice, and a failure is always explained. */
async function act(button, work, busy) {
  const before = button.textContent;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  if (busy) button.textContent = busy;
  problem(button);
  try { return await work(); }
  catch (e) {
    if (!e.shown && !(e instanceof TypeError)) console.error(e);
    problem(button, e.shown ? e.message : e.name === "NotAllowedError" ? "This browser blocked the sound. Press again." : "TubeKarigar is not answering. Is its window still open?");
  }
  finally { button.disabled = false; button.removeAttribute("aria-busy"); if (busy && button.textContent === busy) button.textContent = before; }
}

const S = { state: null, choices: null, job: null, open: null, health: null, stopping: null, fresh: 0 };
const time = (sec) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
const size = (b) => (b < 1e6 ? "under 1 MB" : b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`);
const active = (j) => j && (j.status === "queued" || j.status === "running");
const drawn = {};
/** Redraw a part of the page only when what it shows has really changed. */
function draw(host, key, data, make) {
  const sig = JSON.stringify(data);
  if (drawn[key] === sig && host.childNodes.length) return false;
  drawn[key] = sig;
  const focused = host.contains(document.activeElement);
  host.replaceChildren(...[make()].flat().filter(Boolean));
  if (focused && document.activeElement === document.body) {  // the pressed button is gone: carry on from the new heading
    const next = $("h1, h2, h3, button", host);
    if (next) { if (!next.matches("button")) next.tabIndex = -1; next.focus({ preventScroll: true }); }
  }
  return true;
}

const still = matchMedia("(prefers-reduced-motion: reduce)");
/** Change the page with a soft cross-fade, where the browser can. */
function swap(change) {
  if (document.startViewTransition && !still.matches && !document.hidden) document.startViewTransition(change); else change();
}
let shown = null;
/** The entrance runs once for each new view, not on every small update. */
const entrance = (key) => { const isNew = shown !== key; shown = key; return isNew ? "enter" : ""; };

/* ------------------------------------------------------------------ studio */

const STEPS = [["script", "Script"], ["voice", "Voice"], ["pictures", "Pictures"], ["render", "Video"]];
const DOING = { script: "Preparing the script", voice: "Recording the voice", pictures: "Finding pictures", render: "Making the video" };

/** What is typed in the form. It is kept in this browser, so a closed tab never loses a script. */
const blank = { mode: "", topic: "", kind: "explain", short: 45, long: 240, title: "", text: "", pictures: "", format: "short", language: "", voice: "", claims: [], sources: [], facts: [], chat: null, own: [], show: "photos", look: "photo", wishes: "" };
const F = { ...blank };
try { Object.assign(F, JSON.parse(localStorage.getItem("draft") || "{}")); } catch { /* private window */ }
const keep = () => { try { localStorage.setItem("draft", JSON.stringify(F)); } catch { /* private window */ } };
const set = (changes) => { Object.assign(F, changes); keep(); };
let picked = false;  // the language was chosen by hand for the text that is there now
const tongue = (id = F.language) => S.choices.languages.find((l) => l.id === id) || S.choices.languages.find((l) => l.id === "en");
const voicesOf = (id) => S.choices.voices.filter((v) => v.language === id);

function studio() {
  const v = $("#view-studio");
  if (!v.childNodes.length) v.append(el("div", { id: "now" }), el("div", { id: "videos", class: "videos" }));
  const job = S.job;
  Loom.busy(Boolean(active(job)));
  if (!job) {
    settle();
    draw($("#now"), "now", ["new", F.mode, F.language, F.format, F.show, S.state.writers.length > 0, S.state.painter, S.state.clip_keys, S.state.offline.ready, S.fresh, F.own.map((o) => o.file)], newVideo);
  } else if (job.ready) {
    draw($("#now"), "now", ["done", job.id, job.finished, job.checks, job.shots.length], () => finished(job));
    patchPublish(job);
  } else {
    draw($("#now"), "now", ["work", job.id, job.title], () => working(job));
    update(job);
  }
  $("#videos").hidden = !S.state.jobs.length;
  draw($("#videos"), "videos", [S.state.jobs.map((j) => [j.id, j.status, j.ready, j.title, j.upload && [j.upload.status, j.upload.video]]), job && job.id], videoList);
}

/** Sensible first choices: the language of this browser, the voice used last time. */
function settle() {
  const known = (id) => S.choices.languages.some((l) => l.id === id);
  if (!known(F.language)) {
    F.language = [S.state.settings.video_language, ...homes(), "en"].find(known);
  }
  if (!voicesOf(F.language).some((v) => v.id === F.voice)) F.voice = S.state.settings.voices[F.language] || voicesOf(F.language)[0].id;
  F.mode ||= S.state.writers.length ? "topic" : "words";
  if (!S.choices.shows.some((s) => s.id === F.show)) F.show = "photos";
  if (!S.choices.looks.some((s) => s.id === F.look)) F.look = "photo";
}

const pickOne = (label, options, value, onchange, props = {}) => el("label", {}, el("span", {}, label), el("select", { ...props, onchange: (e) => onchange(e.target.value) },
  options.map(([k, text, off]) => el("option", { value: k, selected: String(k) === String(value), disabled: off }, text))));

function newVideo() {
  const lang = tongue(), topic = F.mode === "topic", can = S.state.writers.length > 0;
  const redraw = (id) => { studio(); const n = $(id); if (n) n.focus(); };
  const radio = (name, id, text, cls) => el("label", { class: cls || id }, el("input", { type: "radio", name, value: id, checked: F[name] === id, id: `${name}-${id}`,
    onchange: () => { set({ [name]: id }); redraw(`#${name}-${id}`); } }), el("span", {}, text));
  const flow = { dir: lang.rtl ? "rtl" : "auto", lang: lang.id, spellcheck: false };
  const follow = (e) => { // the language follows the letters, unless it was chosen for this very text
    const box = e.target, at = [box.selectionStart, box.selectionEnd, box.scrollTop], here = navigator.languages.map((l) => l.toLowerCase().split("-")[0]);
    if (box.value.trim().length < 2) picked = false;
    const to = picked || e.isComposing ? F.language : languageOf(box.value, F.language, here);
    if (to === F.language || !voicesOf(to).length) return;
    hush();
    set({ language: to, voice: "" });
    redraw(`#${box.id}`);
    const now = $(`#${box.id}`);
    now.setSelectionRange(at[0], at[1]);
    now.scrollTop = at[2];
    toast(`Language changed to ${tongue().name}, to match your words.`);
  };
  const typed = (key, more) => (e) => { set({ [key]: e.target.value }); preview(); if (more) more(); if (key === "text" || key === "topic") follow(e); };
  const tally = el("p", { class: "soft small num", id: "tally" });
  const count = () => { tally.textContent = howLong(); };

  const send = () => ({ mode: F.mode, format: F.format, voice: F.voice, topic: F.topic, kind: F.kind, seconds: F[F.format], title: F.title, text: F.text, pictures: F.pictures, claims: F.claims, sources: F.sources, show: F.show, look: F.look, wishes: F.wishes, own: F.own });
  const go = el("button", { class: "go", type: "submit" }, "Make the video");
  const read = topic && can && F[F.format] <= 360 ? el("button", { type: "button", onclick: () => act(read, async () => written(await api("/api/script", send())), "Writing, up to a minute…") }, "Show me the script first") : null;  // a long script is written while its video is made

  const written = (r) => {
    set({ mode: "words", title: r.title, text: r.text, claims: r.claims, sources: r.sources, pictures: "" });
    swap(() => { studio(); $("#words").focus({ preventScroll: true }); });
    toast(`Written by ${r.writer}. Change anything you like, then make the video.`);
  };
  const chat = () => ownChat({ open: F.chat ?? !can, toggled: (open) => set({ chat: open }), limit: F[F.format] > S.choices.chat_most ? `A chat can write up to ${S.choices.chat_most / 60} minutes in one answer. Choose a shorter length for this way.` : "",
    request: async () => { const r = await api("/api/chat/request", send()); set({ facts: r.facts }); return r.request; },
    answer: async (answer) => written(await api("/api/chat/answer", { ...send(), answer, facts: F.facts })) });
  const wishes = (label, placeholder) => el("label", {}, el("span", {}, label), el("textarea", { id: "wishes", rows: 2, maxLength: 600, value: F.wishes, dir: "auto", placeholder, oninput: (e) => set({ wishes: e.target.value }) }));
  const about = topic ? [
    el("label", {}, el("span", {}, "What is it about?"), el("textarea", { id: "topic", rows: 3, maxLength: 400, value: F.topic, ...flow, oninput: typed("topic"),
      placeholder: "Anything: how black holes form, five ways to save money, a story about a brave fox…" })),
    el("div", { class: "choices two" },
      pickOne("Kind of video", S.choices.kinds.map((k) => [k.id, k.name]), F.kind, (v) => { set({ kind: v }); if (v === "own") $("#wishes").focus(); }),
      pickOne("Length", S.choices.lengths[F.format].map((s) => [s, s < 120 ? `${s} seconds` : s < 3600 ? `${s / 60} minutes` : s === 3600 ? "1 hour" : `${s / 3600} hours`]), F[F.format], (v) => { set({ [F.format]: Number(v) }); redraw("#length"); }, { id: "length" })),
    wishes("Your own idea for it", "Optional: who it is for, how it should feel, what must be in it. For example: funny, for teenagers, begins with a question, a grandmother tells it")]
    : [
      el("label", {}, el("span", {}, "Title"), el("input", { type: "text", id: "title", maxLength: 100, value: F.title, ...flow, oninput: typed("title"), placeholder: "Empty: your first sentence is used" })),
      el("label", {}, el("span", {}, "The words to speak"), el("textarea", { id: "words", rows: 9, maxLength: 110000, value: F.text, ...flow, "aria-describedby": "tally",
        oninput: typed("text", count), placeholder: "Paste or write anything: a story, a lesson, news, a poem, an advert for your shop…" })),
      tally,
      F.claims.length ? el("div", { class: "message" }, el("h3", {}, "Facts to check yourself"), el("ul", { lang: lang.id, dir: "auto" }, F.claims.map((c) => el("li", {}, c)))) : null,
      el("label", {}, el("span", {}, "Show pictures of"), el("input", { type: "text", id: "pictures", maxLength: 200, value: F.pictures, oninput: typed("pictures"),
        placeholder: can ? "Empty: chosen for you. Or: coffee beans, busy café" : "In English works best: coffee beans, busy café, morning street" })),
      el("details", { class: "more" }, el("summary", {}, "Choose pictures and headings for each part"), el("p", {}, "Put these on a line of their own, above the part they belong to:"),
        el("p", {}, el("code", {}, "[old boat, river]"), " shows these pictures from here on"), el("p", {}, el("code", {}, "# Life on the river"), " shows these words at the top of the screen"))];

  const names = el("details", { class: "more" }, el("summary", {}, "Does the voice say a name wrong?"), el("p", {}, "Write it the way it sounds, one on each line. The screen keeps your spelling, and Listen lets you check it."),
    el("textarea", { id: "aloud", rows: 3, maxLength: 12000, value: S.state.settings.aloud[lang.id] || "", spellcheck: false, dir: "auto", "aria-label": "How names should sound", placeholder: "Worcester = Wooster",
      onchange: async (e) => {
        try { S.state.settings = (await api("/api/settings", { aloud: { [lang.id]: e.target.value } })).settings; toast("Saved for every video in this language."); }
        catch (x) { toast(x.shown ? x.message : "TubeKarigar is not answering."); }
      } }));

  const files = el("input", { type: "file", id: "own-files", accept: "image/*,video/*,.mkv", multiple: true, class: "sr", tabIndex: -1, onchange: () => act(mine, () => takeFiles([...files.files].slice(0, 200), mine)) });
  const mine = el("button", { type: "button", id: "own", onclick: () => files.click() }, F.own.length ? "Choose other files" : "Use my own photos or videos");

  count();
  const enter = entrance("new");
  const listen = el("button", { type: "button", id: "listen", onclick: () => hear(listen) }, "Listen");
  return el("div", { class: "stage" },
    el("div", { class: enter },
      el("h1", {}, "Make a video about anything"),
      el("p", { class: "lead" }, "Type a topic, or bring your own words. You get a finished video with a natural voice, photos or moving clips, and captions, ready for you to approve."),
      el("form", { class: "dock", onsubmit: (e) => { e.preventDefault(); act(go, async () => {
        const r = await api("/api/videos", send());
        S.open = r.id;
        await refresh();
        scrollTo({ top: 0 });
      }, "Starting…"); } },
      el("fieldset", { class: "modes" }, el("legend", { class: "sr" }, "How to begin"), el("div", { class: "shape plain" }, radio("mode", "topic", "Write it for me"), radio("mode", "words", "My own words"))),
      about,
      el("div", { class: "choices" },
        el("fieldset", {}, el("legend", { class: "label" }, "Shape"), el("div", { class: "shape" }, radio("format", "short", "Short"), radio("format", "long", "Normal"))),
        finder({ id: "language", label: "Language", hint: `Search ${S.choices.languages.length} languages or a country`, options: languageEntries(S.choices.languages, S.choices.voices), value: F.language,
          onchange: (v) => { hush(); set({ language: v, voice: "" }); picked = Boolean(F.text || F.topic); redraw("#language"); } }),
        el("div", { class: "voice" }, finder({ id: "voice", label: "Voice", hint: "Search a name, woman, man or a country", value: F.voice,
          options: voiceEntries(S.choices.languages, S.choices.voices.map((v) => ({ ...v, off: v.offline && !S.state.offline.ready })), F.language),
          onchange: (v) => { // a voice of another language brings its language along
            hush();
            const to = S.choices.voices.find((x) => x.id === v).language, moved = to !== F.language;
            set({ voice: v, language: to });
            if (moved) { picked = Boolean(F.text || F.topic); redraw("#voice"); }
          } }), listen)),
      el("fieldset", {}, el("legend", { class: "label" }, "What to show"), el("div", { class: "shape plain many" }, S.choices.shows.map((s) => radio("show", s.id, s.name)))),
      F.show === "ai" ? el("div", { class: "choices" }, pickOne("Look of the pictures", S.choices.looks.map((l) => [l.id, l.name]), F.look, (v) => set({ look: v }), { id: "look" })) : null,
      F.show === "ai" && !topic && can ? wishes("What the pictures should be like", "Optional: the hero is a small red robot, always at night, rainy streets") : null,
      F.show === "ai" && !S.state.painter ? el("p", { class: "hint" }, `Without a key, an AI makes ${S.choices.keyless} pictures for one video, about one a minute, with the small mark of pollinations.ai. Its rules ask you to check the licence before you earn money with them. With `, el("a", { href: "#setup" }, "a free Cloudflare key"), " there is no mark, every shot gets its own picture, and they may be used commercially.") : null,
      (F.show === "clips" || F.show === "mixed") && !S.state.clip_keys ? el("p", { class: "hint" }, "Without a key, clips come from Wikimedia Commons and NASA, which have few of them. Where none fits, a photo is shown. ", el("a", { href: "#setup" }, "A free Pixabay key"), " adds a great many.") : null,
      F.show === "cartoon" ? el("p", { class: "hint" }, "Drawn and moved by TubeKarigar itself, without a key. Each drawing pops in when its word is spoken.") : null,
      el("div", { class: "mine" }, el("div", { class: "actions" }, mine, F.own.length ? el("button", { type: "button", onclick: () => { set({ own: [] }); redraw("#own"); } }, "Remove them") : null, files),
        F.own.length ? el("p", { class: "soft small", id: "own-list" }, `${F.own.length === 1 ? "1 file of yours" : `${F.own.length} files of yours`}, shown first and in this order: ${F.own.slice(0, 6).map((o) => o.name).join(", ")}${F.own.length > 6 ? "…" : ""}. A video plays on from shot to shot, without its sound.`) : null),
      names,
      topic && !can ? el("p", { class: "hint" }, "Two free ways to get the script. ", el("a", { href: "#setup" }, "Add a free writing key once"), " (two minutes, no bank card), and every video needs one press. Or let your own chat write it:")
        : el("div", { class: "actions" }, go, read),
      topic ? chat() : null)),
    el("div", { class: `phone ${enter && "arrive"}`, id: "preview" }, sample(F.language, F.mode === "topic" ? F.topic : F.text || F.title)));
}

/** Your own photos, turned upright and without the place where they were taken, and videos as they are. They are copied into the folder of this app. */
async function takeFiles(chosen, button) {
  const good = [], lost = [];
  for (const [n, f] of chosen.entries()) {
    button.textContent = `Copying file ${n + 1} of ${chosen.length}…`;
    const film = f.type.startsWith("video/") || /\.(mp4|mov|m4v|webm|mkv|avi)$/i.test(f.name);
    try {
      let body = f;
      if (!film) {
        const image = await createImageBitmap(f, { imageOrientation: "from-image" }), k = Math.min(1, 3840 / Math.max(image.width, image.height)), c = el("canvas", { width: Math.round(image.width * k), height: Math.round(image.height * k) }), x = c.getContext("2d");
        x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height);
        x.drawImage(image, 0, 0, c.width, c.height);
        image.close();
        body = await new Promise((ok) => { c.toBlob(ok, "image/jpeg", 0.93); });
      }
      const r = await fetch(`/api/own?${new URLSearchParams({ name: f.name, film: film ? 1 : 0 })}`, { method: "POST", headers: { "X-TubeKarigar": "1", "Content-Type": "application/octet-stream" }, body });
      const d = await r.json().catch(() => ({}));
      if (r.ok) good.push(d); else lost.push(d.error || `“${f.name}” could not be copied.`);
    } catch (e) { lost.push(e instanceof TypeError ? `“${f.name}” could not be copied. Is the window of TubeKarigar still open?` : `“${f.name}” is not a photo that can be opened here.`); }
  }
  if (good.length) set({ own: good });
  studio();
  $("#own").focus({ preventScroll: true });
  if (lost.length) problem($("#own"), lost.length === 1 ? lost[0] : `${lost.length} files could not be used. ${lost[0]}`);
}

/** Roughly how long the text takes to say. */
function howLong() {
  const said = F.text.split("\n").filter((l) => !/^\s*(\[.*\]|#.*)\s*$/.test(l)).join(" ").replace(/\s+/g, " ").trim();
  if (!said) return "Any length, from one sentence to 100,000 letters. That is about two hours.";
  const sec = said.length / ({ zh: 4.4, ja: 6.2, ko: 7 }[F.language] || 14.5);
  return `${said.length.toLocaleString("en")} letters, about ${sec < 90 ? `${Math.max(1, Math.round(sec))} seconds` : `${(sec / 60).toFixed(1)} minutes`} long.${F.format === "short" && sec > 175 ? " A Short can be 3 minutes at most: choose Normal." : ""}`;
}

let player;
function hush() { if (player) { player.pause(); player = null; } const b = $("#listen"); if (b) b.textContent = "Listen"; }
async function hear(button) {
  if (player) { hush(); return; }
  await act(button, async () => {
    const r = await api(`/api/voices/${F.voice}/sample`, { text: F.mode === "words" ? F.text.replace(/^\s*(\[.*\]|#.*)\s*$/gm, "").trim() : "" });
    player = new Audio(r.url);
    player.addEventListener("ended", hush);
    await player.play();
  }, "Getting it…");
  if (player) button.textContent = "Stop";
}

function wordsOf(text, language) {
  const l = tongue(language);
  const bare = text.replace(/^\s*(\[.*\]|#+)\s*/gm, " ").trim();
  if (l.spaces) return bare.split(/\s+/).filter(Boolean);
  if (!Intl.Segmenter) return [bare];
  return [...new Intl.Segmenter(l.id, { granularity: "word" }).segment(bare)].map((s) => s.segment).filter((s) => s.trim());
}

/** The empty phone speaks your own words, lit one by one, the way finished captions look. */
function sample(language, text = "") {
  const l = tongue(language);
  let words = wordsOf(text, language), size = 0;
  if (!words.length) words = wordsOf(l.hello, language);
  words = words.filter((w) => { size += w.length + 1; return size < 34 || size === w.length + 1; }).slice(0, l.spaces ? 5 : 12).map((w) => el("b", {}, w.slice(0, 18)));
  const box = el("div", { class: "sample", lang: language, dir: l.rtl ? "rtl" : "ltr" }, el("p", {}, words.flatMap((w) => (l.spaces ? [w, " "] : [w]))));
  let i = 0;
  const step = () => {
    if (!box.isConnected && i) return;
    words.forEach((w, k) => w.classList.toggle("on", k === i % (words.length + 2)));
    i += 1;
    setTimeout(step, 420);
  };
  if (still.matches) words[Math.min(1, words.length - 1)].classList.add("on");
  else setTimeout(step, 50);
  return box;
}

let previewTimer;
function preview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => { const p = $("#preview"); if (p) p.replaceChildren(sample(F.language, F.mode === "topic" ? F.topic : F.text || F.title)); }, 350);
}

/** Put a finished video's words back into the form, to change them and make it again. */
function reuse(job) {
  set({ mode: "words", title: job.title, text: job.text, claims: job.claims, sources: job.sources, own: job.own || [], pictures: "", language: job.language, format: job.format, voice: "" });
  S.fresh = Date.now();
  openJob(null);
}

/** The language that is offered first for a second version: the last one, one of this computer, or a widely spoken one. */
const homes = () => [Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Dhaka" ? "bn" : null, ...navigator.languages.map((l) => l.toLowerCase().split("-")[0]).map((l) => (l === "no" || l === "nn" ? "nb" : l === "tl" ? "fil" : l))];
const elsewhere = (job) => [S.elsewhere, ...homes(), "en", "es", "hi"].find((l) => l && l !== job.language && voicesOf(l).length);
function again(job) {
  const make = async (what) => { S.open = (await api(`/api/jobs/${job.id}/version`, what)).id; await refresh(); scrollTo({ top: 0 }); };
  const voice = (l) => { S.elsewhere = l; return S.state.settings.voices[l] || voicesOf(l).find((v) => !v.offline).id; };
  return onceMore({ tall: job.format === "short", seconds: (job.voice || {}).duration || 0, value: elsewhere(job), can: S.state.writers.length > 0,
    languages: languageEntries(S.choices.languages, S.choices.voices).filter((l) => l.value !== job.language),
    shape: () => make({ format: job.format === "short" ? "long" : "short" }), translate: (l) => make({ voice: voice(l) }),
    request: async (l) => (await api(`/api/jobs/${job.id}/translation`, { voice: voice(l) })).request, answer: (l, text) => make({ voice: voice(l), answer: text }) });
}

function reel(job, onpick) {
  const total = job.shots.reduce((a, s) => a + s.end - s.start, 0) || 1;
  return el("div", { class: "reel", role: "group", "aria-label": "Shots" }, job.shots.map((s, i) => el("button", {
    type: "button", class: onpick ? "ready" : "", disabled: !onpick, vars: { "--w": ((s.end - s.start) / total).toFixed(4), "--i": i },
    "aria-label": `Shot ${i + 1}: ${s.picture.title}`, onclick: () => onpick && onpick(s), "data-shot": i },
  el("img", { src: `/media/${job.id}/${s.small}`, alt: "", loading: "lazy" }))));
}

function working(job) {
  const enter = entrance(`work ${job.id}`);
  return [
    el("div", { class: `stage ${job.format === "long" ? "wide" : ""}` },
      el("div", { class: enter },
        el("h1", {}, el("span", { id: "doing" })),
        el("p", { class: "lead", lang: job.language, dir: "auto" }, job.title),
        el("ol", { class: "steps", id: "steps" }, STEPS.map(([k, name]) => el("li", { "data-step": k }, el("strong", {}, name), el("small", { class: "num" })))),
        el("div", { class: "weave", id: "bar", role: "progressbar", "aria-label": "Progress", "aria-valuemin": 0, "aria-valuemax": 100 }, el("canvas", { id: "cloth" })),
        el("div", { id: "trouble" }),
        el("div", { class: "actions", id: "job-actions" })),
      el("div", { class: `phone ${job.format === "long" ? "flat" : ""}`, id: "screen" })),
    el("div", { id: "reel" })];
}

function note(job, name, st) {
  const p = job.progress;
  if (st.status === "running" && p && p.step === name) {
    if (name === "script") return { translating: p.total > 1 ? `Translating, ${p.done + 1} of ${p.total}` : "Translating", facts: "Looking up facts", writing: "Writing", review: "Checking every sentence" }[p.text] || "";
    if (name === "voice") return `Sentence ${Math.min(p.done + 1, p.total || 1)} of ${p.total || "…"}, ${p.text}`;
    if (name === "pictures" && p.text === "ideas") return "Thinking of pictures";
    if (name === "pictures" && p.text === "clips") return p.done ? `Clip ${Math.min(p.done, p.total)} of ${p.total}` : "Searching for clips";
    if (name === "pictures" && p.text === "cartoon") return `Cartoon scene ${Math.min(p.done + 1, p.total)} of ${p.total}`;
    if (name === "pictures" && p.text === "ai") return `AI picture ${Math.min(p.done + 1, p.total)} of ${p.total}`;
    if (name === "pictures") return p.total ? `Picture ${Math.min(p.done + 1, p.total)} of ${p.total}` : "";
    if (name === "render") return { shot: `Shot ${p.done + 1} of ${p.total}`, sound: "Mixing the sound", join: "Joining the shots", check: "Checking the result" }[p.text] || "";
  }
  if (st.status === "done") return st.note;
  return "";
}

function update(job) {
  const failed = job.status === "failed", stopped = job.status === "stopped";
  const now = STEPS.find(([k]) => job.steps[k].status === "running");
  const text = failed ? "This video needs a hand" : stopped ? "Stopped" : job.status === "queued" ? "Waiting to start" : now ? DOING[now[0]] : "Working";
  if ($("#live").textContent !== text) $("#live").textContent = text;
  draw($("#doing"), "doing", [text, failed || stopped], () => (failed || stopped ? document.createTextNode(text) : el("span", { class: "lit" }, text)));
  for (const [k] of STEPS) {  // changed in place, so each step can move smoothly into its next state
    const st = job.steps[k], li = $(`#steps [data-step=${k}]`), small = $("small", li), says = note(job, k, st) || "";
    li.className = st.status === "running" && !active(job) ? "failed" : st.status;
    if (small.textContent !== says) small.textContent = says;
  }
  const weight = { script: 2, voice: 20, pictures: 18, render: 60 };
  let p = 0;
  for (const [k, w] of Object.entries(weight)) {
    if (job.steps[k].status === "done") p += w;
    else if (job.progress && job.progress.step === k && job.progress.total) p += w * Math.min(1, job.progress.done / job.progress.total);
  }
  Loom.progress(p / 100);
  $("#bar").setAttribute("aria-valuenow", Math.round(p));
  if (active(job)) document.title = `${Math.round(p)}%, TubeKarigar`;
  draw($("#trouble"), "trouble", [job.error], () => (job.error ? el("div", { class: "message bad", role: "alert" }, el("h3", {}, "What went wrong"), el("p", {}, job.error)) : null));
  if (!active(job)) S.stopping = null;
  draw($("#job-actions"), "job-actions", [job.id, job.status, S.stopping], () => {
    if (S.stopping === job.id) return el("button", { type: "button", disabled: true, "aria-busy": "true" }, "Stopping…");
    if (active(job)) {
      const b = el("button", { type: "button", onclick: () => act(b, async () => { await api(`/api/jobs/${job.id}/stop`, {}); S.stopping = job.id; await refresh(); }) }, "Stop");
      return b;
    }
    const again = el("button", { class: "go", type: "button", onclick: () => act(again, async () => { await api(`/api/jobs/${job.id}/retry`, {}); await refresh(); }, "Continuing…") }, "Continue");
    return [again, job.text ? el("button", { type: "button", onclick: () => reuse(job) }, "Change the words") : null, el("button", { type: "button", onclick: () => openJob(null) }, "Start a new one")];
  });
  const shot = job.progress && job.progress.step === "render" ? job.progress.done : -1;
  draw($("#reel"), "reel", [job.shots.map((s) => s.small)], () => (job.shots.length ? reel(job) : null));
  $$("#reel button").forEach((b, i) => { b.classList.toggle("ready", i < shot || shot >= job.shots.length); b.classList.toggle("now", i === shot); });
  const pic = job.shots[Math.max(0, Math.min(shot, job.shots.length - 1))];
  onScreen(pic ? `/media/${job.id}/${pic.medium || pic.small}` : "", () => (pic ? el("div", { class: "drift" }, el("img", { src: `/media/${job.id}/${pic.medium || pic.small}`, alt: pic.picture.title })) : sample(job.language, job.title)));
}

/** The new picture fades in over the old one. */
function onScreen(key, make) {
  const host = $("#screen");
  if (host.dataset.key === key) return;
  host.dataset.key = key;
  const old = [...host.children];
  host.append(make());
  setTimeout(() => old.forEach((n) => n.remove()), 1000);
}

function finished(job) {
  const src = `/media/${job.id}/final.mp4`;
  const video = el("video", { src, poster: `/media/${job.id}/poster.jpg`, controls: true, playsInline: true, preload: "metadata" });
  const strip = reel(job, (s) => { video.currentTime = s.start / 30 + 0.02; video.play(); });
  const where = el("span", { class: "soft small" }, "Press a shot to jump to it");
  video.addEventListener("timeupdate", () => {
    const f = video.currentTime * 30;
    const i = job.shots.findIndex((s) => f >= s.start && f < s.end);
    $$("button", strip).forEach((b, k) => b.classList.toggle("now", k === i));
    if (i >= 0) where.textContent = `Shot ${i + 1}: “${job.shots[i].picture.title}”`;
  });
  const seconds = Object.values(job.steps).reduce((a, s) => a + (s.seconds || 0), 0);
  const save = (name, text, cls) => el("a", { class: `button ${cls || ""}`, href: `/media/${job.id}/${name}?save=1`, download: "" }, text);
  const bad = (job.checks || []).filter((c) => !c.ok);
  const v = job.voice || {};
  const folder = el("button", { type: "button", onclick: () => act(folder, () => api(`/api/jobs/${job.id}/folder`, {})) }, "Open folder");
  const look = el("button", { type: "button", onclick: () => act(look, async () => { await api(`/api/jobs/${job.id}/retry`, { again: "pictures" }); await refresh(); }, "Looking…") }, "Look for pictures again");
  return [
    el("div", { class: `stage ${job.format === "long" ? "wide" : ""}` },
      el("div", { class: entrance(`done ${job.id}`) },
        el("h1", { class: job.title.length > 42 ? "long" : "", lang: job.language, dir: "auto" }, job.title),
        el("p", { class: "lead" }, bad.length ? "The video is made, but the final check found something to look at."
          : `Ready to watch. ${time(v.duration || 0)} long, made in ${time(seconds)} minutes.`),
        el("div", { class: "actions" }, save("final.mp4", "Save video", "go"), job.audio ? save("audio.mp3", "Save audio") : null, save("captions.srt", "Save subtitles"), folder),
        v.tried && v.tried.length ? el("div", { class: "message" }, el("h3", {}, `${v.name} spoke this one`),
          el("p", {}, `${v.tried.map((t) => t.why).join(" ")} The next voice was used for the whole video.`)) : null,
        job.drawn ? el("div", { class: "message" }, el("h3", {}, `${job.drawn} shot${job.drawn > 1 ? "s use" : " uses"} a drawn background`),
          el("p", {}, `No fitting free photo could be fetched. ${Object.values(job.trouble).join(" ")}`), el("div", { class: "actions" }, look)) : null,
        job.ai ? el("div", { class: "message" }, el("h3", {}, `${job.ai} picture${job.ai > 1 ? "s were" : " was"} made with AI`),
          el("p", {}, "When you upload it and they look real, answer “Yes” to YouTube's question about altered or synthetic content.", job.trouble["AI pictures"] ? ` ${job.trouble["AI pictures"]} The other shots show photos.` : "")) : null,
        !job.ai && job.trouble["AI pictures"] ? el("div", { class: "message" }, el("h3", {}, "No AI pictures this time"), el("p", {}, `${job.trouble["AI pictures"]} Photos were used instead.`)) : null,
        job.claims.length ? el("div", { class: "next" }, el("h3", {}, "Facts to check yourself"),
          el("ul", { lang: job.language, dir: "auto" }, job.claims.map((c) => el("li", {}, c)))) : null,
        el("div", { class: "actions" }, el("button", { type: "button", onclick: () => { set({ topic: "", title: "", text: "", pictures: "", claims: [], sources: [] }); S.fresh = Date.now(); openJob(null); } }, "Make another"),
          job.text ? el("button", { type: "button", onclick: () => reuse(job) }, "Change the words") : null),
        again(job)),
      el("div", { class: `phone ${job.format === "long" ? "flat" : ""}` }, video)),
    el("div", {}, strip, el("div", { class: "reel-note" }, where)),
    el("section", { class: "publish", id: "publish", "aria-label": "Put it on YouTube" }),
    el("div", { class: "pair" },
      el("div", {}, el("h2", {}, "Final check"), el("ul", { class: "lines" }, (job.checks || []).map((c) =>
        el("li", {}, el("i", { class: `mark ${c.ok ? "" : "bad"}`, role: "img", "aria-label": c.ok ? "Passed" : "Needs a look" }), el("span", {}, c.name), el("span", { class: "num" }, c.text))))),
      el("div", {}, el("h2", {}, "Picture credits"), el("ul", { class: "credits", tabIndex: 0 }, job.shots.map((s) => el("li", {},
        s.picture.page ? el("a", { href: s.picture.page, target: "_blank", rel: "noreferrer" }, s.picture.title) : s.picture.title,
        ` by ${s.picture.author}, `, s.picture.licence_url ? el("a", { href: s.picture.licence_url, target: "_blank", rel: "noreferrer" }, s.picture.licence) : s.picture.licence))),
      el("div", { class: "actions" }, save("credits.txt", "Save credits"))))];
}

const STATUS = { queued: "Waiting", running: "Being made", review: "Ready to watch", failed: "Needs a hand", stopped: "Stopped" };
function videoList() {
  return [el("h2", {}, "Your videos"), el("div", { class: "grid" }, S.state.jobs.map((j) => el("button", {
    type: "button", class: `tile ${j.format}`, "aria-current": S.job && S.job.id === j.id ? "true" : null, onclick: () => openJob(j.id) },
  el("span", { class: "shot" }, j.ready ? el("img", { src: `/media/${j.id}/poster.jpg`, alt: "", loading: "lazy" }) : null),
  el("span", { lang: j.language, dir: "auto" }, j.title),
  el("small", {}, `${uploading(j) ? "Being uploaded" : j.upload && j.upload.video ? "On YouTube" : STATUS[j.status] || j.status}, ${new Date(j.created * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}`))))];
}

async function openJob(id) {
  S.open = id;
  S.job = null;
  if (id) await loadJob();
  swap(() => { studio(); scrollTo({ top: 0 }); });
}

async function loadJob() {
  if (!S.open) { S.job = null; return; }
  try { S.job = await api(`/api/jobs/${S.open}`); }
  catch (e) { if (e.shown) S.open = S.job = null; else throw e; }
}

/* ------------------------------------------------------------------ setup */

const CHIP = { works: "Works", bad_key: "Not accepted", limit: "Limit reached", offline: "Not tested", unknown: "Not tested" };

function setup() {
  const v = $("#view-setup");
  if (!v.childNodes.length) {
    v.append(el("div", { class: "setup" },
      el("div", { class: "enter" }, el("h1", {}, "Setup"),
        el("p", { class: "lead" }, "Everything works free of charge. For each key, press “Create”, copy it there, come back and press “Paste”. It is tested at once, encrypted on this laptop, and never shown again."),
        el("ul", { class: "can", id: "can" }), S.state.groups.map(group)),
      el("aside", { class: "enter" }, el("div", { id: "health" }), el("div", { id: "offline" }), el("div", { id: "space" }), el("div", { id: "limits" }), el("div", {}, preferences()))));
    loadHealth();
  }
  const works = (id) => S.state.groups.some((g) => g.services.some((s) => s.id === id && s.saved && s.test && s.test.state !== "bad_key"));
  const writer = ["gemini", "groq", "openrouter", "cloudflare", "anthropic", "openai"].some(works);
  const channel = S.state.channel;
  const phone = S.state.bot.name;
  draw($("#can"), "can", [writer, channel, phone], () => [
    [true, "Videos from your own words: ready now, no keys needed"],
    [writer, writer ? "Videos about any topic: ready" : "Videos about any topic: add one writing key. Gemini is the best first one"],
    [Boolean(channel && !channel.again), channel ? (channel.again ? "YouTube: Google asks you to connect again" : `YouTube: uploads to ${channel.name} after you approve`) : "YouTube: connect your channel, or save the video and upload it by hand"],
    [Boolean(phone), phone ? `Telegram: paired with ${phone}` : "Telegram: add a bot to order and approve videos from your phone"],
  ].map(([ok, t]) => el("li", {}, el("i", { class: `mark ${ok ? "" : "todo"}`, "aria-hidden": "true" }), el("span", {}, t))));
  for (const s of S.state.groups.flatMap((g) => g.services)) patchService(s);
  const o = S.state.offline;
  draw($("#offline"), "offline", [o], () => {
    const b = el("button", { type: "button", onclick: () => act(b, async () => { await api("/api/voices/offline", {}); await refresh(); }) }, o.status === "failed" ? "Try again" : "Install, 108 MB");
    return [el("h2", {}, "Offline voice"),
      el("p", { class: "soft small" }, o.ready ? "Installed. It is a backup for days without internet and sounds robotic, so the natural voices are always tried first."
        : "A backup Bangla voice for days without internet. It sounds robotic next to the natural voices."),
      !o.ready && o.status === "running" ? el("div", { class: "bar", vars: { "--p": o.total ? o.done / o.total : 0 } }, el("i")) : null,
      !o.ready && o.status === "running" ? el("p", { class: "small num" }, o.done < o.total ? `${size(o.done)} of ${size(o.total)}` : "Unpacking…") : null,
      o.status === "failed" ? el("p", { class: "answer bad_key" }, o.error) : null,
      !o.ready && o.status !== "running" ? el("div", { class: "actions" }, b) : null];
  });
  const lim = S.state.limits.openverse;
  $("#limits").hidden = !lim;
  if (lim) draw($("#limits"), "limits", [lim], () => [el("h2", {}, "Free limits today"),
    el("div", { class: "bar", vars: { "--p": lim.left / lim.limit } }, el("i")),
    el("p", { class: "small num" }, `Openverse: ${lim.left} of ${lim.limit} picture searches left`)]);
}

function group(g) {
  return el("div", { class: "group" }, el("h2", {}, g.title), el("p", {}, g.text), el("div", { class: "actions-list" }, g.services.map(service)));
}

function service(s) {
  const answer = el("p", { class: "answer", role: "status" });
  const say = (r) => { answer.className = `answer ${r.state || ""}`; answer.textContent = r.message || ""; };
  const save = el("button", { class: "go", type: "submit" }, "Test and save");
  const form = el("form", { autocomplete: "off", onsubmit: (e) => {
    e.preventDefault();
    say({});
    act(save, async () => {
      const body = {};
      for (const f of s.fields) {
        const input = form.elements[f.name];
        body[f.name] = f.kind === "json_file" ? (input.files[0] ? await input.files[0].text() : "") : input.value;
      }
      try {
        const r = await api(`/api/keys/${s.id}`, body);
        say(r);
        if (r.saved) form.reset();
        $$(".file span", form).forEach((x) => { x.textContent = "Choose the file"; });
        await refresh();
        const next = r.saved && $(`#linked-${s.id}`);  // the channel or the phone: the next press comes into view by itself
        if (next && $(".go", next)) { next.scrollIntoView({ block: "center" }); $(".go", next).focus({ preventScroll: true }); }
      } catch (e) { if (!e.shown) throw e; say({ state: "bad_key", message: e.message }); }
    }, "Testing…");
  } }, s.fields.map((f) => (f.kind === "json_file"
    ? el("div", {}, el("span", { class: "label" }, f.label), el("label", { class: "button file" }, el("span", {}, "Choose the file"),
      el("input", { type: "file", name: f.name, accept: ".json,application/json", "aria-label": f.label,
        onchange: (e) => { e.target.previousSibling.textContent = e.target.files[0] ? e.target.files[0].name : "Choose the file"; } })))
    : f.kind === "choice" ? el("label", {}, el("span", {}, f.label), el("select", { name: f.name }, f.options.map(([k, text]) => el("option", { value: k, selected: k === f.now }, text))))
    : el("div", {}, el("label", {}, el("span", {}, f.label)), el("div", { class: "pasting" }, el("input", { type: f.secret ? "password" : "text", name: f.name, "aria-label": f.label, autocomplete: "off", spellcheck: false, required: !s.fields.some((x) => x.kind === "choice"),
        onpaste: () => setTimeout(() => { if (form.checkValidity()) form.requestSubmit(); }) }),  // Ctrl and V does the same as the button: paste, then test
      el("button", { type: "button", class: "by-button", "aria-label": `Paste the ${f.label}`, onclick: async (e) => {  // one press: paste, and test when nothing is missing
        try { form.elements[f.name].value = (await navigator.clipboard.readText()).trim(); }
        catch { form.elements[f.name].focus(); say({ state: "unknown", message: "This browser did not allow pasting by button. Click the field and press Ctrl and V." }); return; }
        if (form.checkValidity()) form.requestSubmit(); else (s.fields.map((x) => form.elements[x.name]).find((x) => !x.value) || e.target).focus();
      } }, s.fields.filter((x) => x.kind === "text").length > 1 ? `Paste the ${f.label}` : f.name === "token" ? "Paste my token" : "Paste my key"))))),
  el("div", { class: "actions" }, save));
  const open = s.steps.some((x) => x[1]) ? null : el("a", { class: "button go", href: s.link, target: "_blank", rel: "noreferrer" }, s.id === "pexels" ? "Open Pexels" : s.id === "telegram" ? "Create my free bot" : `Create my ${s.note ? "" : "free "}${s.name.replace(/ Workers AI| API$/, "")} key`);
  // a browser that never lets a page read what was copied gets no button that cannot work
  navigator.permissions?.query({ name: "clipboard-read" }).then((p) => {
    if (p.state === "denied") $$(".by-button", form).forEach((b) => { b.previousSibling.placeholder = "Click here, then press Ctrl and V"; b.remove(); });
  }).catch(() => {});
  const web = s.id === "telegram" ? el("p", { class: "small soft" }, "No Telegram on this computer? ", el("a", { href: "https://web.telegram.org/", target: "_blank", rel: "noreferrer" }, "Use it in the browser"), " and look for @BotFather.") : null;
  const again = el("button", { type: "button", onclick: () => act(again, async () => { say(await api(`/api/keys/${s.id}/test`, {})); await refresh(); }, "Testing…") }, "Test again");
  const remove = el("button", { type: "button", class: "quiet", onclick: () => act(remove, async () => {
    await api(`/api/keys/${s.id}`, {}, "DELETE"); say({}); await refresh(); toast(`${s.name} was removed from this laptop.`);
  }) }, "Remove");
  return el("details", { class: "service", "data-service": s.id, name: "service" },
    el("summary", {}, el("h3", {}, s.name), el("p", {}, s.why), el("span", { class: "chip" })),
    el("div", { class: "how" }, s.note ? el("p", { class: "answer unknown" }, s.note) : null, el("ol", {}, s.steps.map(([text, link]) => el("li", {}, text, link ? [" ", el("a", { href: link, target: "_blank", rel: "noreferrer" }, "Open that page")] : null))), open ? el("div", {}, open) : null, web, form, answer,
      el("div", { class: "actions saved" }, again, remove), el("div", { class: "linked", id: `linked-${s.id}`, hidden: true })));
}

function patchService(s) {
  const d = $(`[data-service=${s.id}]`);
  const st = s.saved && s.test ? s.test.state : null;
  const chip = $(".chip", d);
  const lead = s.id === "gemini" && !S.state.groups[0].services.some((x) => x.saved);
  chip.className = `chip ${st || (lead ? "first" : "")}`;
  chip.textContent = st ? CHIP[st] : lead ? "Add this first" : s.recommended ? "Recommended" : "Not added";
  $(".saved", d).hidden = !s.saved;
  $("form [type=submit]", d).className = s.saved ? "" : "go";  // one red button at a time: what comes next
  const a = $(".answer:not(.unknown)", d) || $("[role=status]", d);
  if (s.id === "youtube") patchChannel(s.saved);
  if (s.id === "telegram") patchPhone(s.saved);
  if (s.saved && s.test && !a.textContent) { a.className = `answer ${st}`; a.textContent = s.test.message; }
}

async function loadHealth(again) {
  S.health = await api(`/api/health${again ? "?again=1" : ""}`);
  const h = S.health;
  draw($("#health"), "health", [h.checks], () => {
    const b = el("button", { type: "button", onclick: () => act(b, () => loadHealth(true), "Checking…") }, "Check again");
    return [el("h2", {}, "This computer"), el("ul", { class: "lines" }, h.checks.map((c) => el("li", {},
      el("i", { class: `mark ${c.state === "ok" ? "" : c.state}`, role: "img", "aria-label": { ok: "Fine", warn: "Note", bad: "Problem" }[c.state] }), el("span", {}, c.name), el("span", {}, c.text)))),
    el("div", { class: "actions" }, b)];
  });
  const bad = h.checks.filter((c) => c.state === "bad").length;
  $("#nav-count").hidden = !bad;
  $("#nav-count").textContent = bad;
  draw($("#space"), "space", [h.disk], () => {
    const b = el("button", { type: "button", onclick: () => act(b, async () => {
      const r = await api("/api/clean", {}); toast(r.freed > 1e6 ? `${size(r.freed)} freed. Your videos were kept.` : "Nothing to clean up."); await loadHealth();
    }, "Cleaning…") }, "Clean up");
    return [el("h2", {}, "Disk space"), el("p", { class: "small num" }, `Used by your videos and settings: ${size(h.disk.used)}. Free: ${size(h.disk.free)}.`),
      el("p", { class: "soft small" }, "Cleaning up deletes working files of finished videos. The videos themselves stay."), el("div", { class: "actions" }, b)];
  });
}

function preferences() {
  const save = (k, read) => async (e) => {
    try { S.state.settings = (await api("/api/settings", { [k]: read(e.target) })).settings; toast("Saved."); }
    catch (x) { toast(x.shown ? x.message : "TubeKarigar is not answering."); e.target.value = S.state.settings[k]; }
  };
  const s = S.state.settings;
  return [el("h2", {}, "Preferences"),
    el("label", {}, el("span", {}, "Creator name"), el("input", { type: "text", value: s.creator_name, maxLength: 80, onchange: save("creator_name", (t) => t.value) })),
    el("label", { class: "tick" }, el("input", { type: "checkbox", checked: s.made_with, onchange: save("made_with", (t) => t.checked) }), el("span", {}, "Add “Made with TubeKarigar” to the credits")),
    el("label", {}, el("span", {}, "Your email or website, for Wikimedia (optional)"), el("input", { type: "text", value: s.contact, maxLength: 120, inputMode: "email", autocomplete: "off", "aria-describedby": "contact-why",
      onchange: save("contact", (t) => t.value.trim()) })),
    el("p", { class: "soft small", id: "contact-why" }, "Wikimedia answers 200 photo searches a minute to people who say how to reach them, and 10 to others. It is sent to Wikimedia only."),
    el("p", { class: "soft small next" }, `TubeKarigar ${S.state.version}. Developer: ${S.state.author}`)];
}

/* ------------------------------------------------------------------ page */

function theme() {
  const root = document.documentElement, b = $("#theme");
  const dark = () => root.dataset.theme !== "light";
  const label = () => { b.textContent = dark() ? "Light" : "Dark"; b.setAttribute("aria-label", `Switch to ${dark() ? "light" : "dark"} colours`); };
  b.addEventListener("click", () => swap(() => { root.dataset.theme = dark() ? "light" : "dark"; try { localStorage.setItem("theme", root.dataset.theme); } catch { /* private window */ } label(); }));
  label();
}

function route() {
  const view = location.hash === "#setup" ? "setup" : "studio";
  $("#view-studio").hidden = view !== "studio";
  $("#view-setup").hidden = view !== "setup";
  $$("[data-nav]").forEach((a) => (a.dataset.nav === view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  document.title = view === "setup" ? "Setup, TubeKarigar" : "TubeKarigar";
  if (S.state) (view === "setup" ? setup : studio)();
}

let first = true;
async function refresh() {
  const making = S.job && active(S.job) ? S.job.id : null;
  S.choices ??= await api("/api/choices");
  S.state = await api("/api/state");
  const running = S.state.jobs.find(active);
  if (first) { first = false; S.open = running ? running.id : null; }
  await loadJob();
  $("#loading").hidden = true;
  $("#lost").hidden = true;
  route();
  if (making && S.job && S.job.id === making && S.job.ready) { Loom.pulse(); toast("Your video is ready."); }
}

async function loop() {
  let wait = 4000;
  try {
    if (!document.hidden) await refresh();
    if (S.state && (S.state.jobs.some((j) => active(j) || uploading(j)) || S.state.offline.status === "running" || S.state.sign_in.status === "waiting" || S.state.bot.pairing)) wait = 900;
  } catch (e) {
    if (!e.shown) { $("#lost").hidden = false; wait = 2000; } else console.error(e);
  }
  setTimeout(loop, wait);
}

addEventListener("hashchange", () => swap(() => { route(); $("#main").focus({ preventScroll: true }); scrollTo({ top: 0 }); }));
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh().catch(() => {}); });
theme();
loop();
