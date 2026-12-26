// Writes a script about any topic with the visitor's own free Gemini key. The instructions come from the Windows app.
import { R, LANG, tidy, spoken } from "./text.js";
import { wiki } from "./pictures.js";
const GEMINI = "https://generativelanguage.googleapis.com/v1beta";
const fill = (text, gaps) => {
  for (const [k, v] of Object.entries(gaps)) text = text.split(`"{{${k}}}"`).join(JSON.stringify(v)).split(`{{${k}}}`).join(typeof v === "string" ? v : JSON.stringify(v));
  return text;
};
const why = { 400: "Gemini did not accept this key. Copy it again from Google AI Studio.", 401: "Gemini did not accept this key.", 403: "Gemini did not accept this key.", 429: "Gemini has reached its free limit for now. Try again later, or paste your own words." };

async function gemini(path, key, body, signal) {
  let r;
  try {
    r = await fetch(`${GEMINI}/${path}`, { method: body ? "POST" : "GET", headers: { "x-goog-api-key": key, ...(body && { "content-type": "application/json" }) }, body: body && JSON.stringify(body), signal });
  } catch { signal?.throwIfAborted(); throw new Error("Gemini did not answer. Check your internet connection."); }
  if (!r.ok) throw Object.assign(new Error(why[r.status] || `Gemini answered with error ${r.status}. Try again in a moment.`), { status: r.status });
  return r.json();
}

/** The newest stable Flash models this key may use, as Google itself lists them. Flash has a free plan. */
export async function models(key, signal) {
  const d = await gemini("models?pageSize=1000", key, null, signal);
  const found = (d.models || []).flatMap((m) => {
    const v = /^models\/(gemini-(\d+(?:\.\d+)?)-flash(-lite)?)$/.exec(m.name);
    return v && m.supportedGenerationMethods?.includes("generateContent") ? [[v[3] ? 0 : 1, Number(v[2]), v[1]]] : [];
  }).sort((a, b) => b[0] - a[0] || b[1] - a[1]).map((x) => x[2]).slice(0, 4);
  if (!found.length) throw new Error("This key offers no free Gemini model right now.");
  return found;
}

async function ask(prompt, understand, key, signal) {
  let last;
  for (const model of await models(key, signal)) {
    try {
      const d = await gemini(`models/${model}:generateContent`, key, { contents: [{ role: "user", parts: [{ text: prompt }] }] }, signal);
      return understand((d.candidates?.[0]?.content?.parts || []).filter((p) => !p.thought).map((p) => p.text || "").join(""));
    } catch (e) { signal?.throwIfAborted(); last = e; if ([400, 401, 403].includes(e.status)) break; }
  }
  throw last;
}

