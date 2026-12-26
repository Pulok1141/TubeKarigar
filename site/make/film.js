// Turns scenes into an MP4 inside the browser: voice, photos, captions, sound. Nothing is uploaded except the words for the voice.
import { R, LANG, VOICES, splitWords, joiner, align, aloud, share, restAfter, planShots, chunks, srt } from "./text.js";
import { choose, credits, takesOwn, wait } from "./pictures.js";
import * as clips from "./clips.js";
import * as paint from "./paint.js";
import * as cartoon from "./cartoon.js";
const FPS = 30, RATE = 48000, INK = "#091016", LIT = "#ffc83c", LOUD = -14, CEILING = 0.8;
const FONT = '"Karigar", "Noto Sans", "Nirmala UI", "Leelawadee UI", "Ebrima", system-ui, sans-serif';
const CARD = { short: { side: 40, top: 322, tall: 1010 }, long: { side: 90, top: 190, tall: 640 } };
const PALETTES = [[[24, 6, 10], [118, 14, 34], [255, 120, 128]], [[9, 46, 38], [16, 94, 74], [232, 178, 62]], [[20, 32, 58], [38, 78, 122], [240, 150, 96]], [[58, 24, 30], [134, 50, 48], [244, 196, 120]]];

// ---------------------------------------------------------------- voice

let service = "/api/voice";
/** “patient” says whether a voice that sends no sound is worth asking again. */
export async function speak(text, voice, rate, signal, patient = () => false) {
  for (let tries = 0; ; tries++) {
    let r;
    try { r = await fetch(service, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text, voice, rate }), signal }); } catch { signal?.throwIfAborted(); }
    const type = r?.headers.get("content-type") || "";
    if (r?.ok && type.includes("json")) {
      const d = await r.json(), bytes = Uint8Array.from(atob(d.audio), (c) => c.charCodeAt(0));
      return { bytes, events: d.words };
    }
    const other = document.querySelector('meta[name="voice"]')?.content;
    if (other && service !== other && (!r || !type.includes("json"))) { service = other; continue; } // this copy of the site has no voice of its own
    const { error: why = "", silent = false } = type.includes("json") ? await r.json() : {};
    if ((silent ? !patient() || tries >= 4 : tries >= 2) || (r && [400, 403, 413].includes(r.status))) throw Object.assign(new Error(why || "The voice service did not answer. Check your internet connection and try again."), { silent });
    await wait(r?.status === 429 ? 20000 : 1500 * (tries + 1), signal);
  }
}

let ear;
/** The recorded sound with less rumble and boom, and a little more of what makes words clear. */
async function pcm(bytes) {
  ear ||= new OfflineAudioContext(1, 1, RATE);
  const sound = await ear.decodeAudioData(bytes.slice().buffer), room = new OfflineAudioContext(1, sound.length, RATE), from = room.createBufferSource();
  from.buffer = sound;
  let last = from;
  for (const [type, frequency, q, gain] of [["highpass", 75, 0, 0], ["peaking", 240, 0.9, -1.5], ["peaking", 3300, 0.8, 2.5]]) {
    const f = room.createBiquadFilter();
    f.type = type; f.frequency.value = frequency; f.Q.value = q; f.gain.value = gain;
    last.connect(f); last = f;
  }
  last.connect(room.destination);
  from.start();
  return (await room.startRendering()).getChannelData(0);
}

/** The longest stretch without sound between two places. */
function quiet(x, from, to) {
  const step = RATE / 200;
  let best = [from, from], a = -1;
  for (let i = Math.max(0, from); i + step <= Math.min(x.length, to); i += step) {
    let sum = 0;
    for (let k = i; k < i + step; k++) sum += x[k] * x[k];
    if (sum / step < 1.6e-5) { if (a < 0) a = i; if (i + step - a > best[1] - best[0]) best = [a, i + step]; } else a = -1;
  }
  return best;
}

