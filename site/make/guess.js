"use strict";
/** Which language is this text in, judged by its letters? `now` is kept whenever it can be written with these letters.
 *  The website uses a copy of this file: tools/site.py makes it. */
const LETTERS = {
  Bengali: ["bn"], Devanagari: ["hi", "mr", "ne"], Arabic: ["ar", "ur", "ps", "fa"], Cyrillic: ["ru", "uk", "kk", "mk", "sr", "mn", "bg"], Greek: ["el"], Hebrew: ["he"],
  Thai: ["th"], Lao: ["lo"], Khmer: ["km"], Myanmar: ["my"], Georgian: ["ka"], Tamil: ["ta"], Telugu: ["te"], Kannada: ["kn"], Malayalam: ["ml"], Gujarati: ["gu"], Sinhala: ["si"],
  Ethiopic: ["am"], Hangul: ["ko"], Hiragana: ["ja"], Katakana: ["ja"], Han: ["zh", "ja"], Canadian_Aboriginal: ["iu"], Latin: [],
};
const OTHERS = new Set(Object.values(LETTERS).flat());
/** Letters or words that only one of the languages sharing an alphabet uses. The first match wins. */
const CLUES = [["mr", /ळ|आहे/u], ["ne", /छ[।\s]|हुन्छ|गर्न|(^|\s)यो\s/u], ["ur", /[ٹڈڑےں]/u], ["ps", /[ټډړږښځڅګېۍ]/u], ["fa", /[پچژگکی]/u],
  ["kk", /[әғқңұһ]/iu], ["uk", /[іїєґ]/iu], ["mk", /[ѓќѕ]|(?=.*[јљњџ])(?=.*\sе\s)/isu], ["sr", /[ђћџљњј]/iu], ["mn", /[өү]|(^|\s)(байна|энэ|бол|нь)(\s|[.,])/iu],
  ["ru", /[ыэё]/iu], ["bg", /ъ|\s(е|са|това|се)\s/iu], ["ja", /[\p{Script=Hiragana}\p{Script=Katakana}]/u]];

function languageOf(text, now, home = []) {
  const some = text.replace(/^\s*(\[.*\]|#+)/gm, " ").slice(0, 1500), count = {};
  let all = 0;
  for (const name of Object.keys(LETTERS)) all += count[name] = (some.match(new RegExp(`\\p{Script=${name}}`, "gu")) || []).length;
  if (count.Hiragana + count.Katakana > all * 0.1) { count.Hiragana += count.Katakana + count.Han; count.Katakana = count.Han = 0; }
  if (all - count.Latin > Math.max(1, all * 0.25)) { all -= count.Latin; count.Latin = 0; }  // names like iPhone turn up in every language
  const most = Object.keys(count).reduce((a, b) => (count[b] > count[a] ? b : a));
  if (all < (most === "Latin" ? 12 : 2) || count[most] < all * 0.6) return now;
  if (most === "Latin") return OTHERS.has(now) && now !== "sr" ? home.find((l) => !OTHERS.has(l)) || "en" : now;
  const fits = LETTERS[most];
  if (fits.includes(now)) return now;
  return (CLUES.find(([l, clue]) => fits.includes(l) && clue.test(some)) || [home.find((l) => fits.includes(l)) || fits[0]])[0];
}
