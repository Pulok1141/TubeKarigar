"use strict";
/* The part under a finished video: approve it for YouTube, follow the upload, choose who may watch. Loaded before app.js, which has the helpers. */

const SENDING = ["queued", "sending", "finishing"];
const PUB = { typed: {}, again: null, stamp: Date.now() };
const uploading = (j) => Boolean(j && j.upload && SENDING.includes(j.upload.status));
const megabytes = (b) => (b / 1e6).toFixed(b < 1e7 ? 1 : 0);
const day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });

async function copy(text, what) {
  try { await navigator.clipboard.writeText(text); toast(`${what} copied.`); }
  catch { toast("This browser did not allow copying. Mark the text and copy it by hand."); }
}

/** Google's own page opens in a new tab, and its answer comes back to this computer. */
async function connectChannel() {
  const r = await api("/api/youtube/connect", {});
  const w = window.open(r.url, "_blank");
  if (w) w.opener = null;
  await refresh();
}

function signingIn() {
  const s = S.state.sign_in;
  if (s.status === "failed") return el("p", { class: "answer bad_key", role: "alert" }, s.error);
  if (s.status !== "waiting") return null;
  return el("div", { class: "hint", role: "status" }, "Google's page is open in a new tab. Choose your account and allow YouTube. If Google says that it has not checked this app: the app is your own project, so press “Continue”, or “Advanced” and then “Go to…”. ",
    el("a", { href: s.url, target: "_blank", rel: "noreferrer" }, "Nothing opened? Open it here"));
}

function publishView(job) {
  const u = job.upload, c = S.state.channel;
  if (uploading(job)) return u.video ? "there" : "sending";
  if (u && u.video) return "there";
  if (PUB.again !== job.id && u && (u.status === "failed" || u.status === "stopped")) return "trouble";
  return !c || c.again ? "connect" : "form";
}

function patchPublish(job) {
  const host = $("#publish");
  if (!host) return;
  const u = job.upload || {}, c = S.state.channel, view = publishView(job);
  const make = { sending, there, trouble, connect: connectFirst, form: uploadForm }[view];
  draw(host, "publish", [job.id, job.finished, view, c, S.state.sign_in, view === "form" ? 0 : [u.status, u.error, u.extras, u.seen, u.unsure]], () => [el("h2", {}, "Put it on YouTube"), make(job)]);
  if (view === "sending") {
    const p = u.total ? u.sent / u.total : 0;
    $("#send-bar").style.setProperty("--p", p);
    $("#send-bar").setAttribute("aria-valuenow", Math.round(p * 100));
    $("#send-text").textContent = u.status === "queued" ? "Waiting for its turn" : `${megabytes(u.sent || 0)} of ${megabytes(u.total)} MB sent, ${Math.floor(p * 100)}%`;
  }
}

const stopUpload = (job) => { const b = el("button", { type: "button", onclick: () => act(b, async () => { await api(`/api/jobs/${job.id}/upload/stop`, {}); await refresh(); }, "Stopping…") }, "Stop"); return b; };
const carryOn = (job, text = "Continue", cls = "go") => { const b = el("button", { type: "button", class: cls, onclick: () => act(b, async () => { await api(`/api/jobs/${job.id}/upload/continue`, {}); await refresh(); }, "Continuing…") }, text); return b; };

function sending(job) {
  return el("div", { class: "sheet" },
    el("p", { class: "lead" }, "On its way to ", el("strong", {}, job.upload.channel), ". You can keep working, or close TubeKarigar: it goes on when you open it again."),
    el("div", { class: "bar", id: "send-bar", role: "progressbar", "aria-label": "Upload", "aria-valuemin": 0, "aria-valuemax": 100 }, el("i")),
    el("p", { class: "small num", id: "send-text", role: "status" }), el("div", { class: "actions" }, stopUpload(job)));
}