/** Most voices stop for a whole second after every sentence, which no person does. Says which silent pieces to leave out. */
function breathe(x, times, words, format, n) {
  const cuts = [], moved = [];
  let gone = 0;
  times.forEach(([s, e], i) => {
    moved.push([s - gone / RATE, e - gone / RATE]);
    if (i + 1 === times.length) return;
    const most = Math.round(restAfter(words[i], format, n + i) * RATE), [a, b] = quiet(x, Math.round((e - 0.12) * RATE), Math.round((times[i + 1][0] + 0.12) * RATE)), extra = b - a - most;
    if (extra > 0.03 * RATE) { cuts.push([a + (most >> 1), a + (most >> 1) + extra]); gone += extra; }
  });
  return { cuts, moved };
}
function without(x, cuts) {
  if (!cuts.length) return x;
  const out = new Float32Array(x.length - cuts.reduce((n, [a, b]) => n + b - a, 0));
  let at = 0, to = 0;
  for (const [a, b] of [...cuts, [x.length, x.length]]) { out.set(x.subarray(at, a), to); to += a - at; at = b; }
  return out;
}

/** The chosen voice first, then two others of the language, the same gender first: one voice may be silent for an hour. */
export function sisters(voice) {
  const v = VOICES.find((x) => x.id === voice), kind = (x) => x.label.split(",")[0];
  return [v, ...VOICES.filter((x) => x.language === v.language && x !== v).sort((a, b) => (kind(a) !== kind(v)) - (kind(b) !== kind(v))).slice(0, 2)];
}

/** Mean power of every tenth of a second, heard the way people hear it (ITU-R BS.1770). */
function power(x, from, to) {
  const hop = RATE / 10, out = [];
  let a1 = 0, a2 = 0, b1 = 0, b2 = 0, sum = 0, n = 0;
  for (let i = from; i < to; i++) {
    const w = x[i] + 1.69065929318241 * a1 - 0.73248077421585 * a2, y = 1.53512485958697 * w - 2.69169618940638 * a1 + 1.19839281085285 * a2;
    a2 = a1; a1 = w;
    const v = y + 1.99004745483398 * b1 - 0.99007225036621 * b2, z = v - 2 * b1 + b2;
    b2 = b1; b1 = v;
    sum += z * z;
    if (++n === hop) { out.push(sum / hop); sum = 0; n = 0; }
  }
  if (n) out.push(sum / n);
  return out;
}

export function loudness(hops) {
  const blocks = hops.slice(3).map((_, i) => (hops[i] + hops[i + 1] + hops[i + 2] + hops[i + 3]) / 4), db = (p) => -0.691 + 10 * Math.log10(2 * p + 1e-12), mean = (l) => l.reduce((a, b) => a + b, 0) / (l.length || 1);
  const heard = blocks.filter((p) => db(p) > -70), gate = db(mean(heard)) - 10;
  return db(mean(heard.filter((p) => db(p) > gate)));
}

/** Louder, but never past the ceiling: short peaks are turned down smoothly. */
export function limit(x, gain) {
  const size = 96, n = Math.ceil(x.length / size), g = new Float32Array(n + 2).fill(1);
  for (let b = 0; b < n; b++) {
    let top = 0;
    for (let i = b * size; i < Math.min(x.length, (b + 1) * size); i++) top = Math.max(top, Math.abs(x[i] * gain));
    if (top > CEILING) for (let k = Math.max(0, b - 2); k <= b + 2 && k < n + 2; k++) g[k] = Math.min(g[k], CEILING / top);
  }
  for (let b = 1; b < g.length; b++) g[b] = Math.min(g[b], g[b - 1] + 0.02);
  for (let b = g.length - 2; b >= 0; b--) g[b] = Math.min(g[b], g[b + 1] + 0.2);
  for (let i = 0; i < x.length; i++) { const b = Math.floor(i / size), f = (i % size) / size; x[i] *= gain * (g[b] * (1 - f) + g[b + 1] * f); }
  return x;
}

/** Every scene spoken, placed on one timeline and measured. Only the small MP3 pieces are kept in memory. */
async function record(scenes, language, voice, format, own, tell, signal) {
  const all = sisters(voice), quiet = new Set(), kept = new Map(all.map((v) => [v, new Map()]));
  let why;
  const go = async (v) => {
    try { return { ...await recordWith(scenes, language, v.id, format, own, tell, signal, kept.get(v)), voice: v }; } catch (e) { signal.throwIfAborted(); why = e; if (!e.voice) throw e; if (e.silent) quiet.add(v); else quiet.delete(v); }
  };
  for (const v of all) { const r = await go(v); if (r) return r; }
  // Every voice went quiet: ask them in turns, first the one that could say something. That one also gets more tries
  for (let round = 0; round < 3; round++) for (const v of [...quiet].sort((a, b) => kept.get(b).size - kept.get(a).size)) { const r = await go(v); if (r) return r; }
  throw why;
}

