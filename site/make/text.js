// Words, sentences and scenes in every language. The same rules as tubekarigar/text.py, captions.py and voice.py.
export const R = await (await fetch(new URL("rules.json", import.meta.url))).json();
export const LANG = Object.fromEntries(R.languages.map(([id, name, native, hello, rtl, spaces]) => [id, { id, name, native, hello, rtl, spaces }]));
export const VOICES = R.voices.map(([id, name, label, language]) => ({ id, name, label, language }));
const has = (s, c) => c !== undefined && c !== "" && s.includes(c);
const WORDY = /[\p{L}\p{M}\p{N}_]/u;
export const spoken = (t) => /[\p{L}\p{N}]/u.test(t);

export function tidy(text) {
  return text.normalize("NFC").replace(/\r\n?/g, "\n")
    .replace(/[\u{1f000}-\u{1faff}\u2600-\u27bf\u2b00-\u2bff\u2190-\u21ff\ufe0f\u20e3\u{e0020}-\u{e007f}]\u200d?/gu, "")
    .replace(/[\u200b\ufeff]/g, "").replace(/[^\P{C}\n\t\p{Cf}]/gu, "")
    .replace(/[*`~]+|(?<![\p{L}\p{N}_])_+|_+(?![\p{L}\p{N}_])/gu, "")
    .split("\n").map((l) => l.trim().split(/\s+/).join(" ")).join("\n").trim();
}

export function splitWords(text, language) {
  text = text.normalize("NFC");
  if (LANG[language].spaces) {
    const out = [];
    for (const w of text.split(/\s+/).filter(Boolean)) out.length && !WORDY.test(w) ? out[out.length - 1] += " " + w : out.push(w);
    return out;
  }
  const opens = "\"'“‘«([（「『【《〈", out = [];
  let opening = "";
  const pieces = typeof Intl.Segmenter === "function" ? [...new Intl.Segmenter(language, { granularity: "word" }).segment(text.trim().replace(/\s+/g, " "))].map((s) => s.segment) : [...text];
  for (const p of pieces) {
    if (!p.trim()) { if (out.length) out[out.length - 1] += " "; }
    else if (opens.includes(p)) opening += p;
    else if (out.length && !opening && !WORDY.test(p)) out[out.length - 1] = out[out.length - 1].trimEnd() + p;
    else { out.push(opening + p); opening = ""; }
  }
  if (out.length) out[out.length - 1] = out[out.length - 1].trimEnd() + opening;
  return out;
}
export const joiner = (language) => (LANG[language].spaces ? " " : "");

const strip = (s, set) => { let n = s.length; while (n && set.includes(s[n - 1])) n--; return s.slice(0, n); };
export const endsPhrase = (w) => has(R.stops + R.pauses + ".", strip(w.trimEnd(), R.closes).at(-1));

export function sentences(text) {
  text = text.normalize("NFC");
  const out = [], short = new Set(R.short);
  let a = 0, i = 0;
  while (i < text.length) {
    const c = text[i];
    let end = has(R.stops, c);
    if (c === ".") {
      const before = /[\p{L}\p{M}\p{N}_.]*$/u.exec(text.slice(a, i))[0].toLowerCase();
      let k = i + 1;
      while (k < text.length && (R.closes + ".").includes(text[k])) k++;
      const after = text.slice(k), next = after.trimStart()[0] || "";
      end = (!after || /^\s/.test(after)) && !short.has(before) && !(before.length === 1 && /\p{L}/u.test(before)) && !/\p{Ll}/u.test(next) && !(/^\p{Nd}{1,2}$/u.test(before) && after.trim()); // “am 6. Mai”, “1. Mix”
    }
    i++;
    if (end) {
      while (i < text.length && (R.stops + R.closes + ".").includes(text[i])) i++;
      out.push(text.slice(a, i)); a = i;
    }
  }
  return [...out, text.slice(a)].map((s) => s.trim()).filter(Boolean);
}

function shorten(sentence, most, language) {
  if (sentence.length <= most) return [sentence];
  const gap = joiner(language), out = [];
  let now = "";
  for (const w of splitWords(sentence, language)) {
    if (now && (now.length + w.length > most || (now.length > most * 0.6 && endsPhrase(now)))) { out.push(now.trim()); now = ""; }
    now += (now ? gap : "") + w;
  }
  return [...out, now.trim()];
}

/** Scenes from plain text. “[old boat, river]” sets the pictures from here on, “# Words” shows words at the top. */
export function parseScript(text, language) {
  const scenes = [], room = LANG[language].spaces ? 170 : 75;
  let search = [], key = "";
  for (const block of tidy(text).split(/\n\s*\n|\n(?=[[#])|(?<=\])\n/)) {
    const lines = [];
    for (const line of block.split("\n")) {
      const m = /^\[(.+)\]$/.exec(line);
      if (m) search = m[1].split(/[,،、，;]/).map((w) => w.trim()).filter(Boolean).slice(0, 6);
      else if (line.startsWith("#")) key = line.replace(/^[# ]+/, "").trim().slice(0, 60);
      else lines.push(line);
    }
    const said = [];
    let now = "";
    for (const s of lines.flatMap(sentences)) for (const piece of shorten(s, room * 2, language)) {
      if (now && now.length + piece.length > room) { said.push(now); now = piece; } else now = `${now} ${piece}`.trim();
    }
    for (const say of [...said, now]) if (spoken(say)) { scenes.push({ say, key, search }); key = ""; }
  }
  return scenes;
}

export function writeScript(scenes) {
  let before = "";
  return scenes.map((s) => {
    const lines = [], search = (s.search || []).join(", ");
    if (search && search !== before) { lines.push(`[${search}]`); before = search; }
    if (s.key) lines.push(`# ${s.key}`);
    return [...lines, s.say].join("\n");
  }).join("\n\n");
}

