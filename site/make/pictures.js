// Free photos from Wikimedia Commons, asked for by the visitor's own browser. The same rules as tubekarigar/pictures.py.
import { R, LANG, splitWords } from "./text.js";
export const COMMONS = "https://commons.wikimedia.org/w/api.php", FREE = new RegExp(R.free, "i");
const set = (l) => new Set(l);
const NOT = set(R.notPhoto), PLACES = set(R.places), FILLER = set(R.filler);
export const GENERAL = set(R.general), HEAVY = set(R.heavy), EVENTS = set(R.events);
const PHOTO = { prop: "imageinfo", iiprop: "url|size|mime|extmetadata", iiurlwidth: 1280 };
export const wait = (ms, signal) => new Promise((ok, no) => {
  const t = setTimeout(ok, ms);
  signal?.addEventListener("abort", () => { clearTimeout(t); no(signal.reason); }, { once: true });
});

let line = Promise.resolve(), restUntil = 0;
/** One question at a time, so Wikimedia is never flooded. It says how long to wait when it is busy. */
export function wiki(address, params, signal) {
  const ask = async () => {
    for (let tries = 0; ; tries++) {
      signal?.throwIfAborted();
      let r;
      try {
        r = await fetch(`${address}?${new URLSearchParams({ action: "query", format: "json", formatversion: 2, origin: "*", ...params })}`, { signal, headers: { "Api-User-Agent": `TubeKarigar-web (${location.origin})` } });
      } catch (e) { signal?.throwIfAborted(); if (tries > 1) throw e; }
      if (r?.ok) { await wait(120, signal); return r.json(); }
      if (tries > 2 || (r && r.status !== 429 && r.status < 500)) throw new Error("The photo library did not answer.");
      await wait(Math.min(31, Number(r?.headers.get("retry-after")) || 4 * (tries + 1)) * 1000, signal);
    }
  };
  const mine = line.then(ask, ask);
  line = mine.catch(() => {});
  return mine;
}

export const plain = (s) => new DOMParser().parseFromString(String(s || ""), "text/html").body.textContent.trim().replace(/\s+/g, " ").slice(0, 200);
export const said = (t) => new Set((t.toLowerCase().match(/[a-z]+/g) || []).flatMap((w) => [w, w.replace(/s+$/, "")]));
export const stems = (t) => new Set((t.toLowerCase().match(/\p{L}[\p{L}\p{M}]{2,}/gu) || []).map((w) => w.slice(0, 5)));
export const meets = (a, b) => [...a].some((x) => b.has(x)), minus = (a, b) => new Set([...a].filter((x) => !b.has(x)));

function records(d) {
  return (d.query?.pages || []).sort((a, b) => (a.index || 0) - (b.index || 0)).flatMap((p) => {
    const i = p.imageinfo?.[0] || {}, m = i.extmetadata || {}, licence = plain(m.LicenseShortName?.value);
    if (!FREE.test(licence) || !["image/jpeg", "image/png", "image/webp"].includes(i.mime) || Math.min(i.width, i.height) < 500) return [];
    const step = [1920, 1280].find((s) => s < i.width) || 1280, thumb = (i.thumburl || i.url).split("?")[0];
    return [{ id: p.title, title: p.title.replace(/^[^:]*:/, "").replace(/\.\w+$/, ""), author: plain(m.Artist?.value) || "Unknown author", licence, page: i.descriptionurl,
      url: thumb.includes("/thumb/") ? thumb.replace(/\/\d+px-(?=[^/]*$)/, `/${step}px-`) : thumb, width: i.width, height: i.height, praised: Boolean(m.Assessments?.value), png: i.mime !== "image/jpeg" }];
  });
}

