"use strict";
/** The loom: threads that run into the phone, and the cloth that is woven while a video is made.
 *  Decoration only. It stays light, because the same laptop is rendering a video at that moment. */
const Loom = (() => {
  const N = 60;
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const mouse = { x: -9999, y: -9999 };
  const pull = new Float32Array(N);
  const beads = Array.from({ length: 9 }, (_, i) => ({ thread: (i * 23 + 7) % N, at: i / 9, speed: 0.10 + (i % 4) * 0.025, low: i % 3 === 2 }));
  let busy = false, wave = 0, before = 0, colours = null, goal = 0, woven = 0, force = true;

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  function recolour() {
    colours = { threads: [css("--thread-1"), css("--thread-2"), css("--thread-3")], bead: css("--bead"), cloth: css("--cloth"), motif: css("--motif"), empty: css("--line"), gold: css("--gold") };
    force = true;
  }

  function fit(canvas) {
    const r = canvas.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2);
    const w = Math.round(r.width * d), h = Math.round(r.height * d);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; force = true; }
    const g = canvas.getContext("2d");
    g.setTransform(d, 0, 0, d, 0, 0);
    return { g, w: r.width, h: r.height, box: r };
  }

  const point = (c, t) => {
    const u = 1 - t, a = u * u * u, b = 3 * u * u * t, e = 3 * u * t * t, f = t * t * t;
    return [a * c[0] + b * c[2] + e * c[4] + f * c[6], a * c[1] + b * c[3] + e * c[5] + f * c[7]];
  };

  function threads(now, passed) {
    const canvas = document.getElementById("loom");
    const phone = document.querySelector("#view-studio:not([hidden]) .phone");
    canvas.hidden = !phone;
    if (!phone) return;
    const { g, w, h, box } = fit(canvas), p = phone.getBoundingClientRect();
    const left = p.left - box.left, top = p.top - box.top, bottom = top + p.height, mid = left + p.width / 2;
    const wide = Math.max(p.width * 1.9, 560), t0 = now / 1000;
    const curve = (i, low) => {
      const k = i / (N - 1) - 0.5, x = mid + k * (p.width - 56);
      const sway = Math.sin(t0 * 0.7 + i * 0.33) * 5 + Math.sin(t0 * 0.31 + i * 0.12) * 7 + pull[i] + Math.sin(t0 * 5 - i * 0.28) * 20 * wave * wave;
      if (low) return [x, bottom - 4, x, bottom + 90, mid + k * wide * 1.3 + sway * 1.6, bottom + 80, mid + k * wide * 2.1 + sway, h + 10];
      return [mid + k * wide * 2, -10, mid + k * wide * 1.5 + sway * 1.4, top * 0.62, x, top * 0.36 + sway * 0.4, x, top + 6];
    };
    wave = Math.max(0, wave - passed / 3);
    for (let i = 0; i < N; i++) {  // a thread bends softly away from the pointer
      const c = curve(i, mouse.y > bottom), near = c[2] - mouse.x, gap = Math.abs(near);
      const wanted = mouse.y > -99 && (mouse.y < top || mouse.y > bottom) && gap < 90 ? Math.sign(near || 1) * (90 - gap) * 0.3 : 0;
      pull[i] += (wanted - pull[i]) * Math.min(1, passed * 5);
    }
    g.clearRect(0, 0, w, h);
    colours.threads.forEach((colour, n) => {
      g.beginPath();
      for (let i = 0; i < N; i++) {
        if ((i * 7) % 3 !== n) continue;
        for (const low of [false, true]) { const c = curve(i, low); g.moveTo(c[0], c[1]); g.bezierCurveTo(c[2], c[3], c[4], c[5], c[6], c[7]); }
      }
      g.strokeStyle = colour;
      g.lineWidth = n === 0 ? 1.25 : 1;
      g.stroke();
    });
    if (still.matches) return;
    g.fillStyle = colours.bead;
    for (const b of beads) {
      b.at += passed * b.speed * (busy || wave ? 4 : 1);
      if (b.at > 1) { b.at = 0; b.thread = (b.thread + 17) % N; }
      const c = curve(b.thread, b.low);
      for (let k = 0; k < 7; k++) {
        const t = b.at - k * 0.012;
        if (t < 0) break;
        const [x, y] = point(c, t);
        g.globalAlpha = (1 - k / 7) * Math.min(1, b.at * 6, (1 - b.at) * 8 + 0.15);
        g.beginPath(); g.arc(x, y, 2.1 - k * 0.2, 0, 7); g.fill();
      }
    }
    g.globalAlpha = 1;
  }

  /** Progress as cloth: every column of stitches is a small part of the video. */
  function cloth() {
    const canvas = document.getElementById("cloth");
    if (!canvas) return;
    const step = still.matches ? 1 : 0.14;
    const moving = Math.abs(goal - woven) > 0.0004;
    woven = moving ? woven + (goal - woven) * step : goal;
    const { g, w, h } = fit(canvas);
    if (!moving && !force) return;
    const s = 7, cols = Math.floor(w / s), rows = Math.floor(h / s), edge = woven * cols;
    g.clearRect(0, 0, w, h);
    for (let x = 0; x < cols; x++) {
      const fill = Math.max(0, Math.min(1, edge - x));
      for (let y = 0; y < rows; y++) {
        const d = Math.abs((x % 18) - 8.5) + Math.abs(y - (rows - 1) / 2) * 1.6;
        const motif = d < 2 || (d > 4.4 && d < 6) || (d > 8 && (y === 0 || y === rows - 1) && x % 2 === 0);
        g.fillStyle = !fill ? colours.empty : edge - x < 2 && woven < 1 ? colours.gold : motif ? colours.motif : colours.cloth;
        g.globalAlpha = fill ? 0.35 + 0.65 * fill : 0.75;
        const r = fill ? 5.6 : 2;
        g.fillRect(x * s + (s - r) / 2, y * s + (s - r) / 2, r, r);
      }
    }
    g.globalAlpha = 1;
  }

  function frame(now) {
    requestAnimationFrame(frame);
    const wait = still.matches ? 500 : busy ? 48 : 30;
    if (document.hidden || now - before < wait) return;
    const passed = Math.min(0.1, (now - before) / 1000);
    before = now;
    if (!colours) recolour();
    if (scrollY < innerHeight * 1.2) threads(still.matches ? 0 : now, passed);
    cloth();
    force = false;
  }

  addEventListener("pointermove", (e) => { mouse.x = e.pageX; mouse.y = e.pageY; }, { passive: true });
  document.addEventListener("pointerleave", () => { mouse.y = -9999; });
  new MutationObserver(recolour).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  requestAnimationFrame(frame);

  return {
    busy(on) { busy = on; },
    pulse() { wave = 1; },
    progress(p) { if (p < goal) woven = p; goal = p; force = true; },
  };
})();
