"use strict";
/* “Make it once more”: a finished video in the other shape, or in another language. Both editions use this file.
   tall: the finished one is a Short. seconds: its length. languages: entries for the search list. value: the language that is offered first.
   can: a writing key translates. shape, translate, request, answer: functions that return a promise; they fail with a sentence that says what to do. */
function onceMore({ tall, seconds, languages, value, can, shape, translate, request, answer }) {
  const make = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const alert = make("p", { className: "chat-says", hidden: true }), name = () => languages.find((l) => l.value === value).text.replace(/ \(.*/, "");
  alert.setAttribute("role", "alert");
  const press = (button, words, work) => button.addEventListener("click", async () => {
    const before = button.textContent;
    alert.hidden = true;
    button.disabled = true; button.textContent = words;
    try { await work(button); } catch (e) {
      alert.textContent = e instanceof TypeError ? "That did not work. Check your internet connection and try again." : e.message || "That did not work. Try again.";
      alert.hidden = false;
      button.after(alert);
    }
    button.disabled = false; button.textContent = before;
  });
  const other = make("button", { type: "button", id: "other-shape", textContent: tall ? "Also as a normal video" : seconds > 180 ? "Also as a tall video" : "Also as a Short" });
  press(other, "Starting…", shape);
  const place = make("div", { className: "again-way" });
  const way = () => {
    if (can) {
      const go = make("button", { type: "button", id: "other-language", textContent: `Make it in ${name()}` });
      press(go, "Starting…", (b) => translate(value, b));
      return place.replaceChildren(go);
    }
    place.replaceChildren(ownChat({ open: false, title: `Translate it into ${name()} with my own ChatGPT, Claude or Gemini`, busy: "One moment…",
      holds: "Everything is in it: your whole script, and the rules for a translation that sounds natural.", request: () => request(value), answer: (text) => answer(value, text) }));
  };
  const list = finder({ id: "again-language", label: "The same video in another language", hint: `Search ${languages.length} languages or a country`, options: languages, value, onchange: (v) => { value = v; way(); } });
  way();
  const root = make("div", { className: "again" }, make("h3", { textContent: "Make it once more" }), make("p", { textContent: "Same words, same pictures. This one stays as it is." }), other, list, place);
  return root;
}