function trouble(job) {
  const u = job.upload, c = S.state.channel, again = !u.unsure && (!c || c.again);
  const edit = (text) => el("button", { type: "button", onclick: () => { PUB.again = job.id; patchPublish(job); } }, text);
  return el("div", { class: "sheet" },
    u.status === "stopped" ? el("p", { class: "lead" }, "The upload is stopped. What was sent is kept.")
      : el("div", { class: "message bad", role: "alert" }, el("h3", {}, u.unsure ? "Please look first" : "The upload did not finish"), el("p", {}, u.error)),
    again ? reconnect(c ? "Connect again" : "Connect my channel") : el("div", { class: "actions" }, u.unsure ? el("a", { class: "button go", href: "https://studio.youtube.com", target: "_blank", rel: "noreferrer" }, "Open YouTube Studio") : carryOn(job),
      u.unsure ? edit("Send it again") : edit("Change the details")));
}

function reconnect(text) {
  const b = el("button", { type: "button", class: "go", onclick: () => act(b, connectChannel, "Opening Google…") }, text);
  return el("div", {}, el("div", { class: "actions" }, b), signingIn());
}

const SEEN = { processed: "YouTube has finished working on it.", uploaded: "YouTube is still working on it. The best picture quality comes last.", failed: "YouTube could not work with the file.",
  rejected: "YouTube rejected it.", deleted: "It was deleted on YouTube.", gone: "YouTube does not list this video any more." };
function there(job) {
  const u = job.upload, seen = u.seen || {}, now = seen.publish_at ? "later" : seen.privacy || u.details.privacy;
  const says = { private: "Only you can see it.", unlisted: "Anyone with the link can see it.", public: "Everyone can see it.", later: `It becomes public on ${new Date(seen.publish_at || u.details.publish_at).toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" })}.` };
  const change = (privacy, text, cls) => { const b = el("button", { type: "button", class: cls, onclick: () => act(b, async () => { await api(`/api/jobs/${job.id}/upload/privacy`, { privacy }); await refresh(); }, "Changing…") }, text); return b; };
  const check = el("button", { type: "button", onclick: () => act(check, async () => { await api(`/api/jobs/${job.id}/upload/look`, {}); await refresh(); }, "Looking…") }, "Look again");
  const wrong = Object.values(u.extras || {}).filter((x) => x !== "done"), lost = ["failed", "rejected", "deleted", "gone"].includes(seen.upload);
  return el("div", { class: "sheet" },
    el("p", { class: "lead" }, "It is on ", el("strong", {}, u.channel), ". ", lost ? null : says[now]),
    el("p", { class: "soft" }, seen.upload ? `${SEEN[seen.upload] || ""}${seen.why ? ` Reason: ${seen.why}.` : ""}` : ""),
    u.status === "finishing" ? el("p", { class: "soft", role: "status" }, job.format === "short" ? "The thumbnail follows as soon as YouTube has worked through the video." : "Adding the subtitles and the thumbnail…") : null,
    wrong.length && u.status !== "finishing" ? el("div", { class: "message" }, wrong.map((w) => el("p", {}, w))) : null,
    el("div", { class: "actions" }, el("a", { class: "button go", href: u.url, target: "_blank", rel: "noreferrer" }, "Watch on YouTube"), el("a", { class: "button", href: u.studio, target: "_blank", rel: "noreferrer" }, "Open in Studio"),
      lost ? null : [now !== "public" ? change("public", "Make it public") : null, now !== "private" ? change("private", "Make it private") : null, now === "private" ? change("unlisted", "Share by link") : null],
      check, wrong.length && u.status !== "finishing" ? carryOn(job, "Try the rest again", "") : null));
}

