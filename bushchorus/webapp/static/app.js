/* Page script for the webapp: canvas charts and the clip review controls.
   It loads no library or CDN script, so the app runs with no internet access. */

const COL = { bar: '#7fb069', alt: '#7aa0c4', grid: '#36412f',
              ink: '#e6efe3', muted: '#8ea48b' };

function setupCanvas(cv) {
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext('2d');
  ctx.scale(dpr, dpr);
  return { ctx, w, h };
}

// Width of the label column on horizontal bar charts, fitted to the longest label.
function labelGutter(ctx, labels, w, font) {
  ctx.font = font;
  let longest = 0;
  labels.forEach(l => {
    longest = Math.max(longest, ctx.measureText(String(l == null ? '' : l)).width);
  });
  return Math.max(64, Math.min(Math.ceil(longest) + 8, Math.floor(w * 0.55)));
}

function fitText(ctx, s, maxPx) {
  s = String(s == null ? '' : s);
  if (ctx.measureText(s).width <= maxPx) return s;
  while (s.length > 1 && ctx.measureText(s + '…').width > maxPx) s = s.slice(0, -1);
  return s + '…';
}

function fmt(v) {
  if (v >= 10000) return (v / 1000).toFixed(0) + 'k';
  if (v >= 1000) return (v / 1000).toFixed(1) + 'k';
  return String(v);
}

/* Colour ramp for the sky-brightness bins on the by-hour chart, night blue to day yellow, index 0
   darkest. The grey middle stop keeps a blend from reading as dawn orange. */
function lerpHex(a, b, t) {
  const pa = [1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map(i => parseInt(b.slice(i, i + 2), 16));
  return '#' + pa.map((v, i) =>
    Math.round(v + (pb[i] - v) * t).toString(16).padStart(2, '0')).join('');
}
function shadeRamp(n) {
  const stops = ['#2c3d66', '#8a8f98', '#ecd77f'];
  return Array.from({ length: n }, (_, i) => {
    const t = n === 1 ? 0 : i / (n - 1);
    return t <= 0.5 ? lerpHex(stops[0], stops[1], t * 2)
                    : lerpHex(stops[1], stops[2], (t - 0.5) * 2);
  });
}
const SHADE_UNKNOWN = '#4a5346';

function niceMax(v) {
  if (v <= 0) return 1;
  const pow = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / pow;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return step * pow;
}

function drawBars(cv, data, horizontal) {
  const { ctx, w, h } = setupCanvas(cv);
  const vals = data.values || [], labels = data.labels || [];
  if (!vals.length) return drawEmpty(ctx, w, h);
  const max = niceMax(Math.max(...vals));
  if (horizontal) {
    const padR = 28, padL = labelGutter(ctx, labels, w, '10px sans-serif');
    const bh = (h - 8) / vals.length;
    vals.forEach((v, i) => {
      const y = 4 + i * bh, bw = (w - padL - padR) * (v / max);
      ctx.fillStyle = COL.bar;
      ctx.fillRect(padL, y + 2, bw, bh - 4);
      ctx.fillStyle = COL.muted; ctx.font = '10px sans-serif';
      ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      ctx.fillText(fitText(ctx, labels[i], padL - 6), padL - 4, y + bh / 2);
      ctx.fillStyle = COL.ink; ctx.textAlign = 'left';
      ctx.fillText(fmt(v), padL + bw + 4, y + bh / 2);
    });
  } else {
    const padB = 18, padT = 6, bw = w / vals.length;
    const br = data.brightness;
    const ramp = br ? shadeRamp(br.bins) : null;
    vals.forEach((v, i) => {
      const bh = (h - padB - padT) * (v / max);
      if (br && v > 0) {
        // Stack the bar by brightness bin, unknown then darkest from the bottom. An hour with
        // both dark and light calls shows both.
        const slices = [[SHADE_UNKNOWN, br.unknown[i]]];
        br.hist[i].forEach((n, bin) => slices.push([ramp[bin], n]));
        let y = h - padB;
        slices.forEach(([col, n]) => {
          if (!n) return;
          const sh = bh * (n / v);
          ctx.fillStyle = col;
          ctx.fillRect(i * bw + 1, y - sh, bw - 2, sh);
          y -= sh;
        });
      } else {
        ctx.fillStyle = COL.bar;
        ctx.fillRect(i * bw + 1, h - padB - bh, bw - 2, bh);
      }
    });
    ctx.fillStyle = COL.muted; ctx.font = '9px sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    labels.forEach((l, i) => {
      if (labels.length <= 24 && (i % Math.ceil(labels.length / 12) === 0))
        ctx.fillText(l, i * bw + bw / 2, h - padB + 3);
    });
  }
}

function drawGrouped(cv, data) {
  const { ctx, w, h } = setupCanvas(cv);
  const a = data.hits || [], b = data.events || [], labels = data.labels || [];
  if (!a.length) return drawEmpty(ctx, w, h);
  const max = niceMax(Math.max(...a, ...b));
  const padR = 28, padL = labelGutter(ctx, labels, w, '10px sans-serif');
  const gh = (h - 8) / a.length;
  a.forEach((v, i) => {
    const y = 4 + i * gh;
    ctx.fillStyle = COL.bar;
    ctx.fillRect(padL, y + 2, (w - padL - padR) * (v / max), gh / 2 - 2);
    ctx.fillStyle = COL.alt;
    ctx.fillRect(padL, y + gh / 2, (w - padL - padR) * (b[i] / max), gh / 2 - 2);
    ctx.fillStyle = COL.muted; ctx.font = '10px sans-serif';
    ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    ctx.fillText(fitText(ctx, labels[i], padL - 6), padL - 4, y + gh / 2);
  });
}

function drawLine(cv, data) {
  const { ctx, w, h } = setupCanvas(cv);
  const vals = data.values || [], labels = data.labels || [];
  if (!vals.length) return drawEmpty(ctx, w, h);
  const max = niceMax(Math.max(...vals));
  const padB = 18, padT = 6, padL = 28;
  const x = i => padL + (w - padL - 6) * (i / Math.max(1, vals.length - 1));
  const y = v => h - padB - (h - padB - padT) * (v / max);
  ctx.strokeStyle = COL.bar; ctx.lineWidth = 1.5; ctx.beginPath();
  vals.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
  ctx.stroke();
  ctx.fillStyle = COL.muted; ctx.font = '9px sans-serif';
  ctx.textBaseline = 'top';
  if (labels.length) {
    ctx.textAlign = 'left'; ctx.fillText(labels[0], padL, h - padB + 3);
    ctx.textAlign = 'right'; ctx.fillText(labels[labels.length - 1], w - 4, h - padB + 3);
  }
}

function drawEmpty(ctx, w, h) {
  ctx.fillStyle = COL.muted; ctx.font = '12px sans-serif';
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText('no data', w / 2, h / 2);
}

