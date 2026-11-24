// Receives QRD1-protocol lines from a keyboard-emulating barcode scanner,
// reassembles multi-chunk batches, and decompresses them fully client-side.
//
// Protocol (see qrgen/core.py on the generator side):
//   QRD1|<session:6hex>|<flag:D|P>|<kind:T|F>|<index>|<total>|<name>|<base64-chunk>
// flag 'D' = raw DEFLATE (wbits=-15) then base64; 'P' = plain base64.
// kind 'T' = text (decode reassembled bytes as UTF-8); 'F' = file (offer as
// a binary download); name = base64 of the original filename, UTF-8, empty
// for text. Raw DEFLATE decodes natively via DecompressionStream
// ('deflate-raw') -- no server round trip and no external libraries needed.

const LINE_RE = /^QRD1\|([0-9a-fA-F]{6})\|([A-Z])\|([A-Z])\|(\d+)\|(\d+)\|([^|]*)\|([\s\S]*)$/;

const els = {
  input: document.getElementById("scan-input"),
  flash: document.getElementById("scan-flash"),
  progressEmpty: document.getElementById("progress-empty"),
  progressContent: document.getElementById("progress-content"),
  progressSession: document.getElementById("progress-session"),
  progressCount: document.getElementById("progress-count"),
  progressFill: document.getElementById("progress-fill"),
  progressChips: document.getElementById("progress-chips"),
  btnCancelBatch: document.getElementById("btn-cancel-batch"),
  historyList: document.getElementById("history-list"),
  resultFileInfo: document.getElementById("result-file-info"),
  resultFileName: document.getElementById("result-file-name"),
  resultFileSize: document.getElementById("result-file-size"),
  resultText: document.getElementById("result-text"),
  btnCopy: document.getElementById("btn-copy"),
  btnDownload: document.getElementById("btn-download"),
  btnClear: document.getElementById("btn-clear"),
  supportWarning: document.getElementById("support-warning"),
};

/** @type {Map<string, {flag: string, kind: string, total: number, nameB64: string, chunks: Map<number, string>}>} */
const sessions = new Map();
/**
 * @type {Array<{session: string, total: number, flag: string, kind: string,
 *   filename?: string, text?: string, bytes?: Uint8Array, size: number, time: Date}>}
 */
const history = [];
let activeSession = null;

