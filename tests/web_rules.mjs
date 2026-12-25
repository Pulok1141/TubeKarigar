// Runs the website's own rules on the sentences that come in, so a test can compare them with the Windows app.
import { readFile } from "node:fs/promises";
globalThis.fetch = async (url) => ({ json: async () => JSON.parse(await readFile(url, "utf8")) });
const T = await import(new URL("../site/make/text.js", import.meta.url));
let raw = "";
for await (const c of process.stdin) raw += c;
const jobs = JSON.parse(raw);
process.stdout.write(JSON.stringify(jobs.map(({ text, language, own, words }) => {
  const w = words || T.splitWords(text, language);
  return { words: T.splitWords(text, language), aloud: T.aloud(w, language, T.ownList(own)), sentences: T.sentences(text), scenes: T.parseScript(text, language), tidy: T.tidy(text), ends: w.map(T.endsPhrase) };
})));
