"use strict";
/* A list with a search field, for the 75 languages and 309 voices. Both editions use this file.
   options: [{value, text, note, find, off, far}]. “find”: more words that lead to it. “far”: only shown while searching. */
function finder({ id, label, hint, options, value, onchange }) {
  const make = (tag, cls, more = {}) => Object.assign(document.createElement(tag), cls ? { className: cls } : {}, more);
  const plain = (s) => String(s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const root = make("div", "finder"), name = make("span", "label", { id: `${id}-label`, textContent: label });
  const button = make("button", "finder-open", { type: "button", id }), words = make("span", "", { id: `${id}-now` });
  const panel = make("div", "finder-panel", { hidden: true });
  const box = make("input", "", { type: "search", id: `${id}-search`, placeholder: hint, autocomplete: "off", spellcheck: false, enterKeyHint: "done" });
  const list = make("ul", "", { id: `${id}-list` }), none = make("p", "finder-none", { hidden: true });
  button.append(words);
  button.setAttribute("aria-haspopup", "listbox");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-labelledby", `${name.id} ${words.id}`);
  for (const [k, v] of Object.entries({ role: "combobox", "aria-expanded": "true", "aria-controls": list.id, "aria-autocomplete": "list", "aria-label": hint })) box.setAttribute(k, v);
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", label);
  none.setAttribute("role", "status");
  panel.append(box, list, none);
  root.append(name, button, panel);
  let shown = [], at = 0, texts = [];

  const show = () => { words.textContent = (options.find((o) => o.value === value) || options[0] || { text: "" }).text; };
  const load = () => { texts = options.map((o) => ({ name: plain(o.text), all: ` ${plain(`${o.text} ${o.note || ""} ${o.find || ""}`).replace(/[(),./-]+/g, " ")}` })); };
  function match(typed) {
    const asked = plain(typed).split(/[\s,]+/).filter(Boolean);
    if (!asked.length) return options.filter((o) => !o.far);
    const good = [];
    options.forEach((o, i) => { // every typed word begins a word of the entry; names that begin with it come first
      if (asked.every((a) => texts[i].all.includes(` ${a}`))) good.push([(o.far ? 4 : 0) + (texts[i].name.startsWith(asked[0]) ? 0 : 1), i, o]);
    });
    return good.sort((a, b) => a[0] - b[0] || a[1] - b[1]).slice(0, 60).map((g) => g[2]);
  }
  function mark(to) {
    at = Math.max(0, Math.min(shown.length - 1, to));
    [...list.children].forEach((li, i) => li.classList.toggle("on", i === at));
    const li = list.children[at];
    if (li) { box.setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); } else box.removeAttribute("aria-activedescendant");
  }
  function fill() {
    shown = match(box.value);
    list.replaceChildren(...shown.map((o, i) => {
      const li = make("li", "", { id: `${id}-o${i}` });
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(o.value === value));
      if (o.off) li.setAttribute("aria-disabled", "true");
      li.append(make("b", "", { textContent: o.text }));
      if (o.note) li.append(make("small", "", { textContent: o.note }));
      li.addEventListener("click", () => choose(o));
      li.addEventListener("pointermove", () => { if (at !== i) { at = i; [...list.children].forEach((x, k) => x.classList.toggle("on", k === i)); box.setAttribute("aria-activedescendant", li.id); } });
      return li;
    }));
    none.hidden = shown.length > 0;
    none.textContent = shown.length ? "" : `Nothing found for “${box.value.trim()}”.`;
    const now = box.value ? 0 : shown.findIndex((o) => o.value === value);
    mark(now < 0 ? 0 : now);
  }
  const outside = (e) => { if (!root.contains(e.target)) close(false); };
  function open() {
    if (!panel.hidden) return;
    panel.hidden = false;
    button.setAttribute("aria-expanded", "true");
    box.value = "";
    fill();
    box.focus({ preventScroll: true });
    const over = panel.getBoundingClientRect(), high = innerHeight;
    if (over.bottom > high || over.top < 0) root.scrollIntoView({ block: innerWidth < 700 ? "start" : "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    document.addEventListener("pointerdown", outside);
  }
  function close(back) {
    if (panel.hidden) return;
    panel.hidden = true;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside);
    if (back) button.focus({ preventScroll: true });
  }
  function choose(o) {
    if (!o || o.off) return;
    close(true);
    if (o.value === value) return;
    value = o.value;
    show();
    onchange(value);
  }
  button.addEventListener("click", () => (panel.hidden ? open() : close(true)));
  button.addEventListener("keydown", (e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(); } });
  box.addEventListener("input", (e) => { e.stopPropagation(); fill(); });
  box.addEventListener("keydown", (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[e.key];
    if (step) { e.preventDefault(); mark(at + step); }
    else if (e.key === "Enter") { e.preventDefault(); if (!e.isComposing) choose(shown[at]); }
    else if (e.key === "Escape") { e.preventDefault(); close(true); }
    else if (e.key === "Tab") close(false);
  });
  /** New entries or another choice, without rebuilding the form around it. */
  root.update = (more) => { if (more.options) options = more.options; if (more.value !== undefined) value = more.value; load(); show(); };
  load();
  show();
  return root;
}

/** The entries of both lists. Languages are also found by their countries, voices also in every other language. */
function languageEntries(languages, voices) {
  const land = {};
  for (const v of voices) (land[v.language] ||= new Set()).add(v.label.split(", ").slice(1).join(" "));
  return languages.map((l) => ({ value: l.id, text: l.native === l.name ? l.name : `${l.name} (${l.native})`, find: `${l.id} ${l.also || ""} ${[...(land[l.id] || [])].join(" ")}` }));
}
function voiceEntries(languages, voices, language) {
  const names = Object.fromEntries(languages.map((l) => [l.id, `${l.name} ${l.also || ""}`]));
  const entry = (v) => ({ value: v.id, text: `${v.name}, ${v.label}${v.off ? " (not installed)" : ""}`, off: v.off, far: v.language !== language, note: v.language !== language ? names[v.language].split(" ")[0] : "",
    find: `${names[v.language]} ${/female/.test(v.label) ? "woman women lady girl" : /male/.test(v.label) ? "man men boy" : "kid girl"}` });
  return [...voices.filter((v) => v.language === language), ...voices.filter((v) => v.language !== language)].map(entry);
}