async function recordWith(scenes, language, voice, format, own, tell, signal, kept) {
  const spoken = [], waiting = [...scenes.entries()];
  let done = 0, over = false;
  tell("voice", 0, scenes.length);
  await Promise.all([0, 1, 2].map(async () => {
    while (waiting.length) {
      signal.throwIfAborted();
      const [i, s] = waiting.shift(), words = splitWords(s.say, language), gap = joiner(language), groups = aloud(words, language, own), said = groups.map((g) => g[1]);
      let r = kept.get(i);
      try { r ||= await speak(said.join(gap), voice, (format === "short" ? 6 : 0) + R.pace[i % R.pace.length], signal, () => !over && kept.size > 0); } catch (e) { waiting.length = 0; over = true; throw Object.assign(e, { voice: true }); }
      kept.set(i, r);
      const raw = await pcm(r.bytes), { cuts, moved: times } = breathe(raw, share(groups, align(said, r.events, raw.length / RATE, gap), words), words, format, i), x = without(raw, cuts), a = Math.max(0, Math.round((times[0][0] - 0.06) * RATE)), b = Math.min(x.length, Math.round((times.at(-1)[1] + 0.16) * RATE));
      spoken[i] = { bytes: r.bytes, cuts, a, b, words, times, hops: power(x, a, b) };
      tell("voice", ++done, scenes.length);
    }
  }));
  let at = Math.round(0.1 * RATE);
  const hops = [], out = spoken.map((s, n) => {
    const shift = (at - s.a) / RATE, gap = Math.round(R.gap[format] * R.breath[n % R.breath.length] * RATE), r = { ...s, at, gap, start: at / RATE, words: s.words.map((t, i) => ({ t, s: s.times[i][0] + shift, e: s.times[i][1] + shift })) };
    hops.push(...s.hops, ...Array(Math.round(gap / RATE * 10)).fill(0));
    at += s.b - s.a + gap;
    return r;
  });
  const frames = Math.ceil(((at + 0.35 * RATE) / RATE) * FPS), heard = loudness(hops);
  if (!Number.isFinite(heard) || heard < -60) throw new Error("The voice recording is silent. Choose another voice.");
  return { scenes: out, frames, duration: frames / FPS, gain: 10 ** ((LOUD - heard) / 20) };
}

/** The finished sound from the start of one scene to the start of the next. */
async function soundOf(track, i) {
  const s = track.scenes[i], x = without(await pcm(s.bytes), s.cuts).slice(s.a, s.b), lead = i ? 0 : s.at, end = i + 1 < track.scenes.length ? track.scenes[i + 1].at : Math.round(track.duration * RATE), fade = Math.min(x.length >> 1, 384);
  for (let k = 0; k < fade; k++) { x[k] *= k / fade; x[x.length - 1 - k] *= k / fade; }
  limit(x, track.gain);
  const b = new AudioBuffer({ length: end - (i ? s.at : 0), numberOfChannels: 2, sampleRate: RATE });
  for (const c of [0, 1]) b.copyToChannel(x, c, lead);
  return b;
}

// ---------------------------------------------------------------- pictures in motion

function layout(sw, sh, format) {
  const [w, h] = R.shape[format], c = CARD[format];
  if (Math.min(sw / w, sh / h) ** 2 >= 0.5) return { full: true, x: 0, y: 0, w, h };
  let cw, ch;
  if (format === "short") { cw = w - 2 * c.side; ch = Math.max(Math.min(c.tall, Math.max((cw * sh) / sw, 1.6 * sh)), cw * 0.62); }
  else { ch = c.tall; cw = Math.min(w - 2 * c.side, Math.max((ch * sw) / sh, ch * 1.1)); }
  return { full: false, w: cw, h: ch, x: (w - cw) / 2, y: c.top + (c.tall - ch) / 2 };
}

