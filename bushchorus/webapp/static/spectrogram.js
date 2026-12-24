// Spectrogram players for clips and reference calls, on wavesurfer.js and its spectrogram
// plugin (static/vendor). The wavesurfer instance is the player: the play button and time
// readout drive it, and a click on the spectrogram seeks. A clip's player is built when its
// host comes near the viewport. A build queue (startBuildQueue) builds the remaining clip
// players one at a time, in page order.
// Also holds the region rail (drawRail),
// the padding and already-played overlays, and context stepping (setContext).
import WaveSurfer from "/static/vendor/wavesurfer.esm.js";
import Spectrogram from "/static/vendor/spectrogram.esm.js";

const SPEC_OPTS = {
  labels: true,
  height: 130,         // px
  scale: "linear",
  frequencyMin: 0,
  frequencyMax: 12000,
  fftSamples: 512,     // balances frequency resolution against time resolution
  windowFunc: "hann",
  colorMap: "roseus",
  // The plugin computes the FFT in an inline Web Worker and falls back to the main thread
  // on a worker error.
  useWebWorker: true,
};

// Pixels per second for every clip and reference (minPxPerSec, with fillParent off, in
// buildPlayer), so a call's width is comparable between clips. The overlays and the rail
// place their marks at t * PX_PER_SEC.
const PX_PER_SEC = 130;

function fmt(t) {
  if (!isFinite(t)) return "0:00";
  const m = Math.floor(t / 60), s = Math.floor(t % 60);
  return m + ":" + String(s).padStart(2, "0");
}

// Lines where the padding meets the scored window, on a clip's base view. A clip carries
// CLIP_PAD_S of unscored padding each side (clips_cache.py). The padding is left untinted,
// because a wash reads as call energy.
const PAD_TIP = "Edge of the scored window. Beyond it is padding the detector did not score, " +
                "so ignore a call heard only there.";
function drawPadOverlay(host, ws) {
  if (!host.dataset.clipSrc) return;               // references have no scored window
  const clip = host.closest(".clip");
  if (!clip) return;
  if ((clip.dataset.ctxOffset || "0") !== "0") return;  // context window: nothing is scored
  const start = parseFloat(clip.dataset.start);
  const end = parseFloat(clip.dataset.end);
  const pad = clipPad();
  const dur = ws.getDuration();
  if (!isFinite(start) || !isFinite(end) || !(dur > 0)) return;
  const lead = Math.min(pad, start);
  const win = Math.max(0, end - start);
  host.style.position = "relative";
  host.querySelectorAll(".spec-edge").forEach((n) => n.remove());
  const edge = (t) => {
    const d = document.createElement("div");
    d.className = "spec-edge";
    d.style.left = (t * PX_PER_SEC) + "px";
    d.title = PAD_TIP;
    host.appendChild(d);
  };
  if (lead > 0.02) edge(lead);                     // inside edge of the intro pad
  if (lead + win < dur - 0.02) edge(lead + win);   // inside edge of the outro pad
}

// Marks the part of a context window already played in the previous view. It reads
// data-heardBefore, set by setContext before the step, because data-heard grows with this
// view's own decode and would cover the whole view.
function drawHeardOverlay(host, ws) {
  if (!host.dataset.clipSrc) return;               // references have no context window
  const clip = host.closest(".clip");
  if (!clip || (clip.dataset.ctxOffset || "0") === "0") return;
  let heard = null;
  try { heard = JSON.parse(clip.dataset.heardBefore || ""); } catch (err) { /* none yet */ }
  if (!Array.isArray(heard) || heard.length !== 2) return;
  const qs = /[&?]start_s=([\d.]+)/.exec(host.dataset.clipSrc);
  const dur = ws.getDuration();
  if (!qs || !(dur > 0)) return;
  const pad = clipPad();
  const ss = Math.max(0, parseFloat(qs[1]) - pad);  // view start in file time (as served)
  const a = Math.max(heard[0], ss) - ss;            // overlap, in this view's audio time
  const b = Math.min(heard[1], ss + dur) - ss;
  if (!(b - a > 0.05)) return;
  host.style.position = "relative";
  host.querySelectorAll(".spec-heard").forEach((n) => n.remove());
  const band = document.createElement("div");
  band.className = "spec-heard";
  band.style.left = (a * PX_PER_SEC) + "px";
  band.style.width = ((b - a) * PX_PER_SEC) + "px";
  if (a > 0.02) band.classList.add("j-l");
  if (b < dur - 0.02) band.classList.add("j-r");
  const tag = document.createElement("div");
  tag.className = "spec-heard-tag";
  tag.textContent = b - a > dur - 0.05 ? "already played (whole view)" : "already played";
  tag.title = "This span repeats audio from the window you just heard, because the 1 s "
            + "padding overlaps on every step. New audio starts past the dashed edge.";
  band.appendChild(tag);
  host.appendChild(band);
}