/* Writes the chart's rows into a visually hidden table for screen readers. Its headers are
   the canvas's data-cols. */
function describeChart(cv, rows) {
  const fig = cv.parentElement;
  fig.querySelectorAll('.chart-data').forEach(t => t.remove());
  cv.setAttribute('aria-hidden', 'true');
  const t = document.createElement('table');
  t.className = 'sr-only chart-data';
  const cap = fig.querySelector('figcaption');
  if (cap) t.appendChild(document.createElement('caption')).textContent = cap.textContent;
  const head = t.createTHead().insertRow();
  (cv.dataset.cols || '').split(',').forEach(c => {
    const th = document.createElement('th');
    th.scope = 'col'; th.textContent = c;
    head.appendChild(th);
  });
  const body = t.createTBody();
  if (!rows.length) body.insertRow().insertCell().textContent = 'no data';
  rows.forEach(r => {
    const tr = body.insertRow();
    r.forEach(v => { tr.insertCell().textContent = v; });
  });
  fig.appendChild(t);
}

function renderChart(cv, data) {
  const type = cv.dataset.type, labels = data.labels || [];
  if (type === 'barh') drawBars(cv, data, true);
  else if (type === 'bar') drawBars(cv, data, false);
  else if (type === 'grouped') drawGrouped(cv, data);
  else if (type === 'line') drawLine(cv, data);
  describeChart(cv, type === 'grouped'
    ? labels.map((l, i) => [l, data.hits[i], data.events[i]])
    : labels.map((l, i) => [l, data.values[i]]));
}

function paintFrom(container, charts) {
  container.querySelectorAll('canvas[data-chart]').forEach(cv => {
    const d = charts[cv.dataset.chart];
    if (d) renderChart(cv, d);
  });
}

/* JSON body of url. Throws on a non-2xx status, which fetch() resolves without error. */
async function getJSON(url, init) {
  const r = await fetch(url, init);
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    throw new Error(typeof j.detail === 'string' ? j.detail : 'HTTP ' + r.status);
  }
  return r.json();
}

async function drawIndexCharts() {
  const c = document.getElementById('index-charts');
  if (!c) return;
  const qs = `cls=${encodeURIComponent(c.dataset.cls)}&scope=${encodeURIComponent(c.dataset.scope)}`;
  // Two requests: the aggregated charts, then hits_vs_events, whose vocal-event merge is slower.
  try {
    paintFrom(c, await getJSON(`/api/charts/index?${qs}`));
  } catch (e) {
    // A failed chart request leaves empty charts, without a toast.
    c.querySelectorAll('canvas[data-chart]').forEach(cv => {
      const { ctx, w, h } = setupCanvas(cv); drawEmpty(ctx, w, h); describeChart(cv, []);
    });
  }
  const ev = c.querySelector('canvas[data-chart="hits_vs_events"]');
  if (ev) {
    const { ctx, w, h } = setupCanvas(ev);
    ctx.fillStyle = COL.muted; ctx.font = '12px sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('loading…', w / 2, h / 2);
  }
  try {
    paintFrom(c, await getJSON(`/api/charts/index/events?${qs}`));
  } catch (e) {
    if (ev) { const { ctx, w, h } = setupCanvas(ev); drawEmpty(ctx, w, h); describeChart(ev, []); }
  }
}

async function drawSpeciesCharts() {
  const c = document.getElementById('species-charts');
  if (!c) return;
  let charts;
  try {
    charts = await getJSON(`/api/charts/species/${encodeURIComponent(c.dataset.species)}?cls=${encodeURIComponent(c.dataset.cls)}&scope=${encodeURIComponent(c.dataset.scope)}`);
  } catch (e) {
    c.querySelectorAll('canvas[data-chart]').forEach(cv => {
      const { ctx, w, h } = setupCanvas(cv); drawEmpty(ctx, w, h); describeChart(cv, []);
    });
    return;
  }
  paintFrom(c, charts);
}

/* --- toast, copy link and on-demand backup --- */
// Transient status message, usable from any page. A new call replaces the message and restarts
// its timer.
function showToast(msg, isErr) {
  let t = document.getElementById('toast');
  if (!t) { t = document.createElement('div'); t.id = 'toast'; document.body.appendChild(t); }
  t.setAttribute('role', isErr ? 'alert' : 'status');
  t.textContent = msg;
  t.className = 'toast show' + (isErr ? ' err' : '');
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => { t.className = 'toast'; }, 6000);
}

// Copies a clip's link (a.copy-link) on click. navigator.clipboard needs a secure context,
// so plain http copies with execCommand('copy').
function wireCopyLinks() {
  document.querySelectorAll('a.copy-link').forEach(a => {
    a.addEventListener('click', async e => {
      const url = a.href;                       // resolved to an absolute URL
      let ok = false;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(url); ok = true;
        } else {
          const ta = document.createElement('textarea');
          ta.value = url; ta.setAttribute('readonly', '');
          ta.style.position = 'fixed'; ta.style.opacity = '0';
          document.body.appendChild(ta); ta.select();
          ok = document.execCommand('copy');
          ta.remove();
        }
      } catch (_) { ok = false; }
      if (ok) { e.preventDefault(); showToast('Link copied: ' + url); }
      // A failed copy lets the click follow the link, which puts the URL in the address bar.
    });
  });
}

// An ISO timestamp with its UTC offset, as "YYYY-MM-DD HH:MM" in the browser's timezone.
function localTime(iso) {
  const d = new Date(iso);
  if (!iso || isNaN(d)) return iso || '';
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

// Rewrites each time.utc element and sign-off title from the template's UTC text to the
// browser's timezone. The sign-off title's wording is repeated in the template.
function wireLocalTimes() {
  document.querySelectorAll('time.utc').forEach(t => { t.textContent = localTime(t.dateTime); });
  document.querySelectorAll('[data-signoff-at]').forEach(el => {
    el.title = `signed off by ${el.dataset.signoffBy} at ${localTime(el.dataset.signoffAt)}`;
  });
}

// "Back up now" on the deployments page: a snapshot of the verdict database (/api/backup).
function wireBackup() {
  const btn = document.getElementById('backup-now');
  if (!btn) return;
  btn.addEventListener('click', async () => {
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = 'Backing up…';
    try {
      const r = await fetch('/api/backup', { method: 'POST' });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) showToast(`Backed up → ${j.path} (${j.size_mb} MB)`);
      else showToast('Backup failed: ' + (j.detail || ('HTTP ' + r.status)), true);
    } catch (e) {
      showToast('Backup failed: ' + e, true);
    } finally {
      btn.disabled = false; btn.textContent = label;
    }
  });
}