/** A slow, even move that differs from the shot before it. */
function motion(n, sw, sh, box, frames) {
  const k = Math.max(box.w / sw, box.h / sh), spareX = (sw * k) / box.w - 1, spareY = (sh * k) / box.h - 1, seconds = frames / FPS;
  if (spareX > 0.12) { const d = Math.min(spareX, 0.036 * seconds + 0.03) / 2; return { z: [1, 1], x: n % 2 ? [d, -d] : [-d, d], y: [0, 0] }; }
  if (spareY > 0.12 && n % 3 === 2) { const d = Math.min(spareY, 0.022 * seconds + 0.02) / 2; return { z: [1, 1], x: [0, 0], y: [d, -d] }; }
  const zoom = 1 + Math.min(0.1, 0.025 * seconds + 0.025);
  return { z: n % 2 ? [zoom, 1] : [1, zoom], x: [0, 0], y: [0, 0] };
}

const board = (w, h) => Object.assign(document.createElement("canvas"), { width: Math.round(w), height: Math.round(h) });
/** Fill a box with the middle of a picture. */
function cover(x, image, sw, sh, w, h) { const k = Math.max(w / sw, h / sh); x.drawImage(image, (w - sw * k) / 2, (h - sh * k) / 2, sw * k, sh * k); }

export function pattern(n, w, h) {
  const c = board(w, h), x = c.getContext("2d"), [dark, mid, dot] = PALETTES[n % PALETTES.length], g = x.createRadialGradient(w / 2, h * 0.42, 0, w / 2, h * 0.42, Math.hypot(w, h) * 0.6), step = 150;
  g.addColorStop(0, `rgb(${mid})`); g.addColorStop(1, `rgb(${dark})`);
  x.fillStyle = g; x.fillRect(0, 0, w, h);
  x.fillStyle = `rgb(${dot} / .16)`;
  for (let row = 0; row * step < h + step; row++) for (let col = 0; col * step < w + step; col++) {
    const cx = col * step + (row % 2) * (step / 2), cy = row * step;
    for (let a = -4; a <= 4; a++) for (let b = -4; b <= 4; b++) { const d = Math.abs(a) + Math.abs(b); if (d === 4 || d === 2 || !d) x.fillRect(cx + a * 9 - 3, cy + b * 9 - 3, 6, 6); }
  }
  return c;
}

/** The moments of a clip that belong to the frames of its shot, read one after the other. */
async function* moments({ track, from, slow }, frames) {
  const m = await tools(false), times = Array.from({ length: frames }, (_, i) => from + i / FPS / slow);
  let last = null;
  try {
    for await (const s of new m.VideoSampleSink(track).samplesAtTimestamps(times)) { if (s) { last?.close(); last = s; } yield last; }
  } finally { last?.close(); }
}

/** Everything about one shot that does not change from frame to frame, drawn once. */
async function stage(n, shot, photo, format) {
  if (photo.cartoon) { await cartoon.ready(photo.cartoon); return { cartoon: photo.cartoon, start: shot.start, frames: shot.end - shot.start, format }; }
  const [w, h] = R.shape[format], run = photo.clip && moments(photo.clip, shot.end - shot.start), one = run && (await run.next()).value;
  if (run && !one) throw new Error("A clip could not be read. Please try again, or choose photos.");
  const [bl, bt, br, bb] = photo.clip?.black || [0, 0, 0, 0], seen = one && { x: one.displayWidth * bl, y: one.displayHeight * bt, w: one.displayWidth * (1 - bl - br), h: one.displayHeight * (1 - bt - bb) };
  const image = one ? board(seen.w, seen.h) : photo.blob ? await createImageBitmap(photo.blob, { imageOrientation: "from-image" }) : pattern(photo.record.drawn, w, h);
  one?.draw(image.getContext("2d"), seen.x, seen.y, seen.w, seen.h, 0, 0, image.width, image.height);
  const sw = image.width, sh = image.height, box = layout(sw, sh, format), move = motion(n, sw, sh, box, shot.end - shot.start), spanX = 1 + Math.abs(move.x[1] - move.x[0]), spanY = 1 + Math.abs(move.y[1] - move.y[0]);
  const still = run ? board(1, 1) : board(box.w * spanX, box.h * spanY), x = still.getContext("2d");
  x.imageSmoothingQuality = "high";
  if (!run) cover(x, image, sw, sh, still.width, still.height);
  let back = null;
  if (!box.full) { // a dark, blurred copy behind the card. Shrinking and growing is a blur that every browser can do
    const tiny = board(w / 40, h / 40), t = tiny.getContext("2d"), mid = board(w / 10, h / 10), m = mid.getContext("2d");
    t.imageSmoothingQuality = m.imageSmoothingQuality = "high";
    cover(t, image, sw, sh, tiny.width, tiny.height);
    m.drawImage(tiny, 0, 0, mid.width, mid.height);
    back = board(w, h);
    const b = back.getContext("2d");
    b.imageSmoothingQuality = "high";
    b.drawImage(mid, 0, 0, w, h);
    b.fillStyle = "rgb(0 0 0 / .56)"; b.fillRect(0, 0, w, h);
    b.shadowColor = "rgb(0 0 0 / .75)"; b.shadowBlur = 70; b.shadowOffsetY = 18; b.fillStyle = "#000";
    b.beginPath(); b.roundRect(box.x, box.y, box.w, box.h, 34); b.fill();
  }
  image.close?.();
  if (run) image.width = image.height = 0;
  return { still, back, box, move, frames: shot.end - shot.start, run, one, seen };
}

