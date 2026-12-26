// Free moving clips from Wikimedia Commons and NASA, read by the visitor's own browser. The same rules as tubekarigar/clips.py.
import { R } from "./text.js";
import { COMMONS, FREE, GENERAL, HEAVY, EVENTS, alike, judged, meets, minus, phrases, plain, ranked, said, wait, wiki, wordsOf } from "./pictures.js";
const TALK = new Set(R.talk), LAND = new Set(R.land), FINE = new Set(R.fine), INFO = { prop: "videoinfo|categories", viprop: "url|size|mime|derivatives|extmetadata", cllimit: "max", clshow: "!hidden" };
const LARGEST = 16e6, ALL = (navigator.deviceMemory || 4) > 4 ? 320e6 : 160e6, SPOTS = [0.12, 0.45, 0.75], ROOM = 4;

/** The sharpest copy that a phone can load quickly. */
function copy(v) {
  const made = (v.derivatives || []).filter((d) => /^\d+p\.(vp9\.)?webm$/.test(d.transcodekey || "")).map((d) => ({ url: d.src, width: Number(d.width), height: Number(d.height), size: ((d.bandwidth || 0) * v.duration) / 8 }))
    .filter((d) => Math.min(d.width, d.height) <= 1100 && d.size <= LARGEST).sort((a, b) => b.height - a.height);
  return made[0] || (v.size <= LARGEST ? { url: v.url, width: v.width, height: v.height, size: v.size } : null);
}

/** The beginnings of the words, so that “bees” and “bee” are the same. */
const near = (t) => new Set((t.toLowerCase().match(/\p{L}[\p{L}\p{M}]{2,}/gu) || []).map((w) => (w.replace(/s+$/, "") || w).slice(0, 5)));

/** Does the title name what was searched? “Istanbul tram” needs Istanbul, “espresso machine” needs espresso. */
export function about(title, query) {
  const words = wordsOf(query).filter((w) => near(w).size), has = near(title), big = (w) => /^\p{Lu}/u.test(w), isName = words.slice(1).some(big);
  let names = words.length > 1 ? words.filter((w, i) => big(w) && (i || isName || !GENERAL.has(w.toLowerCase()))) : [];
  if (names.length) {
    const own = names.filter((w) => !LAND.has(w.toLowerCase()));
    if (own.length) names = own;
    return names.every((w) => [...near(w)].every((s) => has.has(s)));
  }
  const clear = words.find((w) => !GENERAL.has(w.toLowerCase())) || words[0];
  return Boolean(clear) && meets(near(clear), has);
}

/** sure: from an album about exactly this. Otherwise the title must name it: a wrong clip is worse than a good photo. */
function records(d, query, sure) {
  return (d.query?.pages || []).sort((a, b) => (a.index || 0) - (b.index || 0)).flatMap((p) => {
    const v = p.videoinfo?.[0] || {}, m = v.extmetadata || {}, licence = plain(m.LicenseShortName?.value), title = p.title.replace(/^[^:]*:/, "").replace(/\.\w+$/, "");
    if (!FREE.test(licence) || !/^(video\/|application\/ogg)/.test(v.mime || "") || !v.height || !(v.duration >= 2.5 && v.duration <= 1800)) return [];
    if (!sure && !about(title, query) && (/\s\p{Lu}/u.test(query) || [...near(title)].filter((s) => near(query).has(s)).length < 2)) return [];
    const albums = minus(said((p.categories || []).map((c) => c.title.replace(/^[^:]*:/, "")).join(" ")), said(query));
    if (meets(minus(albums, FINE), TALK)) return [];
    if (meets(minus(said(title), said(query)), TALK) || meets(minus(said(title), said(query)), HEAVY) || meets(minus(said(title), said(query)), EVENTS)) return [];
    const c = copy(v);
    return c && Math.min(c.width, c.height) >= 460 ? [{ id: p.title, title, author: plain(m.Artist?.value) || "Unknown author", licence, page: v.descriptionurl, ...c, seconds: v.duration }] : [];
  });
}