function connectFirst(job) {
  const ready = S.state.groups.some((g) => g.services.some((s) => s.id === "youtube" && s.saved)), c = S.state.channel;
  const host = el("div", {});
  api(`/api/jobs/${job.id}/upload`).then((d) => host.append(byHand(job, () => d.answers)), () => {});
  return el("div", { class: "sheet" },
    el("p", { class: "lead" }, c ? "Google asks you to sign in again. Your channel stays the same." : ready ? "One step is left: say yes on Google's page." : "Connect your channel once, under Setup. It is free. After that, one press here is enough."),
    ready ? reconnect(c ? "Connect again" : "Connect my channel") : el("div", { class: "actions" }, el("a", { class: "button go", href: "#setup" }, "Set up YouTube")), host);
}

function byHand(job, answers) {
  const save = (name, text) => el("a", { class: "button", href: `/media/${job.id}/${name}?save=1`, download: "" }, text);
  return el("details", { class: "more by-hand" }, el("summary", {}, "Upload it by hand instead"), el("p", {}, "Open YouTube Studio, press Create, choose the saved video, and paste these there."),
    el("div", { class: "actions" }, el("button", { type: "button", onclick: () => copy(answers().title, "Title") }, "Copy title"), el("button", { type: "button", onclick: () => copy(answers().description, "Description") }, "Copy description"),
      el("button", { type: "button", onclick: () => copy([answers().tags].flat().join(", "), "Tags") }, "Copy tags"), save("thumbnail.jpg", "Save thumbnail"), el("a", { class: "button", href: "https://studio.youtube.com", target: "_blank", rel: "noreferrer" }, "Open YouTube Studio")));
}

/** Local time for the date field, which knows no time zones. */
const localTime = (d) => new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);

function uploadForm(job) {
  const host = el("div", { class: "sheet" }, el("div", { class: "skeleton", "aria-hidden": "true" }, el("i"), el("i"), el("i")));
  api(`/api/jobs/${job.id}/upload`).then((d) => host.replaceChildren(...filled(job, d)), (e) => host.replaceChildren(el("p", { class: "problem" }, e.shown ? e.message : "TubeKarigar is not answering.")));
  return host;
}

function filled(job, d) {
  const was = PUB.typed[job.id], fresh = { ...d.answers, tags: [d.answers.tags].flat().join(", "), film: job.finished };
  if (!was || was.film !== job.finished) PUB.typed[job.id] = was ? { ...was, description: fresh.description, synthetic: fresh.synthetic, film: job.finished } : fresh; // new pictures bring new credits
  const a = PUB.typed[job.id];
  const count = (key, most) => { const c = el("small", { class: "soft num" }), show = () => { c.textContent = `${[...a[key]].length.toLocaleString("en")} of ${most.toLocaleString("en")}`; c.classList.toggle("over", [...a[key]].length > most); }; show(); return [c, show]; };
  const [titleCount, countTitle] = count("title", 100), [textCount, countText] = count("description", 5000);
  const flow = { dir: "auto", lang: job.language, spellcheck: false };
  const tick = (key, text) => el("label", { class: "tick" }, el("input", { type: "checkbox", checked: a[key], onchange: (e) => { a[key] = e.target.checked; } }), el("span", {}, text));
  const when = el("label", { hidden: a.privacy !== "later" }, el("span", {}, "Publish on"), el("input", { type: "datetime-local", min: localTime(new Date(Date.now() + 2e6)), value: localTime(a.publish_at ? new Date(a.publish_at) : new Date(new Date(Date.now() + 864e5).setHours(18, 0, 0, 0))) }));
  const promise = el("p", { class: "soft small" });
  const say = () => { promise.textContent = `Goes to ${S.state.channel.name}. ${{ private: "Nobody else can see it until you make it public.", unlisted: "Only people with the link can see it.", public: "Everyone can see it as soon as it is there.", later: "Nobody else can see it until then." }[a.privacy]}`; when.hidden = a.privacy !== "later"; };
  say();
  const kid = (value, text) => el("label", {}, el("input", { type: "radio", name: "kids", checked: a.kids === value, onchange: () => { a.kids = value; } }), el("span", {}, text));
  const go = el("button", { class: "go", type: "submit" }, "Approve and upload");
  const form = el("form", { class: "publish-form", onsubmit: (e) => { e.preventDefault(); act(go, async () => {
    const at = $("input", when).value;
    await api(`/api/jobs/${job.id}/upload`, { ...a, publish_at: a.privacy === "later" && at ? new Date(at).toISOString() : "", sure: PUB.again === job.id });
    PUB.again = null;
    await refresh();
    $("#publish").scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "nearest" });
  }, "Starting…"); } },
  el("label", {}, el("span", { class: "counted" }, "Title", titleCount), el("input", { type: "text", value: a.title, ...flow, oninput: (e) => { a.title = e.target.value; countTitle(); } })),
  el("label", {}, el("span", { class: "counted" }, "Description", textCount), el("textarea", { rows: 9, value: a.description, ...flow, oninput: (e) => { a.description = e.target.value; countText(); } })),
  d.answers.cut ? el("p", { class: "hint" }, "This video uses more pictures than one description can name. Press “Save credits” above and put the rest where viewers find it, for example in the first comment.") : null,
  el("label", {}, el("span", {}, "Tags, with commas between them"), el("input", { type: "text", value: a.tags, ...flow, oninput: (e) => { a.tags = e.target.value; } })),
  el("div", { class: "choices" }, pickOne("Category", d.categories, a.category, (v) => { a.category = v; }), pickOne("Who may watch", d.privacy, a.privacy, (v) => { a.privacy = v; say(); })), when,
  el("fieldset", {}, el("legend", { class: "label" }, "Is it made for children?"), el("div", { class: "shape plain" }, kid(false, "No"), kid(true, "Yes, for children")),
    el("p", { class: "soft small" }, "YouTube asks this for every video, by law. Say yes only when children are the people it is made for.")),
  tick("synthetic", "It shows AI pictures that look real. YouTube then tells viewers"), tick("captions", "Add the subtitles"), tick("thumbnail", "Use this thumbnail"),
  d.long ? el("p", { class: "hint" }, d.long) : null,
  el("div", { class: "actions" }, go), promise, byHand(job, () => a));
  return [el("div", { class: "publish-pair" }, thumbnailMaker(job, d), form)];
}