/* --- clip review --- */
// The row's annotation keys, sorted. Null when the row has no annotation controls, which
// leaves the stored annotations unchanged.
function currentAnnotations(el) {
  const box = el.querySelector('.correction .ann-set');
  if (!box) return null;
  return Array.from(box.querySelectorAll('.ann-chip'), b => b.dataset.ann).sort();
}

// Display label for an annotation key, read from the .ann-select options on first use.
let ANN_LABELS = null;
function annLabel(key) {
  if (!ANN_LABELS) {
    ANN_LABELS = new Map();
    document.querySelectorAll('.ann-select option').forEach(o => {
      if (o.value) ANN_LABELS.set(o.value, o.textContent);
    });
  }
  return ANN_LABELS.get(key) || key;
}

function makeAnnToken(key) {
  const b = el('button', 'ann-chip on', annLabel(key) + ' ');
  b.type = 'button';
  b.dataset.ann = key;
  b.title = 'click to remove';
  b.appendChild(el('span', 'ann-x', '×'));
  return b;
}

// Clip padding in seconds (window.CLIP_PAD_S), 1.0 when the page does not set it. Zero is a
// valid setting. spectrogram.js, a module, calls this as a global.
function clipPad() {
  const pad = Number(window.CLIP_PAD_S);
  return Number.isFinite(pad) ? pad : 1.0;
}

function clipPayload(el, verdict) {
  const rem = el.querySelector('.remarks');
  // A co-species row sits inside its .clip, which carries the mode, draw context and heard span.
  const host = el.closest('.clip') || el;
  const rowKind = el.classList.contains('corow')
    ? (el.classList.contains('crossgrid') ? 'crossgrid'
      : el.classList.contains('humanrow') ? 'human' : 'cospecies') : 'primary';
  // The draw context the server stamped on the clip, recorded with the verdict.
  let drawParams = null;
  try { drawParams = host.dataset.draw ? JSON.parse(host.dataset.draw) : null; }
  catch (e) { /* malformed data-draw: saved without a draw context */ }
  // The span of the recording heard before this save (noteHeard in spectrogram.js). Before any
  // decode it is the padded clip window, which can run past the end of a truncated final window.
  let heard = null;
  try { heard = host.dataset.heard ? JSON.parse(host.dataset.heard) : null; }
  catch (e) { /* malformed data-heard: the padded clip window below is used */ }
  if (!heard) {
    const hs = parseFloat(host.dataset.start), he = parseFloat(host.dataset.end);
    const pad = clipPad();
    if (isFinite(hs) && isFinite(he)) heard = [Math.max(0, hs - pad), he + pad];
  }
  return {
    profile: el.dataset.profile, deployment_id: el.dataset.deployment,
    file: el.dataset.file, start_s: parseFloat(el.dataset.start),
    end_s: parseFloat(el.dataset.end), scientific_name: el.dataset.sci,
    common_name: el.dataset.common, confidence: parseFloat(el.dataset.conf),
    verdict,
    // Current control values, so a cleared control clears the stored value.
    annotations: currentAnnotations(el),
    remarks: rem ? rem.value : null,
    clip_mode: host.dataset.mode || null, row_kind: rowKind,
    draw_params: drawParams,
    heard_span: heard,
    // A blind re-listen of the clip itself (species.html data-relisten), never of its rows.
    relisten: el === host && host.dataset.relisten === '1',
  };
}

// ctx:heard (spectrogram.js): once context stepping has covered an uncontained cross-grid row's
// whole window, its disabled Reject is enabled.
document.addEventListener('ctx:heard', e => {
  const clip = e.target;
  let heard;
  try { heard = JSON.parse(clip.dataset.heard || ''); } catch (err) { return; }
  if (!Array.isArray(heard) || heard.length !== 2) return;
  clip.querySelectorAll('.corow.crossgrid.uncontained').forEach(row => {
    const btn = row.querySelector('.verdicts .verdict[data-verdict="reject"]');
    if (!btn || !btn.disabled) return;
    const rs = parseFloat(row.dataset.start), re = parseFloat(row.dataset.end);
    if (heard[0] <= rs + 1e-6 && re <= heard[1] + 1e-6) {
      btn.disabled = false;
      btn.title = 'The whole ' + rs + '–' + re + ' s window has been heard, so reject is allowed.';
    }
  });
});

// The row's own verdict buttons, excluding those of the co-species rows nested in a clip.
function ownVerdicts(el) { return el.querySelectorAll(':scope > .verdicts .verdict'); }

// The row's selected verdict, else 'not-reviewed'. A note or annotation change is saved with
// it, so describing a clip leaves its verdict as it is.
function currentVerdict(clip) {
  const on = clip.querySelector(':scope > .verdicts .verdict.on');
  return on ? on.dataset.verdict : 'not-reviewed';
}

