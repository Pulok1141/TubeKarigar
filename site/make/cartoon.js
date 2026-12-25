// Cartoon films: the browser builds every scene itself and moves it. No key, no limit, every language.
// The same as tubekarigar/cartoon.py; a test compares the two. Places and drawings come from tools/site.py.
import { R } from "./text.js";

const FPS = 30, HOME = new URL("art/", import.meta.url), sin = Math.sin, mod = (a, b) => ((a % b) + b) % b;
/** Rounds like Python: a half goes to the even number. */
const near = (x) => (Math.abs(x % 1) === 0.5 ? 2 * Math.round(x / 2) : Math.round(x));
let C = null;
const lists = new Map(), images = new Map(), chances = new Map();

/** The rules and the word lists of a language. Later calls cost nothing. */
export async function open(language) {
  const load = async (name) => { const r = await fetch(new URL(name, HOME)); if (!r.ok) throw new Error("The cartoon drawings could not be loaded. Check your internet connection and try again."); return r.json(); };
  C ||= await load("cartoon.json");
  for (const l of new Set(["en", language])) if (!lists.has(l)) lists.set(l, C.lists.includes(l) ? await load(`words/${l}.json`) : {});
}

// ---------------------------------------------------------------- which drawing a word shows

const plain = (text) => text.normalize("NFC").toLowerCase().replaceAll("’", "'").replace(/[^\p{L}\p{M}\p{N}']+/gu, " ").trim().replace(/^'+|'+$/g, "");

function lookUp(word, language) {
  const known = lists.get(language), has = (w) => Object.hasOwn(known, w), letters = [...word];
  if (has(word)) return known[word];
  for (const start of C.starts[language] || []) if (word.startsWith(start) && has(word.slice(start.length))) return known[word.slice(start.length)];
  if (C.cuts[language]) {
    for (const end of C.cuts[language]) if (word.endsWith(end) && letters.length - [...end].length >= 2 && has(word.slice(0, -end.length))) return known[word.slice(0, -end.length)];
    return language === "en" && word.endsWith("ies") && has(`${word.slice(0, -3)}y`) ? known[`${word.slice(0, -3)}y`] : "";
  }
  const indic = /[\u0900-\u0dff]/.test(word);
  for (let cut = 1; cut < (indic ? 5 : 3); cut++) {
    const left = letters.slice(0, -cut);
    if (left.length < (indic ? 3 : cut === 1 && "sneaoi".includes(letters.at(-1)) ? 4 : 5)) break;
    if (has(left.join(""))) return known[left.join("")];
  }
  return "";
}

/** [number of the word, drawing] for every word of a text that can be shown. */
export function drawings(words, language) {
  const clear = words.map(plain), gap = ["zh", "ja", "th", "km", "lo", "my"].includes(language) ? "" : " ", out = [];
  for (let i = 0; i < clear.length;) {
    let step = 1;
    for (const many of [3, 2, 1]) {
      const part = clear.slice(i, i + many), hit = part.length === many && part.every(Boolean) && lookUp(part.join(gap), language);
      if (hit) { out.push([i, hit.split(" ")[0]]); step = many; break; }
    }
    i += step;
  }
  return out;
}

// ---------------------------------------------------------------- the plan of the film

const split = (t) => t.split(/\s+/).filter(Boolean);

function wayOf(d, place) {
  const way = C.way[d] || "hop";
  if (place === "deep") return ["swim", "sail", "hop", "drive", "fly"].includes(way) ? "swim" : way;
  if (C.water.includes(place) && way !== "fly") return ["sail", "swim"].includes(way) ? "sail" : "float";
  return way;
}

/** For every shot: the place, the weather, and who appears when. */
export function plan(scenes, spoken, shots, language, title, format) {
  const most = C.many[format], out = [], home = new Map();
  let subject = drawings(split(title), language).map((x) => x[1]), before = [], last = "", stayed = 0;
  if (!subject.length && /^[\x00-\x7f]*$/.test(title)) subject = drawings(split(title), "en").map((x) => x[1]);
  shots.forEach((shot, n) => {
    const inside = spoken[shot.scene].words.filter((w) => { const f = near(w.s * FPS); return shot.start <= f && f < shot.end; });
    let found = drawings(inside.map((w) => w.t), language).map(([i, d]) => [Math.max(shot.start, near(inside[i].s * FPS) - 3), d]);
    const first = !shots.slice(0, n).some((s) => s.scene === shot.scene), asked = (scenes[shot.scene].search || []).flatMap((q) => drawings(split(q), "en").map((x) => x[1]));
    if ((first && asked.length) || !found.length) {
      const have = new Set(found.map((x) => x[1]));
      found = [...new Set(asked.filter((d) => !have.has(d)))].map((d, i) => [shot.start + 3 + 8 * i, d]).slice(0, found.length ? 1 : most).concat(found);
    }
    const votes = new Map();
    for (const [, d] of found) if (C.place[d]) votes.set(C.place[d], (votes.get(C.place[d]) || 0) + (asked.includes(d) ? 1 : 2));
    let place = votes.size ? [...votes].reduce((a, b) => (b[1] > a[1] ? b : a))[0] : home.get(shot.scene), night = (home.get(shot.scene) || "").endsWith("night");
    if (!place && last && !stayed) { place = last; stayed = 1; night = last.endsWith("night"); }
    else if (!place) { place = (subject.length && shot.scene % 2 === 0 && C.place[subject[0]]) || C.calm[shot.scene % C.calm.length]; stayed = 0; }
    else if (votes.size) stayed = 0;
    const any = (set) => found.some((x) => set.includes(x[1])), weather = any(C.rain) ? "rain" : place === "snow" || any(C.snow) ? "snow" : "";
    if (weather && C.inside.includes(place)) place = out.findLast((o) => !C.inside.includes(o.place))?.place || "meadow";
    if ((night || any(C.dark)) && ["city", "meadow", "farm", "mountain"].includes(place)) place = place === "city" ? "city-night" : "night";
    if (["sunset", "sea-dusk"].includes(home.get(shot.scene)) && ["meadow", "farm", "mountain"].includes(place)) place = "sunset";
    if (found.some((x) => C.way[x[1]] === "sail") && !C.water.includes(place)) place = C.shore[place] || "sea";
    if (night && place === "sea") place = "sea-night";
    home.set(shot.scene, place); last = place;
    let cast = [];
    for (const [at, d] of found) if (!C.scenery.includes(d) && !cast.some((c) => c[1] === d) && cast.length < most && shot.end - at > 12) cast.push([at, d]);
    if (!cast.length && subject.length && n % 3 === 1) cast = subject.filter((d) => !C.scenery.includes(d)).slice(0, 1).map((d) => [shot.start + 3, d]);
    if (!cast.length && before.length && n % 3 === 2) cast = [[shot.start + 3, before.at(-1)]];
    const host = !cast.length;
    if (cast.length) { cast[0][0] = n ? Math.min(cast[0][0], shot.start + 6) : -C.there; before = cast.map((c) => c[1]); }
    out.push({ place, weather, cast: cast.map(([at, d]) => [at - shot.start, d, wayOf(d, place)]), host, since: n ? 1 : -C.there, talk: host ? inside.map((w) => [near(w.s * FPS) - shot.start, near(w.e * FPS) - shot.start]) : [] });
  });
  return out;
}

// ---------------------------------------------------------------- one frame, as a list of things to draw

function chance(i, k) {
  const id = i * 64 + k;
  if (!chances.has(id)) {
    let x = (Math.imul(i + 1, 374761393) + Math.imul(k + 1, 668265263)) >>> 0;
    x = Math.imul(x ^ (x >>> 13), 1274126177) >>> 0;
    chances.set(id, (((x ^ (x >>> 16)) >>> 0) % 100003) / 100003);
  }
  return chances.get(id);
}
const spring = (t) => (t <= 0 ? 0 : t >= 0.7 ? 1 : 1 + 2 ** (-11 * t) * sin(((t * 11 - 0.75) * 2 * Math.PI) / 3.4));

/** f counts from the start of the shot, start from the start of the film: the scenery moves on from shot to shot. */
export function frame(scene, f, start, frames, format) {
  const [w, h] = R.shape[format], unit = Math.min(w, h), p = C.places[scene.place], now = start + f, t = now / FPS, ground = near(h * C.ground[format]);
  const out = [["sky", scene.place]], here = scene.cast.map((c) => c[1]), seen = (set) => here.some((d) => set.includes(d));
  if (p.stars) for (let i = 0; i < 70; i++) out.push(["dot", chance(i, 1) * w, chance(i, 2) * ground * 0.95, 1.5 + 3 * chance(i, 3), "#ffffff", 0.35 + 0.45 * Math.abs(sin(t * (0.6 + chance(i, 4)) + i))]);
  if (p.sun && scene.weather !== "rain" && !seen(C.sun)) out.push(["dot", w * 0.82, h * 0.15, unit * (0.17 + 0.008 * sin(t * 1.3)), "#fff3b0", 0.28], ["dot", w * 0.82, h * 0.15, unit * 0.115, "#ffe27a", 0.95]);
  if (p["low sun"]) out.push(["dot", w * 0.5, ground - unit * 0.26, unit * (0.33 + 0.01 * sin(t)), "#ffd98a", 0.35], ["dot", w * 0.5, ground - unit * 0.26, unit * 0.24, "#ffe9b0", 0.95]);
  if (p.moon && !seen(C.moon)) out.push(["dot", w * 0.8, h * 0.15, unit * 0.14, "#cfd8ff", 0.16], ["img", "1f315", w * 0.8, h * 0.15, unit * 0.2, 1, 1, 0, 1]);
  if (p.planet) out.push(["img", "1fa90", w * 0.8, h * 0.17 + 8 * sin(t * 0.7), unit * 0.26, 1, 1, 6 * sin(t * 0.4), 0.95]);
  if (p.clouds) for (let i = 0; i < 4; i++) {
    const s = unit * (0.16 + 0.12 * chance(i, 5));
    out.push(["img", "2601", mod(chance(i, 6) * (w + 2 * s) + now * (0.5 + 0.5 * (i % 2)), w + 2 * s) - s, h * (0.07 + 0.07 * i), s, 1, 1, 0, 0.85]);
  }
  for (const [name, up, speed] of p.strips) out.push(["strip", name, now * speed, ground - up * unit]);
  if (p.above) out.push(["strip", p.above, 0, -h * 0.02]);
  if (p.sparks) for (let i = 0; i < 36; i++) {
    const y = ground - mod(chance(i, 7) * ground + now * (0.6 + chance(i, 8)), ground);
    out.push(["dot", mod(chance(i, 9) * w + 24 * sin(t * 0.8 + i), w), y, 2 + 4 * chance(i, 10), p.sparks, 0.15 + 0.4 * Math.abs(sin(t * 1.4 + i))]);
  }
  if (p.bubbles) for (let i = 0; i < 30; i++) {
    const y = h - mod(chance(i, 7) * h + now * (1.5 + 2 * chance(i, 8)), h);
    out.push(["dot", chance(i, 9) * w + 18 * sin(t * 1.5 + i), y, 4 + 12 * chance(i, 10), "#d8f4ff", 0.28]);
  }
  const away = Math.min(1, (frames - f) / 5);
  if (scene.host) out.push(...speaker(scene, f, t, w, ground, unit, format, away));
  const spots = C.spots[format][Math.max(0, scene.cast.length - 1)];
  scene.cast.forEach(([at, name, way], i) => { if (f >= at) out.push(...actor(name, way, (f - at) / FPS, spots[i][0] * w, ground, spots[i][1] * C.size[format] * unit, w, away)); });
  for (const [name, up, speed] of p.front || []) out.push(["strip", name, now * speed, ground - up * unit]);
  if (scene.weather === "rain") {
    out.push(["shade", "#0a1430", 0.22]);
    for (let i = 0; i < 110; i++) {
      const fast = 30 + 16 * chance(i, 11), y = mod(chance(i, 12) * (h + 120) + now * fast, h + 120) - 120, x = mod(chance(i, 13) * (w + 200) - y * 0.16, w + 200) - 100;
      out.push(["line", x, y, x - fast * 0.32, y + fast * 2, 3.5, "#d6e8ff", 0.42]);
    }
  } else if (scene.weather === "snow") for (let i = 0; i < 90; i++) {
    const y = mod(chance(i, 12) * (h + 40) + now * (2 + 3 * chance(i, 11)), h + 40) - 20;
    out.push(["dot", mod(chance(i, 13) * w + 40 * sin(t * 0.9 + i), w), y, 3 + 7 * chance(i, 14), "#ffffff", 0.8]);
  }
  return out;
}

function actor(name, way, t, x, ground, s, w, away) {
  const pop = spring(t) * away;
  if (way === "float") {
    const y = ground - s * 0.66 + s * 0.035 * sin(t * 2.1);
    return [["dot", x, y, s * 0.5 * pop, "#ffffff", 0.16], ["img", name, x, y, s * 0.8, pop, pop, 4 * sin(t * 1.7), 1]];
  }
  if (way === "fly" || way === "swim") {
    const come = w * 0.7 * 2 ** (-6 * t), y = ground - s * (way === "fly" ? 0.78 : 0.62) + s * 0.08 * sin(t * 2.6);
    return [["img", name, x + come - 22 * t, y, s * 0.9, away, away, 5 * sin(t * 2.6 + 1), 1]];
  }
  if (way === "sail") {
    const come = w * 0.7 * 2 ** (-5 * t);
    return [["img", name, x + come - 18 * t, ground - s * 0.36 + s * 0.03 * sin(t * 2.4), s, away, away, 4 * sin(t * 1.9), 1]];
  }
  if (way === "drive") {
    const come = w * 0.8 * 2 ** (-5 * t), jump = Math.abs(sin(t * 9)) * s * 0.018;
    return [["oval", x + come - 26 * t, ground + s * 0.03, s * 0.4 * away, s * 0.05, "#000000", 0.22], ["img", name, x + come - 26 * t, ground - s * 0.44 * away - jump, s, away, away, -7 * 2 ** (-5 * t), 1]];
  }
  if (way === "grow") return [["oval", x, ground + s * 0.03, s * 0.42 * Math.min(1, pop), s * 0.05, "#000000", 0.2], ["img", name, x, ground - s * 0.46 * pop, s, Math.min(1, t * 6) * away * (1 + 0.012 * sin(t * 2)), pop, 1.4 * sin(t * 1.5), 1]];
  const hop = t > 0.5 ? Math.abs(sin(t * 3.3)) : 0, flat = t > 0.5 ? 0.05 * Math.max(0, 1 - hop * 4) : 0;
  return [["oval", x, ground + s * 0.03, s * (0.4 - 0.08 * hop) * Math.min(1, pop), s * 0.05, "#000000", 0.24 - 0.08 * hop], ["img", name, x, ground - s * (0.45 * pop * (1 - flat) + 0.09 * hop), s, pop * (1 + flat), pop * (1 - flat), 3 * sin(t * 3.3), 1]];
}

/** The small robot that speaks when no drawing fits. */
function speaker(scene, f, t, w, ground, unit, format, away) {
  const s = unit * C.size[format] * 0.95, pop = spring((f - scene.since) / FPS) * away, x = w / 2, y = ground - s * 0.56 + s * 0.025 * sin(t * 2.2), turn = 3 * sin(t * 1.4);
  const word = scene.talk.find(([a, b]) => a <= f && f < b), wide = word ? Math.abs(sin((f - word[0]) * 0.62 + 0.5)) : 0, blink = mod(t, 3.7) < 0.13 ? 0.12 : 1, k = (s / 32) * pop, a = (turn * Math.PI) / 180;
  const part = (px, py, pw, ph, colour) => { const dx = (px - 16) * k, dy = (py - 16) * k; return ["pill", x + dx * Math.cos(a) - dy * sin(a), y + dx * sin(a) + dy * Math.cos(a), pw * k, ph * k, turn, colour, 1]; };
  return [["oval", x, ground + s * 0.03, s * 0.36 * Math.min(1, pop), s * 0.045, "#000000", 0.24], ["img", "host", x, y, s, pop, pop, turn, 1],
    part(10.2, 14.4, 2.7, 5 * blink, "#35b6ff"), part(21.8, 14.4, 2.7, 5 * blink, "#35b6ff"), part(16, 24.4, 7.6 - 2.4 * wide, 1.3 + 3.4 * wide, "#3a2350")];
}

// ---------------------------------------------------------------- drawing it

async function image(folder, name) {
  const id = `${folder}/${name}`;
  if (!images.has(id)) {
    for (let tries = 0; ; tries++) try {
      const r = await fetch(new URL(`${id}.webp`, HOME));
      if (!r.ok) throw new Error(r.status);
      images.set(id, await createImageBitmap(await r.blob()));
      break;
    } catch { if (tries > 2) throw new Error("A cartoon drawing could not be loaded. Check your internet connection and try again."); await new Promise((ok) => { setTimeout(ok, 1200 * (tries + 1)); }); }
  }
  return images.get(id);
}

/** Loads everything that a scene needs, so that drawing never has to wait. */
export async function ready(scene) {
  const p = C.places[scene.place], strips = [...p.strips, ...(p.front || [])].map((s) => s[0]).concat(p.above || []);
  const things = [...scene.cast.map((c) => c[1]), scene.host && "host", p.moon && "1f315", p.planet && "1fa90", p.clouds && "2601"].filter(Boolean);
  if (images.size > 160) { for (const i of images.values()) i.close(); images.clear(); } // a long film on a phone
  await Promise.all([...strips.map((n) => image("scenery", n)), ...things.map((n) => image("things", n))]);
}

export function draw(x, list, format) {
  const [w, h] = R.shape[format];
  x.imageSmoothingQuality = "high";
  for (const [kind, ...a] of list) {
    if (kind === "sky") {
      const g = x.createLinearGradient(0, 0, 0, h * C.ground[format]);
      C.places[a[0]].sky.forEach((c, i) => g.addColorStop([0, 0.55, 1][i], c));
      x.globalAlpha = 1; x.fillStyle = g; x.fillRect(0, 0, w, h);
    } else if (kind === "strip") {
      const im = images.get(`scenery/${a[0]}`);
      x.globalAlpha = 1;
      for (let l = -mod(a[1], im.width); l < w; l += im.width) x.drawImage(im, l, Math.round(a[2]));
    } else if (kind === "img") {
      const [name, cx, cy, size, sx, sy, turn, alpha] = a;
      if (!(sx > 0 && sy > 0)) continue;
      x.save(); x.globalAlpha = alpha; x.translate(cx, cy); x.scale(sx, sy); x.rotate((turn * Math.PI) / 180);
      x.drawImage(images.get(`things/${name}`), -size / 2, -size / 2, size, size); x.restore();
    } else if (kind === "dot" || kind === "oval") {
      const [cx, cy, rx, ry, colour, alpha] = kind === "dot" ? [a[0], a[1], a[2], a[2], a[3], a[4]] : a;
      if (!(rx > 0 && ry > 0)) continue;
      x.globalAlpha = alpha; x.fillStyle = colour; x.beginPath(); x.ellipse(cx, cy, rx, ry, 0, 0, 2 * Math.PI); x.fill();
    } else if (kind === "pill") {
      const [cx, cy, wide, tall, turn, colour, alpha] = a;
      if (!(wide > 0 && tall > 0)) continue;
      x.save(); x.globalAlpha = alpha; x.fillStyle = colour; x.translate(cx, cy); x.rotate((turn * Math.PI) / 180);
      x.beginPath(); x.roundRect(-wide / 2, -tall / 2, wide, tall, Math.min(wide, tall) / 2); x.fill(); x.restore();
    } else if (kind === "line") {
      x.globalAlpha = a[6]; x.strokeStyle = a[5]; x.lineWidth = a[4]; x.lineCap = "round"; x.beginPath(); x.moveTo(a[0], a[1]); x.lineTo(a[2], a[3]); x.stroke();
    } else if (kind === "shade") { x.globalAlpha = a[1]; x.fillStyle = a[0]; x.fillRect(0, 0, w, h); }
  }
  x.globalAlpha = 1;
}