/** Give each written word the time of the spoken events inside it. Gaps are filled evenly. */
export function align(words, events, total, gap) {
  let text = "", cursor = 0;
  const spans = words.map((w) => { const a = text.length; text += w + gap; return [a, a + w.length]; });
  const times = words.map(() => null);
  for (const [start, end, raw] of events) {
    const said = raw.normalize("NFC").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, "\"").replace(/&(apos|#39);/g, "'").trim();
    const at = said ? text.indexOf(said, cursor) : -1;
    if (at < 0) continue;
    cursor = at + said.length;
    const inside = spans.flatMap(([a, b], i) => (a < cursor && b > at ? [i] : []));
    const weight = inside.map((i) => [...words[i]].reduce((n, c) => n + (/\p{Nd}/u.test(c) ? 4 : 1), 0)), all = weight.reduce((a, b) => a + b, 0);
    let t = start;
    inside.forEach((i, n) => { const s = t; t += (end - start) * weight[n] / all; times[i] = times[i] ? [Math.min(times[i][0], s), Math.max(times[i][1], t)] : [s, t]; });
  }
  for (let i = 0; i < words.length;) {
    if (times[i]) { i++; continue; }
    let j = i;
    while (j < words.length && !times[j]) j++;
    const a = i ? times[i - 1][1] : 0, b = j < words.length ? times[j][0] : Math.max(total, a), step = Math.max(0, b - a) / (j - i);
    for (let k = i; k < j; k++) times[k] = [a + step * (k - i), a + step * (k - i + 1)];
    i = j;
  }
  let last = 0;
  return times.map(([s, e]) => { s = Math.min(Math.max(s, last), total); e = s < total ? Math.min(Math.max(e, s + 0.02), total) : total; last = s; return [s, e]; });
}

const FPS = 30;
/** Cut the video into shots. Every cut lands on the start of a word. */
export function planShots(scenes, duration, format) {
  const [low, ideal, high] = duration < 480 ? R.shot[format] : duration < 1500 ? [3.6, 5.6, 7] : [5, 8, 10], shots = [];
  scenes.forEach((sc, i) => {
    let at = i ? Math.round(sc.words[0].s * FPS) : 0;
    const b = i + 1 === scenes.length ? Math.round(duration * FPS) : Math.round(scenes[i + 1].words[0].s * FPS), starts = sc.words.slice(1).map((w) => Math.round(w.s * FPS)), cuts = [at];
    while (b - at > high * FPS) {
      const left = b - at;
      let n = Math.max(2, Math.round(left / (ideal * FPS)));
      if (left / n < low * FPS && left / (n - 1) <= high * FPS * 1.15) n--;
      if (n < 2) break;
      const target = at + left / n;
      let options = starts.filter((s) => at + low * FPS * 0.6 <= s && s <= Math.min(at + high * FPS, b - low * FPS * 0.5));
      if (!options.length) options = [Math.round(at + Math.min(left / n, high * FPS))];
      at = options.reduce((x, y) => (Math.abs(y - target) < Math.abs(x - target) ? y : x));
      cuts.push(at);
    }
    cuts.forEach((x, k) => shots.push({ scene: i, start: x, end: cuts[k + 1] ?? b }));
  });
  return shots;
}

/** Groups of 2 to 4 words for Shorts, up to 7 for normal videos. “wide” measures words in pixels. */
export function chunks(words, format, language, wide) {
  const most = R.style[format].most * (LANG[language].spaces ? 1 : 3), room = R.style[format].room, size = (g) => wide(g.map((w) => w.t)), groups = [], out = [];
  let cur = [];
  words.forEach((w, i) => {
    cur.push(w);
    const next = words[i + 1];
    if (!next || cur.length >= most || size([...cur, next]) > room || (cur.length >= 2 && endsPhrase(w.t)) || next.s - w.e > 0.45) { groups.push(cur); cur = []; }
  });
  for (const g of groups) {
    const last = out.at(-1);
    if (g.length === 1 && last && last.length < most && !endsPhrase(last.at(-1).t) && size([...last, ...g]) <= room * 1.15) last.push(...g);
    else {
      if (g.length === 1 && last && last.length >= 3 && !endsPhrase(last.at(-1).t)) g.unshift(last.pop());
      out.push(g);
    }
  }
  return out;
}

const columns = (t) => [...t].reduce((n, c) => n + (/[\p{Mn}\p{Me}\p{Cf}]/u.test(c) ? 0 : /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6]/.test(c) ? 2 : 1), 0);
/** Sentence-sized subtitles: at most two lines of 42 letters and seven seconds. */
export function srt(scenes, duration, language) {
  const join = (ws) => ws.map((w) => w.t).join(joiner(language)), cues = [];
  for (const sc of scenes) {
    let cur = [];
    sc.words.forEach((w, i) => {
      cur.push(w);
      const next = sc.words[i + 1], size = columns(join(cur));
      if (!next || size + columns(next.t) > 80 || next.e - cur[0].s > 7 || (has(R.stops + ".", w.t.trimEnd().at(-1)) && size > 12) || (size > 45 && endsPhrase(w.t))) { cues.push(cur); cur = []; }
    });
  }
  const p = (n, k = 2) => String(n).padStart(k, "0"), stamp = (t) => { const ms = Math.max(0, Math.round(t * 1000)); return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)},${p(ms % 1000, 3)}`; };
  return cues.map((c, n) => {
    let line = join(c).trim();
    if (columns(line) > 42 && c.length > 1) {
      let best = 1;
      for (let k = 2; k < c.length; k++) if (Math.abs(columns(join(c.slice(0, k))) - columns(line) / 2) < Math.abs(columns(join(c.slice(0, best))) - columns(line) / 2)) best = k;
      line = `${join(c.slice(0, best)).trimEnd()}\n${join(c.slice(best)).trim()}`;
    }
    return `${n + 1}\n${stamp(c[0].s)} --> ${stamp(Math.min(c.at(-1).e + 0.3, cues[n + 1]?.[0].s ?? duration))}\n${line}\n`;
  }).join("\n");
}

// ---------------------------------------------------------------- what the voice is given to say (tubekarigar/aloud.py)

const NUM = "\\p{Nd}(?:[\\p{Nd}.,]*\\p{Nd})?", BN = R.bn[0], bnWord = R.bn[1];
const digits = (t) => t.replace(/[০-৯]/g, (c) => String(c.charCodeAt(0) - 0x9e6));
const value = (n) => { const p = digits(n).split(/[.,]/); return p.some((x) => !/^\d+$/.test(x)) ? NaN : p.length === 2 && p[1].length !== 3 ? Number(p.join(".")) : Number(p.join("")); };
function upwards(text, a, b) {
  const first = /[\p{Nd}.,–—-]*$/u.exec(text.slice(0, a))[0], last = /^[\p{Nd}.,–—-]*/u.exec(text.slice(b))[0].replace(/[.,]+$/, "");
  return Math.max(first.length, last.length) < 8 && !/^[0০]./.test(first) && value(first) < value(last);
}

export function ownList(text) {
  const out = new Map();
  for (const line of String(text || "").split(/\r?\n/).slice(0, 300)) {
    const k = line.indexOf("=");
    if (k < 0) continue;
    const written = line.slice(0, k).normalize("NFC").split(/\s+/).filter(Boolean).join(" ").slice(0, 60), sound = line.slice(k + 1).normalize("NFC").split(/\s+/).filter(Boolean).join(" ").slice(0, 120);
    if (written && spoken(sound)) out.set(written, sound);
  }
  return [...out].sort((a, b) => b[0].length - a[0].length || (a[0] < b[0] ? -1 : 1));
}

function edits(text, language, own) {
  const found = [], spaced = LANG[language].spaces, quote = (s) => s.replace(/[.*+?^${}()|[\]\\/-]/g, "\\$&");
  const add = (pattern, words, allowed = () => true, flags = "") => {
    for (const m of text.matchAll(new RegExp(pattern, `gu${flags}`))) {
      const a = m.index, b = a + m[0].length;
      if (allowed(m, a, b) && !found.some(([x, y]) => a < y && x < b)) found.push([a, b, typeof words === "function" ? words(m) : words]);
    }
  };
  for (const [written, sound] of own) add(quote(written), sound, (m, a, b) => !spaced || !(/[\p{L}\p{M}\p{N}]$/u.test(text.slice(0, a)) || /^[\p{L}\p{M}\p{N}]/u.test(text.slice(b))), "i");
  const [minus, to, and, percent, degree, dollar, euro, km] = R.signs[language] || Array(8).fill("");
  for (const [sign, name] of [["\\$", dollar], ["€", euro], ["৳", language === "bn" ? "টাকা" : ""]]) {
    if (name) add(`${sign}\\s?(${NUM}(?:\\s(?:${R.sizes})[^\\s.,;:!?।)”"]*)?)|(${NUM})\\s?${sign}`, (m) => (name[0] === "^" ? `${name.slice(1)} ${m[1] || m[2]}` : `${m[1] || m[2]} ${name}`), undefined, "i");
  }
  if (percent[0] === "^") add(`(${NUM})\\s?[%٪]`, (m) => `${percent.slice(1)} ${m[1]}`);
  else if (percent) add("(?<=\\p{Nd})\\s?[%٪]", ` ${percent}`);
  if (to) add("(?<=\\p{Nd})\\s?[–—\\-]\\s?(?=\\p{Nd})", ` ${to} `, (m, a, b) => upwards(text, a, b));
  if (minus) add(spaced ? "(?:(?<=[\\s(“\"])|^)[−–\\-](?=[$€৳]?\\p{Nd})" : "(?<![\\p{Nd}A-Za-z])[−–\\-](?=\\p{Nd})", `${minus} `, (m, a) => !/\p{Nd}\s*$/u.test(text.slice(0, a)));
  if (degree) add("(?<=\\p{Nd})\\s?(?:°\\s?C|℃)(?![\\p{L}\\p{N}_])", ` ${degree}`);
  if (and) add("(?<![A-Za-z])&|&(?![A-Za-z])", ` ${and} `);
  if (km) add(`(?<=\\p{Nd})\\s?(?:${R.km})(?![\\p{L}\\p{N}_/²³])`, ` ${km}`);
  return found.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
}

