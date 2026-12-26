// AI-made pictures without a key, from Pollinations: one every 45 seconds, with its small mark. The same rules as tubekarigar/painter.py.
import { R, sentences } from "./text.js";
import { wait } from "./pictures.js";
import { scenesToPaint } from "./write.js";
const PAGE = "https://pollinations.ai";
let nextTurn = 0;

async function paint(prompt, seed, tall, signal) {
  const [width, height] = tall ? [768, 768] : [864, 672]; // shapes that are shown whole, so the mark is never cut off
  let status = 0;
  for (let k = 0; k < 3; k++) {
    if (nextTurn > Date.now()) await wait(nextTurn - Date.now(), signal);
    const r = await fetch(`https://image.pollinations.ai/prompt/${encodeURIComponent(prompt.replace(/[^A-Za-z0-9,.-]+/g, " ").slice(0, 600))}?width=${width}&height=${height}&seed=${seed}&safe=true`, { signal, referrerPolicy: "no-referrer" });
    nextTurn = Date.now() + 46000;
    if (r.ok && r.headers.get("content-type")?.startsWith("image/")) return r.blob();
    status = r.status;
    if (![402, 429].includes(status)) break;
    nextTurn = Date.now() + Math.min(90, Number(/retry after (\d+)/i.exec(await r.text())?.[1]) + 1 || 46) * 1000;
  }
  throw new Error(`The picture service made no picture (answer ${status}).`);
}

/** Words the painters understand: they learned from English. */
const latin = (t) => (t.match(/[\x20-\x7e]/g) || []).length >= 0.95 * t.length;
/** Without a writing key: the picture words of the scene, or else what is said in it. */
export function simply(scene, about) {
  if (scene.search?.length) return scene.search.map((q) => (!about || q.toLowerCase().includes(about.toLowerCase()) ? q : `${q}, ${about}`));
  if (latin(scene.say)) return sentences(scene.say).map((x) => (about && x.replace(/[.!?]+$/, "") !== about.replace(/[.!?]+$/, "") ? `${about}: ${x}` : x));
  return scene.spare || [];
}

export const spread = (many, most) => (many <= most ? [...Array(many).keys()] : Array.from({ length: most }, (_, i) => Math.floor((i * many) / most)));

/** AI pictures for some of the free shots, evenly over the film: a map from the number of the shot to {blob, record}. */
export async function find(scenes, shots, free, { title, look, wishes, key }, tall, tell, signal) {
  const out = new Map(), wanted = spread(free.length, R.keyless).map((i) => free[i]), [, name, style] = R.looks.find((l) => l[0] === look) || R.looks[0], count = new Map(), same = new Map(), about = latin(title) ? title : "";
  let told = null, trouble = "", failed = 0;
  tell(0, wanted.length);
  if (key) try { told = await scenesToPaint(scenes, title, name, wishes, key, signal); } catch { signal?.throwIfAborted(); }
  told ||= scenes.map((s) => simply(s, about));
  for (const [i, n] of wanted.entries()) {
    const scene = shots[n].scene, k = count.get(scene) || 0, ideas = told[scene]?.length ? told[scene] : [about || "a calm landscape"];
    const idea = ideas[k % ideas.length].replace(/[. ]+$/, ""), seed = (same.get(idea) || 0) + 1; // the same words with another seed make another picture
    count.set(scene, k + 1);
    same.set(idea, seed);
    tell(i, wanted.length);
    try {
      out.set(n, { blob: await paint(`${idea}. ${style}`, seed, tall, signal), record: { id: `ai:${n}`, title: idea.slice(0, 140), author: "AI (Pollinations)", licence: R.madeWithAi, page: PAGE, ai: true } });
    } catch (e) { signal?.throwIfAborted(); trouble = e.message; if (++failed >= 3) break; }
  }
  tell(wanted.length, wanted.length);
  return { found: out, trouble };
}