// Mark verdict as the pressed button among el's own verdict buttons. species.html renders the
// same `on` class and aria-pressed on load.
function markVerdict(el, verdict) {
  ownVerdicts(el).forEach(b => {
    const on = b.dataset.verdict === verdict;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}

// The other elements on the page that are the same detection (species.html data-rkey): a
// line on another card, or the card a line stands for. A blind re-listen card stays as served.
function sameDetection(el) {
  const key = el.dataset.rkey;
  if (!key) return [];
  return [...document.querySelectorAll('.clip, .corow')].filter(o => o !== el
    && o.dataset.rkey === key && o.dataset.relisten !== '1');
}

// Selector for a clip card's remarks mark, matched from the card's article.
const NOTE_MARK = ':scope > .verdicts .note-mark, :scope > .own-lines .note-mark';

// After a save, the verdict and note on every other element that is the same detection.
function reflectSiblings(el, data) {
  sameDetection(el).forEach(o => {
    markVerdict(o, data.verdict);
    const rem = o.querySelector(':scope > .correction .remarks');
    if (rem) rem.value = data.remarks || '';
    const mark = o.querySelector(NOTE_MARK);
    if (mark) { mark.hidden = !data.remarks; mark.title = data.remarks || ''; }
  });
}

function reflect(clip, data) {
  markVerdict(clip, data.verdict);
  reflectSiblings(clip, data);
  const rem = clip.querySelector('.remarks');
  if (rem) rem.value = data.remarks || '';
  // The saved-note caption and the 💬 marker on the verdict row.
  const cap = clip.querySelector(':scope > .correction .rem-saved');
  if (cap) {
    const hhmm = data.updated_at ? localTime(data.updated_at).slice(11) : '';
    cap.textContent = data.remarks ? 'note saved' + (hhmm ? ' ' + hhmm : '')
      : (rem && rem.dataset.hadNote ? 'note cleared' : '');
    if (rem) rem.dataset.hadNote = data.remarks ? '1' : '';
  }
  const mark = clip.querySelector(NOTE_MARK);
  if (mark) { mark.hidden = !data.remarks; mark.title = data.remarks || ''; }
  const tokBox = clip.querySelector('.correction .ann-set');
  if (tokBox) {
    tokBox.textContent = '';
    (data.annotations || []).forEach(k => tokBox.appendChild(makeAnnToken(k)));
  }
  const corr = clip.querySelector('.correction');
  if (corr) { corr.classList.add('saved'); setTimeout(() => corr.classList.remove('saved'), 600); }
  // The server decides whether a human row is withdrawn (its creator rejected it).
  if (clip.classList.contains('humanrow') && typeof data.withdrawn === 'boolean') {
    clip.classList.toggle('withdrawn', data.withdrawn);
  }
  const hd = clip.querySelector('.history');
  if (hd && !hd.hidden) renderHistory(hd, data.history);
}

// Re-renders the progress block from /api/progress after a save that changed a verdict.
async function updateDetectorProgress(before, after) {
  if (before === after) return;
  const box = document.getElementById('review-progress');
  if (!box || !box.dataset.common) return;
  const qs = new URLSearchParams({ common_name: box.dataset.common, cls: box.dataset.cls,
    scope: box.dataset.scope });
  const doneBefore = finishedDetectors(box);
  try {
    const r = await fetch('/api/progress?' + qs.toString());
    // The app's own autoescaped partial, the markup the page rendered on load.
    if (r.ok) box.innerHTML = await r.text();
  } catch (e) { /* the block refreshes on the next page load */ }
  const newlyDone = [...finishedDetectors(box)].filter(d => !doneBefore.has(d));
  if (newlyDone.length) showFinishedNotice(newlyDone.join(' and '), shortDetectors(box));
}

// The unfinished detectors in the progress block that still need clips, with each one's count.
function shortDetectors(box) {
  return [...box.querySelectorAll('.rp-row:not(.done)')]
    .filter(r => Number(r.dataset.more) > 0)
    .map(r => ({ detector: r.dataset.detector, label: r.querySelector('.rp-det').textContent,
      more: Number(r.dataset.more) }));
}

// The detector labels the progress block marks as finished.
function finishedDetectors(box) {
  return new Set([...box.querySelectorAll('.rp-row.done .rp-det')].map(e => e.textContent));
}

// Opens the finished dialog for the detectors named in `label`. `short` is the detectors
// still needing clips. When it is empty the dialog shows the stop-here text.
function showFinishedNotice(label, short = []) {
  const el = document.querySelector('.finished-notice');
  if (!el || el.open) return;
  el.querySelector('.finished-det').textContent = label;
  const part = short.length > 0;
  el.dataset.part = part ? '1' : '';
  el.querySelectorAll('.finished-whole').forEach(e => { e.hidden = part; });
  el.querySelector('.finished-part').hidden = !part;
  el.querySelector('.finished-rest').textContent = short.map((s, i) =>
    (i ? s.label + ' ' : s.label + ' still needs ') + s.more.toLocaleString('en-AU')
    + (i ? '' : s.more === 1 ? ' clip' : ' clips')).join(' and ') + '.';
  const all = el.dataset.alldets === '1';
  const sw = el.querySelector('.finished-switch');
  sw.hidden = short.length !== 1;
  if (!sw.hidden) {
    const u = new URL(location.href);
    u.searchParams.set('mode', 'random:' + short[0].detector);
    sw.href = u.pathname + u.search;
    sw.textContent = all ? 'Continue with ' + short[0].label + ' only'
      : 'Switch to ' + short[0].label;
  }
  el.querySelector('.finished-dismiss').textContent =
    part && all ? 'Keep going with all detectors' : 'Keep going';
  el.showModal();
  if (!sw.hidden) sw.focus();
}

// Wires the finished dialog and opens it on page load when data-finished names detectors.
// Any close, Escape included, marks it seen in sessionStorage for this class and species.
document.addEventListener('DOMContentLoaded', () => {
  const el = document.querySelector('.finished-notice');
  if (!el) return;
  const key = 'finished:' + el.dataset.key;
  el.addEventListener('close', () => {
    try { sessionStorage.setItem(key, '1'); } catch (err) { /* asks again next load */ }
  });
  el.querySelector('.finished-dismiss').addEventListener('click', () => el.close());
  if (!el.dataset.finished) return;
  let seen = false;
  try { seen = sessionStorage.getItem(key) === '1'; } catch (err) { /* asks */ }
  const box = document.getElementById('review-progress');
  const short = box ? shortDetectors(box) : [];
  if (short.some(s => s.detector === el.dataset.drawfrom)) return;
  if (!seen) showFinishedNotice(el.dataset.finished, short);
});

// The failures save() retries once: a 5xx, or no response at all. Reads the status from
// getJSON's 'HTTP nnn' message.
function isTransient(err) {
  const m = /HTTP (\d{3})/.exec(err && err.message || '');
  if (m) return Number(m[1]) >= 500 || Number(m[1]) === 0;
  return true;
}

async function save(clip, verdict) {
  // No save while the player shows a context window (.ctx-off), for the clip or any of its rows.
  const art = clip.closest('.clip');
  if (art && art.classList.contains('ctx-off')) {
    showToast('Viewing a context window — press ⟲ detection to review this clip');
    return;
  }
  // A re-listen clip saves nothing while its verdict is not-reviewed, a note or annotation
  // included. The server answers that save with a 400 naming the re-listen, which the toast
  // would show.
  if (clip.dataset.relisten === '1' && verdict === 'not-reviewed') return;
  // A save leaves playback running, for marking a clip while still listening to its rows.
  const before = currentVerdict(clip);
  // On failure the clip keeps showing what the server last held: a toast, and no reflect().
  // A 5xx or a dropped connection is retried once after 5 s, which covers an app restart. A
  // repeat of a save the server did record keeps one review row and adds a second history event.
  let data;
  const body = JSON.stringify(clipPayload(clip, verdict));
  const post = () => getJSON('/api/verdict', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body,
  });
  try {
    data = await post();
  } catch (e) {
    if (!isTransient(e)) {
      showToast('Verdict NOT saved (' + e.message + ') — try again', true);
      return;
    }
    await new Promise(r => setTimeout(r, 5000));
    try {
      data = await post();
    } catch (e2) {
      showToast('Verdict NOT saved (' + e2.message + ') — try again', true);
      return;
    }
  }
  // From here on a save on this clip is an ordinary verdict.
  if (data.relisten) delete clip.dataset.relisten;
  reflect(clip, data);
  // A withdrawn human row leaves the tally, so its reject counts as not reviewed.
  updateDetectorProgress(before, data.withdrawn ? 'not-reviewed' : data.verdict);
}

function renderHistory(div, history) {
  div.textContent = '';
  if (!history.length) {
    const i = document.createElement('i'); i.textContent = 'no history';
    div.appendChild(i); return;
  }
  const table = document.createElement('table');
  history.forEach(h => {
    const tr = table.insertRow();
    // How the clip was served (mode, row kind, draw scope). Older events carry none.
    const scope = h.draw_params && h.draw_params.scope && h.draw_params.scope !== 'all'
      ? ' · scope ' + h.draw_params.scope : '';
    const via = h.clip_mode
      ? 'via ' + h.clip_mode
        + (h.row_kind && h.row_kind !== 'primary' ? ' · ' + h.row_kind : '') + scope
      : '';
    // The reviewer whose verdict this save confirmed.
    const confirmed = h.confirmed_from
      ? 'confirmed ' + (h.confirmed_from_name || h.confirmed_from) : '';
    const extra = [confirmed, h.remarks, via].filter(Boolean).join(' · ');
    [h.verdict, h.reviewer, localTime(h.changed_at), extra]
      .forEach(txt => { tr.insertCell().textContent = txt; });
  });
  div.appendChild(table);
}

function wireClips() {
  document.querySelectorAll('.clip').forEach(clip => {
    ownVerdicts(clip).forEach(btn => {
      btn.addEventListener('click', () => save(clip, btn.dataset.verdict));
    });
    const rem = clip.querySelector('.remarks');
    rem && rem.addEventListener('change', () => save(clip, currentVerdict(clip)));
    // Annotation chips: the select adds one, a click removes one, and each change saves at once.
    const tokBox = clip.querySelector('.correction .ann-set');
    const sel = clip.querySelector('.correction .ann-select');
    if (tokBox) {
      tokBox.addEventListener('click', e => {        // delegated: reflect() rebuilds the chips
        const t = e.target.closest('.ann-chip');
        if (!t) return;
        t.remove();
        save(clip, currentVerdict(clip));
      });
    }
    if (sel && tokBox) {
      sel.addEventListener('change', () => {
        const key = sel.value;
        sel.value = '';
        if (!key) return;
        if (!tokBox.querySelector('.ann-chip[data-ann="' + key + '"]')) {
          tokBox.appendChild(makeAnnToken(key));
        }
        save(clip, currentVerdict(clip));
      });
    }
    const toggle = clip.querySelector('.hist-toggle');
    const hd = clip.querySelector('.history');
    toggle && toggle.addEventListener('click', async () => {
      hd.hidden = !hd.hidden;
      if (!hd.hidden) {
        const p = clipPayload(clip, '');
        const qs = new URLSearchParams({ profile: p.profile, deployment_id: p.deployment_id,
          file: p.file, start_s: p.start_s, scientific_name: p.scientific_name });
        try {
          renderHistory(hd, (await getJSON('/api/history?' + qs.toString())).history);
        } catch (e) {
          hd.textContent = 'Could not load history (' + e.message + ')';
        }
      }
    });
  });
  document.querySelectorAll('.clip').forEach(wireAddSpecies);
  // Co-species rows save like a clip, each under its own species and detector. The reject gate
  // on an uncontained cross-grid row is client-side only. /api/verdict accepts any verdict.
  document.querySelectorAll('.corow').forEach(wireCorow);
}

function wireCorow(row) {
  ownVerdicts(row).forEach(btn => {
    btn.addEventListener('click', () => { if (!btn.disabled) save(row, btn.dataset.verdict); });
  });
}

/* --- Cross-reviewer view ------------------------------------------------------
   Other reviewers' verdict badges (species.html) stay hidden until "also show verdicts by" is
   set. The choice is stored per browser (OTHERS_KEY). With none stored, a ?by= reviewer's
   badges are shown. [confirm] saves a badge's verdict as the reader's own
   (/api/verdict/confirm). */
const OTHERS_KEY = 'bushchorus-show-others';

function applyOthers(v) {
  document.body.classList.toggle('others-on', v !== '');
  document.querySelectorAll('.others').forEach(box => {
    let any = false;
    box.querySelectorAll('.other-badge').forEach(b => {
      const show = v === '*' || b.dataset.reviewer === v;
      b.hidden = !show;
      if (show) any = true;
    });
    box.hidden = !any;
  });
}

async function confirmOther(btn) {
  const row = btn.closest('.corow') || btn.closest('.clip');
  if (!row) return;
  const art = row.closest('.clip');
  if (art && art.classList.contains('ctx-off')) {
    showToast('Viewing a context window — press ⟲ detection to review this clip');
    return;
  }
  // A confirm follows the row's own gate: a disabled verdict button refuses it.
  const badge = btn.closest('.other-badge');
  const target = badge && row.querySelector(
    ':scope > .verdicts .verdict[data-verdict="' + badge.dataset.verdict + '"]');
  if (target && target.disabled) {
    showToast(target.title || 'Hear the whole window first');
    return;
  }
  const before = currentVerdict(row);
  const p = clipPayload(row, '');
  let data;
  try {
    data = await getJSON('/api/verdict/confirm', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        profile: p.profile, deployment_id: p.deployment_id, file: p.file,
        start_s: p.start_s, end_s: p.end_s, scientific_name: p.scientific_name,
        common_name: p.common_name, confidence: p.confidence, from_reviewer: btn.dataset.fromReviewer,
        clip_mode: p.clip_mode, row_kind: p.row_kind,
        draw_params: p.draw_params, heard_span: p.heard_span,
      }),
    });
  } catch (e) {
    showToast('Not confirmed (' + e.message + ') — try again', true);
    return;
  }
  reflect(row, data);
  updateDetectorProgress(before, data.verdict);
}

