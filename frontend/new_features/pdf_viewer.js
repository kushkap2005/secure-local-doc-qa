/* Feature 3: built-in PDF viewer.
 *
 * Two ways to open it:
 *   - click a document's name in the Documents list  -> opens at page 1
 *   - open a source chip under an answer, then click "Open PDF" -> opens at the
 *     cited page with the cited passage highlighted
 *
 * It downloads the PDF from the server (GET /documents/{hash}/pdf, which only
 * answers if your role may see that document) and draws it with pdf.js, which
 * is bundled in frontend/vendor/pdfjs/ so nothing is loaded from the internet.
 * If those two files are missing it falls back to the browser's own PDF
 * viewer (page jump works, highlighting does not).
 *
 * Text view: Word, Excel, PowerPoint, HTML, CSV, TXT and MD files are not kept
 * as originals (only as the encrypted text used for search), and neither are
 * PDFs uploaded before the viewer existed. For those, the same window shows
 * the stored text of the page instead (GET /documents/{hash}/pages/{page}/text,
 * which checks the role the same way), with the cited passage highlighted.
 *
 * It does not change app.js: it watches the chat and the document list and
 * adds its buttons, the same way badges.js and source_cards.js do.
 * To remove: delete the <script> line in index.html.
 */
(function () {
  "use strict";

  const PDFJS_SRC = "vendor/pdfjs/pdf.min.js";
  const WORKER_SRC = "vendor/pdfjs/pdf.worker.min.js";
  const MIN_SCALE = 0.6;
  const MAX_SCALE = 3;

  const css = `
    .pv-overlay { position:fixed; inset:0; z-index:70; background:rgba(0,0,0,.65); display:flex;
                  align-items:center; justify-content:center; padding:2vh 2vw; }
    .pv-overlay[hidden] { display:none; }
    .pv { width:min(1000px,100%); height:100%; display:flex; flex-direction:column; border-radius:14px; overflow:hidden;
          background:var(--bg-panel, #11151f); color:inherit; border:1px solid var(--border, rgba(128,128,128,.3)); }
    .pv-bar { display:flex; flex-wrap:wrap; align-items:center; gap:8px; padding:10px 14px;
              border-bottom:1px solid var(--border, rgba(128,128,128,.3)); }
    .pv-title { font-weight:600; font-size:14px; flex:1 1 200px; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
    .pv-bar button { font:inherit; font-size:13px; padding:4px 10px; border-radius:8px; cursor:pointer; color:inherit;
                     background:transparent; border:1px solid var(--border, rgba(128,128,128,.4)); }
    .pv-bar button:disabled { opacity:.4; cursor:default; }
    .pv-pageinfo { font-size:13px; min-width:92px; text-align:center; font-variant-numeric:tabular-nums; }
    .pv-note { padding:6px 14px; font-size:12px; opacity:.85; border-bottom:1px solid var(--border, rgba(128,128,128,.25)); }
    .pv-stage { flex:1; overflow:auto; padding:16px; background:rgba(128,128,128,.12); position:relative; }
    .pv-page { position:relative; margin:0 auto; background:#fff; box-shadow:0 2px 14px rgba(0,0,0,.35); }
    .pv-page canvas { display:block; }
    .pv-text { position:absolute; inset:0; overflow:hidden; line-height:1; }
    .pv-text span { position:absolute; white-space:pre; color:transparent; transform-origin:0 0; cursor:text; }
    .pv-text .pv-hit { background:rgba(255,200,0,.42); border-radius:2px; }
    .pv-text .pv-soft { background:rgba(255,200,0,.12); border-radius:2px; }
    .pv-msg { padding:40px 16px; text-align:center; font-size:14px; }
    .pv-frame { width:100%; height:100%; border:0; background:#fff; }
    .doc-item-name.pv-link { cursor:pointer; }
    .doc-item-name.pv-link:hover { text-decoration:underline; }
    .pv-open { font:inherit; font-size:12px; padding:2px 10px; border-radius:8px; cursor:pointer; color:inherit;
               background:transparent; border:1px solid var(--accent, #6366f1); }
    .pv-textpage { max-width:780px; margin:0 auto; padding:28px 32px; border-radius:10px; white-space:pre-wrap;
                   overflow-wrap:anywhere; line-height:1.65; font-size:calc(14px * var(--pv-text-scale, 1));
                   background:var(--bg-panel, #11151f); border:1px solid var(--border, rgba(128,128,128,.3)); }
    .pv-textpage mark { color:inherit; background:rgba(255,200,0,.42); border-radius:3px;
                        box-shadow:0 0 0 2px rgba(255,200,0,.42); }
    .pv-textpage .pv-soft { background:rgba(255,200,0,.10); border-radius:3px; }
  `;
  const style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);

  // ---------- helpers: finding the cited passage on a page -------------------
  const WORD_RE = /[a-z0-9\u00c0-\u024f]+|[^\s]/g; // a word, or one symbol on its own
  function words(s) {
    return String(s).toLowerCase().match(WORD_RE) || [];
  }
  function isWord(t) {
    return /[a-z0-9\u00c0-\u024f]/.test(t);
  }

  function indexOfSeq(hay, needle, from) {
    outer: for (let s = from; s + needle.length <= hay.length; s++) {
      for (let k = 0; k < needle.length; k++) if (hay[s + k].w !== needle[k]) continue outer;
      return s;
    }
    return -1;
  }

  /** itemStrings = the page's text pieces in order; passage = the cited chunk.
   *  Returns { from, to } (indexes into itemStrings) or null if it can't be located. */
  function findRange(itemStrings, passage) {
    const hay = [];
    itemStrings.forEach((str, i) => words(str).forEach((w) => hay.push({ w, i })));
    const pw = words(passage);
    if (!hay.length || pw.length < 3) return null;

    // chunks are cut by length, so the first/last word may be a fragment:
    // try anchors that skip a few words at either end.
    let startWord = -1;
    for (const K of [6, 5, 4, 3]) {
      for (let a = 0; a <= 8 && a + K <= pw.length && startWord < 0; a++) {
        const s = indexOfSeq(hay, pw.slice(a, a + K), 0);
        if (s >= 0) startWord = Math.max(0, s - a);
      }
      if (startWord >= 0) break;
    }
    if (startWord < 0) return null;

    let endWord = -1;
    for (const K of [6, 5, 4, 3]) {
      for (let b = 0; b <= 8 && pw.length - b - K >= 0 && endWord < 0; b++) {
        const needle = pw.slice(pw.length - b - K, pw.length - b);
        const e = indexOfSeq(hay, needle, startWord);
        if (e >= 0) endWord = Math.min(hay.length - 1, e + K - 1 + b);
      }
      if (endWord >= 0) break;
    }
    if (endWord < startWord) endWord = Math.min(hay.length - 1, startWord + pw.length - 1);
    return { from: hay[startWord].i, to: hay[endWord].i };
  }

  /** Order-independent fallback. PDF text pieces can come back in a different
   *  order than the saved chunk (columns, text boxes on slides), so a single
   *  unbroken match fails. This marks every piece whose words appear in the
   *  passage, then fills single-word gaps between two marked pieces.
   *  Returns the sorted list of piece indexes to highlight (empty = none). */
  function scatterHits(itemStrings, passage) {
    const pw = words(passage);
    if (pw.filter(isWord).length < 3) return [];
    const text = " " + pw.join(" ") + " ";
    const wl = itemStrings.map(words);
    const real = wl.map((iw) => iw.filter(isWord).length);
    const mark = new Array(itemStrings.length).fill(false);
    wl.forEach((iw, i) => {
      if (real[i] < 2) return;
      const n = Math.min(4, iw.length);
      for (let a = 0; a + n <= iw.length; a++) {
        const piece = iw.slice(a, a + n);
        if (piece.filter(isWord).length >= 2 && text.indexOf(" " + piece.join(" ") + " ") >= 0) {
          mark[i] = true;
          break;
        }
      }
    });
    // short pieces (bullets, symbols, one word) sitting between two hits belong to the passage
    const filled = mark.slice();
    for (let i = 1; i < mark.length - 1; i++) {
      if (mark[i] || real[i] > 1) continue;
      let l = i - 1;
      let r = i + 1;
      while (l > 0 && !mark[l] && real[l] <= 1) l--;
      while (r < mark.length - 1 && !mark[r] && real[r] <= 1) r++;
      if (mark[l] && mark[r]) filled[i] = true;
    }
    const out = [];
    filled.forEach((m, i) => m && out.push(i));
    return out;
  }

  // ---------- which part of the passage did the answer use? ------------------
  // The cited chunk is a block of a few hundred characters. To point at the
  // exact sentences, compare them with the answer's own words: sentences that
  // share several of them get the strong highlight, the rest of the chunk a
  // faint one. Without an answer (or with no clear match) the whole chunk is
  // highlighted, as before.
  const STOP = new Set(("the a an and or but of to in on at by for with from as is are was were be been being it its this " +
    "that these those there here what which who whom whose when where why how not no yes do does did has have had " +
    "can could will would should may might must shall about into over under than then so such also only just very " +
    "more most some any each all both other their they them his her he she we you your our us i me my mine source " +
    "page document documents provided find found answer").split(" "));
  function keyWords(answer) {
    const clean = String(answer || "").replace(/\[source[^\]]*\]/gi, " ");
    return new Set(words(clean).filter((w) => isWord(w) && w.length >= 3 && !STOP.has(w)));
  }
  function overlapCount(text, keys) {
    const seen = new Set();
    words(text).forEach((w) => { if (keys.has(w)) seen.add(w); });
    return seen.size;
  }
  /** Sentences in text[start, end) that the answer used: [{start, end}] (may be empty). */
  function usedSentences(text, start, end, keys) {
    if (!keys || !keys.size) return [];
    const need = keys.size <= 2 ? 1 : 2;
    const out = [];
    const re = /[^.!?\n]+(?:[.!?]+|\n|$)/g;
    const part = text.slice(start, end);
    let m;
    while ((m = re.exec(part))) {
      if (!m[0].trim()) { if (m[0] === "") re.lastIndex++; continue; }
      const score = overlapCount(m[0], keys);
      const lead = m[0].length - m[0].trimStart().length; // don't highlight the space before a sentence
      if (score >= need) out.push({ start: start + m.index + lead, end: start + m.index + m[0].length, score });
    }
    if (!out.length) return [];
    const best = Math.max(...out.map((x) => x.score));
    return out.filter((x) => x.score >= Math.max(need, Math.ceil(best * 0.5)));
  }

  // ---------- loading pdf.js and the PDF -------------------------------------
  let pdfjsPromise = null;
  function loadPdfJs() {
    if (window.pdfjsLib) {
      window.pdfjsLib.GlobalWorkerOptions.workerSrc = WORKER_SRC;
      return Promise.resolve(window.pdfjsLib);
    }
    if (!pdfjsPromise) {
      pdfjsPromise = new Promise((resolve) => {
        const s = document.createElement("script");
        s.src = PDFJS_SRC;
        s.onload = () => {
          if (window.pdfjsLib) window.pdfjsLib.GlobalWorkerOptions.workerSrc = WORKER_SRC;
          resolve(window.pdfjsLib || null);
        };
        s.onerror = () => resolve(null);
        document.head.appendChild(s);
      });
    }
    return pdfjsPromise;
  }

  async function fetchPdfBytes(hash) {
    const token = typeof authToken !== "undefined" ? authToken : null;
    let res;
    try {
      res = await fetch(`${API_BASE}/documents/${encodeURIComponent(hash)}/pdf`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
    } catch (e) {
      return { error: "Can't reach the backend." };
    }
    if (res.status === 401) {
      if (token && typeof unauthorizedHandler === "function") unauthorizedHandler("Please sign in again.");
      return { error: "Please sign in again." };
    }
    if (res.status === 404) return { missing: true }; // no stored original: use the text view
    if (!res.ok) return { error: `Couldn't load the PDF (error ${res.status}).` };
    return { buffer: await res.arrayBuffer() };
  }

  // ---------- the viewer window ----------------------------------------------
  let ui = null;
  let state_ = { hash: null, doc: null, bytes: null, page: 1, scale: 1.3, target: null, token: 0, native: null,
                 mode: "pdf", textScale: 1, textNote: "" };
  const TEXT_MIN = 0.8;
  const TEXT_MAX = 1.6;
  const isPdfName = (name) => /\.pdf$/i.test(name || "");

  function build() {
    if (ui) return ui;
    const overlay = document.createElement("div");
    overlay.className = "pv-overlay";
    overlay.hidden = true;
    overlay.innerHTML = `
      <div class="pv" role="dialog" aria-modal="true" aria-label="Document viewer">
        <div class="pv-bar">
          <div class="pv-title"></div>
          <button type="button" data-a="prev" aria-label="Previous page">&lsaquo; Prev</button>
          <span class="pv-pageinfo"></span>
          <button type="button" data-a="next" aria-label="Next page">Next &rsaquo;</button>
          <button type="button" data-a="zoomout" aria-label="Zoom out">&minus;</button>
          <button type="button" data-a="zoomin" aria-label="Zoom in">+</button>
          <button type="button" data-a="mode" hidden title="Switch between the PDF page and the text stored for it">Show text</button>
          <button type="button" data-a="close">Close</button>
        </div>
        <div class="pv-note" hidden></div>
        <div class="pv-stage"></div>
      </div>`;
    document.body.appendChild(overlay);
    ui = {
      overlay,
      title: overlay.querySelector(".pv-title"),
      info: overlay.querySelector(".pv-pageinfo"),
      note: overlay.querySelector(".pv-note"),
      stage: overlay.querySelector(".pv-stage"),
      btn: (a) => overlay.querySelector(`[data-a="${a}"]`),
    };
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) close();
    });
    ui.btn("close").addEventListener("click", close);
    ui.btn("prev").addEventListener("click", () => goTo(state_.page - 1));
    ui.btn("next").addEventListener("click", () => goTo(state_.page + 1));
    ui.btn("zoomin").addEventListener("click", () => zoom(1.2));
    ui.btn("zoomout").addEventListener("click", () => zoom(1 / 1.2));
    ui.btn("mode").addEventListener("click", toggleMode);
    document.addEventListener("keydown", (e) => {
      if (ui.overlay.hidden) return;
      if (e.key === "Escape") close();
      else if (e.key === "ArrowRight") goTo(state_.page + 1);
      else if (e.key === "ArrowLeft") goTo(state_.page - 1);
    });
    return ui;
  }

  function close() {
    if (!ui) return;
    ui.overlay.hidden = true;
    state_.token++;
    ui.stage.textContent = "";
    if (state_.native) {
      URL.revokeObjectURL(state_.native);
      state_.native = null;
    }
    state_.doc = null;
    state_.bytes = null;
    state_.hash = null;
  }

  function message(text) {
    ui.stage.textContent = "";
    const m = document.createElement("div");
    m.className = "pv-msg";
    m.textContent = text;
    ui.stage.appendChild(m);
    ui.info.textContent = "";
    ["prev", "next", "zoomin", "zoomout"].forEach((a) => (ui.btn(a).disabled = true));
  }

  function setControls() {
    const n = state_.doc ? state_.doc.numPages : 0;
    ui.info.textContent = n ? `Page ${state_.page} of ${n}` : "";
    ui.btn("prev").disabled = !n || state_.page <= 1;
    ui.btn("next").disabled = !n || state_.page >= n;
    ui.btn("zoomin").disabled = !n || state_.scale >= MAX_SCALE;
    ui.btn("zoomout").disabled = !n || state_.scale <= MIN_SCALE;
  }

  /** PDFs only: switch between the page itself and the text stored for it.
   *  The stored text is what search and the answer used, so for a picture
   *  (a diagram described by the vision model) it is the only place where
   *  the cited passage can be highlighted. */
  function toggleMode() {
    if (!state_.doc) return;
    if (state_.mode === "pdf") {
      state_.mode = "text";
      state_.textNote = "This is the text stored for this page, which is what search and the answer used (for a picture, the description of it).";
      ui.btn("mode").textContent = "Show page";
      renderTextPage();
    } else {
      state_.mode = "pdf";
      ui.btn("mode").textContent = "Show text";
      if (state_.page > state_.doc.numPages) state_.page = state_.doc.numPages;
      renderPage();
    }
  }

  function goTo(n) {
    if (state_.mode === "text") {
      if (n < 1 || n === state_.page) return;
      if (n > state_.page && ui.btn("next").disabled) return; // no stored text after this page
      state_.page = n;
      renderTextPage();
      return;
    }
    if (!state_.doc || n < 1 || n > state_.doc.numPages) return;
    state_.page = n;
    renderPage();
  }

  function zoom(f) {
    if (state_.mode === "text") {
      state_.textScale = Math.max(TEXT_MIN, Math.min(TEXT_MAX, state_.textScale * f));
      const box = ui.stage.querySelector(".pv-textpage");
      if (box) box.style.setProperty("--pv-text-scale", String(state_.textScale));
      ui.btn("zoomin").disabled = state_.textScale >= TEXT_MAX - 1e-9;
      ui.btn("zoomout").disabled = state_.textScale <= TEXT_MIN + 1e-9;
      return;
    }
    if (!state_.doc) return;
    state_.scale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, state_.scale * f));
    renderPage();
  }

  async function renderPage() {
    const myToken = ++state_.token;
    setControls();
    const page = await state_.doc.getPage(state_.page);
    if (myToken !== state_.token) return;

    const viewport = page.getViewport({ scale: state_.scale });
    const ratio = window.devicePixelRatio || 1;

    const holder = document.createElement("div");
    holder.className = "pv-page";
    holder.style.width = `${Math.floor(viewport.width)}px`;
    holder.style.height = `${Math.floor(viewport.height)}px`;
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width * ratio);
    canvas.height = Math.floor(viewport.height * ratio);
    canvas.style.width = holder.style.width;
    canvas.style.height = holder.style.height;
    const textLayer = document.createElement("div");
    textLayer.className = "pv-text";
    textLayer.style.setProperty("--scale-factor", String(viewport.scale));
    holder.append(canvas, textLayer);

    const ctx = canvas.getContext("2d");
    await page.render({
      canvasContext: ctx,
      viewport,
      transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null,
    }).promise;
    if (myToken !== state_.token) return;

    ui.stage.textContent = "";
    ui.stage.appendChild(holder);

    try {
      const textContent = await page.getTextContent();
      if (myToken !== state_.token) return;
      const divs = [];
      const strs = [];
      await window.pdfjsLib.renderTextLayer({
        textContentSource: textContent,
        container: textLayer,
        viewport,
        textDivs: divs,
        textContentItemsStr: strs,
      }).promise;
      if (myToken !== state_.token) return;

      const t = state_.target;
      if (t && t.passage && t.page === state_.page) {
        const range = findRange(strs, t.passage);
        const scattered = scatterHits(strs, t.passage);
        const wordsIn = (idx) => idx.reduce((n, i) => n + words(strs[i] || "").filter(isWord).length, 0);
        const rangeIdx = [];
        if (range) for (let i = range.from; i <= range.to && i < divs.length; i++) rangeIdx.push(i);
        // an unbroken match is best, but if it covers far less than the order-free
        // match (text order differs in this PDF), prefer the order-free one
        // The unbroken match fills EVERYTHING between its first and last anchor, so
        // when the passage's start and end sit far apart it lights up the whole
        // page. The piece-by-piece match marks only text that is really in the
        // passage, so it is preferred whenever it finds a decent part of it.
        const passageWords = words(t.passage).filter(isWord).length || 1;
        const useScatter = scattered.length >= 2 && (!range || wordsIn(scattered) / passageWords >= 0.4);
        const hits = useScatter ? scattered.filter((i) => i < divs.length) : rangeIdx;
        if (hits.length) {
          // join the cited lines back into sentences, then mark every line that
          // belongs to a sentence the answer used
          const keys = keyWords(t.answer);
          let joined = "";
          const at = hits.map((i) => {
            if (joined) joined += " ";
            const start = joined.length;
            joined += strs[i] || "";
            return { i, start, end: joined.length };
          });
          const used = usedSentences(joined, 0, joined.length, keys);
          const strong = at.filter((a) => used.some((u) => a.start < u.end && a.end > u.start)).map((a) => a.i);
          const sharp = strong.length > 0 && strong.length < hits.length;
          hits.forEach((i) => divs[i].classList.add(sharp && !strong.includes(i) ? "pv-soft" : "pv-hit"));
          const first = sharp ? strong[0] : hits[0];
          if (divs[first]) divs[first].scrollIntoView({ block: "center" });
          ui.note.hidden = false;
          ui.note.textContent = sharp
            ? "The lines the answer used are highlighted; the rest of the cited passage is lightly shaded."
            : "The passage the answer used is highlighted.";
        } else {
          ui.note.hidden = false;
          ui.note.textContent = "The passage can't be marked on this page (it is a picture, or its text is laid out differently). Click \u201cShow text\u201d to see the stored text with the passage highlighted.";
        }
      } else {
        ui.note.hidden = true;
      }
    } catch (e) {
      /* text layer is optional: the page is still readable */
    }
  }

  function showNative(bytes, page, note) {
    const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
    state_.native = url;
    ui.stage.textContent = "";
    ui.stage.style.padding = "0";
    const frame = document.createElement("iframe");
    frame.className = "pv-frame";
    frame.src = `${url}#page=${page}`;
    ui.stage.appendChild(frame);
    ui.info.textContent = "";
    ["prev", "next", "zoomin", "zoomout"].forEach((a) => (ui.btn(a).disabled = true));
    ui.note.hidden = false;
    ui.note.textContent = note || "Using the browser's own PDF viewer. Add the pdf.js files in frontend/vendor/pdfjs to get highlighting.";
  }

  // ---------- text view: documents without a stored original -----------------
  /** Chunks of a page can overlap (the end of one repeats at the start of the
   *  next). Join them into one text without the repeats, and remember where
   *  each chunk sits in it, so a cited chunk can be highlighted in place. */
  function mergeChunks(chunks) {
    let text = "";
    const spans = [];
    chunks.forEach((raw) => {
      const c = String(raw || "");
      if (!c) return;
      let k = 0;
      for (let n = Math.min(text.length, c.length, 600); n >= 20; n--) {
        if (text.endsWith(c.slice(0, n))) {
          k = n;
          break;
        }
      }
      if (k) {
        const start = text.length - k;
        text += c.slice(k);
        spans.push({ start, end: text.length, chunk: c });
      } else {
        if (text) text += "\n\n";
        const start = text.length;
        text += c;
        spans.push({ start, end: text.length, chunk: c });
      }
    });
    return { text, spans };
  }

  /** Is this stored chunk the cited passage? Same text, or most of its
   *  3-word runs appear in the passage (the card may trim or re-space it). */
  function chunkMatches(chunk, passage) {
    const cw = words(chunk).filter(isWord);
    const pw = words(passage).filter(isWord);
    if (!cw.length || !pw.length) return false;
    if (cw.join(" ") === pw.join(" ")) return true;
    if (cw.length < 3) return false;
    const hay = " " + pw.join(" ") + " ";
    let hit = 0;
    let total = 0;
    for (let i = 0; i + 3 <= cw.length; i++) {
      total++;
      if (hay.indexOf(" " + cw.slice(i, i + 3).join(" ") + " ") >= 0) hit++;
    }
    return hit / total >= 0.5;
  }

  async function renderTextPage() {
    const myToken = ++state_.token;
    const { hash, page } = state_;
    message("Loading\u2026");
    ui.info.textContent = `Page ${page}`;
    const found = await fetchPageText(hash, page, "");
    if (myToken !== state_.token || ui.overlay.hidden) return;
    if (!found) {
      message(
        page === 1
          ? "The text of this document isn't available. It may no longer be visible to your role, or it was removed."
          : `There is no stored text for page ${page}.`
      );
      ui.info.textContent = `Page ${page}`;
      ui.btn("prev").disabled = page <= 1;
      return;
    }

    const { text, spans } = mergeChunks(found.chunks);
    const t = state_.target;
    const passage = t && t.page === page ? t.passage : "";
    // character ranges to highlight, merged where they touch
    const ranges = [];
    if (passage) {
      spans.filter((sp) => chunkMatches(sp.chunk, passage)).forEach((sp) => {
        const last = ranges[ranges.length - 1];
        if (last && sp.start <= last.end) last.end = Math.max(last.end, sp.end);
        else ranges.push({ start: sp.start, end: sp.end });
      });
    }

    // inside each cited chunk, the sentences the answer used get the strong
    // highlight and the rest a faint one; with no clear match, the whole chunk
    const keys = keyWords(t && t.answer);
    const pieces = []; // {start, end, cls}
    let sharp = false;
    ranges.forEach((r) => {
      const used = usedSentences(text, r.start, r.end, keys);
      const covers = used.length && used[0].start <= r.start + 1 && used[used.length - 1].end >= r.end - 1 &&
        used.reduce((n, u) => n + (u.end - u.start), 0) >= (r.end - r.start) * 0.9;
      if (!used.length || covers) {
        pieces.push({ start: r.start, end: r.end, cls: "strong" });
        return;
      }
      sharp = true;
      let p = r.start;
      used.forEach((u) => {
        if (u.start > p) pieces.push({ start: p, end: u.start, cls: "soft" });
        pieces.push({ start: u.start, end: u.end, cls: "strong" });
        p = u.end;
      });
      if (p < r.end) pieces.push({ start: p, end: r.end, cls: "soft" });
    });

    const box = document.createElement("div");
    box.className = "pv-textpage";
    box.style.setProperty("--pv-text-scale", String(state_.textScale));
    // textContent only: document text is untrusted
    let pos = 0;
    let firstMark = null;
    pieces.forEach((pc) => {
      if (pc.start > pos) box.appendChild(document.createTextNode(text.slice(pos, pc.start)));
      const el = document.createElement(pc.cls === "strong" ? "mark" : "span");
      if (pc.cls === "soft") el.className = "pv-soft";
      el.textContent = text.slice(pc.start, pc.end);
      box.appendChild(el);
      if (!firstMark && pc.cls === "strong") firstMark = el;
      pos = pc.end;
    });
    if (pos < text.length) box.appendChild(document.createTextNode(text.slice(pos)));
    ui.stage.textContent = "";
    ui.stage.appendChild(box);

    ui.note.hidden = false;
    ui.note.textContent =
      state_.textNote +
      (passage
        ? firstMark
          ? sharp
            ? " The sentences the answer used are highlighted; the rest of the cited passage is lightly shaded."
            : " The passage the answer used is highlighted."
          : " Couldn't pinpoint the passage, so the whole page is shown."
        : "");
    if (firstMark) firstMark.scrollIntoView({ block: "center" });

    ui.btn("prev").disabled = page <= 1;
    ui.btn("zoomin").disabled = state_.textScale >= TEXT_MAX - 1e-9;
    ui.btn("zoomout").disabled = state_.textScale <= TEXT_MIN + 1e-9;
    ui.btn("next").disabled = true;
    // is there a next page? ask quietly, then enable the button
    const next = await fetchPageText(hash, page + 1, "");
    if (myToken !== state_.token || ui.overlay.hidden) return;
    ui.btn("next").disabled = !next;
  }

  function openTextView(note) {
    state_.mode = "text";
    state_.textNote = note;
    ui.stage.style.padding = "";
    return renderTextPage();
  }

  /** Open the viewer. hash: document id. page: 1-based. passage: text to highlight (optional). */
  async function openViewer({ hash, name, page = 1, passage = "", answer = "" }) {
    build();
    ui.stage.style.padding = "";
    ui.title.textContent = name || "Document";
    ui.note.hidden = true;
    ui.overlay.hidden = false;
    state_ = { hash, doc: null, bytes: null, page: Math.max(1, page), scale: 1.3, target: { page: Math.max(1, page), passage, answer }, token: state_.token + 1, native: null,
               mode: "pdf", textScale: state_.textScale || 1, textNote: "" };
    message("Loading\u2026");
    ui.btn("mode").hidden = true;
    ui.btn("mode").textContent = "Show text";

    if (name && !isPdfName(name)) {
      return openTextView("This file type isn't kept as an original, so this shows the text stored for the page.");
    }

    const [got, lib] = await Promise.all([fetchPdfBytes(hash), loadPdfJs()]);
    if (ui.overlay.hidden || state_.hash !== hash) return; // closed meanwhile
    if (got.missing) {
      return openTextView("The original of this PDF isn't stored (it was uploaded before the viewer existed), so this shows the text stored for the page.");
    }
    if (got.error) return message(got.error);

    if (!lib) return showNative(got.buffer, state_.page);

    // pdf.js takes ownership of the buffer it is given, so give it a copy and
    // keep the original for the browser's own viewer as a fallback.
    const head = new Uint8Array(got.buffer.slice(0, 5));
    const looksLikePdf = String.fromCharCode(...head) === "%PDF-";
    try {
      if (!looksLikePdf) throw new Error("the stored file does not start with %PDF (" + got.buffer.byteLength + " bytes)");
      state_.doc = await lib.getDocument({ data: got.buffer.slice(0), isEvalSupported: false }).promise;
    } catch (e) {
      console.error("PDF viewer: pdf.js could not open the file", e);
      if (looksLikePdf) return showNative(got.buffer, state_.page, "The built-in reader couldn't parse this file, so the browser's own PDF viewer is used (no highlighting)."); // the browser's viewer can usually still show it
      return message("The stored file is not a valid PDF (" + got.buffer.byteLength + " bytes). Clear all documents and upload it again.");
    }
    if (state_.page > state_.doc.numPages) state_.page = state_.doc.numPages;
    ui.btn("mode").hidden = false;
    // Start at "fit to window width" instead of a fixed zoom, so wide slide
    // pages aren't cut off. The zoom buttons still work from there.
    try {
      const first = await state_.doc.getPage(state_.page);
      const pageWidth = first.getViewport({ scale: 1 }).width;
      const room = ui.stage.clientWidth - 40;
      if (pageWidth > 0 && room > 0) state_.scale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, 1.6, room / pageWidth));
    } catch (e) {
      /* keep the default zoom */
    }
    await renderPage();
  }

  window.openPdfViewer = openViewer; // handy for testing from the console

  // ---------- hook 1: document names in the sidebar --------------------------
  function hashForName(name) {
    const docs = typeof state !== "undefined" && state.documents ? state.documents : [];
    const d = docs.find((x) => x.name === name);
    return d ? d.file_hash : null;
  }

  function decorateDocs() {
    document.querySelectorAll("#doc-list .doc-item-name").forEach((n) => {
      if (n.dataset.pvReady) return;
      n.dataset.pvReady = "1";
      n.classList.add("pv-link");
      n.title = isPdfName(n.textContent.trim()) ? "Open this PDF" : "Show this document's text";
      n.tabIndex = 0;
      n.setAttribute("role", "button");
      const go = () => {
        const name = n.textContent.trim();
        const hash = hashForName(name);
        if (hash) openViewer({ hash, name, page: 1 });
      };
      n.addEventListener("click", go);
      n.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          go();
        }
      });
    });
  }

  // ---------- closing an opened source card ------------------------------------
  // Both kinds of card are closed the same way a second click on their chip
  // would close them, so the card scripts keep their own state in step.
  function closePanel(panel) {
    if (!panel) return;
    const chip = panel.parentElement && panel.parentElement.querySelector('.source-chip[aria-expanded="true"]');
    if (chip) chip.click();
    else panel.hidden = true;
  }
  function closeAllPanels() {
    document.querySelectorAll("#chat .source-passage:not([hidden])").forEach(closePanel);
  }
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (ui && !ui.overlay.hidden) return; // the PDF window handles its own Esc
    closeAllPanels();
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest(".source-passage, .source-chip, .pv-overlay")) return;
    closeAllPanels();
  });

  // ---------- hook 2: "Open PDF" inside an opened source card ------------------
  function decorateSources() {
    document.querySelectorAll(".source-passage:not([hidden]) .source-passage-head").forEach((head) => {
      if (!head.querySelector(".pv-close")) {
        const x = document.createElement("button");
        x.type = "button";
        x.className = "pv-open pv-close";
        x.textContent = "\u2715";
        x.title = "Close";
        x.setAttribute("aria-label", "Close this passage");
        x.addEventListener("click", () => closePanel(head.parentElement));
        head.appendChild(x);
      }
      if (head.querySelector(".pv-open:not(.pv-close)")) return;
      const label = head.firstElementChild ? head.firstElementChild.textContent : "";
      const m = /^(.*) \u00b7 page (\d+)$/.exec(label.trim());
      if (!m) return;
      const name = m[1];
      const page = parseInt(m[2], 10);
      const hash = hashForName(name);
      if (!hash) return;
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pv-open";
      const ext = (/\.([a-z0-9]{1,5})$/i.exec(name) || [])[1];
      b.textContent = ext ? `Open ${ext.toUpperCase()}` : "Open file"; // e.g. Open PDF, Open DOCX, Open TXT
      b.title = isPdfName(name)
        ? "Open the PDF at this page with the passage highlighted"
        : "Show the stored text of this page with the passage highlighted";
      b.addEventListener("click", () => {
        // checked at click time: a saved answer's card first shows the whole page
        // (nothing to highlight) and may switch to the closest passage once found
        const pageOnly = head.parentElement.dataset.pageText === "1";
        const text = head.parentElement.querySelector(".source-passage-text");
        // the answer this card belongs to: used to find the exact sentences
        const row = head.closest(".msg-row");
        const bubble = row && row.querySelector(".msg-bubble");
        openViewer({
          hash, name, page,
          passage: text && !pageOnly ? text.textContent : "",
          answer: bubble ? bubble.textContent : "",
        });
      });
      head.insertBefore(b, head.lastElementChild);
    });
  }

  // ---------- hook 3: chips of saved (older) answers --------------------------
  // After a refresh, answers come back from chat history without any document
  // text (by design: history never stores it). Clicking such a chip fetches
  // the text of that page again from the server, under the viewer's CURRENT
  // role, and shows it in the same kind of card as a fresh answer, with the
  // same "Open PDF" button. If the document is no longer visible to the
  // role, the server refuses and the card says so.
  const CHIP_LABEL = /(.+?)\s\u00b7\sp(\d+)/;

  async function fetchPageText(hash, page, question) {
    const token = typeof authToken !== "undefined" ? authToken : null;
    const q = question ? "?q=" + encodeURIComponent(question.slice(0, 4000)) : "";
    try {
      const res = await fetch(`${API_BASE}/documents/${encodeURIComponent(hash)}/pages/${page}/text${q}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (res.status === 401 && token && typeof unauthorizedHandler === "function") unauthorizedHandler("Please sign in again.");
      if (!res.ok) return null;
      const data = await res.json();
      if (!data.chunks || !data.chunks.length) return null;
      return { chunks: data.chunks, best: data.best && data.best.length ? data.best : null };
    } catch (e) {
      return null;
    }
  }

  function fillPagePanel(panel, name, page, found) {
    panel.textContent = "";
    // "1" = whole page shown, nothing specific to highlight. Cleared when the
    // passage that best matches the old question was found.
    const best = found && found.best;
    if (best) delete panel.dataset.pageText;
    else panel.dataset.pageText = "1";
    const head = document.createElement("div");
    head.className = "source-passage-head";
    const l = document.createElement("span");
    l.textContent = name + " \u00b7 page " + page;
    const r = document.createElement("span");
    r.textContent = best ? "closest passage to your question" : "text on this page";
    head.append(l, r);
    const body = document.createElement("div");
    body.className = "source-passage-text";
    // textContent only: document text is untrusted
    body.textContent = found
      ? (best || found.chunks).join("\n\n")
      : "The text of this page isn't available (the document may no longer be visible to your role, or it was removed). You can still try opening the PDF.";
    panel.append(head, body);
  }

  function decorateChips() {
    document.querySelectorAll("#chat .source-chip:not([data-has-passage])").forEach((chip) => {
      if (chip.dataset.pvChip) return;
      const copy = chip.cloneNode(true);
      copy.querySelectorAll(".chip-copy, .relevance-bar, .relevance").forEach((x) => x.remove());
      const m = CHIP_LABEL.exec(copy.textContent.replace(/\s+/g, " ").trim());
      if (!m) return;
      const name = m[1].trim();
      const page = parseInt(m[2], 10);
      const box = chip.closest(".sources");
      if (!box) return;
      chip.dataset.pvChip = "1";
      chip.dataset.pvIndex = String(Math.random()).slice(2); // identifies this chip
      chip.style.cursor = "pointer";
      chip.tabIndex = 0;
      chip.setAttribute("role", "button");
      chip.setAttribute("aria-expanded", "false");
      chip.title = "Show the text of page " + page;

      const toggle = async () => {
        // one card per answer, placed under its chips
        let panel = box.nextElementSibling;
        if (!panel || !panel.classList.contains("pv-pagepanel")) {
          panel = document.createElement("div");
          panel.className = "source-passage pv-pagepanel";
          panel.hidden = true;
          box.insertAdjacentElement("afterend", panel);
        }
        const wasOpenHere = !panel.hidden && panel.dataset.owner === chip.dataset.pvIndex;
        box.querySelectorAll(".source-chip[aria-expanded]").forEach((c) => c.setAttribute("aria-expanded", "false"));
        if (wasOpenHere) {
          panel.hidden = true;
          return;
        }
        panel.dataset.owner = chip.dataset.pvIndex;
        chip.setAttribute("aria-expanded", "true");
        fillPagePanel(panel, name, page, null);
        panel.querySelector(".source-passage-text").textContent = "Loading\u2026";
        panel.hidden = false;
        const hash = hashForName(name);
        // the question this saved answer replied to: the user bubble just above it
        const row = chip.closest(".msg-row");
        const prev = row && row.previousElementSibling;
        const qEl = prev && prev.classList.contains("msg-row-user") ? prev.querySelector(".msg-bubble") : null;
        const found = hash ? await fetchPageText(hash, page, qEl ? qEl.textContent.trim() : "") : null;
        if (panel.hidden || panel.dataset.owner !== chip.dataset.pvIndex) return; // closed or switched meanwhile
        fillPagePanel(panel, name, page, found);
      };

      chip.addEventListener("click", (e) => {
        if (e.target.closest(".chip-copy")) return; // the copy icon keeps its own job
        toggle();
      });
      chip.addEventListener("keydown", (e) => {
        if (e.target !== chip) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggle();
        }
      });
    });
  }

  function decorateChat() {
    decorateSources();
    decorateChips();
  }

  function start() {
    decorateDocs();
    const docList = document.getElementById("doc-list");
    if (docList) new MutationObserver(decorateDocs).observe(docList, { childList: true, subtree: true });
    const chat = document.getElementById("chat");
    if (chat) new MutationObserver(decorateChat).observe(chat, { childList: true, subtree: true });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();

  window.__pvFindRange = findRange; // for tests
  window.__pvScatter = scatterHits; // for tests
  window.__pvMerge = mergeChunks; // for tests
  window.__pvMatch = chunkMatches; // for tests
  window.__pvUsed = (text, keysFrom) => usedSentences(text, 0, text.length, keyWords(keysFrom)); // for tests
})();