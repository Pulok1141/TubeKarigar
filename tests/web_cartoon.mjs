// Plans and draws cartoon films the way the website does, so a test can compare them with the Windows app.
import { readFile } from "node:fs/promises";
globalThis.fetch = async (url) => ({ ok: true, json: async () => JSON.parse(await readFile(url, "utf8")) });
const { open, plan, frame, drawings } = await import(new URL("../site/make/cartoon.js", import.meta.url));
let raw = "";
for await (const c of process.stdin) raw += c;
const out = [];
for (const j of JSON.parse(raw)) {
  await open(j.language);
  const made = plan(j.scenes, j.spoken, j.shots, j.language, j.title, j.format);
  out.push({ words: j.spoken.map((s) => drawings(s.words.map((w) => w.t), j.language)), plan: made,
    frames: j.at.map(([n, f]) => frame(made[n], f, j.shots[n].start, j.shots[n].end - j.shots[n].start, j.format)) });
}
process.stdout.write(JSON.stringify(out));