export function ranked(query, found, tall) {
  const asked = stems(query), own = said(query);
  const score = (r, i) => {
    const title = stems(r.title), both = [...asked].filter((x) => title.has(x)).length, words = minus(said(r.title), own);
    return (i / 30) * 0.7 - (both ? (2 * both) / (asked.size + title.size) : 0) - (r.height > r.width === tall ? 0.2 : 0) - (r.praised ? 0.35 : 0) + (r.png || meets(words, NOT) ? 1.5 : 0)
      + (meets(words, EVENTS) ? 0.8 : 0) + (meets(words, PLACES) ? 0.6 : 0) + (meets(words, HEAVY) ? 1.2 : 0) + (Math.min(r.width, r.height) < 900 ? 0.5 : 0);
  };
  return found.map((r, i) => [score(r, i), r]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
}

export const wordsOf = (q) => (q.match(/[\p{L}\p{M}\p{N}]+(?:['’-][\p{L}\p{M}\p{N}]+)*/gu) || []).slice(0, 6);
/** The search itself, then simpler forms of it. Names and whole sentences are never taken apart: a wrong photo is worse than none. */
export function phrases(query) {
  const w = wordsOf(query);
  if (w.length < 2 || w.length > 4 || w.slice(1).some((x) => /^\p{Lu}/u.test(x))) return w.length ? [w.join(" ")] : [];
  const alone = [...w].reverse().filter((x) => x.length > 2 && !GENERAL.has(x.toLowerCase()) && !GENERAL.has(x.toLowerCase().replace(/s+$/, "")) && !/ing$/i.test(x));
  return [...new Set([...w.slice(0, -1).map((_, i) => w.slice(i).join(" ")).slice(0, 3), ...(w.length > 2 && !/ing$/i.test(w.at(-2)) ? [w.slice(0, -1).join(" ")] : []), ...alone.slice(0, 2)])];
}

async function album(phrase, signal) {
  const cap = phrase[0].toUpperCase() + phrase.slice(1), names = [...new Set([`${cap}s`, cap, cap.replace(/s$/, "")])];
  const d = await wiki(COMMONS, { titles: names.map((n) => `Category:${n}`).join("|"), prop: "categoryinfo|templates|links", tltemplates: "Template:Category redirect", plnamespace: 14, pllimit: "max", redirects: 1 }, signal);
  const pages = d.query?.pages || [], to = pages.find((p) => p.templates && p.links), full = pages.find((p) => (p.categoryinfo?.files || 0) >= 5), title = full?.title || to?.links[0].title;
  return title ? records(await wiki(COMMONS, { generator: "categorymembers", gcmtitle: title, gcmtype: "file", gcmlimit: 50, ...PHOTO }, signal)) : [];
}

const kept = new Map();
export function search(query, tall, signal) {
  const key = `${query}|${tall}`;
  if (!kept.has(key)) kept.set(key, (async () => {
    let found = [];
    for (const p of phrases(query)) {
      if (Date.now() >= restUntil) {
        const d = await wiki(COMMONS, { generator: "search", gsrsearch: `${p} filetype:bitmap haslicense:attribution|unrestricted`, gsrnamespace: 6, gsrlimit: 40, ...PHOTO }, signal);
        if (d.error) restUntil = Date.now() + 300000; // “too busy”: its albums still answer
        else found.push(...records(d));
      }
      if (Date.now() < restUntil) found.push(...await album(p, signal));
      if (found.length >= 6) break;
    }
    found = [...new Map(found.map((r) => [r.id, r])).values()];
    return ranked(query, found, tall);
  })().catch((e) => { kept.delete(key); throw e; }));
  return kept.get(key);
}

const roots = (t, language) => new Set(splitWords(t, language).map((x) => x.trim().replace(/^[.,:;!?।“”"'()¿¡؟、。]+|[.,:;!?।“”"'()¿¡؟、。]+$/g, "").toLowerCase()).filter((x) => x.length > (LANG[language].spaces ? 2 : 1)).map((x) => x.slice(0, 5)));
/** English names for a phrase in any language: the Wikipedia articles that share a word with it. */
export async function articles(phrase, language, signal) {
  try {
    const d = await wiki(`https://${R.edition[language] || language}.wikipedia.org/w/api.php`, { generator: "search", gsrsearch: phrase.slice(0, 250), gsrlimit: 4, prop: "langlinks", lllang: "en", lllimit: 20 }, signal);
    const asked = roots(phrase, language), own = language === "en" ? said(phrase) : new Set();
    const fit = (p) => { const t = roots(p.title, language); return (2 * [...asked].filter((x) => t.has(x)).length) / (asked.size + t.size || 1); };
    const names = (d.query?.pages || []).sort((a, b) => (a.index || 0) - (b.index || 0)).map((p) => [fit(p), p]).filter((x) => x[0] > 0).sort((a, b) => b[0] - a[0])
      .map(([, p]) => (language === "en" ? p.title : p.langlinks?.[0]?.title)).filter(Boolean).map((n) => n.replace(/\s*\(.*?\)$/, ""));
    return [...new Set(names)].filter((n) => !meets(minus(said(n), own), HEAVY)).slice(0, 3);
  } catch { signal?.throwIfAborted(); return []; }
}

/** "graphic" for charts, logos and cut-outs: they have large, perfectly even bright areas. "dark" for a photo that is nearly black everywhere and would look like a hole in the film. */
export function judged(image) {
  const c = document.createElement("canvas"), n = 120;
  c.width = c.height = n;
  const x = c.getContext("2d", { willReadFrequently: true });
  x.drawImage(image, 0, 0, n, n);
  const a = x.getImageData(0, 0, n, n).data;
  let even = 0, black = 0;
  for (let p = 0; p < a.length; p += 4) if (a[p] + a[p + 1] + a[p + 2] < 66) black++;
  if (black / (n * n) >= 0.96) return "dark";
  for (let i = 0; i < n * (n - 1); i++) {
    if (i % n === n - 1) continue;
    const p = i * 4;
    let d = 0;
    for (let k = 0; k < 3; k++) d = Math.max(d, Math.abs(a[p + k] - a[p + 4 + k]), Math.abs(a[p + k] - a[p + n * 4 + k]));
    if (d <= 1 && a[p] + a[p + 1] + a[p + 2] > 180) even++;
  }
  return even / (n * n) >= 0.5 ? "graphic" : "";
}

export const alike = (t) => (t.toLowerCase().match(/\p{L}{3,}/gu) || []).filter((w) => !FILLER.has(w)).slice(0, 3).join(" ");

/** The visitor's own files come first, and again wherever a scene names nothing to show. The Windows app has the same rule in own.place. */
export const takesOwn = (n, scene, own) => own.length > 0 && (n < own.length || !scene.search?.length);

/** One photo for every shot. Returns [{blob, record}] with record null for the visitor's own photos and {drawn: n} when nothing fits.
 *  ready: moving clips and AI pictures that were already found for some of the shots. */
export async function choose(scenes, shots, tall, own, ready, tell, signal) {
  const used = new Set(), looks = new Set(), out = [];
  let drawn = 0, refused = 0, trouble = "";
  const from = async function* (scene) {
    const later = [];
    for (const q of [...(scene.search || []), ...(scene.spare || [])]) {
      let found = [];
      try { found = await search(q, tall, signal); } catch (e) { signal?.throwIfAborted(); trouble = e.message; }
      for (const r of found) { if (used.has(r.id)) continue; const look = alike(r.title); if (look && looks.has(look)) later.push(r); else yield r; }
    }
    yield* later;
  };
  for (const [n, shot] of shots.entries()) {
    signal?.throwIfAborted();
    tell(n, shots.length);
    if (takesOwn(n, scenes[shot.scene], own) && !(n >= own.length && ready.get(n)?.cartoon)) { out.push({ ...own[n % own.length], record: null }); continue; }
    if (ready.has(n)) { out.push(ready.get(n)); continue; }
    let got = null, spare = null, graphics = 0;
    for await (const r of from(scenes[shot.scene])) {
      if (used.has(r.id) || refused > 8) continue;
      used.add(r.id);
      try {
        const a = await fetch(r.url, { signal });
        if (!a.ok) { refused++; if (a.status === 429) await wait(2500, signal); continue; }
        const blob = await a.blob(), image = await createImageBitmap(blob), look = judged(image);
        image.close();
        refused = 0;
        if (look === "dark") continue;
        if (look && graphics < 3) { graphics++; spare ||= { blob, record: r }; continue; }
        looks.add(alike(r.title));
        got = { blob, record: r };
        break;
      } catch { signal?.throwIfAborted(); refused++; }
    }
    got ||= spare;
    if (!got) { // a photo from long ago is better than a drawn background
      const old = out.slice(0, Math.max(0, out.length - R.apart)).find((o) => o.record && !o.clip && !out.slice(-R.apart).some((x) => x.record === o.record));
      got = old || { blob: null, record: { drawn: drawn++ } };
    }
    out.push(got);
  }
  tell(shots.length, shots.length);
  return { photos: out, trouble };
}

export function credits(photos, sources = []) {
  const seen = new Map(photos.filter((p) => p.record?.page && !p.record.ai).map((p) => [p.record.id, p.record])), painter = photos.find((p) => p.record?.ai)?.record;
  const lines = [...seen.values()].map((r) => `“${r.title}” by ${r.author} (${r.licence}) ${r.page}`);
  const cartoon = photos.some((p) => p.cartoon) ? `${lines.length ? "\n" : ""}Cartoon drawings: Microsoft Fluent Emoji (MIT licence), https://github.com/microsoft/fluentui-emoji\n` : "";
  return (lines.length ? `Pictures:\n${lines.join("\n")}\n` : "") + cartoon + (painter ? `${lines.length ? "\n" : ""}Some pictures were made with AI: ${painter.author.slice(4, -1)}, ${painter.page}\n` : "") + (sources.length ? `\nRead more:\n${sources.map((s) => `${s.title}: ${s.page}`).join("\n")}\n` : "");
}