function bnInt(n) {
  if (n < 100) return BN[n];
  const out = [];
  if (n >= 1e7) { out.push(`${bnInt(Math.floor(n / 1e7))} কোটি`); n %= 1e7; }
  for (const [size, name] of [[1e5, "লাখ"], [1000, "হাজার"]]) if (n >= size) { out.push(`${BN[Math.floor(n / size)]} ${name}`); n %= size; }
  if (n >= 100) { out.push(Math.floor(n / 100) === 1 ? "একশো" : `${BN[Math.floor(n / 100)]}শো`); n %= 100; }
  if (n) out.push(BN[n]);
  return out.join(" ");
}
function bnNumber(token, year) {
  const [whole, frac] = token.replaceAll(",", "").split("."), n = Number(whole), each = (d) => [...d].map((c) => BN[Number(c)]).join(" ");
  if (frac) return `${bnInt(n)} দশমিক ${each(frac)}`;
  if ((whole.length > 1 && whole[0] === "0") || whole.length > 11) return each(whole);
  return year && n >= 1100 && n <= 1999 ? `${BN[Math.floor(n / 100)]}শো${n % 100 ? ` ${BN[n % 100]}` : ""}` : bnInt(n);
}
/** Bangla numbers as people say them: ১৯৭১ সালে is “উনিশশো একাত্তর সালে”. */
export function speakBn(word, following) {
  return digits(word.normalize("NFC")).replace(/\d[\d,]*(?:\.\d+)?|[A-Za-z]+/g, (t) => {
    if (!/\d/.test(t)) return bnWord[t.toLowerCase()] || t;
    const core = t.replace(/,+$/, "");
    return bnNumber(core, /^\d{4}$/.test(core) && /^(সাল|খ্রিস্টাব্দ|খ্রিষ্টাব্দ)/.test(following.normalize("NFC"))) + (core === t ? "" : ",");
  }).replaceAll("%", " শতাংশ").replaceAll("৳", " টাকা ").replaceAll("&", " এবং ").replace(/\s+/g, " ").trim();
}