function base64ToBytes(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

async function inflateRaw(bytes) {
  const ds = new DecompressionStream("deflate-raw");
  const stream = new Blob([bytes]).stream().pipeThrough(ds);
  const buf = await new Response(stream).arrayBuffer();
  return new Uint8Array(buf);
}

async function decodePayloadBytes(base64, flag) {
  const bytes = base64ToBytes(base64);
  return flag === "D" ? await inflateRaw(bytes) : bytes;
}

function decodeFilename(nameB64) {
  if (!nameB64) return "文件";
  return new TextDecoder("utf-8").decode(base64ToBytes(nameB64));
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function flash(kind) {
  els.flash.classList.remove("ok", "err");
  // force reflow so repeated same-kind flashes retrigger the transition
  void els.flash.offsetWidth;
  els.flash.classList.add(kind);
  setTimeout(() => els.flash.classList.remove(kind), 220);
}

function renderProgress() {
  if (!activeSession || !sessions.has(activeSession)) {
    els.progressEmpty.classList.remove("hidden");
    els.progressContent.classList.add("hidden");
    els.btnCancelBatch.classList.add("hidden");
    return;
  }
  const s = sessions.get(activeSession);
  els.progressEmpty.classList.add("hidden");
  els.progressContent.classList.remove("hidden");
  els.btnCancelBatch.classList.remove("hidden");

  const have = s.chunks.size;
  els.progressSession.textContent = activeSession;
  els.progressCount.textContent = `${have} / ${s.total} 张`;
  els.progressFill.style.width = `${(have / s.total) * 100}%`;

  els.progressChips.innerHTML = "";
  for (let i = 1; i <= s.total; i++) {
    const chip = document.createElement("span");
    chip.className = "chip" + (s.chunks.has(i) ? " received" : "");
    chip.textContent = i;
    els.progressChips.appendChild(chip);
  }
}

function cancelActiveBatch() {
  if (!activeSession) return;
  sessions.delete(activeSession);
  activeSession = null;
  renderProgress();
  els.input.focus();
}

function renderHistory() {
  if (history.length === 0) {
    els.historyList.innerHTML = '<li class="empty-state">还没有完成的批次</li>';
    return;
  }
  els.historyList.innerHTML = "";
  history.slice().reverse().forEach((entry) => {
    const li = document.createElement("li");
    li.className = "entry" + (entry === selectedEntry ? " active" : "");
    const left = document.createElement("span");
    left.className = "mono";
    const fileTag = entry.kind === "F" ? `，文件: ${entry.filename}` : "";
    left.textContent = `${entry.session}  (${entry.total} 张${entry.flag === "D" ? "，已压缩" : ""}${fileTag})`;
    const right = document.createElement("span");
    right.className = "entry-time";
    right.textContent = entry.time.toLocaleTimeString();
    li.appendChild(left);
    li.appendChild(right);
    li.addEventListener("click", () => selectHistoryEntry(entry));
    els.historyList.appendChild(li);
  });
}

let selectedEntry = null;

function selectHistoryEntry(entry) {
  selectedEntry = entry;
  showResult(entry);
  renderHistory();
}

function showResult(entry) {
  if (!entry) {
    els.resultFileInfo.classList.add("hidden");
    els.resultText.classList.remove("hidden");
    els.resultText.value = "";
    els.btnCopy.disabled = true;
    els.btnDownload.disabled = true;
    els.btnDownload.textContent = "下载 .txt";
    return;
  }

  if (entry.kind === "F") {
    els.resultText.classList.add("hidden");
    els.resultFileInfo.classList.remove("hidden");
    els.resultFileName.textContent = entry.filename;
    els.resultFileSize.textContent = `(${formatSize(entry.size)})`;
    els.btnCopy.disabled = true;
    els.btnDownload.disabled = false;
    els.btnDownload.textContent = "下载文件";
  } else {
    els.resultFileInfo.classList.add("hidden");
    els.resultText.classList.remove("hidden");
    els.resultText.value = entry.text;
    els.btnCopy.disabled = false;
    els.btnDownload.disabled = false;
    els.btnDownload.textContent = "下载 .txt";
  }
}

async function tryComplete(sessionId) {
  const s = sessions.get(sessionId);
  if (!s || s.chunks.size !== s.total) return;

  let combined = "";
  for (let i = 1; i <= s.total; i++) combined += s.chunks.get(i);

  try {
    const finalBytes = await decodePayloadBytes(combined, s.flag);
    let entry;
    if (s.kind === "F") {
      entry = {
        session: sessionId, total: s.total, flag: s.flag, kind: "F",
        filename: decodeFilename(s.nameB64), bytes: finalBytes, size: finalBytes.length,
        time: new Date(),
      };
    } else {
      const text = new TextDecoder("utf-8", { fatal: true }).decode(finalBytes);
      entry = {
        session: sessionId, total: s.total, flag: s.flag, kind: "T",
        text, size: finalBytes.length, time: new Date(),
      };
    }
    history.push(entry);
    selectedEntry = entry;
    renderHistory();
    showResult(entry);
    flash("ok");
  } catch (err) {
    alert(`批次 ${sessionId} 解压失败：${err.message}`);
    flash("err");
  } finally {
    sessions.delete(sessionId);
    if (activeSession === sessionId) activeSession = null;
    renderProgress();
  }
}

function processLine(raw) {
  const line = raw.trim();
  if (!line) return;

  const m = LINE_RE.exec(line);
  if (!m) {
    flash("err");
    return;
  }

  const [, sessionId, flag, kind, idxStr, totalStr, nameB64, payload] = m;
  const idx = parseInt(idxStr, 10);
  const total = parseInt(totalStr, 10);

  if (!sessions.has(sessionId)) {
    sessions.set(sessionId, { flag, kind, total, nameB64, chunks: new Map() });
  }
  const s = sessions.get(sessionId);
  s.chunks.set(idx, payload);
  activeSession = sessionId;
  renderProgress();
  flash("ok");
  tryComplete(sessionId);
}

// Scanners that send a trailing Enter submit immediately via this handler.
els.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    if (idleSubmitTimer) {
      clearTimeout(idleSubmitTimer);
      idleSubmitTimer = null;
    }
    const line = els.input.value;
    els.input.value = "";
    processLine(line);
  }
});

// Scanners with no configured suffix key never send Enter -- fall back to
// idle-detection: a scanner types a whole line within a few ms, far faster
// than a human, so a short pause with no new characters means the scan (or
// a manual paste) is done and the buffered line should be submitted.
const SCAN_IDLE_MS = 120;
let idleSubmitTimer = null;

els.input.addEventListener("input", () => {
  if (idleSubmitTimer) clearTimeout(idleSubmitTimer);
  idleSubmitTimer = setTimeout(() => {
    idleSubmitTimer = null;
    const line = els.input.value;
    if (!line) return;
    els.input.value = "";
    processLine(line);
  }, SCAN_IDLE_MS);
});

els.btnCopy.addEventListener("click", async () => {
  if (!selectedEntry || selectedEntry.kind !== "T") return;
  await navigator.clipboard.writeText(selectedEntry.text);
});

els.btnDownload.addEventListener("click", () => {
  if (!selectedEntry) return;
  let blob, filename;
  if (selectedEntry.kind === "F") {
    blob = new Blob([selectedEntry.bytes]);
    filename = selectedEntry.filename;
  } else {
    blob = new Blob([selectedEntry.text], { type: "text/plain;charset=utf-8" });
    filename = "解压结果.txt";
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
});

els.btnCancelBatch.addEventListener("click", cancelActiveBatch);

els.btnClear.addEventListener("click", () => {
  if (idleSubmitTimer) {
    clearTimeout(idleSubmitTimer);
    idleSubmitTimer = null;
  }
  sessions.clear();
  history.length = 0;
  activeSession = null;
  selectedEntry = null;
  renderProgress();
  renderHistory();
  showResult(null);
  els.input.value = "";
  els.input.focus();
});

// Keep the scan-capture input focused so the scanner's keystrokes always
// land in the right place, even if the user clicks elsewhere on the page.
document.addEventListener("click", (e) => {
  if (e.target.closest("button") || e.target.closest("li.entry") || e.target === els.resultText) return;
  els.input.focus();
});
window.addEventListener("focus", () => els.input.focus());
els.input.focus();

if (typeof DecompressionStream === "undefined") {
  els.supportWarning.classList.remove("hidden");
}