function drawShot(x, s, frame) {
  if (s.cartoon) return cartoon.draw(x, cartoon.frame(s.cartoon, frame, s.start, s.frames, s.format), s.format);
  const p = Math.min(1, frame / Math.max(1, s.frames - 1)), mix = ([a, b]) => a + (b - a) * p, z = mix(s.move.z), { box, still } = s;
  const vw = box.w / z, vh = box.h / z, sx = still.width / 2 + box.w * mix(s.move.x) - vw / 2, sy = still.height / 2 + box.h * mix(s.move.y) - vh / 2;
  x.save();
  if (s.back) { x.drawImage(s.back, 0, 0); x.beginPath(); x.roundRect(box.x, box.y, box.w, box.h, 34); x.clip(); }
  if (s.one) { // a moving clip fills the box
    const { x: left, y: top, w, h } = s.seen, k = Math.max(box.w / w, box.h / h), cw = box.w / k, ch = box.h / k;
    s.one.draw(x, left + (w - cw) / 2, top + (h - ch) / 2, cw, ch, box.x, box.y, box.w, box.h);
  } else x.drawImage(still, Math.max(0, sx), Math.max(0, sy), Math.min(vw, still.width), Math.min(vh, still.height), box.x, box.y, box.w, box.h);
  x.restore();
}

// ---------------------------------------------------------------- words on the picture

const RTL = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/, meter = document.createElement("canvas").getContext("2d");
const use = (x, size) => { x.font = `700 ${size}px ${FONT}`; };
export const fonts = () => Promise.all(["Aa", "আমার"].map((t) => document.fonts.load(`700 60px "Karigar"`, t))).catch(() => {});

function lines(words, language, size, room) {
  use(meter, size);
  const gap = LANG[language].spaces ? meter.measureText(" ").width : 0, wide = words.map((w) => meter.measureText(w).width), sum = (a, b) => { let t = 0; for (let i = a; i < b; i++) t += wide[i] + (i > a ? gap : 0); return t; };
  let cut = words.length, shrink = Math.min(1, room / sum(0, words.length));
  if (shrink < 1 && words.length > 1) {
    cut = 1;
    for (let k = 2; k < words.length; k++) if (Math.max(sum(0, k), sum(k, words.length)) < Math.max(sum(0, cut), sum(cut, words.length))) cut = k;
    shrink = Math.min(1, room / Math.max(sum(0, cut), sum(cut, words.length)));
  }
  return { rows: cut < words.length ? [[0, cut], [cut, words.length]] : [[0, cut]], shrink };
}