/** How the written words are said: [how many written words, what is spoken for them]. */
export function aloud(words, language, own = []) {
  const gap = joiner(language), spans = [], out = [];
  let text = "";
  for (const w of words) { spans.push([text.length, text.length + w.length]); text += w + gap; }
  if (gap) text = text.slice(0, -1);
  const list = edits(text, language, own);
  for (let i = 0; i < words.length;) {
    let j = i, end = spans[i][1], said = "";
    const start = spans[i][0];
    while (j + 1 < words.length && list.some(([a, b]) => a < end && b > end + gap.length)) end = spans[++j][1];
    let at = start;
    for (const [a, b, put] of list) if (a < end && b > start) { said += text.slice(at, Math.max(a, at)) + put; at = b; }
    said += text.slice(at, Math.max(end, at));
    const tail = /\s*$/.exec(said)[0];
    said = said.split(/\s+/).filter(Boolean).join(" ");
    if (language === "bn") { const parts = said.split(" "); said = parts.map((w, k) => speakBn(w, parts[k + 1] ?? words[j + 1] ?? "")).join(" "); }
    out.push([j - i + 1, (said || text.slice(start, end).trim()) + (gap ? "" : tail)]);
    i = j + 1;
  }
  return out;
}

/** The time of each spoken group, given back to the written words in it. */
export function share(groups, times, words) {
  const out = [];
  let i = 0;
  groups.forEach(([n], g) => {
    const [s, e] = times[g], size = words.slice(i, i + n).map((w) => Math.max(1, w.length)), all = size.reduce((a, b) => a + b, 0);
    let t = 0;
    for (const x of size) { out.push([s + (e - s) * t / all, s + (e - s) * (t + x) / all]); t += x; }
    i += n;
  });
  return out;
}

/** The longest pause that may follow a word, in seconds. */
export function restAfter(word, format, n) {
  const end = strip(word.trimEnd(), "\"'”’»)]）」』").at(-1), [sentence, comma] = R.rest[format];
  return has("।॥?!。！？؟۔።။។։….", end) ? sentence * R.breath[n % R.breath.length] / 1.17 : endsPhrase(word) ? comma : R.noRest;
}