function thumbnailMaker(job, d) {
  const t = { ...d.thumbnail };
  const src = () => `/media/${job.id}/thumbnail.jpg?v=${PUB.stamp}`;
  const img = el("img", { src: src(), alt: "The thumbnail", class: job.format }), wrong = el("p", { class: "problem", role: "alert", hidden: true });
  let timer, drawing = false, changed = false;
  const work = async () => { // one after another, so that the newest choice is always the one that stays
    changed = true;
    if (drawing) return;
    drawing = true;
    img.classList.add("busy");
    while (changed) {
      changed = false;
      try { await api(`/api/jobs/${job.id}/thumbnail`, { text: t.text, shot: t.shot, style: t.style }); wrong.hidden = true; }
      catch (e) { wrong.hidden = false; wrong.textContent = e.shown ? e.message : "TubeKarigar is not answering."; }
    }
    drawing = false;
    PUB.stamp = Date.now();
    img.src = src();
    img.classList.remove("busy");
  };
  const make = (wait = 0) => { clearTimeout(timer); timer = setTimeout(work, wait); };
  const strip = el("div", { class: "strip", role: "group", "aria-label": "Picture for the thumbnail" }, job.shots.map((s, i) => el("button", { type: "button", "aria-pressed": String(i === t.shot), "aria-label": `Use picture ${i + 1}: ${s.picture.title}`,
    onclick: (e) => { t.shot = i; $$("button", strip).forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); make(); } }, el("img", { src: `/media/${job.id}/${s.small}`, alt: "", loading: "lazy" }))));
  return el("div", { class: "thumb-maker" }, el("h3", {}, "Thumbnail"), img,
    el("label", {}, el("span", {}, "Words on it"), el("input", { type: "text", maxLength: 120, value: t.text, dir: "auto", lang: job.language, spellcheck: false, placeholder: "Empty: only the picture", oninput: (e) => { t.text = e.target.value; make(500); } })),
    el("div", { class: "shape plain" }, d.styles.map(([k, name]) => el("label", {}, el("input", { type: "radio", name: "thumb-style", checked: t.style === k, onchange: () => { t.style = k; make(); } }), el("span", {}, name)))),
    job.shots.length > 1 ? strip : null, wrong);
}