// Bracket colour per detector, the same values as the .cg-slot colours in app.css.
const RAIL_HUE = { birds: "#5cc8e8", birdnet3: "#8ea8f5", frogs: "#b98cf0", perch: "#e0913f" };

// Region rail under a clip's spectrogram: a seconds ruler, the scored-window bracket and one
// bracket per cross-grid window.
function drawRail(host, ws) {
  if (!host.dataset.clipSrc) return;
  const clip = host.closest(".clip");
  if (!clip) return;
  const stepped = (clip.dataset.ctxOffset || "0") !== "0";
  const start = parseFloat(clip.dataset.start);
  const end = parseFloat(clip.dataset.end);
  const pad = clipPad();
  const dur = ws.getDuration();
  if (!isFinite(start) || !isFinite(end) || !(dur > 0)) return;
  const lead = Math.min(pad, start);
  const win = Math.max(0, end - start);
  // mainL and mainR bound the unstepped view in recording seconds. offset is the recording
  // time at the rail's left edge. data-fileEnd is where a short decode showed the recording ends.
  const mainL = start - lead;
  const fend = parseFloat(clip.dataset.fileEnd);
  const mainR = isFinite(fend) ? Math.min(end + pad, fend) : end + pad;
  let offset = mainL;
  if (stepped) {
    const qs = /[&?]start_s=([\d.]+)/.exec(host.dataset.clipSrc);
    if (!qs) return;
    offset = Math.max(0, parseFloat(qs[1]) - pad);
  }
  const px = PX_PER_SEC;

  const rail = clip.querySelector(".spec-rail");
  if (!rail) return;
  rail.replaceChildren();
  rail.style.width = (dur * px) + "px";

  // Seconds ruler.
  for (let s = 0; !stepped && s <= dur + 1e-6; s++) {
    const t = document.createElement("div");
    t.className = "rk-tick sec"; t.style.left = (s * px) + "px"; rail.appendChild(t);
    const n = document.createElement("div");
    n.className = "rk-num"; n.style.left = (s * px) + "px"; n.textContent = s; rail.appendChild(n);
  }
  for (let s = 0.5; !stepped && s < dur; s += 1) {
    const t = document.createElement("div");
    t.className = "rk-tick"; t.style.left = (s * px) + "px"; rail.appendChild(t);
  }

  const bracket = (l, w, top, hue, cls) => {
    const b = document.createElement("div");
    b.className = "rk-brk" + (cls ? " " + cls : "");
    b.style.left = l + "px"; b.style.width = Math.max(3, w) + "px";
    b.style.top = top + "px"; b.style.background = hue;
    b.style.setProperty("--brk-hue", hue);
    rail.appendChild(b);
    return b;
  };

  // The scored-window bracket, on the upper row. Cross-grid brackets take the row below.
  const mainHue = RAIL_HUE[clip.dataset.profile] || "#8ea48b";
  const mainB = stepped ? null : bracket(lead * px, win * px, 27, mainHue, "rk-main");

  // One bracket per cross-grid window, shared by the own lines and co-species rows from it. The
  // windows are adjacent frames of the other detector's grid, so they abut and one row holds them all.
  const rows = [...clip.querySelectorAll(".corow.crossgrid")];
  const windows = new Map();   // keyed by the rows' "start|end", in file time
  rows.forEach((row) => {
    const key = row.dataset.start + "|" + row.dataset.end;
    if (!windows.has(key)) windows.set(key, {
      start: parseFloat(row.dataset.start), end: parseFloat(row.dataset.end),
      label: row.dataset.wlabel || "", rows: [],
    });
    windows.get(key).rows.push(row);
  });

  // Draws the span of a cross-grid window from fs to fe, in recording seconds, clipped to the view.
  const segment = (wdw, fs, fe) => {
    const vs = Math.max(0, fs - offset), ve = Math.min(dur, fe - offset);
    if (!(ve - vs > 0.02)) return;
    const hue = RAIL_HUE[wdw.rows[0].dataset.profile] || "#8ea48b";
    const b = bracket(vs * px, (ve - vs) * px, 37, hue);
    if (vs + offset > wdw.start + 1e-6) b.classList.add("cont-l");
    if (ve + offset < wdw.end - 1e-6) b.classList.add("cont-r");
    // The window key, which db.assign_cross_grid_windows leaves empty for a single window.
    if (wdw.label) {
      const lab = document.createElement("div");
      lab.className = "rk-wlabel"; lab.textContent = wdw.label;
      lab.style.left = ((vs + ve) / 2 * px) + "px";
      lab.style.setProperty("--brk-hue", hue);
      rail.appendChild(lab);
    }
    // Hover on the bar or any of its rows. Handler properties, so a redraw replaces the old ones.
    const on = () => { b.classList.add("on"); if (mainB) mainB.classList.add("dim"); };
    const off = () => { b.classList.remove("on"); if (mainB) mainB.classList.remove("dim"); };
    b.onmouseenter = on; b.onmouseleave = off;
    wdw.rows.forEach((row) => { row.onmouseenter = on; row.onmouseleave = off; });
  };

  // A stepped view draws only the parts of a window outside the main view. They continue the
  // bars cut off at the main view's edges.
  windows.forEach((wdw) => {
    if (!isFinite(wdw.start) || !isFinite(wdw.end)) return;
    if (!stepped) { segment(wdw, wdw.start, wdw.end); return; }
    if (wdw.start < mainL - 1e-6) segment(wdw, wdw.start, Math.min(wdw.end, mainL));
    if (wdw.end > mainR + 1e-6) segment(wdw, Math.max(wdw.start, mainR), wdw.end);
  });
  if (stepped) return;

  const axis = document.createElement("div");
  axis.className = "rk-axis"; axis.textContent = "Time (sec)";
  axis.style.top = "17px"; axis.style.right = "2px";
  rail.appendChild(axis);
}

