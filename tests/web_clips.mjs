// Asks the website's own rule whether a title fits a search, so a test can compare it with the Windows app.
import { readFile } from "node:fs/promises";
Object.defineProperty(globalThis, "navigator", { value: { language: "en", deviceMemory: 8 }, configurable: true });
globalThis.fetch = async (url) => ({ json: async () => JSON.parse(await readFile(url, "utf8")) });
const { about, nasaView } = await import(new URL("../site/make/clips.js", import.meta.url));
const { spread, simply } = await import(new URL("../site/make/paint.js", import.meta.url));
let raw = "";
for await (const c of process.stdin) raw += c;
const { takesOwn } = await import(new URL("../site/make/pictures.js", import.meta.url));
const { titles, spreads, scenes, nasa, mine } = JSON.parse(raw);
process.stdout.write(JSON.stringify({ mine: mine.map(([n, own, search]) => takesOwn(n, { search }, Array(own).fill({}))), about: titles.map(([t, q]) => about(t, q)), nasa: nasa.map(([d, q]) => nasaView(d, q)), spread: spreads.map(([a, b]) => spread(a, b)), simply: scenes.map(([s, about]) => simply(s, about)) }));