/* ---- the channel, on the Setup page ---- */

function patchChannel(saved) {
  const host = $("#linked-youtube"), c = S.state.channel;
  host.hidden = !saved;
  if (!saved) return;
  draw(host, "channel", [c, S.state.sign_in], () => {
    if (!c) return [el("h3", {}, "Your channel"), el("p", {}, "The file works. Now allow uploads on Google's own page. TubeKarigar never sees your password."), reconnect("Connect my channel")];
    const off = el("button", { type: "button", class: "quiet", onclick: () => act(off, async () => { await api("/api/youtube", {}, "DELETE"); await refresh(); toast("Your channel is disconnected."); }) }, "Disconnect");
    const again = el("button", { type: "button", class: c.again ? "go" : "", onclick: () => act(again, connectChannel, "Opening Google…") }, "Connect again");
    return [el("h3", {}, c.name), el("p", { class: `answer ${c.again ? "bad_key" : "works"}` }, c.again ? "Google asks you to sign in again." : "Connected. Videos go up only after you approve them."),
      c.ends && !c.again ? el("p", { class: "small soft" }, `Google asks you to sign in again on ${day(c.ends)}. To be asked only once, press “Publish app” under Audience in Google Cloud. Google wants a home page and a privacy page under Branding first.`) : null,
      el("div", { class: "actions" }, again, off), signingIn()];
  });
}

/* ---- the phone, on the Setup page ---- */

function patchPhone(saved) {
  const host = $("#linked-telegram"), b = S.state.bot;
  host.hidden = !saved;
  if (!saved) return;
  draw(host, "phone", [b.name, b.pairing, b.error, b.status === "on"], () => {
    const pair = (words, kind) => { const p = el("button", { type: "button", class: kind, onclick: () => act(p, async () => { await api("/api/telegram/pair", {}); await refresh(); }, "Asking Telegram…") }, words); return p; };
    const wrong = b.error ? el("p", { class: "answer bad_key" }, b.error) : null;
    if (b.pairing) return [el("h3", {}, "Pair your phone"), wrong,
      el("div", { class: "scan" }, el("img", { class: "qr", src: b.pairing.qr, alt: "A code to scan with your phone" }),
        el("div", {}, el("ol", {}, el("li", {}, "Point your phone's camera at this code."), el("li", {}, "Open the link. Telegram shows your bot."), el("li", {}, "Press Start.")),
          el("p", { class: "small soft" }, "The code works once, and for 10 minutes."),
          el("a", { href: b.pairing.link, target: "_blank", rel: "noreferrer" }, "Telegram is on this computer: open it here")))];
    if (!b.name) return [el("h3", {}, "Your phone"), wrong, el("p", {}, "The token works. Now pair your phone, so that the bot obeys only you."), el("div", { class: "actions" }, pair("Pair my phone", "go"))];
    const off = el("button", { type: "button", class: "quiet", onclick: () => act(off, async () => { await api("/api/telegram", {}, "DELETE"); await refresh(); toast("Your phone is not paired any more."); }) }, "Unpair");
    return [el("h3", {}, `Paired with ${b.name}`), wrong || el("p", { class: "answer works" }, "Send your bot a topic, and the film comes back to your phone."),
      el("p", { class: "small soft" }, "This computer does the work, so it must be on, with TubeKarigar open."),
      el("div", { class: "actions" }, el("a", { class: "button", href: `https://t.me/${b.bot}`, target: "_blank", rel: "noreferrer" }, "Open my bot"), pair("Pair another phone", ""), off)];
  });
}
