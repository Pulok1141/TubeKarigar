// Lets the website write the request for somebody's own chat and read the answer, so a test can compare both with the Windows app.
import { readFile } from "node:fs/promises";
let raw = "";
for await (const c of process.stdin) raw += c;
const { jobs, pages, script } = JSON.parse(raw);
globalThis.location = { origin: "https://example.org" };
const later = setTimeout;
globalThis.setTimeout = (f) => later(f, 0);  // no polite waiting here: nothing leaves this computer
globalThis.fetch = async (url) => (String(url).startsWith("file:") ? { json: async () => JSON.parse(await readFile(url, "utf8")) } : Response.json({ query: { pages } }));
const { chatRequest, fromChat, writtenIn, translationForChat, translatedByChat } = await import(new URL("../site/make/write.js", import.meta.url));
const out = [];
const turn = (text, language, more) => { try { return translatedByChat(text, script, language, more); } catch (e) { return e.message; } };
for (const { ask, answers, hello, turned } of jobs) {
  const r = await chatRequest(ask);
  const again = translationForChat(script, ask.language);
  out.push({ ...r, again, turned: [...turned, again].flatMap((a) => [turn(a, ask.language, true), turn(a, ask.language, false)]), own: writtenIn(hello, ask.language), read: answers.map((a) => { try { return fromChat(a === "REQUEST" ? r.text : a, ask.language, r.facts); } catch (e) { return e.message; } }) });
}
process.stdout.write(JSON.stringify(out));