function wireOthers() {
  const sel = document.querySelector('.others-select');
  let stored = '';
  try { stored = localStorage.getItem(OTHERS_KEY) || ''; } catch (e) { /* storage unavailable */ }
  if (sel) {
    // A stored choice missing from the picker falls back to off.
    if (stored && !Array.from(sel.options).some(o => o.value === stored)) stored = '';
    sel.value = stored;
    sel.addEventListener('change', () => {
      try { localStorage.setItem(OTHERS_KEY, sel.value); } catch (e) { /* storage unavailable */ }
      applyOthers(sel.value);
    });
  } else {
    stored = '';
  }
  const clips = document.querySelector('.clips');
  const by = clips ? (clips.dataset.by || '') : '';
  let shown = stored;
  if (by && !stored) {
    shown = by;
    if (sel) sel.value = by;
  }
  applyOthers(shown);
  document.querySelectorAll('.confirm-btn').forEach(btn => {
    btn.addEventListener('click', () => confirmOther(btn));
  });
}

/* --- [+ add species] ----------------------------------------------------------
   A species heard in the window that no detector caught is saved as a `human` detector
   detection with its verdict (/api/species/add). The entry line has no save button: the
   chosen verdict button saves. */
const ALL_VERDICTS = ['accept', 'likely', 'uncertain', 'reject', 'not-reviewed'];