const forms = (p) => [...new Set([/ies$/.test(p) ? p.replace(/ies$/, "y") : /[^s]s$/.test(p) ? p.slice(0, -1) : `${p.replace(/([^aeiou])y$/, "$1ie")}s`, p])];
const kept = new Map();
let restUntil = 0;
export function search(query, tall, signal) {
  if (!kept.has(query)) kept.set(query, (async () => {
    let out = [];
    const isName = /\s\p{Lu}/u.test(query), names = phrases(query).flatMap((p) => forms(isName || /^\p{Lu}/u.test(p) ? p : p.toLowerCase())).map((n) => `Category:Videos of ${n}`);
    if (!names.length) return [];
    const d = await wiki(COMMONS, { titles: names.join("|"), prop: "categoryinfo", redirects: 1 }, signal), moved = Object.fromEntries((d.query?.redirects || []).map((r) => [r.from, r.to]));
    const full = new Set((d.query?.pages || []).filter((p) => p.categoryinfo?.files).map((p) => p.title));
    for (const [i, n] of names.entries()) {
      const title = moved[n] || n;
      if (!full.delete(title)) continue;
      out.push(...records(await wiki(COMMONS, { generator: "categorymembers", gcmtitle: title, gcmtype: "file", gcmlimit: 50, ...INFO }, signal), query, i < 2));
      if (out.length >= 8) break;
    }
    for (let k = 0; k < 4 && Date.now() >= restUntil; k++) { // its search is often “too busy”, and answers a moment later
      const s = await wiki(COMMONS, { generator: "search", gsrsearch: `${query} filetype:video`, gsrnamespace: 6, gsrlimit: 40, ...INFO }, signal);
      if (!s.error) { out = [...records(s, query, false), ...out]; break; }
      if (k === 3) restUntil = Date.now() + 60000;
      await wait(1500, signal);
    }
    return ranked(query, [...new Map(out.map((r) => [r.id, r])).values()], tall);
  })().catch((e) => { kept.delete(query); throw e; }));
  return kept.get(query);
}

const SPACE = new Set(R.space), CHAT = new Set(R.chat), VIEW = new RegExp(R.view, "i"), OTHERS = new RegExp(R.others, "i"), NASA = "https://images-assets.nasa.gov/";
/** Is this film by NASA itself, a plain view, and about the search? */
export function nasaView(d, query) {
  const title = d.title || "", who = `${d.photographer || ""} ${d.secondary_creator || ""}`.trim();
  return (!who || who.includes("NASA")) && !OTHERS.test(`${title} ${who} ${d.description || ""}`) && VIEW.test(title) && !meets(minus(said(title), said(query)), CHAT) && about(title, query);
}