// Stops and removes the host's player, ready for buildPlayer. A no-op on a host with no player.
// destroy() can throw before it pauses the audio, so pause() runs first in its own try.
function teardownPlayer(host) {
  if (!host || !host._ws) return;
  try { host._ws.pause(); } catch (err) { /* go on to destroy() */ }
  try { host._ws.destroy(); } catch (err) { /* the host is reset regardless */ }
  host._ws = null; host._ready = false; host._wantPlay = false;
  host.replaceChildren();
}

// The host's player, built from data-clip-src or data-ref-src on the first call. Null when
// the host has neither.
function buildPlayer(host) {
  if (host._ws) return host._ws;
  const url = host.dataset.clipSrc || host.dataset.refSrc;
  if (!url) return null;

  const ws = WaveSurfer.create({
    container: host,
    url,
    sampleRate: 48000,   // wavesurfer's default 8 kHz decode would cap the plot at 4 kHz
    height: 20,          // the waveform strip, used as the scrub track
    minPxPerSec: PX_PER_SEC,
    fillParent: false,
    waveColor: "#9bbcc0",
    progressColor: "#4a7a80",
    cursorColor: "#d33",
    plugins: [Spectrogram.create(SPEC_OPTS)],
  });
  host._ws = ws;

  const scope = host.closest(".clip") || host.closest(".ref-spec-panel");
  const playBtn = scope && scope.querySelector(".play-btn");
  const timeEl = scope && scope.querySelector(".play-time");
  ws.on("ready", () => {
    host._ready = true;
    drawPadOverlay(host, ws);
    drawHeardOverlay(host, ws);
    drawRail(host, ws);
    noteHeard(host, ws);
    if (host._wantPlay) { host._wantPlay = false; ws.play(); }
  });
  if (playBtn) {
    ws.on("play", () => { playBtn.textContent = "⏸"; playBtn.setAttribute("aria-label", "Pause"); });
    ws.on("pause", () => { playBtn.textContent = "▶"; playBtn.setAttribute("aria-label", "Play"); });
    ws.on("finish", () => { playBtn.textContent = "▶"; playBtn.setAttribute("aria-label", "Play"); });
  }
  if (timeEl) {
    const upd = () => { timeEl.textContent = fmt(ws.getCurrentTime()) + " / " + fmt(ws.getDuration()); };
    ws.on("ready", upd); ws.on("timeupdate", upd);
  }
  ws.on("error", (err) => {
    console.error("spectrogram error", err);
    host.textContent = "spectrogram failed to load — see console";
  });
  return ws;
}