function renderHumanRow(clip, r) {
  const rows = clip.querySelector('.cospecies-rows');
  if (!rows) return;
  // Reuses the human row already on the page for this species.
  let row = Array.from(rows.querySelectorAll('.corow.humanrow'))
    .find(x => x.dataset.sci === r.scientific_name);
  if (!row) {
    row = el('div', 'corow humanrow');
    row.dataset.profile = 'human';
    row.dataset.deployment = clip.dataset.deployment;
    row.dataset.file = clip.dataset.file;
    row.dataset.start = clip.dataset.start;
    row.dataset.end = clip.dataset.end;
    row.dataset.sci = r.scientific_name;
    row.dataset.common = r.common_name;
    row.dataset.conf = '';
    const usp = new URLSearchParams(location.search);
    const a = el('a', 'corow-name', r.display_name || r.common_name);
    a.href = '/species/' + encodeURIComponent(r.common_name)
      + '?cls=' + encodeURIComponent(r.cls)
      + '&scope=' + encodeURIComponent(usp.get('scope') || '')
      + '&sort=' + encodeURIComponent(usp.get('sort') || '');
    row.appendChild(a);
    const model = el('span', 'corow-model');
    const badge = el('span', 'mbadge m-human', r.detector_label || 'Human');
    badge.title = r.detector_tooltip || '';
    model.appendChild(badge);
    row.appendChild(model);
    const slot = el('span', 'cg-slot-blank');
    slot.setAttribute('aria-hidden', 'true');
    row.appendChild(slot);
    const group = el('div', 'verdicts');
    group.setAttribute('role', 'group');
    ALL_VERDICTS.forEach(v => {
      const b = el('button', 'verdict v-' + v, v);
      b.dataset.verdict = v;
      group.appendChild(b);
    });
    row.appendChild(group);
    rows.appendChild(row);
    wireCorow(row);
    // The toggle's species count, updated for the new row.
    const t = clip.querySelector('.cospecies-toggle');
    if (t) {
      const n = rows.querySelectorAll('.corow').length;
      t.textContent = '';
      t.appendChild(el('span', 'tw', '▾'));
      t.appendChild(document.createTextNode(
        ' ' + n + ' other species in this window'));
    }
  }
  markVerdict(row, r.verdict);
}

// The clip or row that already lists the typed species, else null. Matches a picker label, a
// scientific name or a common name, ignoring case.
function listedRowFor(clip, typed) {
  const t = typed.trim().toLowerCase();
  if (!t) return null;
  const opt = Array.from(document.querySelectorAll('#species-list option'))
    .find(o => o.value.trim().toLowerCase() === t);
  const sci = (opt && opt.dataset.sci ? opt.dataset.sci : typed).trim().toLowerCase();
  const names = new Set([t, sci]);
  const matches = row => names.has((row.dataset.sci || '').toLowerCase())
    || names.has((row.dataset.common || '').toLowerCase());
  if (matches(clip)) return clip;
  return Array.from(clip.querySelectorAll('.corow')).find(matches) || null;
}

function dupSentence(row) {
  const name = row.classList.contains('clip')
    ? (row.dataset.common || row.dataset.sci)
    : ((row.querySelector('.corow-name') || {}).textContent || row.dataset.sci);
  if (row.classList.contains('clip')) {
    return name + " is this clip's own species — set its verdict instead";
  }
  if (row.classList.contains('withdrawn')) {
    return name + ' was added by hand and withdrawn — any other verdict on that row restores it';
  }
  const badge = row.querySelector('.mbadge');
  const det = badge ? ' (' + badge.textContent.trim() + ')' : '';
  return name + ' is already on this window' + det + ' — set its verdict instead';
}

// Flashes and scrolls to the row that already lists the species.
function pointAtRow(row) {
  if (!row) return;
  const target = row.classList.contains('clip') ? row.querySelector('.clip-main') || row : row;
  target.classList.remove('dup-hit');
  void target.offsetWidth;                     // a reflow, which restarts the animation on a repeat
  target.classList.add('dup-hit');
  target.scrollIntoView({ block: 'nearest' });
  setTimeout(() => target.classList.remove('dup-hit'), 2400);
}

function wireAddSpecies(clip) {
  const box = clip.querySelector('.addspecies');
  if (!box) return;
  const toggle = box.querySelector('.addsp-toggle');
  const entry = box.querySelector('.addsp-entry');
  const name = box.querySelector('.addsp-name');
  const open = show => { entry.hidden = !show; toggle.hidden = show; if (show) name.focus(); };
  toggle.addEventListener('click', () => open(true));
  box.querySelector('.addsp-cancel').addEventListener('click', () => {
    name.value = ''; open(false);
  });
  name.addEventListener('keydown', e => {
    if (e.key === 'Escape') { name.value = ''; open(false); }
  });
  entry.querySelectorAll('.verdict').forEach(btn => {
    btn.addEventListener('click', async () => {
      const typed = name.value.trim();
      if (!typed) { showToast('Type the species first'); name.focus(); return; }
      if (clip.classList.contains('ctx-off')) {
        showToast('Viewing a context window — press ⟲ detection first');
        return;
      }
      // A species the window already lists is refused here without a request. /api/species/add
      // refuses it too (409), and also catches synonym spellings.
      const dup = listedRowFor(clip, typed);
      if (dup) {
        showToast(dupSentence(dup));
        pointAtRow(dup);
        return;
      }
      const p = clipPayload(clip, btn.dataset.verdict);
      let added;
      try {
        const resp = await fetch('/api/species/add', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            deployment_id: p.deployment_id, file: p.file,
            start_s: p.start_s, end_s: p.end_s,
            species: typed, verdict: btn.dataset.verdict,
            site: clip.dataset.site || null,
            location: clip.dataset.location || null,
            detection_datetime: clip.dataset.datetime || null,
            source_profile: p.profile, source_scientific_name: p.scientific_name,
            clip_mode: p.clip_mode, draw_params: p.draw_params,
            heard_span: p.heard_span,
          }),
        });
        if (!resp.ok) {
          let detail = 'HTTP ' + resp.status;
          try { detail = (await resp.json()).detail || detail; } catch (_) { /* not JSON */ }
          if (resp.status === 409) {           // already listed: detail names the row
            showToast(detail);
            pointAtRow(listedRowFor(clip, typed));
            return;
          }
          throw new Error(detail);
        }
        added = await resp.json();
      } catch (e) {
        showToast('Could not add the species (' + e.message + ')', true);
        return;
      }
      renderHumanRow(clip, added.row);
      name.value = '';
      open(false);
    });
  });
}

// Collapse or expand every co-species list to the default, except lists the reviewer toggled.
function applyCospeciesDefault(expanded) {
  document.querySelectorAll('.cospecies').forEach(cs => {
    if (cs.dataset.userToggled) return;
    cs.classList.toggle('collapsed', !expanded);
    const t = cs.querySelector('.cospecies-toggle');
    if (t) t.setAttribute('aria-expanded', expanded ? 'true' : 'false');
  });
}