const views = new Map();
/** NASA's archive is asked only when a search is about its world. A shot reads just its seconds from the film. */
export function nasa(m, query, signal) {
  if (!meets(said(query), SPACE)) return Promise.resolve([]);
  if (!views.has(query)) views.set(query, (async () => {
    const address = (u) => encodeURI(decodeURI(u.replace(/^http:/, "https:"))), ask = async (u) => { const r = await fetch(u, { signal }); if (!r.ok) throw new Error("NASA's archive did not answer."); return r.json(); };
    const d = await ask(`https://images-api.nasa.gov/search?${new URLSearchParams({ q: query.slice(0, 100), media_type: "video", page_size: 100 })}`), plainOnes = new Map();
    for (const i of d.collection.items) if (nasaView(i.data[0], query) && !plainOnes.has(alike(i.data[0].title))) plainOnes.set(alike(i.data[0].title), i);
    const out = await Promise.all([...plainOnes.values()].slice(0, 5).map(async (i) => {
      try {
        const files = (await ask(`https://images-api.nasa.gov/asset/${encodeURIComponent(i.data[0].nasa_id)}`)).collection.items.map((f) => address(f.href)), url = ["medium", "large"].map((s) => files.find((u) => u.startsWith(NASA) && u.endsWith(`~${s}.mp4`))).find(Boolean), { title, nasa_id: id, photographer: who = "" } = i.data[0];
        const track = await new m.Input({ source: new m.UrlSource(url), formats: m.ALL_FORMATS }).getPrimaryVideoTrack(), seconds = await track.computeDuration();
        if (Math.min(track.displayWidth, track.displayHeight) < 460 || seconds < 2.5 || seconds > (title.startsWith("Earth") ? 7200 : 900) || meets(minus(said(title), said(query)), TALK)) return null;
        return { id: `nasa:${id}`, title, author: /NASA/.test(who) && who.length < 50 ? who : "NASA", licence: "Public domain", page: `https://images.nasa.gov/details/${encodeURIComponent(id)}`, url, width: track.displayWidth, height: track.displayHeight, seconds, inside: true };
      } catch { signal?.throwIfAborted(); return null; }
    }));
    return out.filter(Boolean);
  })().catch(() => { signal?.throwIfAborted(); views.delete(query); return []; }));
  return views.get(query);
}

/** A title or a chart is even to the last dot. A bird in a plain sky is not. */
function even(a) {
  let n = 0;
  for (let y = 0; y < 63; y++) for (let x = 0; x < 63; x++) { const p = (y * 64 + x) * 4; if ([0, 1, 2].every((k) => a[p + k] === a[p + 4 + k] && a[p + k] === a[p + 256 + k])) n++; }
  return n / 3969 >= 0.7;
}

/** Opens a clip and finds a calm stretch in it: no cut to another scene, not black, not a title card, really moving. */
export async function open(m, file, need, spot = 0, strict = true) {
  const track = await new m.Input({ source: typeof file === "string" ? new m.UrlSource(file) : new m.BlobSource(file), formats: m.ALL_FORMATS }).getPrimaryVideoTrack();
  if (!track || !(await track.canDecode())) throw new Error("This browser cannot show this clip.");
  const first = Math.max(0, await track.getFirstTimestamp()), last = await track.computeDuration(), whole = last - first;
  if (whole < need * (strict ? 0.75 : 0.3)) throw new Error("The clip is too short.");
  const start = first + (whole > need + 1 ? Math.min(whole - need, whole * SPOTS[spot]) : 0), end = Math.min(last, start + need + ROOM), looks = [];
  if (strict) {
    const sink = new m.CanvasSink(track, { width: 64, height: 64, fit: "fill", poolSize: 1 }), times = [];
    for (let t = start; t < end - 0.05; t += 0.2) times.push(t);
    let was = null;
    for await (const c of sink.canvasesAtTimestamps(times)) {
      if (!c) break;
      const a = c.canvas.getContext("2d").getImageData(0, 0, 64, 64).data, grey = new Float32Array(4096), rows = new Float32Array(64), columns = new Float32Array(64);
      let sum = 0, step = 0;
      for (let i = 0; i < 4096; i++) { grey[i] = (a[i * 4] + a[i * 4 + 1] + a[i * 4 + 2]) / 3; sum += grey[i]; rows[i >> 6] = Math.max(rows[i >> 6], grey[i]); columns[i & 63] = Math.max(columns[i & 63], grey[i]); if (was) step += Math.abs(grey[i] - was[i]); }
      looks.push({ light: sum / 4096, step: step / 4096, rows, columns, graphic: looks.length % 8 === 4 && judged(c.canvas) === "graphic" && even(a) });
      was = grey;
    }
    const usual = looks.map((l) => l.step).sort((a, b) => a - b)[looks.length >> 1] || 0, edges = [0, ...looks.flatMap((l, i) => (i && l.step > 16 && l.step > 5 * usual + 4 ? [i] : [])), looks.length];
    let a = 0, b = 0;
    for (let i = 1; i < edges.length; i++) if (edges[i] - edges[i - 1] > b - a) [a, b] = [edges[i - 1], edges[i]];
    const part = looks.slice(a, b), have = part.length * 0.2;
    if (have < need * 0.75) throw new Error("The clip changes its view too quickly.");
    if (part.reduce((s, l) => s + l.light, 0) / part.length < 34 || part.some((l) => l.graphic) || part.slice(1).reduce((s, l) => s + l.step, 0) / part.length < 0.22) throw new Error("Nothing to see in this clip.");
    const from = start + a * 0.2 + (a ? 0.2 : 0), rest = have - (a ? 0.2 : 0);
    const most = (k) => Array.from({ length: 64 }, (_, i) => Math.max(...part.map((l) => l[k][i]))), edge = (line) => { const n = line.findIndex((v) => v > 30); return n >= 2 && n <= 24 ? (n + 1) / 64 : 0; };
    const across = most("columns"), down = most("rows"), black = [edge(across), edge(down), edge(across.reverse()), edge(down.reverse())]; // black edges around the picture, as parts of its size
    return { track, black, from: from + Math.max(0, rest - need) / 2, slow: Math.max(1, need / rest) };
  }
  return { track, first, last, from: start, slow: 1 };
}