// Play button, for clips and reference panels. Delegated on document, so it also covers the
// reference popup built after load.
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".play-btn");
  if (!btn) return;
  const scope = btn.closest(".clip") || btn.closest(".ref-spec-panel");
  const host = scope.querySelector(".spec-host, .ref-spec-host");
  const ws = buildPlayer(host);
  if (!ws) return;
  if (host._ready) ws.playPause();
  else host._wantPlay = true;
});

// Reference clip switcher: loads the chosen clip into the panel's player and plays it.
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".ref-clip-btn");
  if (!btn) return;
  const panel = btn.closest(".ref-spec-panel");
  const host = panel && panel.querySelector(".ref-spec-host");
  if (!host) return;
  const base = (host.dataset.refSrc || "").replace(/&clip_index=\d+/, "");
  host.dataset.refSrc = base + "&clip_index=" + btn.dataset.clipIndex;
  panel.querySelectorAll(".ref-clip-btn").forEach((b) => b.classList.toggle("on", b === btn));
  // Shows the chosen clip's credit (app.css hides the others).
  panel.querySelectorAll(".refcredit-item").forEach(
    (c) => c.classList.toggle("on", c.dataset.clipIndex === btn.dataset.clipIndex));
  teardownPlayer(host);
  if (buildPlayer(host)) host._wantPlay = true;     // auto-play the chosen clip
});

// Builds a host inserted after init() (the reference popup in app.js). app.js is a classic
// script and cannot import this module.
document.addEventListener("spec:build", (e) => {
  if (e.detail) buildPlayer(e.detail);
});

// The matching teardown, for the reference popup when it closes.
document.addEventListener("spec:teardown", (e) => {
  if (e.detail) teardownPlayer(e.detail);
});

// --- Context stepping ---------------------------------------------------------
// ‹ and › play the neighbouring windows of the same recording in a clip's player. The clip
// endpoint cuts any window, with or without a detection in it. Only the player's source
// changes: the clip's data-start and data-end, which key its verdicts, stay as they are.
function setContext(clip, k) {
  const host = clip.querySelector(".spec-host");
  if (!host || !(host.dataset.clipSrc || host.dataset.clipSrc0)) return;
  const start = parseFloat(clip.dataset.start);
  const end = parseFloat(clip.dataset.end);
  // Steps are the nominal window length (data-winlen). A final window truncated at the file
  // end has a shorter end − start.
  const nom = parseFloat(clip.dataset.winlen);
  const len = isFinite(nom) && nom > 0 ? nom : end - start;
  if (!isFinite(len) || !(len > 0)) return;
  const s = start + k * len;
  if (s < 0) return;
  const fend = parseFloat(clip.dataset.fileEnd);
  if (isFinite(fend) && s >= fend - 1e-6) return;  // fileEnd: set by noteHeard on a short decode
  if (!host.dataset.clipSrc0) host.dataset.clipSrc0 = host.dataset.clipSrc;
  // The heard span before this step, read by drawHeardOverlay.
  clip.dataset.heardBefore = clip.dataset.heard || "";
  clip.dataset.ctxOffset = String(k);
  clip.classList.toggle("ctx-off", k !== 0);
  host.dataset.clipSrc = k === 0 ? host.dataset.clipSrc0
    : host.dataset.clipSrc0
        .replace(/([&?])start_s=[^&]*/, "$1start_s=" + s)
        .replace(/([&?])end_s=[^&]*/, "$1end_s=" + (s + len));
  const status = clip.querySelector(".ctx-status");
  const where = clip.querySelector(".ctx-where");
  if (status) status.hidden = k === 0;
  if (where && k !== 0) {
    where.textContent = "context " + (k > 0 ? "+" + k : k) + " · "
      + s.toFixed(1) + "–" + (s + len).toFixed(1) + " s — verdicts paused";
  }
  updateCtxButtons(clip);
  clip.querySelectorAll(".spec-rail").forEach((n) => n.replaceChildren());
  teardownPlayer(host);
  if (buildPlayer(host)) host._wantPlay = true;    // a step plays at once
}