/** Draws words centred on (cx, cy), one of them lit. Right-to-left lines keep numbers and Latin words readable. */
export function drawWords(x, words, language, { size, room, cx, cy, out, lit = -1, tag = 0 }) {
  const { rows, shrink } = lines(words, language, size, room), px = size * shrink, high = px * 1.3, rtl = LANG[language].rtl;
  use(x, px);
  x.textBaseline = "alphabetic"; x.textAlign = "left"; x.lineJoin = "round"; x.direction = rtl ? "rtl" : "ltr";
  const gap = LANG[language].spaces ? x.measureText(" ").width : 0, placed = [];
  rows.forEach(([a, b], r) => {
    let order = Array.from({ length: b - a }, (_, i) => a + i);
    if (rtl) {
      const runs = [];
      for (const i of order) { const left = !RTL.test(words[i]) && /[\p{L}\p{N}]/u.test(words[i]); if (left && runs.at(-1)?.left) runs.at(-1).list.push(i); else runs.push({ left, list: [i] }); }
      order = runs.reverse().flatMap((q) => q.list);
    }
    const wide = order.map((i) => x.measureText(words[i]).width), total = wide.reduce((p, q) => p + q, 0) + gap * (order.length - 1), base = cy + (r - (rows.length - 1) / 2) * high + px * 0.35;
    let left = cx - total / 2;
    if (tag) { x.fillStyle = LIT; x.beginPath(); x.roundRect(left - tag, base - px * 1.02 - tag * 0.4, total + 2 * tag, px * 1.36 + tag * 0.8, 10); x.fill(); }
    order.forEach((i, k) => { placed.push([i, rtl ? left + wide[k] : left, base]); left += wide[k] + gap; });
  });
  x.textAlign = rtl ? "right" : "left";
  if (out) { x.strokeStyle = INK; x.lineWidth = out * 2 * shrink; for (const [i, l, b] of placed) x.strokeText(words[i], l, b); }
  for (const [i, l, b] of placed) { x.fillStyle = tag ? INK : i === lit ? LIT : "#fff"; x.fillText(words[i], l, b); }
}

/** Every caption and heading on the timeline of the whole video. */
function events(track, scenes, language, format) {
  const st = R.style[format], out = [], gap = joiner(language);
  use(meter, st.cap);
  track.scenes.forEach((sc, i) => {
    const end = track.scenes[i + 1]?.start ?? track.duration, groups = chunks(sc.words, format, language, (ws) => { use(meter, st.cap); return meter.measureText(ws.join(gap).trim()).width; });
    groups.forEach((g, k) => {
      const until = Math.min(groups[k + 1] ? groups[k + 1][0].s : Math.min(end, g.at(-1).e + 0.35), g.at(-1).e + 0.6);
      g.forEach((w, j) => { const e = g[j + 1]?.s ?? until; if (e > w.s) out.push({ s: w.s, e, words: g.map((v) => v.t), now: j }); });
    });
    if (scenes[i].key) out.push({ key: true, s: sc.start + 0.12, e: Math.min(end, sc.start + 6) - 0.06, words: splitWords(scenes[i].key, language) });
  });
  return out;
}

export function drawEvent(x, e, t, language, format) {
  const st = R.style[format], cx = R.shape[format][0] / 2;
  if (e.key) {
    x.globalAlpha = Math.max(0, Math.min(1, (t - e.s) / 0.16, (e.e - t) / 0.12));
    drawWords(x, e.words, language, { size: st.key, room: st.wide, cx, cy: st.key_y, tag: st.pad });
    x.globalAlpha = 1;
  } else drawWords(x, e.words, language, { size: st.cap, room: st.wide, cx, cy: st.cap_y, out: st.cap_out, lit: e.now });
}

// ---------------------------------------------------------------- the film

let M;
async function tools(needAac) {
  M ||= await import("./vendor/mediabunny.min.mjs");
  if (needAac && !globalThis.MediabunnyAacEncoder) {
    globalThis.Mediabunny = M;
    await new Promise((ok, no) => document.head.append(Object.assign(document.createElement("script"), { src: new URL("vendor/mediabunny-aac-encoder.min.js", import.meta.url).href, onload: ok, onerror: no })));
    globalThis.MediabunnyAacEncoder.registerAacEncoder();
  }
  return M;
}

export const canRecord = () => typeof VideoEncoder === "function" && typeof OfflineAudioContext === "function" && "roundRect" in CanvasRenderingContext2D.prototype;
export const onDisk = () => Boolean(navigator.storage?.getDirectory && globalThis.FileSystemFileHandle?.prototype.createWritable);