/* --- Reference-call popup ----------------------------------------------------
   A plain click on a co-species name opens that species' reference calls in a popup over
   the clip (/api/reference/info). A modifier-click follows the link to the species page.
   spectrogram.js drives the popup's player through the spec:build and spec:teardown events. */
function el(tag, className, text) {
  const n = document.createElement(tag);
  if (className) n.className = className;
  if (text != null) n.textContent = text;
  return n;
}

function closeRefPopup() {
  const o = document.getElementById('refpop-overlay');
  if (!o) return;
  const host = o.querySelector('.ref-spec-host');
  // spec:teardown runs teardownPlayer in spectrogram.js, which pauses then destroys the player.
  // The player's audio element is outside the document, so o.remove() alone leaves it playing.
  if (host) document.dispatchEvent(new CustomEvent('spec:teardown', { detail: host }));
  o.remove();
  document.removeEventListener('keydown', refPopupKey);
}

function refPopupKey(e) { if (e.key === 'Escape') closeRefPopup(); }

// Opens the reference-call popup for a species. With `sci` the server looks the species up by
// scientific name, since a displayed name can be a curated override no store holds.
async function openRefPopup(profile, common, pageHref, sci) {
  closeRefPopup();
  const overlay = el('div', 'refpop-overlay');
  overlay.id = 'refpop-overlay';
  overlay.addEventListener('click', (e) => { if (e.target === overlay) closeRefPopup(); });
  const pop = el('div', 'refpop');
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-modal', 'true');
  pop.setAttribute('aria-label', 'Reference calls — ' + common);
  const head = el('div', 'refpop-head');
  head.appendChild(el('b', '', common));
  const page = el('a', 'refpop-page', 'open species page →');
  page.href = pageHref;
  head.appendChild(page);
  const close = el('button', 'refpop-close', '×');
  close.type = 'button'; close.title = 'Close (Esc)';
  close.setAttribute('aria-label', 'Close');
  close.addEventListener('click', closeRefPopup);
  head.appendChild(close);
  pop.appendChild(head);
  const body = el('div', 'refpop-body', 'loading reference calls…');
  pop.appendChild(body);
  overlay.appendChild(pop);
  document.body.appendChild(overlay);
  document.addEventListener('keydown', refPopupKey);

  let j;
  try {
    const qs = new URLSearchParams({ profile, common_name: common });
    if (sci) qs.set('scientific_name', sci);
    j = await getJSON('/api/reference/info?' + qs.toString());
  } catch (e) {
    body.textContent = 'Could not load reference info (' + e + ')';
    return;
  }
  body.textContent = '';
  if (j.advisory) {
    const adv = el('aside', 'advisory');
    adv.appendChild(el('span', 'advisory-tag', 'Heads-up'));
    adv.appendChild(el('span', 'advisory-text', ' ' + j.advisory));
    body.appendChild(adv);
  }
  if (!j.count) {
    body.appendChild(el('p', 'refpop-none',
      'No reference call for this species yet.'));
    return;
  }
  // The top-of-page panel's classes, which spectrogram.js's play and switcher handlers select.
  const panel = el('div', 'ref-spec-panel');
  const ph = el('div', 'ref-spec-head');
  const play = el('button', 'play-btn', '▶');
  play.type = 'button'; play.setAttribute('aria-label', 'Play');
  ph.appendChild(play);
  ph.appendChild(el('span', 'play-time', '0:00'));
  ph.appendChild(el('span', 'reflabel', common + ' — reference call'));
  if (j.count > 1) {
    const sw = el('span', 'ref-switch');
    for (let i = 0; i < j.count; i++) {
      const b = el('button', 'ref-clip-btn' + (i === 0 ? ' on' : ''), String(i + 1));
      b.type = 'button'; b.dataset.clipIndex = String(i);
      sw.appendChild(b);
    }
    ph.appendChild(sw);
  }
  if (j.credits && j.credits.length) {
    const cr = el('span', 'credit refcredit');
    j.credits.forEach((c, i) => {
      const item = el('span', 'refcredit-item' + (i === 0 ? ' on' : ''));
      item.dataset.clipIndex = String(i);
      if (c.unavailable) {
        // A clip with no credits row keeps its own slot, so each credit stays under its clip.
        const miss = el('span', 'credit-missing', c.display);
        miss.title = "No credit is recorded for this clip, so no recordist is named.";
        item.appendChild(miss);
      } else {
        item.appendChild(document.createTextNode(c.display));
      }
      if (c.licence) {
        item.appendChild(document.createTextNode(', '));
        const lic = el('span', 'lic' + (c.nd ? ' lic-nd' : ''), c.licence);
        if (c.nd) lic.title = 'No-derivatives licence: this recording may not be ' +
                              'distributed as an edited excerpt.';
        item.appendChild(lic);
      }
      if (c.trimmed) {
        item.appendChild(document.createTextNode(' '));
        item.appendChild(el('span', 'trimflag' + (c.nd ? ' trimflag-nd' : ''), 'trimmed'));
      }
      if (c.record) {
        item.appendChild(document.createTextNode(' '));
        const src = el('a', '', 'src');
        src.href = c.record; src.target = '_blank'; src.rel = 'noopener';
        item.appendChild(src);
      }
      cr.appendChild(item);
    });
    ph.appendChild(cr);
  }
  // Report link for the clip the switcher shows (openRefReport).
  const rep = el('a', 'ref-report', 'report');
  rep.href = '#';
  rep.title = 'Report a problem with this reference clip';
  ph.appendChild(rep);
  panel.appendChild(ph);
  const host = el('div', 'ref-spec-host');
  host.dataset.refSrc = '/audio/reference?profile=' + encodeURIComponent(j.asset_profile)
    + '&common_name=' + encodeURIComponent(common)
    + (sci ? '&scientific_name=' + encodeURIComponent(sci) : '');
  panel.appendChild(host);
  body.appendChild(panel);
  // spec:build: spectrogram.js builds the popup's player.
  document.dispatchEvent(new CustomEvent('spec:build', { detail: host }));
}

document.addEventListener('click', (e) => {
  const a = e.target.closest('.corow-name');
  if (!a) return;
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
  const row = a.closest('.corow');
  if (!row || !row.dataset.common) return;
  e.preventDefault();
  openRefPopup(row.dataset.profile, row.dataset.common, a.href);
});

/* --- Listen to another species -----------------------------------------------
   The #ref-listen-other menu offers every species in #species-list and opens the chosen
   one's reference-call popup. It creates no review row. */