const one = (x, most) => tidy(String(x ?? "")).split(/\s+/).join(" ").slice(0, most).trim(), many = (x) => (Array.isArray(x) ? x : []);
function json(answer) {
  try { return JSON.parse(answer.slice(answer.indexOf("{"), answer.lastIndexOf("}") + 1).replace(/[\u0000-\u001f]+/g, " ")); } catch { throw new Error("Gemini's answer was not complete. Try once more."); }
}
function script(answer, exactly) {
  const d = json(answer), parts = many(d.parts).filter((p) => p && spoken(one(p.say, 1200)))
    .map((p) => ({ say: one(p.say, 1200), screen: one(p.screen, 60).replace(/^[#[ ]+/, ""), pictures: many(p.pictures).map((q) => one(q, 60).replace(/[[\],;]/g, " ").trim()).filter(Boolean).slice(0, 3) }));
  if ((exactly ? parts.length !== exactly : parts.length < 2) || !one(d.title, 100)) throw new Error("Gemini's answer was not complete. Try once more.");
  return { title: one(d.title, 100), parts, check: many(d.check).map((c) => one(c, 200)).filter(Boolean).slice(0, 6), used: many(d.used).map((u) => one(u, 200)) };
}

async function notes(topic, language, signal) {
  const out = [];
  for (const [edition, most] of new Map([[R.edition[language] || language, 2], ["en", 2]])) {
    try {
      const d = await wiki(`https://${edition}.wikipedia.org/w/api.php`, { generator: "search", gsrsearch: topic.slice(0, 250), gsrlimit: most, prop: "extracts|info", exintro: 1, explaintext: 1, exlimit: most, inprop: "url" }, signal);
      for (const p of (d.query?.pages || []).sort((a, b) => (a.index || 0) - (b.index || 0))) if ((p.extract || "").length > 80) out.push({ title: p.title, page: p.fullurl, text: p.extract.split(/\s+/).join(" ").slice(0, 1600) });
    } catch { signal?.throwIfAborted(); }
  }
  return out;
}

const known = (facts) => facts.map((f) => `### ${f.title}\n${f.text}`).join("\n\n") || "(none found)";
const amount = (seconds, language) => (["zh", "ja"].includes(language) ? `${seconds * 4} to ${seconds * 5} characters` : `${Math.round(seconds * 2)} to ${Math.round(seconds * 2.4)} words`);

const wished = (w) => (w ? fill(R.prompts.wished, { wishes: w }) : "");

async function part({ topic, language, seconds, how, facts, extra, wishes, key, signal }) {
  const gaps = { language: LANG[language].name, facts: known(facts) };
  let s = await ask(fill(R.prompts.brief, { topic, how, extra: extra + wished(wishes), amount: amount(seconds, language), seconds: String(seconds), ...gaps }), script, key, signal);
  try {
    const better = await ask(fill(R.prompts.review, { script: { title: s.title, parts: s.parts, check: s.check, used: s.used }, wishes: wished(wishes), ...gaps }), script, key, signal);
    if (better.parts.length >= s.parts.length - 1) s = { ...better, check: better.check.length ? better.check : s.check, used: s.used };
  } catch { signal?.throwIfAborted(); }
  return { ...s, sources: facts.filter((f) => s.used.includes(f.title)).map(({ title, page }) => ({ title, page })) };
}

/** A whole script: facts, a first version, a careful second look. Long ones are planned first, then written chapter by chapter. */
export async function write({ topic, language, seconds, kind, wishes = "", key, tell, signal }) {
  const how = R.kinds.find((k) => k[0] === kind)[2], scene = (p) => ({ say: p.say, key: p.screen, search: p.pictures });
  tell("Reading about it…");
  const facts = await notes(topic, language, signal);
  if (seconds <= 2 * R.chapter) {
    tell("Writing, then checking every sentence…");
    const s = await part({ topic, language, seconds, how, facts, extra: "", wishes, key, signal });
    return { title: s.title, scenes: s.parts.map(scene), claims: s.check, sources: s.sources };
  }
  const total = Math.round(seconds / R.chapter);
  tell("Planning the chapters…");
  const plan = await ask(fill(R.prompts.outline, { topic, how, extra: wished(wishes), chapters: String(total), language: LANG[language].name, facts: known(facts) }), (a) => {
    const d = json(a), chapters = many(d.chapters).filter((c) => c && c.name && c.about).slice(0, total).map((c) => ({ name: one(c.name, 300), about: one(c.about, 300), look: one(c.look, 300) }));
    if (!one(d.title, 100) || chapters.length < Math.max(2, total * 0.7)) throw new Error("Gemini's plan was not complete. Try once more.");
    return { title: one(d.title, 100), chapters };
  }, key, signal);
  const out = { title: plan.title, scenes: [], claims: [], sources: [] };
  for (const [i, c] of plan.chapters.entries()) {
    tell(`Writing chapter ${i + 1} of ${plan.chapters.length}…`);
    const place = R.prompts.places[i === 0 ? 0 : i + 1 === plan.chapters.length ? 2 : 1], others = plan.chapters.filter((x) => x !== c).map((x) => x.name);
    const extra = fill(R.prompts.chapter.replace("chapter 2 of 3", `chapter ${i + 1} of ${plan.chapters.length}`).replace(R.prompts.places[1], place).replace('["{{others}}"]', "{{others}}"),
      { title: plan.title, chapter: `${c.name}: ${c.about}`, others, before: (out.scenes.at(-1)?.say || "").slice(-300), language: LANG[language].name });
    const s = await part({ topic, language, seconds: Math.round(seconds / plan.chapters.length), how, facts: [...await notes(c.look || c.name, c.look ? "en" : language, signal), ...facts.slice(0, 1)], extra, wishes, key, signal });
    out.scenes.push(...s.parts.map(scene));
    out.claims.push(...s.check.slice(0, 3));
    out.sources.push(...s.sources.filter((x) => !out.sources.some((y) => y.page === x.page)));
  }
  return out;
}

/** Everything your own ChatGPT, Claude or Gemini has to know to write this script. No key is needed. */
export async function chatRequest({ topic, language, seconds, kind, wishes = "", signal }) {
  const name = LANG[language].name, facts = await notes(topic, language, signal), how = R.kinds.find((k) => k[0] === kind)[2];
  return { text: fill(R.prompts.brief, { topic, how, extra: wished(wishes), amount: amount(seconds, language), seconds: String(seconds), language: name, facts: known(facts) }) + fill(R.prompts.chat, { language: name }), facts: facts.map(({ title, page }) => ({ title, page })) };
}

const SCRIPTS = "Latin Cyrillic Greek Arabic Hebrew Devanagari Bengali Gurmukhi Gujarati Tamil Telugu Kannada Malayalam Sinhala Thai Lao Myanmar Khmer Georgian Ethiopic Hangul Canadian_Aboriginal Armenian Oriya".split(" ").map((s) => new RegExp(`\\p{Script=${s}}`, "u")).concat(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u);
/** How much of a text uses the letters of this language, from 0 to 1. */
export function writtenIn(text, language) {
  const l = LANG[language], ours = SCRIPTS.filter((r) => r.test(l.hello + l.native)), letters = text.match(/\p{L}/gu) || [];
  return letters.length ? letters.filter((c) => ours.some((r) => r.test(c))).length / letters.length : 0;
}

/** What that chat answered, as a script. */
export function fromChat(answer, language, facts) {
  const s = pasted(answer, language);
  return { title: s.title, scenes: s.parts.map((p) => ({ say: p.say, key: p.screen, search: p.pictures })), claims: s.check, sources: facts.filter((f) => s.used.includes(f.title)) };
}
function pasted(answer, language, exactly) {
  if (answer.includes(R.prompts.shape)) throw new Error("This is the request itself. Send it in your chat first, then copy the answer and paste it here.");
  let s;
  try { s = script(answer, exactly); } catch { throw new Error("This is not the whole answer. In your chat, press the copy button of the answer and paste it here again."); }
  if (writtenIn(s.parts.map((p) => p.say).join(""), language) < 0.6) throw new Error(`This answer is not in ${LANG[language].name}. Choose its language, or ask your chat again with a new request.`);
  return s;
}

// ---- the same script in another language: { title, scenes, claims }. more: scenes without picture words may get some

const sent = (s, scenes, claims) => ({ title: s.title, parts: scenes.map((x) => ({ say: x.say, screen: x.key || "", pictures: x.search || [] })), check: claims });
const turned = (scenes, parts, more) => scenes.map((s, i) => ({ ...s, say: parts[i].say, key: s.key ? parts[i].screen : "", search: s.search?.length ? s.search : more ? parts[i].pictures : [] }));
const telling = (s, scenes, claims, before, language) => fill(R.prompts.translation, { script: sent(s, scenes, claims), many: String(scenes.length), before, language: LANG[language].name });

export async function translate(s, language, { more, key, tell, signal }) {
  const groups = [[]], out = { title: "", scenes: [], claims: [] };
  for (const x of s.scenes) {
    if (groups.at(-1).length >= R.atOnce[0] || groups.at(-1).reduce((a, y) => a + y.say.length, x.say.length) > R.atOnce[1]) groups.push([]);
    groups.at(-1).push(x);
  }
  for (const [i, some] of groups.entries()) {
    tell(groups.length > 1 ? `Translating, ${i + 1} of ${groups.length}…` : "Translating…");
    const claims = s.claims.slice(i * 6, (i + 1) * 6);
    const d = await ask(telling(s, some, claims, i ? out.scenes.at(-1).say.slice(-300) : "", language), (a) => {
      const found = script(a, some.length);
      if (writtenIn(found.parts.map((p) => p.say).join(""), language) < 0.6) throw new Error(`Gemini did not answer in ${LANG[language].name}. Try once more.`);
      return found;
    }, key, signal);
    out.title ||= d.title;
    if (claims.length) out.claims.push(...d.check);
    out.scenes.push(...turned(some, d.parts, more));
  }
  return out;
}

export function translationForChat(s, language) {
  if (s.scenes.reduce((a, x) => a + x.say.length, 0) > R.chatLetters) throw new Error("This video is too long for one answer of a chat. Add a free Gemini key: then it is translated part by part.");
  return telling(s, s.scenes, s.claims.slice(0, 6), "", language) + fill(R.prompts.chat, { language: LANG[language].name });
}
export function translatedByChat(answer, s, language, more) {
  const d = pasted(answer, language, s.scenes.length);
  return { title: d.title, scenes: turned(s.scenes, d.parts, more), claims: s.claims.length ? d.check : [] };
}

/** What an AI painter should draw for each scene: two different views, in English. */
export async function scenesToPaint(scenes, title, look, wishes, key, signal) {
  const out = [];
  for (let at = 0; at < scenes.length; at += 40) {
    const some = scenes.slice(at, at + 40), prompt = fill(R.prompts.paint.replace("1. {{numbered}}", "{{numbered}}").replace("exactly 1 entries", `exactly ${some.length} entries`), { title, look, wishes: wished(wishes), numbered: some.map((s, i) => `${i + 1}. ${s.say}`).join("\n") });
    out.push(...await ask(prompt, (a) => {
      const parts = many(json(a).parts).map((p) => many(p).map((q) => one(q, 300)).filter(Boolean).slice(0, 2));
      if (parts.length !== some.length || parts.some((p) => !p.length)) throw new Error("Gemini's answer was not complete.");
      return parts;
    }, key, signal));
  }
  return out;
}

/** English photo searches for scenes that somebody wrote by hand. */
export function pictureWords(scenes, title, key, signal) {
  const prompt = fill(R.prompts.words.replace("1. {{numbered}}", "{{numbered}}").replace("exactly 1 entries", `exactly ${scenes.length} entries`), { title, numbered: scenes.map((s, i) => `${i + 1}. ${s.say}`).join("\n") });
  return ask(prompt, (a) => {
    const parts = many(json(a).parts).map((p) => many(p).map((q) => one(q, 60)).filter(Boolean).slice(0, 3));
    if (parts.length !== scenes.length) throw new Error("Gemini's answer was not complete.");
    return parts;
  }, key, signal);
}