/** The best way this phone or computer can write a video. */
async function encoder(format) {
  const m = await tools(false), [w, h] = R.shape[format];
  for (const codec of ["avc", "vp9", "av1"]) for (const k of [1, 2 / 3]) {
    const o = { width: w * k, height: h * k, bitrate: k === 1 ? 6e6 : 3.5e6 };
    if (await m.canEncodeVideo(codec, o)) return { codec, k, ...o };
  }
  throw new Error("This browser cannot make videos. Open this page in a newer Chrome, Edge, Samsung Internet or Safari.");
}

const mine = new Set(); // films of this page that somebody may still want to save
const alone = (name, work) => (navigator.locks ? navigator.locks.request(name, { ifAvailable: true }, work) : work(true));

async function place() { // long films are written to the browser's own disk space, so they never fill the memory
  if (!onDisk()) return null;
  try {
    const dir = await navigator.storage.getDirectory();
    const old = [];
    for await (const name of dir.keys()) if (name.startsWith("film-") && !mine.has(name)) old.push(name);
    for (const name of old) await alone(name, (free) => free && dir.removeEntry(name).catch(() => {})); // not a film that another tab still shows
    const name = `film-${Date.now()}.mp4`;
    let free;
    const held = new Promise((ok) => { free = ok; });
    mine.add(name);
    alone(name, () => held);
    const letGo = () => { mine.delete(name); free(); }; // the next film clears the file away
    try {
      const handle = await dir.getFileHandle(name, { create: true });
      return { handle, writable: await handle.createWritable(), letGo };
    } catch (e) { letGo(); throw e; }
  } catch { return null; }
}

const catchUp = (() => { const c = new MessageChannel(), q = []; c.port1.onmessage = () => q.shift()?.(); return () => new Promise((ok) => { q.push(ok); c.port2.postMessage(0); }); })();