/** Clips for these shots, where they fit: a map from the number of the shot to {clip, record}. The others get a photo. */
export async function find(m, scenes, shots, free, half, tall, tell, signal) {
  // half: every other shot, and the ones between only when those find nothing
  const wanted = half ? [...free.filter((_, i) => i % 2 === 0), ...free.filter((_, i) => i % 2)] : free, enough = half ? Math.ceil(free.length / 2) : free.length;
  const out = new Map(), tried = new Set(), bad = new Set(), shown = new Map(), looks = new Map(), files = new Map();
  let loaded = 0, refused = 0;
  for (const [i, n] of wanted.entries()) {
    signal?.throwIfAborted();
    if (out.size >= enough) break;
    tell(half ? out.size : i, enough);
    const need = (shots[n].end - shots[n].start) / 30, scene = scenes[shots[n].scene], found = [];
    if (loaded > ALL || refused > 5) break;
    for (const q of scene.search?.length ? scene.search : scene.spare || []) {
      const views = await nasa(m, q, signal);
      let clips = [];
      try { clips = await search(q, tall, signal); } catch { signal?.throwIfAborted(); }
      for (let k = 0; k < Math.max(views.length, clips.length); k++) found.push(...[views[k], clips[k]].filter(Boolean));
    }
    let left = 4;
    search: for (let spot = 0; spot < SPOTS.length; spot++) for (const r of found) {
      const key = `${r.id}@${spot}`, look = alike(r.title) || r.id;
      if (tried.has(key) || bad.has(r.id) || r.seconds < need * 0.8 || (spot && r.seconds < 14 * (spot + 1)) || (shown.get(r.id) || []).some((k) => Math.abs(k - n) < 4) || (!spot && (looks.get(look) || 0) >= 3)) continue;
      tried.add(key);
      if (!left--) break search;
      try {
        if (r.inside) { files.set(r.id, r.url); loaded += 5e6; }
        else if (!files.has(r.id)) {
          const a = await fetch(r.url, { signal });
          if (!a.ok) { refused++; if (a.status === 429) await wait(4000, signal); throw new Error("not now"); }
          files.set(r.id, await a.blob());
          loaded += files.get(r.id).size;
          refused = 0;
        }
        out.set(n, { clip: await open(m, files.get(r.id), need, spot), record: r });
        shown.set(r.id, [...(shown.get(r.id) || []), n]);
        looks.set(look, (looks.get(look) || 0) + 1);
        break search;
      } catch { signal?.throwIfAborted(); if (!spot) bad.add(r.id); }
    }
  }
  tell(enough, enough);
  return out;
}