// --- Heard-span tracking -------------------------------------------------------
// noteHeard extends data-heard by each decoded view: the request's padded start plus the
// decoded duration, so a view cut short by the recording's end counts only real audio.
// Steps move one window at a time, so the span stays a single [lo, hi]. A short decode also
// sets data-fileEnd. Each update fires ctx:heard on the clip.
function noteHeard(host, ws) {
  const clip = host.closest(".clip");
  if (!clip || !host.dataset.clipSrc) return;  // references have no heard span
  const qs = /[&?]start_s=([\d.]+)/.exec(host.dataset.clipSrc);
  const qe = /[&?]end_s=([\d.]+)/.exec(host.dataset.clipSrc);
  const dur = ws.getDuration();
  if (!qs || !qe || !(dur > 0)) return;
  const pad = clipPad();
  const ss = Math.max(0, parseFloat(qs[1]) - pad);  // = clips_cache.extract_clip's ss
  const expected = parseFloat(qe[1]) + pad - ss;
  if (dur < expected - 0.05) {                 // short decode: the recording ends here
    clip.dataset.fileEnd = String(ss + dur);
    updateCtxButtons(clip);
  }
  let heard = null;
  try { heard = JSON.parse(clip.dataset.heard || ""); } catch (err) { /* first decode */ }
  const ok = Array.isArray(heard) && heard.length === 2;
  clip.dataset.heard = JSON.stringify([ok ? Math.min(heard[0], ss) : ss,
                                       ok ? Math.max(heard[1], ss + dur) : ss + dur]);
  clip.dispatchEvent(new CustomEvent("ctx:heard", { bubbles: true }));
}

// Disables ‹ at the recording's start and › at its end. The end is known only after a short
// decode sets data-fileEnd, so › stays enabled until then.
function updateCtxButtons(clip) {
  const start = parseFloat(clip.dataset.start);
  const nom = parseFloat(clip.dataset.winlen);
  const len = isFinite(nom) && nom > 0
    ? nom : parseFloat(clip.dataset.end) - start;
  const k = parseInt(clip.dataset.ctxOffset || "0", 10);
  const prev = clip.querySelector(".ctx-prev");
  if (prev) prev.disabled = start + (k - 1) * len < 0;
  const next = clip.querySelector(".ctx-next");
  const fend = parseFloat(clip.dataset.fileEnd);
  if (next) next.disabled = isFinite(fend) && start + (k + 1) * len >= fend - 1e-6;
}

document.addEventListener("click", (e) => {
  const btn = e.target.closest(".ctx-prev, .ctx-next, .ctx-back");
  if (!btn || btn.disabled) return;
  const clip = btn.closest(".clip");
  if (!clip) return;
  const k = parseInt(clip.dataset.ctxOffset || "0", 10);
  setContext(clip, btn.classList.contains("ctx-back") ? 0
    : k + (btn.classList.contains("ctx-next") ? 1 : -1));
});

// QUEUE_START_MS delays the build queue until the near-viewport and reference players
// have started. QUEUE_STALL_MS is how long the queue waits on a build that emits no event.
const QUEUE_START_MS = 300;
const QUEUE_STALL_MS = 20000;

// Builds every clip player not yet built, one at a time in page order, whether or not the
// page is scrolled.
function startBuildQueue() {
  const hosts = [...document.querySelectorAll(".spec-host[data-clip-src]")];
  let i = 0;
  const next = () => {
    while (i < hosts.length && (hosts[i]._ws || !hosts[i].isConnected)) i++;
    if (i >= hosts.length) return;
    const ws = buildPlayer(hosts[i++]);
    if (!ws) { next(); return; }
    let done = false;
    const advance = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      next();
    };
    const timer = setTimeout(advance, QUEUE_STALL_MS);
    ws.once("ready", advance);
    ws.once("error", advance);
    // teardownPlayer calls destroy(), which removes every listener. Without this listener
    // the queue waits out QUEUE_STALL_MS on a torn-down player.
    ws.once("destroy", advance);
  };
  next();
}

// Starts the players. The reference player is built at once.
function init() {
  const io = new IntersectionObserver((entries, obs) => {
    for (const e of entries) {
      if (e.isIntersecting) { buildPlayer(e.target); obs.unobserve(e.target); }
    }
  }, { rootMargin: "300px" });
  document.querySelectorAll(".spec-host[data-clip-src]").forEach((h) => io.observe(h));

  const ref = document.querySelector(".ref-spec-host");
  if (ref) buildPlayer(ref);
  setTimeout(startBuildQueue, QUEUE_START_MS);
}
if (document.readyState !== "loading") init();
else document.addEventListener("DOMContentLoaded", init);