function wireRefListenOther() {
  const sel = document.getElementById('ref-listen-other');
  const dl = document.getElementById('species-list');
  if (!sel || !dl) return;
  [...dl.options].forEach((o) => {
    const opt = document.createElement('option');
    opt.value = o.dataset.sci || o.value;   // sent as scientific_name
    opt.textContent = o.value;              // 'Display (Scientific)' label
    opt.dataset.common = o.dataset.common;  // the store's common name, which /species/ resolves
    opt.dataset.cls = o.dataset.cls;
    sel.appendChild(opt);
  });
  sel.addEventListener('change', () => {
    const o = sel.selectedOptions[0];
    if (!o || !o.value) return;
    const common = o.textContent.replace(/\s*\([^)]*\)\s*$/, '');
    const q = new URLSearchParams(sel.dataset.q || '');
    q.set('cls', o.dataset.cls);
    openRefPopup(sel.dataset.profile, common,
                 '/species/' + encodeURIComponent(o.dataset.common || common) + '?' + q,
                 o.value);
    sel.selectedIndex = 0;
  });
}

function wireCospecies() {
  let expanded = true;
  try {
    const v = localStorage.getItem('cospecies-default');
    if (v !== null) expanded = v === '1';
  } catch (e) { /* storage unavailable */ }
  const ctl = document.getElementById('cospecies-default');
  if (ctl) {
    ctl.checked = expanded;
    ctl.addEventListener('change', () => {
      try {
        localStorage.setItem('cospecies-default', ctl.checked ? '1' : '0');
      } catch (e) { /* storage unavailable */ }
      document.querySelectorAll('.cospecies').forEach(cs => delete cs.dataset.userToggled);
      applyCospeciesDefault(ctl.checked);
    });
  }
  applyCospeciesDefault(expanded);
  document.querySelectorAll('.cospecies-toggle').forEach(btn => {
    btn.addEventListener('click', () => {
      const cs = btn.closest('.cospecies');
      const nowCollapsed = cs.classList.toggle('collapsed');
      cs.dataset.userToggled = '1';
      btn.setAttribute('aria-expanded', nowCollapsed ? 'false' : 'true');
    });
  });
}


/* --- Report a reference clip -------------------------------------------------
   The report link on a reference panel opens a form for the clip the switcher shows. The
   chosen reasons and comment go to /api/reference/report, which stores an asset report on
   the species and clip. The owner marks it handled on the deployments page. */
function closeRefReport() {
  const o = document.getElementById('reprep-overlay');
  if (o) o.remove();
  document.removeEventListener('keydown', refReportKey);
}
function refReportKey(e) { if (e.key === 'Escape') closeRefReport(); }

function openRefReport(panel) {
  const host = panel.querySelector('.ref-spec-host');
  if (!host || !host.dataset.refSrc) return;
  const src = new URL(host.dataset.refSrc, location.origin);
  const profile = src.searchParams.get('profile');
  const common = src.searchParams.get('common_name');
  const sci = src.searchParams.get('scientific_name');
  const onBtn = panel.querySelector('.ref-clip-btn.on');
  const clipIndex = onBtn ? parseInt(onBtn.dataset.clipIndex, 10) : 0;
  const total = panel.querySelectorAll('.ref-clip-btn').length || 1;
  const reasons = window.REF_REPORT_REASONS || {};
  closeRefReport();
  const overlay = el('div', 'reprep-overlay');
  overlay.id = 'reprep-overlay';
  overlay.addEventListener('click', (e) => { if (e.target === overlay) closeRefReport(); });
  const pop = el('div', 'reprep');
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-modal', 'true');
  pop.setAttribute('aria-label', 'Report a reference clip');
  const head = el('div', 'reprep-head');
  head.appendChild(el('b', '', 'Report reference clip ' + (clipIndex + 1) + ' of ' + total
    + ' — ' + (common || sci || '')));
  const close = el('button', 'refpop-close', '×');
  close.type = 'button'; close.title = 'Close (Esc)';
  close.setAttribute('aria-label', 'Close');
  close.addEventListener('click', closeRefReport);
  head.appendChild(close);
  pop.appendChild(head);
  pop.appendChild(el('p', 'muted small',
    'What is wrong with it? Pick any that apply, add a comment if it helps. '
    + 'This reports the clip to the site owner; it is not a verdict.'));
  const chips = el('div', 'reprep-chips');
  Object.entries(reasons).forEach(([key, label]) => {
    const b = el('button', 'reprep-chip', label);
    b.type = 'button'; b.dataset.reason = key;
    b.setAttribute('aria-pressed', 'false');
    b.addEventListener('click', () =>
      b.setAttribute('aria-pressed', b.classList.toggle('on') ? 'true' : 'false'));
    chips.appendChild(b);
  });
  pop.appendChild(chips);
  const ta = el('textarea', 'reprep-comment');
  ta.placeholder = 'comment (optional)…';
  ta.rows = 3;
  pop.appendChild(ta);
  const row = el('div', 'reprep-actions');
  const send = el('button', 'reprep-send', 'send report');
  send.type = 'button';
  const status = el('span', 'reprep-status');
  row.appendChild(send); row.appendChild(status);
  pop.appendChild(row);
  overlay.appendChild(pop);
  document.body.appendChild(overlay);
  document.addEventListener('keydown', refReportKey);
  send.addEventListener('click', async () => {
    const picked = [...chips.querySelectorAll('.reprep-chip.on')].map(b => b.dataset.reason);
    if (!picked.length && !ta.value.trim()) {
      status.textContent = 'pick a reason or write a comment';
      return;
    }
    send.disabled = true;
    try {
      const body = { profile, common_name: common, clip_index: clipIndex,
                     reasons: picked, comment: ta.value };
      if (sci) body.scientific_name = sci;
      const r = await fetch('/api/reference/report', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) });
      if (!r.ok) throw new Error((await r.json()).detail || r.status);
      const link = panel.querySelector('.ref-report');
      if (link) { link.textContent = 'reported ✓'; link.classList.add('done'); }
      closeRefReport();
    } catch (e) {
      status.textContent = 'not sent: ' + e.message;
      send.disabled = false;
    }
  });
}

document.addEventListener('click', (e) => {
  const a = e.target.closest('.ref-report');
  if (!a) return;
  e.preventDefault();
  const panel = a.closest('.ref-spec-panel');
  if (panel) openRefReport(panel);
});

// Marks a report handled on the deployments page, once the owner has replaced or pinned the clip.
document.addEventListener('click', async (e) => {
  const b = e.target.closest('.refrep-handle');
  if (!b) return;
  const tr = b.closest('tr[data-report-id]');
  if (!tr) return;
  b.disabled = true;
  try {
    const r = await fetch('/api/reference/report/' + tr.dataset.reportId + '/handle',
                          { method: 'POST' });
    if (!r.ok) throw new Error(r.status);
    tr.remove();
  } catch (err) {
    b.disabled = false;
    b.textContent = 'failed (' + err.message + ')';
  }
});