export async function makeFilm({ scenes, language, voice, format, own = [], names = [], sources = [], show = "photos", title = "", look = "photo", wishes = "", key = "", canvas, tell, signal }) {
  const m = await tools(false), enc = await encoder(format);
  await fonts();
  const track = await record(scenes, language, voice, format, names, tell, signal);
  const shots = planShots(track.scenes, track.duration, format);
  const tall = format === "short", all = [...shots.keys()].filter((n) => !takesOwn(n, scenes[shots[n].scene], own)), told = (what) => (n, of) => tell("pictures", n, of, what);
  let ready = new Map(), note = "";
  if (!all.length && show !== "cartoon") ready = new Map(); // the visitor's own files fill the whole film
  else if (show === "clips" || show === "mixed") ready = await clips.find(m, scenes, shots, all, show === "mixed", tall, told("clip"), signal);
  else if (show === "ai") ({ found: ready, trouble: note } = await paint.find(scenes, shots, all, { title, look, wishes, key }, tall, told("AI picture"), signal));
  else if (show === "cartoon") {
    await cartoon.open(language);
    ready = new Map(cartoon.plan(scenes, track.scenes, shots, language, title, format).map((c, n) => [n, { cartoon: c, record: { id: `cartoon:${n}`, cartoon: true } }]));
  }
  for (const o of own) if (o.film) try { o.clip = await clips.open(m, o.film, 1, 0, false); } catch (e) { throw new Error(`“${o.film.name}” could not be used: ${e.message}`); }
  const { photos, trouble } = await choose(scenes, shots, tall, own, ready, told("photo"), signal);
  const reached = new Map();
  photos.forEach((p, i) => { // the visitor's own video simply plays on from shot to shot, and begins again when it is over
    if (!p.film) return;
    const need = (shots[i].end - shots[i].start) / FPS, { first, last } = p.clip, at = reached.get(p.film) ?? first, from = at + need > last ? first : at;
    reached.set(p.film, from + need);
    photos[i] = { ...p, clip: { ...p.clip, from, slow: Math.max(1, need / Math.max(0.1, last - first - 0.05)) } };
  });

  const aac = await m.canEncodeAudio("aac", { numberOfChannels: 2, sampleRate: RATE, bitrate: 160000 });
  if (!aac) await tools(true);
  const disk = await place(), target = disk ? new m.StreamTarget(disk.writable, { chunked: true }) : new m.BufferTarget();
  const output = new m.Output({ format: new m.Mp4OutputFormat({ fastStart: disk ? false : "in-memory" }), target });
  canvas.width = enc.width; canvas.height = enc.height;
  const x = canvas.getContext("2d", { alpha: false });
  const video = new m.CanvasSource(canvas, { codec: enc.codec, bitrate: enc.bitrate, keyFrameInterval: 2 }), audio = new m.AudioBufferSource({ codec: "aac", bitrate: 160000 });
  output.addVideoTrack(video, { frameRate: FPS });
  output.addAudioTrack(audio);
  let finished = false, scene = null;
  try {
    await output.start();
    const evs = events(track, scenes, language, format).sort((a, b) => a.s - b.s), words = board(enc.width, enc.height), wx = words.getContext("2d");
    let k = -1, sounds = 0, first = 0, shown = "";
    for (let f = 0; f < track.frames; f++) {
      const t = f / FPS;
      if (k < 0 || f >= shots[k].end) { k++; await scene?.run?.return(); scene = await stage(k, shots[k], photos[k], format); }
      else if (scene.run) scene.one = (await scene.run.next()).value || scene.one;
      while (sounds < track.scenes.length && track.scenes[sounds].start < t + 1.5) await audio.add(await soundOf(track, sounds++));
      x.setTransform(enc.k, 0, 0, enc.k, 0, 0);
      drawShot(x, scene, f - shots[k].start);
      while (first < evs.length && evs[first].e <= t) first++;
      const now = [];
      for (let i = first; i < evs.length && evs[i].s <= t; i++) if (evs[i].e > t) now.push(i);
      const fading = now.some((i) => evs[i].key && (t - evs[i].s < 0.17 || evs[i].e - t < 0.13)), id = fading ? `${f}` : now.join();
      if (id !== shown) { // letters are drawn only when they change
        wx.setTransform(1, 0, 0, 1, 0, 0); wx.clearRect(0, 0, words.width, words.height); wx.setTransform(enc.k, 0, 0, enc.k, 0, 0);
        for (const i of now) drawEvent(wx, evs[i], t, language, format);
        shown = id;
      }
      x.setTransform(1, 0, 0, 1, 0, 0);
      if (now.length) x.drawImage(words, 0, 0);
      await video.add(t, 1 / FPS);
      if (f % 6 === 0) { signal.throwIfAborted(); tell("film", f, track.frames); await catchUp(); }
    }
    while (sounds < track.scenes.length) await audio.add(await soundOf(track, sounds++));
    video.close(); audio.close();
    await output.finalize();
    finished = true;
  } finally { await scene?.run?.return(); if (!finished) { await output.cancel().catch(() => {}); disk?.letGo(); } }
  const blob = disk ? await disk.handle.getFile() : new Blob([target.buffer], { type: "video/mp4" });
  if (blob.size < 20000) { disk?.letGo(); throw new Error("The video came out empty. Please try again."); }
  tell("film", track.frames, track.frames);
  return { blob, letGo: disk?.letGo || (() => {}), duration: track.duration, width: enc.width, height: enc.height, codec: enc.codec, srt: srt(track.scenes, track.duration, language), credits: credits(photos, sources), trouble: note || trouble, clips: photos.filter((p) => p.clip).length, ai: photos.filter((p) => p.record?.ai).length, voice: track.voice,
    cartoon: photos.filter((p) => p.cartoon).length, drawn: photos.filter((p) => p.record?.drawn !== undefined).length, shots: shots.length, frames: track.frames };
}

/** A cartoon scene for the first words, for the small screen beside the form. Returns a function that draws one frame. */
export async function cartoonOf(words, title, language, format) {
  await cartoon.open(language);
  const frames = 150, spoken = [{ words: words.map((t, i) => ({ t, s: 0.2 + i * 0.35, e: 0.5 + i * 0.35 })) }], [scene] = cartoon.plan([{ search: [] }], spoken, [{ scene: 0, start: 0, end: frames }], language, title, format);
  await cartoon.ready(scene);
  return (x, f) => cartoon.draw(x, cartoon.frame(scene, f, 0, 1e6, format), format);
}

/** Can this browser read this video of the visitor? */
export async function playable(file) {
  try { const m = await tools(false); await clips.open(m, file, 1, 0, false); return true; } catch { return false; }
}
