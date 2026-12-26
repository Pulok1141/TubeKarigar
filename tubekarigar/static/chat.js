"use strict";
/* “Write it with my own ChatGPT, Claude or Gemini”: copy the request, send it in your chat, paste the answer back.
   No key, and nothing to pay here. Both editions use this file.
   request: () => a promise of the text to send. answer: (text) => a promise; it fails with a sentence that says what to do.
   limit: a sentence when a chat cannot write this length. toggled: remembers whether it is open. title, holds, busy: other words for a translation. */
function ownChat({ request, answer, open, limit, toggled, title = "Write it with my own ChatGPT, Claude or Gemini", busy = "Looking up facts…",
  holds = "Everything is in it: your topic, your wishes, facts from Wikipedia and the rules for a good script." }) {
  const make = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const alert = make("p", { className: "chat-says", hidden: true });
  alert.setAttribute("role", "alert");
  const says = (text, near) => { alert.textContent = text || ""; alert.hidden = !text; if (near) near.after(alert); };  // right under what was pressed
  const why = (e) => (e instanceof TypeError ? "That did not work. Check your internet connection and try again." : (e && e.message) || "That did not work. Try again.");

  const text = make("textarea", { readOnly: true, rows: 4, hidden: true }), copy = make("button", { type: "button", className: "chat-copy", textContent: "Copy the request" });
  text.setAttribute("aria-label", "The request for your chat");
  copy.addEventListener("click", async () => {
    copy.disabled = true; copy.textContent = busy; says("");
    const wanted = request();
    let copied = false;
    try {
      // The promise goes straight into the clipboard: Safari allows copying only at the moment of the press.
      if (navigator.clipboard && window.ClipboardItem) try {
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": wanted.then((t) => new Blob([t], { type: "text/plain" })) })]);
        copied = true;
      } catch { /* an older browser: the plain way follows */ }
      text.value = await wanted;
      if (!copied) try { await navigator.clipboard.writeText(text.value); copied = true; } catch { /* the text is shown instead */ }
      text.hidden = copied;
      if (!copied) { text.select(); says("This browser did not allow copying by button. The request is selected in the box: copy it from there.", text); }
      copy.textContent = copied ? "Copied. Now open your chat" : "Copy the request";
      root.dataset.step = "2";
    } catch (e) { says(why(e), copy); copy.textContent = "Copy the request"; }
    copy.disabled = false;
  });

  const chats = [["ChatGPT", "https://chatgpt.com/"], ["Claude", "https://claude.ai/new"], ["Gemini", "https://gemini.google.com/app"]]
    .map(([name, href]) => make("a", { className: "button", href, target: "_blank", rel: "noreferrer", textContent: `Open ${name}` }));

  const box = make("textarea", { rows: 2, placeholder: "Or paste it into this box", spellcheck: false, id: "chat-answer" }), paste = make("button", { type: "button", className: "chat-paste", textContent: "Paste the answer" });
  box.setAttribute("aria-label", "The answer of your chat");
  const use = async () => {
    if (!box.value.trim()) return;
    paste.disabled = true; says("");
    try { await answer(box.value); } catch (e) { says(why(e), box); box.select(); }
    paste.disabled = false;
  };
  paste.addEventListener("click", async () => {
    try { box.value = await navigator.clipboard.readText(); } catch { box.focus(); says("This browser did not allow pasting by button. Tap the box, hold it and choose Paste, or press Ctrl and V.", box); return; }
    if (!box.value.trim()) return says("Nothing is copied yet. Copy the whole answer in your chat first.", box);
    use();
  });
  box.addEventListener("input", (e) => { if (/^insertFromPaste|^insertReplacement/.test(e.inputType || "") || box.value.length > 300) use(); });

  const step = (title, more, ...kids) => make("li", {}, make("b", { textContent: title }), make("p", { textContent: more }), ...kids);
  const root = make("details", { className: "chat", open: Boolean(open) }, make("summary", { textContent: title }),
    make("p", { textContent: "No key needed. Your free chat is enough, and so is the one you already pay for." }),
    limit ? make("p", { className: "chat-says", textContent: limit }) : make("ol", {},
      step("Copy", holds, copy, text),
      step("Send", "Paste it into your chat and send it.", make("div", { className: "chat-row" }, ...chats)),
      step("Paste", "Press the copy button of the answer, come back here and paste it.", make("div", { className: "chat-back" }, paste, box))));
  root.firstChild.addEventListener("click", () => setTimeout(() => toggled && toggled(root.open)));  // only what somebody chose is remembered
  return root;
}
