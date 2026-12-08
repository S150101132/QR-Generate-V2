// Receives QRD2-protocol lines from a keyboard-emulating barcode scanner,
// verifies per-chunk CRC20 and whole-stream CRC32, reassembles multi-chunk
// batches in any order, and decompresses Brotli/DEFLATE fully client-side.
//
// QRD2 Protocol (see qrgen/core.py on the generator side):
//   Q2.<session:5B36>.<index>/<total>.<base45-chunk>.<crc20:4B36>
// - 100% QR Alphanumeric charset (`0-9A-Z $%*+-./:`); uppercase-normalized so
//   Caps Lock mismatches auto-recover.
// - Never strip leading/trailing spaces on raw chunks (Base45 includes `' '`),
//   only strip CR/LF.
// - Inner one-time stream header (only in chunk 1):
//     'Q'(1B) | flags(1B) | orig_crc32(4B BE) | name_len(1B) | name_utf8 | payload

const QRD2_RE = /^Q2\.([0-9A-Z]{5})\.(\d+)\/(\d+)\.([0-9A-Z $%*+\-./:]*)\.([0-9A-Z]{4})$/;
const BASE45_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:";
const BASE45_MAP = new Map(Array.from(BASE45_CHARSET).map((ch, idx) => [ch, idx]));
const BASE36_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";

const COMP_PLAIN = 0;
const COMP_DEFLATE_RAW = 1;
const COMP_BROTLI = 2;

const CHIP_COMPACT_THRESHOLD = 80;
const SCAN_IDLE_MS = 450;
const SCAN_INCOMPLETE_IDLE_MS = 1500;
const STORAGE_THEME_KEY = "qrgen_receiver_theme";
const STORAGE_AUTOCOPY_KEY = "qrgen_receiver_autocopy";

const CRC32_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    t[i] = c >>> 0;
  }
  return t;
})();

function crc32Bytes(u8) {
  let c = 0xffffffff;
  for (let i = 0; i < u8.length; i++) {
    c = CRC32_TABLE[(c ^ u8[i]) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

function crc20Base36(asciiStr) {
  const bytes = new TextEncoder().encode(asciiStr);
  let val = crc32Bytes(bytes) & 0xfffff;
  const out = new Array(4);
  for (let i = 3; i >= 0; i--) {
    out[i] = BASE36_CHARSET[val % 36];
    val = Math.floor(val / 36);
  }
  return out.join("");
}

function base45Decode(str) {
  if (str.length % 3 === 1) throw new Error("Base45 长度无效");
  const out = [];
  for (let i = 0; i + 2 < str.length; i += 3) {
    const c = BASE45_MAP.get(str[i]);
    const d = BASE45_MAP.get(str[i + 1]);
    const e = BASE45_MAP.get(str[i + 2]);
    if (c === undefined || d === undefined || e === undefined) {
      throw new Error("包含非 Base45 字符");
    }
    const val = c + 45 * d + 2025 * e;
    if (val > 0xffff) throw new Error("Base45 三元组溢出");
    out.push((val >> 8) & 0xff, val & 0xff);
  }
  if (str.length % 3 === 2) {
    const i = str.length - 2;
    const c = BASE45_MAP.get(str[i]);
    const d = BASE45_MAP.get(str[i + 1]);
    if (c === undefined || d === undefined) throw new Error("包含非 Base45 字符");
    const val = c + 45 * d;
    if (val > 0xff) throw new Error("Base45 尾字节溢出");
    out.push(val);
  }
  return new Uint8Array(out);
}

function stripCrLf(raw) {
  return raw.replace(/[\r\n]+/g, "");
}

function decodeQrd2Frame(rawLine, normalizeCase = true) {
  const raw = stripCrLf(rawLine);
  const s = normalizeCase ? raw.toUpperCase() : raw;
  const m = QRD2_RE.exec(s);
  if (!m) {
    return { ok: false, error: "帧格式不完整或非 QRD2" };
  }
  const [, session, idxStr, totStr, b45, crcStr] = m;
  const expected = crc20Base36(`Q2.${session}.${idxStr}/${totStr}.${b45}`);
  if (crcStr !== expected) {
    return {
      ok: false,
      error: `单张 CRC20 校验失败（收到 ${crcStr} ≠ 期望 ${expected}）`,
    };
  }
  const idx = parseInt(idxStr, 10);
  const total = parseInt(totStr, 10);
  if (idx < 1 || total < 1 || idx > total) {
    return { ok: false, error: `分片编号异常（${idx}/${total}）` };
  }
  try {
    const bytes = base45Decode(b45);
    return {
      ok: true,
      session,
      idx,
      total,
      bytes,
      capsRecovered: raw !== s,
    };
  } catch (err) {
    return { ok: false, error: err.message || "Base45 解码失败" };
  }
}

function getBrotliDecoder() {
  if (typeof BrotliDecode === "function") return BrotliDecode;
  if (typeof globalThis !== "undefined" && typeof globalThis.BrotliDecode === "function") {
    return globalThis.BrotliDecode;
  }
  if (typeof require === "function") {
    return require("./brotli.js").BrotliDecode;
  }
  throw new Error("未加载 Brotli 解码器");
}

async function inflateRaw(bytes) {
  const ds = new DecompressionStream("deflate-raw");
  const stream = new Blob([bytes]).stream().pipeThrough(ds);
  const buf = await new Response(stream).arrayBuffer();
  return new Uint8Array(buf);
}

async function reassembleQrd2Chunks(chunksMap, total) {
  let streamLen = 0;
  for (let i = 1; i <= total; i++) {
    const part = chunksMap.get(i);
    if (!part) throw new Error(`缺少第 ${i} 张分片`);
    streamLen += part.length;
  }
  const stream = new Uint8Array(streamLen);
  let offset = 0;
  for (let i = 1; i <= total; i++) {
    const part = chunksMap.get(i);
    stream.set(part, offset);
    offset += part.length;
  }
  if (stream.length < 7 || stream[0] !== 0x51) {
    throw new Error("QRD2 流头魔数无效");
  }
  const flagsByte = stream[1];
  const dv = new DataView(stream.buffer, stream.byteOffset, stream.byteLength);
  const origCrc32 = dv.getUint32(2, false);
  const nameLen = stream[6];
  if (stream.length < 7 + nameLen) {
    throw new Error("QRD2 文件名长度越界");
  }
  const filename = nameLen > 0 ? new TextDecoder("utf-8").decode(stream.subarray(7, 7 + nameLen)) : "";
  const payload = stream.subarray(7 + nameLen);
  const kind = (flagsByte & 1) ? "F" : "T";
  const compId = (flagsByte >> 1) & 0x7;

  let finalBytes;
  if (compId === COMP_PLAIN) {
    finalBytes = payload;
  } else if (compId === COMP_DEFLATE_RAW) {
    finalBytes = await inflateRaw(payload);
  } else if (compId === COMP_BROTLI) {
    const decodeBrotli = getBrotliDecoder();
    finalBytes = decodeBrotli(payload);
  } else {
    throw new Error(`不支持的压缩算法编号: ${compId}`);
  }

  const actualCrc32 = crc32Bytes(finalBytes);
  if (actualCrc32 !== origCrc32) {
    throw new Error(
      `整批 CRC32 校验失败（0x${actualCrc32.toString(16)} ≠ 0x${origCrc32.toString(16)}）`
    );
  }
  const flag = compId === COMP_BROTLI ? "B" : compId === COMP_DEFLATE_RAW ? "D" : "P";
  return { kind, flag, compId, filename, bytes: finalBytes };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    QRD2_RE,
    BASE45_CHARSET,
    COMP_PLAIN,
    COMP_DEFLATE_RAW,
    COMP_BROTLI,
    crc32Bytes,
    crc20Base36,
    base45Decode,
    decodeQrd2Frame,
    reassembleQrd2Chunks,
  };
}

if (typeof document !== "undefined") {
  const CHECK_SVG =
    '<svg class="chip-check" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="2.2 6.4 4.8 9 9.8 3.2"/></svg>';

  const els = {
    supportWarning: document.getElementById("support-warning"),
    themeSwitch: document.getElementById("theme-switch"),
    themeThumb: document.getElementById("theme-thumb"),
    themeOpts: Array.from(document.querySelectorAll(".theme-opt")),

    focusPill: document.getElementById("focus-pill"),
    focusPillText: document.getElementById("focus-pill-text"),
    inputWrap: document.getElementById("scan-input-wrap"),
    input: document.getElementById("scan-input"),
    feedbackWrap: document.getElementById("scan-feedback-wrap"),
    feedback: document.getElementById("scan-feedback"),
    feedbackText: document.getElementById("scan-feedback-text"),
    feedbackAction: document.getElementById("scan-feedback-action"),
    guideWrap: document.getElementById("scan-guide-wrap"),

    progressWrap: document.getElementById("progress-wrap"),
    progressSession: document.getElementById("progress-session"),
    progressMode: document.getElementById("progress-mode"),
    progressCount: document.getElementById("progress-count"),
    progressMissing: document.getElementById("progress-missing"),
    progressTrack: document.getElementById("progress-track"),
    progressFill: document.getElementById("progress-fill"),
    progressChips: document.getElementById("progress-chips"),
    chipToggleRow: document.getElementById("chip-toggle-row"),
    btnToggleChips: document.getElementById("btn-toggle-chips"),
    btnCancelBatch: document.getElementById("btn-cancel-batch"),

    resultWrap: document.getElementById("result-wrap"),
    resultCard: document.getElementById("result-card"),
    resultTitle: document.getElementById("result-title"),
    resultMeta: document.getElementById("result-meta"),
    autoCopyWrap: document.getElementById("auto-copy-wrap"),
    autoCopyToggle: document.getElementById("auto-copy-toggle"),
    resultStage: document.getElementById("result-stage"),
    resultFileInfo: document.getElementById("result-file-info"),
    resultFileName: document.getElementById("result-file-name"),
    resultFileMeta: document.getElementById("result-file-meta"),
    btnPreviewFileText: document.getElementById("btn-preview-file-text"),
    resultTextWrap: document.getElementById("result-text-wrap"),
    resultText: document.getElementById("result-text"),
    btnPrimary: document.getElementById("btn-primary-action"),
    btnPrimaryLabel: document.getElementById("btn-primary-label"),
    btnSecondary: document.getElementById("btn-secondary-action"),
    btnSecondaryLabel: document.getElementById("btn-secondary-label"),
    resultShortcutHint: document.getElementById("result-shortcut-hint"),

    historyWrap: document.getElementById("history-wrap"),
    historyCount: document.getElementById("history-count"),
    historyList: document.getElementById("history-list"),
    btnClear: document.getElementById("btn-clear"),

    toast: document.getElementById("toast"),
    toastMsg: document.getElementById("toast-msg"),
    toastAction: document.getElementById("toast-action"),
    toastClose: document.getElementById("toast-close"),
    toastBar: document.getElementById("toast-bar"),
  };

  /** @type {Map<string, {total: number, chunks: Map<number, Uint8Array>, capsRecovered: boolean}>} */
  const sessions = new Map();
  /**
   * @type {Array<{session: string, total: number, flag: string, kind: string,
   *   filename?: string, text?: string, previewText?: string|null, bytes?: Uint8Array, size: number, time: Date, isNew?: boolean}>}
   */
  const history = [];
  let activeSession = null;
  let selectedEntry = null;
  let renderedChipSession = null;
  let renderedChipTotal = 0;
  let chipNodes = [];
  let chipsExpanded = false;
  let fileTextPreviewOpen = false;
  let plainCapturedBuffer = [];

  let idleSubmitTimer = null;
  let receivingResetTimer = null;
  let inputFlashTimer = null;
  let feedbackHideTimer = null;
  let clearConfirmTimer = null;
  let primaryBtnTimer = null;
  let secondaryBtnTimer = null;
  let feedbackActionCb = null;

  // ============================================================================
  // Theme & Preferences
  // ============================================================================

  const THEME_INDEX = { system: 0, light: 1, dark: 2 };

  function applyTheme(mode) {
    const valid = mode in THEME_INDEX ? mode : "system";
    if (valid === "system") {
      document.documentElement.removeAttribute("data-theme");
    } else {
      document.documentElement.setAttribute("data-theme", valid);
    }
    els.themeThumb.style.transform = `translateX(${THEME_INDEX[valid] * 100}%)`;
    els.themeOpts.forEach((btn) => {
      btn.setAttribute("aria-checked", String(btn.dataset.theme === valid));
    });
    try {
      localStorage.setItem(STORAGE_THEME_KEY, valid);
    } catch { /* ignore storage errors */ }
  }

  function initPreferences() {
    let savedTheme = "system";
    let savedAutoCopy = false;
    try {
      savedTheme = localStorage.getItem(STORAGE_THEME_KEY) || "system";
      savedAutoCopy = localStorage.getItem(STORAGE_AUTOCOPY_KEY) === "1";
    } catch { /* ignore */ }
    applyTheme(savedTheme);
    els.autoCopyToggle.checked = savedAutoCopy;
  }

  els.themeOpts.forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.theme));
  });

  els.autoCopyToggle.addEventListener("change", () => {
    try {
      localStorage.setItem(STORAGE_AUTOCOPY_KEY, els.autoCopyToggle.checked ? "1" : "0");
    } catch { /* ignore */ }
    showToast(
      els.autoCopyToggle.checked ? "已开启：文本还原完成后自动复制" : "已关闭自动复制",
      { kind: "info", duration: 2200 }
    );
  });

  // ============================================================================
  // Utilities
  // ============================================================================

  function tryDecodeUtf8TextFile(bytes) {
    if (!bytes || bytes.length === 0 || bytes.length > 200 * 1024) return null;
    for (let i = 0; i < bytes.length; i++) {
      if (bytes[i] === 0) return null;
    }
    try {
      return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    } catch {
      return null;
    }
  }

  function formatSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    return `${(bytes / 1024).toFixed(1)} KB`;
  }

  function formatTimestampForFilename(d) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
  }

  function compName(flag) {
    if (flag === "B") return "QRD2 Brotli";
    if (flag === "D") return "QRD2 Deflate";
    return "QRD2 原样";
  }

  function modeLabel(entry) {
    if (entry.kind === "P") return "纯文本暂存";
    if (entry.kind === "F") return `文件 · ${compName(entry.flag)}`;
    return compName(entry.flag);
  }

  async function copyTextWithFallback(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch { /* fall through to execCommand fallback */ }

    try {
      const tmp = document.createElement("textarea");
      tmp.value = text;
      tmp.style.position = "fixed";
      tmp.style.opacity = "0";
      tmp.style.left = "-9999px";
      document.body.appendChild(tmp);
      tmp.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(tmp);
      if (ok) return true;
    } catch { /* fall through */ }

    return false;
  }

  // ============================================================================
  // Non-Blocking Toast
  // ============================================================================

  const toastState = {
    timer: null,
    actionCb: null,
    barAnim: null,
    visible: false,
    duration: 3000,
    remaining: 0,
    startedAt: 0,
    hovered: false,
  };

  function stopToastBar() {
    if (toastState.barAnim) {
      toastState.barAnim.cancel();
      toastState.barAnim = null;
    }
  }

  function startToastCountdown(ms) {
    if (toastState.timer) clearTimeout(toastState.timer);
    toastState.remaining = ms;
    toastState.startedAt = performance.now();
    toastState.timer = setTimeout(dismissToast, ms);

    stopToastBar();
    const reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reduceMotion && typeof els.toastBar.animate === "function") {
      toastState.barAnim = els.toastBar.animate(
        [{ transform: "scaleX(1)" }, { transform: "scaleX(0)" }],
        { duration: ms, easing: "linear", fill: "forwards" }
      );
    }
  }

  function showToast(message, { kind = "info", duration = null, actionLabel = null, onAction = null } = {}) {
    const ms = duration ?? (actionLabel ? 7500 : kind === "error" ? 4500 : 3000);
    els.toast.classList.remove("kind-info", "kind-success", "kind-warn", "kind-error", "is-bump");
    els.toast.classList.add(`kind-${kind}`);
    els.toastMsg.textContent = message;
    toastState.actionCb = onAction;

    if (actionLabel && onAction) {
      els.toastAction.textContent = actionLabel;
      els.toastAction.classList.remove("hidden");
    } else {
      els.toastAction.classList.add("hidden");
    }

    const wasVisible = toastState.visible;
    toastState.visible = true;
    els.toast.setAttribute("aria-hidden", "false");
    els.toast.classList.add("is-visible");

    if (wasVisible) {
      void els.toast.offsetWidth;
      els.toast.classList.add("is-bump");
    }

    if (!toastState.hovered) {
      startToastCountdown(ms);
    } else {
      toastState.remaining = ms;
    }
  }

  function dismissToast() {
    if (toastState.timer) {
      clearTimeout(toastState.timer);
      toastState.timer = null;
    }
    stopToastBar();
    toastState.visible = false;
    toastState.actionCb = null;
    els.toast.classList.remove("is-visible", "is-bump");
    els.toast.setAttribute("aria-hidden", "true");
  }

  els.toastAction.addEventListener("click", () => {
    const cb = toastState.actionCb;
    dismissToast();
    if (cb) cb();
  });

  els.toastClose.addEventListener("click", dismissToast);

  els.toast.addEventListener("mouseenter", () => {
    if (!toastState.visible) return;
    toastState.hovered = true;
    if (toastState.timer) {
      clearTimeout(toastState.timer);
      toastState.timer = null;
      toastState.remaining = Math.max(1200, toastState.remaining - (performance.now() - toastState.startedAt));
    }
    if (toastState.barAnim) toastState.barAnim.pause();
  });

  els.toast.addEventListener("mouseleave", () => {
    if (!toastState.hovered || !toastState.visible) return;
    toastState.hovered = false;
    if (toastState.remaining > 0) {
      startToastCountdown(toastState.remaining);
    }
  });

  // ============================================================================
  // Focus Pill, Inline Feedback & Guide Visibility
  // ============================================================================

  function updateFocusPill(state) {
    els.focusPill.classList.remove("is-ready", "is-receiving", "is-blurred");
    if (state === "receiving") {
      els.focusPill.classList.add("is-receiving");
      els.focusPillText.textContent = "接收中…";
    } else if (state === "ready") {
      els.focusPill.classList.add("is-ready");
      els.focusPillText.textContent = "就绪，请扫码";
    } else {
      els.focusPill.classList.add("is-blurred");
      els.focusPillText.textContent = "未聚焦，点此恢复";
    }
  }

  function syncFocusState() {
    if (document.activeElement === els.input) {
      updateFocusPill("ready");
    } else {
      updateFocusPill("blurred");
    }
  }

  els.input.addEventListener("focus", syncFocusState);
  els.input.addEventListener("blur", syncFocusState);
  els.focusPill.addEventListener("click", () => {
    els.input.focus();
    syncFocusState();
  });

  function pulseInput(kind) {
    if (inputFlashTimer) clearTimeout(inputFlashTimer);
    els.inputWrap.classList.remove("is-ok", "is-error", "is-shake");
    void els.inputWrap.offsetWidth;
    if (kind === "ok") {
      els.inputWrap.classList.add("is-ok");
      inputFlashTimer = setTimeout(() => els.inputWrap.classList.remove("is-ok"), 280);
    } else {
      els.inputWrap.classList.add("is-error", "is-shake");
      inputFlashTimer = setTimeout(() => els.inputWrap.classList.remove("is-error", "is-shake"), 480);
    }
  }

  function showInlineFeedback(text, { kind = "info", actionLabel = null, onAction = null, autoHideMs = 0 } = {}) {
    if (feedbackHideTimer) {
      clearTimeout(feedbackHideTimer);
      feedbackHideTimer = null;
    }
    els.feedback.classList.remove("kind-ok", "kind-warn", "kind-err", "kind-info");
    els.feedback.classList.add(`kind-${kind}`);
    els.feedbackText.textContent = text;
    feedbackActionCb = onAction;

    if (actionLabel && onAction) {
      els.feedbackAction.textContent = actionLabel;
      els.feedbackAction.classList.remove("hidden");
    } else {
      els.feedbackAction.classList.add("hidden");
    }

    els.feedbackWrap.classList.add("is-open");
    if (autoHideMs > 0) {
      feedbackHideTimer = setTimeout(hideInlineFeedback, autoHideMs);
    }
  }

  function hideInlineFeedback() {
    if (feedbackHideTimer) {
      clearTimeout(feedbackHideTimer);
      feedbackHideTimer = null;
    }
    feedbackActionCb = null;
    els.feedbackWrap.classList.remove("is-open");
  }

  els.feedbackAction.addEventListener("click", () => {
    const cb = feedbackActionCb;
    hideInlineFeedback();
    if (cb) cb();
  });

  function updateGuideVisibility() {
    const busy = Boolean(activeSession) || history.length > 0 || Boolean(selectedEntry);
    els.guideWrap.classList.toggle("is-open", !busy);
  }

  // ============================================================================
  // Progress Rendering
  // ============================================================================

  function getMissingIndices(session) {
    const missing = [];
    for (let i = 1; i <= session.total; i++) {
      if (!session.chunks.has(i)) missing.push(i);
    }
    return missing;
  }

  function formatMissingText(session) {
    const missing = getMissingIndices(session);
    if (missing.length === 0) return "已全部扫齐，正在校验还原…";
    if (missing.length <= 6) {
      return `还差第 ${missing.join("、")} 张`;
    }
    if (session.chunks.size >= session.total / 2) {
      return `还差 ${missing.length} 张（下一张：第 ${missing[0]} 张）`;
    }
    return `剩余 ${missing.length} 张待扫`;
  }

  function ensureChipNodes(sessionId, total) {
    if (renderedChipSession === sessionId && renderedChipTotal === total) {
      return;
    }
    renderedChipSession = sessionId;
    renderedChipTotal = total;
    chipsExpanded = total <= CHIP_COMPACT_THRESHOLD;
    chipNodes = [];
    els.progressChips.innerHTML = "";

    const frag = document.createDocumentFragment();
    for (let i = 1; i <= total; i++) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.innerHTML = `${CHECK_SVG}<span>${i}</span>`;
      chipNodes.push(chip);
      frag.appendChild(chip);
    }
    els.progressChips.appendChild(frag);
  }

  function syncChipVisibility(session) {
    const total = session.total;
    const needToggle = total > CHIP_COMPACT_THRESHOLD;
    els.chipToggleRow.classList.toggle("hidden", !needToggle);

    if (!needToggle || chipsExpanded) {
      for (let i = 0; i < chipNodes.length; i++) {
        chipNodes[i].classList.remove("hidden");
      }
      if (needToggle) {
        els.btnToggleChips.textContent = "仅显示待扫分片";
      }
      return;
    }

    let shown = 0;
    for (let i = 0; i < chipNodes.length; i++) {
      const isReceived = session.chunks.has(i + 1);
      const hide = isReceived || shown >= 40;
      chipNodes[i].classList.toggle("hidden", hide);
      if (!hide) shown++;
    }
    els.btnToggleChips.textContent = `展开全部 ${total} 个分片`;
  }

  els.btnToggleChips.addEventListener("click", () => {
    chipsExpanded = !chipsExpanded;
    if (activeSession && sessions.has(activeSession)) {
      syncChipVisibility(sessions.get(activeSession));
    }
  });

  function renderProgress({ justReceivedIdx = null, duplicateIdx = null } = {}) {
    if (!activeSession || !sessions.has(activeSession)) {
      els.progressWrap.classList.remove("is-open");
      els.progressTrack.classList.remove("is-inflating");
      renderedChipSession = null;
      renderedChipTotal = 0;
      chipNodes = [];
      updateGuideVisibility();
      return;
    }

    const s = sessions.get(activeSession);
    if (s.total === 1 && s.chunks.size === 1) {
      updateGuideVisibility();
      return;
    }

    els.progressWrap.classList.add("is-open");
    els.progressSession.textContent = `#${activeSession}`;
    els.progressMode.textContent = s.capsRecovered ? "QRD2 · 已自动纠偏大写锁" : "QRD2 · CRC 已校验";

    const have = s.chunks.size;
    const countText = `已扫 ${have} / ${s.total} 张`;
    if (els.progressCount.textContent !== countText) {
      els.progressCount.textContent = countText;
      els.progressCount.classList.remove("is-tick");
      void els.progressCount.offsetWidth;
      els.progressCount.classList.add("is-tick");
    }
    els.progressMissing.textContent = formatMissingText(s);

    const ratio = Math.min(1, Math.max(0, have / s.total));
    els.progressFill.style.transform = `scaleX(${ratio})`;

    ensureChipNodes(activeSession, s.total);
    for (let i = 1; i <= s.total; i++) {
      const chip = chipNodes[i - 1];
      const has = s.chunks.has(i);
      chip.classList.toggle("is-received", has);
      if (i === justReceivedIdx) {
        chip.classList.remove("is-just-received");
        void chip.offsetWidth;
        chip.classList.add("is-just-received");
      }
      if (i === duplicateIdx) {
        chip.classList.remove("is-dup");
        void chip.offsetWidth;
        chip.classList.add("is-dup");
      }
    }
    syncChipVisibility(s);
    updateGuideVisibility();
  }

  function cancelActiveBatch() {
    if (!activeSession || !sessions.has(activeSession)) return;
    const cancelledId = activeSession;
    const cancelledSession = sessions.get(cancelledId);
    const savedHave = cancelledSession.chunks.size;
    const savedTotal = cancelledSession.total;

    sessions.delete(cancelledId);
    activeSession = null;
    renderProgress();
    hideInlineFeedback();
    els.input.focus();

    showToast(`已取消批次 #${cancelledId}（已扫 ${savedHave}/${savedTotal} 张）`, {
      kind: "info",
      actionLabel: "撤销",
      onAction: () => {
        sessions.set(cancelledId, cancelledSession);
        activeSession = cancelledId;
        renderProgress();
        els.input.focus();
      },
    });
  }

  // ============================================================================
  // History Rendering
  // ============================================================================

  function renderHistory() {
    const count = history.length;
    els.historyCount.textContent = String(count);
    els.historyWrap.classList.toggle("is-open", count > 0);
    resetClearConfirm();

    if (count === 0) {
      els.historyList.innerHTML = "";
      updateGuideVisibility();
      return;
    }

    els.historyList.innerHTML = "";
    const frag = document.createDocumentFragment();
    history.slice().reverse().forEach((entry) => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "history-item" + (entry === selectedEntry ? " is-active" : "") + (entry.isNew ? " is-new" : "");
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", String(entry === selectedEntry));

      const main = document.createElement("span");
      main.className = "history-main";

      const sess = document.createElement("span");
      sess.className = "history-session";
      sess.textContent = `#${entry.session}`;

      const desc = document.createElement("span");
      desc.className = "history-desc";
      if (entry.kind === "F") {
        desc.textContent = `${entry.filename} · ${formatSize(entry.size)} · ${entry.total} 张`;
      } else {
        const comp = entry.flag === "B" ? "Brotli" : entry.flag === "D" ? "Deflate" : "原样";
        desc.textContent = `${entry.total} 张 · ${formatSize(entry.size)} · ${comp}`;
      }

      main.appendChild(sess);
      main.appendChild(desc);

      const time = document.createElement("span");
      time.className = "history-time";
      time.textContent = entry.time.toLocaleTimeString();

      btn.appendChild(main);
      btn.appendChild(time);
      btn.addEventListener("click", () => selectHistoryEntry(entry));
      li.appendChild(btn);
      frag.appendChild(li);

      entry.isNew = false;
    });
    els.historyList.appendChild(frag);
    updateGuideVisibility();
  }

  function selectHistoryEntry(entry) {
    if (entry === selectedEntry) return;
    selectedEntry = entry;
    fileTextPreviewOpen = false;
    showResult(entry, { animate: true });
    renderHistory();
  }

  // ============================================================================
  // Result Card
  // ============================================================================

  function resetActionButtons() {
    if (primaryBtnTimer) {
      clearTimeout(primaryBtnTimer);
      primaryBtnTimer = null;
    }
    if (secondaryBtnTimer) {
      clearTimeout(secondaryBtnTimer);
      secondaryBtnTimer = null;
    }
    els.btnPrimary.classList.remove("is-success");
    els.btnSecondary.classList.remove("is-success");
  }

  function flashButtonSuccess(btn, labelEl, successText, restoreText, isPrimary) {
    const timerRef = isPrimary ? primaryBtnTimer : secondaryBtnTimer;
    if (timerRef) clearTimeout(timerRef);

    btn.classList.add("is-success");
    labelEl.textContent = successText;

    const t = setTimeout(() => {
      btn.classList.remove("is-success");
      labelEl.textContent = restoreText;
      if (isPrimary) primaryBtnTimer = null;
      else secondaryBtnTimer = null;
    }, 1600);

    if (isPrimary) primaryBtnTimer = t;
    else secondaryBtnTimer = t;
  }

  function showResult(entry, { animate = false, highlight = false } = {}) {
    resetActionButtons();

    if (!entry) {
      els.resultWrap.classList.remove("is-open");
      els.resultText.value = "";
      updateGuideVisibility();
      return;
    }

    els.resultWrap.classList.add("is-open");
    els.resultTitle.textContent = entry.kind === "P" ? "已暂存的纯文本" : "接收结果";
    els.resultMeta.textContent = entry.kind === "P"
      ? `纯文本 · ${formatSize(entry.size)}`
      : `#${entry.session} · ${modeLabel(entry)} · ${formatSize(entry.size)}`;

    if (entry.kind === "F") {
      els.autoCopyWrap.classList.add("hidden");
      els.resultFileInfo.classList.remove("hidden");
      els.resultFileName.textContent = entry.filename;
      const compText = entry.flag === "B" ? "Brotli 还原" : entry.flag === "D" ? "Deflate 还原" : "原样还原";
      els.resultFileMeta.textContent = `${formatSize(entry.size)} · ${entry.total} 张 · ${compText}`;

      const hasPreview = typeof entry.previewText === "string";
      els.btnPreviewFileText.classList.toggle("hidden", !hasPreview);
      if (hasPreview) {
        els.resultText.value = entry.previewText;
        els.btnPreviewFileText.textContent = fileTextPreviewOpen ? "收起预览" : "预览文本内容";
        els.resultTextWrap.classList.toggle("is-open", fileTextPreviewOpen);
      } else {
        els.resultText.value = "";
        els.resultTextWrap.classList.remove("is-open");
      }

      els.btnPrimaryLabel.textContent = `下载 ${entry.filename}`;
      els.btnPrimary.classList.remove("hidden");
      if (hasPreview) {
        els.btnSecondaryLabel.textContent = "复制文本";
        els.btnSecondary.classList.remove("hidden");
        els.resultShortcutHint.textContent = "Ctrl+S 下载 · Ctrl+Shift+C 复制";
      } else {
        els.btnSecondary.classList.add("hidden");
        els.resultShortcutHint.textContent = "Ctrl+S 下载文件";
      }
    } else {
      els.autoCopyWrap.classList.toggle("hidden", entry.kind === "P");
      els.resultFileInfo.classList.add("hidden");
      els.resultText.value = entry.text;
      els.resultTextWrap.classList.add("is-open");

      els.btnPrimaryLabel.textContent = "复制内容";
      els.btnPrimary.classList.remove("hidden");
      els.btnSecondaryLabel.textContent = "下载 .txt";
      els.btnSecondary.classList.remove("hidden");
      els.resultShortcutHint.textContent = "Ctrl+Shift+C 复制 · Ctrl+S 下载";
    }

    if (animate) {
      els.resultStage.classList.remove("is-entering");
      void els.resultStage.offsetWidth;
      els.resultStage.classList.add("is-entering");
    }

    if (highlight) {
      els.resultCard.classList.add("is-highlight");
      setTimeout(() => els.resultCard.classList.remove("is-highlight"), 420);
    }

    updateGuideVisibility();
  }

  els.btnPreviewFileText.addEventListener("click", () => {
    if (!selectedEntry || selectedEntry.kind !== "F" || typeof selectedEntry.previewText !== "string") return;
    fileTextPreviewOpen = !fileTextPreviewOpen;
    els.resultTextWrap.classList.toggle("is-open", fileTextPreviewOpen);
    els.btnPreviewFileText.textContent = fileTextPreviewOpen ? "收起预览" : "预览文本内容";
  });

  // ============================================================================
  // Completion, Scanning & Smart Diagnostics
  // ============================================================================

  async function tryComplete(sessionId) {
    const s = sessions.get(sessionId);
    if (!s || s.chunks.size !== s.total) return;

    const shimmerTimer = setTimeout(() => {
      els.progressTrack.classList.add("is-inflating");
    }, 120);

    try {
      const decoded = await reassembleQrd2Chunks(s.chunks, s.total);
      if (sessions.get(sessionId) !== s) return;

      let entry;
      if (decoded.kind === "F") {
        entry = {
          session: sessionId,
          total: s.total,
          flag: decoded.flag,
          kind: "F",
          filename: decoded.filename || "文件",
          bytes: decoded.bytes,
          previewText: tryDecodeUtf8TextFile(decoded.bytes),
          size: decoded.bytes.length,
          time: new Date(),
          isNew: true,
        };
      } else {
        const text = new TextDecoder("utf-8", { fatal: true }).decode(decoded.bytes);
        entry = {
          session: sessionId,
          total: s.total,
          flag: decoded.flag,
          kind: "T",
          text,
          size: decoded.bytes.length,
          time: new Date(),
          isNew: true,
        };
      }

      history.push(entry);
      selectedEntry = entry;
      fileTextPreviewOpen = false;
      hideInlineFeedback();
      renderHistory();
      showResult(entry, { animate: true, highlight: true });
      pulseInput("ok");

      if (entry.kind === "T" && els.autoCopyToggle.checked) {
        const copied = await copyTextWithFallback(entry.text);
        showToast(
          copied
            ? `批次 #${sessionId} 已校验还原并自动复制（${formatSize(entry.size)}）`
            : `批次 #${sessionId} 已校验还原（${formatSize(entry.size)}）`,
          {
            kind: "success",
            actionLabel: copied ? null : "复制内容",
            onAction: copied ? null : () => triggerCopy(entry.text),
          }
        );
      } else if (entry.kind === "T") {
        showToast(`批次 #${sessionId} 已校验还原（${entry.total} 张 · ${formatSize(entry.size)}）`, {
          kind: "success",
          actionLabel: "复制内容",
          onAction: () => triggerCopy(entry.text),
        });
      } else {
        showToast(`文件 ${entry.filename} 已校验还原（${formatSize(entry.size)}）`, {
          kind: "success",
          actionLabel: "立即下载",
          onAction: () => triggerDownload(entry),
        });
      }
    } catch (err) {
      pulseInput("err");
      showToast(`批次 #${sessionId} 校验/解压失败（${err.message || "数据损坏"}），请重新扫描`, {
        kind: "error",
        duration: 5000,
      });
      showInlineFeedback(`批次 #${sessionId} 校验/解压失败：${err.message || "格式错误"}`, { kind: "err" });
    } finally {
      clearTimeout(shimmerTimer);
      els.progressTrack.classList.remove("is-inflating");
      sessions.delete(sessionId);
      if (activeSession === sessionId) activeSession = null;
      renderProgress();
    }
  }

  function looksLikeChineseImeError(line) {
    if (/[｜，。！？；：【】（）￥％]/.test(line) && /q2|qrd/i.test(line)) return true;
    if (/^q2[。．|｜]/i.test(line)) return true;
    return false;
  }

  function handleNonProtocolLine(line, reason = null) {
    pulseInput("err");
    if (looksLikeChineseImeError(line)) {
      showInlineFeedback("检测到中文输入法或全角符号，请切换为英文输入法后重扫", { kind: "err" });
      return;
    }

    if (/^q2\./i.test(line) || /^qrd1\|/i.test(line)) {
      const msg = /^qrd1\|/i.test(line)
        ? "检测到旧版 QRD1 二维码；本端已升级为 QRD2，请使用新版生成端生成"
        : `${reason || "单张校验未通过"}（可能发生 HID 丢键或未完整扫描），请重扫该张二维码`;
      showInlineFeedback(msg, { kind: "err" });
      return;
    }

    plainCapturedBuffer.push(line);
    const captured = plainCapturedBuffer.join("\n");
    showInlineFeedback("扫到非 QRD2 的二维码，已暂存原文，可点“查看已扫文本”", {
      kind: "info",
      actionLabel: "查看已扫文本",
      onAction: () => {
        const size = new TextEncoder().encode(captured).length;
        selectedEntry = {
          session: "plain",
          total: plainCapturedBuffer.length,
          flag: "P",
          kind: "P",
          text: captured,
          size,
          time: new Date(),
        };
        showResult(selectedEntry, { animate: true });
        plainCapturedBuffer = [];
      },
    });
  }

  function processLine(raw) {
    const line = stripCrLf(raw);
    if (!line.trim()) return;

    const decoded = decodeQrd2Frame(line, true);
    if (!decoded.ok) {
      handleNonProtocolLine(line, decoded.error);
      return;
    }

    const { session: sessionId, idx, total, bytes, capsRecovered } = decoded;
    const prevSessionId = activeSession && activeSession !== sessionId && sessions.has(activeSession)
      ? activeSession
      : null;

    if (!sessions.has(sessionId)) {
      sessions.set(sessionId, { total, chunks: new Map(), capsRecovered: false });
    }
    const s = sessions.get(sessionId);
    if (s.total !== total) {
      pulseInput("err");
      showInlineFeedback(`批次 #${sessionId} 总张数冲突（${total} ≠ ${s.total}），请重扫该张`, { kind: "err" });
      return;
    }
    if (capsRecovered) s.capsRecovered = true;

    const isDuplicate = s.chunks.has(idx);
    s.chunks.set(idx, bytes);
    activeSession = sessionId;
    plainCapturedBuffer = [];

    if (isDuplicate) {
      pulseInput("ok");
      renderProgress({ duplicateIdx: idx });
      const missing = getMissingIndices(s);
      const hint = missing.length > 0 && missing.length <= 6
        ? `第 ${idx} 张已扫过 · 还差第 ${missing.join("、")} 张`
        : `第 ${idx} 张已扫过（共 ${s.chunks.size}/${s.total} 张）`;
      showInlineFeedback(hint, { kind: "warn", autoHideMs: 2800 });
      return;
    }

    pulseInput("ok");
    renderProgress({ justReceivedIdx: idx });

    if (prevSessionId) {
      showInlineFeedback(`已切换至新批次 #${sessionId}（原批次 #${prevSessionId} 已暂存）`, {
        kind: "info",
        actionLabel: "切回原批次",
        onAction: () => {
          if (sessions.has(prevSessionId)) {
            activeSession = prevSessionId;
            renderProgress();
            els.input.focus();
          }
        },
      });
    } else if (capsRecovered) {
      showInlineFeedback("检测到 Caps Lock 开启，已自动完成大小写纠偏", { kind: "info", autoHideMs: 3200 });
    } else {
      hideInlineFeedback();
    }

    tryComplete(sessionId);
  }

  function submitBuffer(rawText) {
    if (!rawText) return;
    const lines = rawText.split(/\r?\n/).filter((l) => l.trim().length > 0);
    for (const l of lines) {
      processLine(l);
    }
  }

  // Scanners that send a trailing Enter submit immediately
  els.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (idleSubmitTimer) {
        clearTimeout(idleSubmitTimer);
        idleSubmitTimer = null;
      }
      const line = els.input.value;
      els.input.value = "";
      syncFocusState();
      submitBuffer(line);
    }
  });

  // Multi-line paste handled immediately
  els.input.addEventListener("paste", (e) => {
    const pasted = e.clipboardData ? e.clipboardData.getData("text") : "";
    if (pasted && pasted.includes("\n")) {
      e.preventDefault();
      if (idleSubmitTimer) {
        clearTimeout(idleSubmitTimer);
        idleSubmitTimer = null;
      }
      els.input.value = "";
      submitBuffer(pasted);
    }
  });

  // Scanners without suffix key fall back to idle detection; guard long Q2 bursts against mid-stream chop
  els.input.addEventListener("input", () => {
    updateFocusPill("receiving");
    if (receivingResetTimer) clearTimeout(receivingResetTimer);
    receivingResetTimer = setTimeout(syncFocusState, 480);

    const cur = stripCrLf(els.input.value);
    const looksIncompleteQ2 = /^q2\./i.test(cur) && !QRD2_RE.test(cur.toUpperCase());
    const waitMs = looksIncompleteQ2 ? SCAN_INCOMPLETE_IDLE_MS : SCAN_IDLE_MS;

    if (idleSubmitTimer) clearTimeout(idleSubmitTimer);
    idleSubmitTimer = setTimeout(() => {
      idleSubmitTimer = null;
      const line = els.input.value;
      if (!line) return;
      els.input.value = "";
      syncFocusState();
      submitBuffer(line);
    }, waitMs);
  });

  // ============================================================================
  // Primary / Secondary Result Actions + Safe Undoable Clear
  // ============================================================================

  async function triggerCopy(text, btn = null, labelEl = null, restoreLabel = "复制内容", isPrimary = true) {
    const ok = await copyTextWithFallback(text);
    if (ok) {
      if (btn && labelEl) {
        flashButtonSuccess(btn, labelEl, "✓ 已复制", restoreLabel, isPrimary);
      } else {
        showToast("已复制到剪贴板", { kind: "success", duration: 2000 });
      }
    } else {
      els.resultTextWrap.classList.add("is-open");
      els.resultText.focus();
      els.resultText.select();
      showToast("自动复制受限，已全选内容，请按 Ctrl+C 复制", { kind: "warn", duration: 4000 });
    }
  }

  function triggerDownload(entry, btn = null, labelEl = null, restoreLabel = null, isPrimary = false) {
    if (!entry) return;
    let blob;
    let filename;
    if (entry.kind === "F") {
      blob = new Blob([entry.bytes]);
      filename = entry.filename;
    } else {
      blob = new Blob([entry.text], { type: "text/plain;charset=utf-8" });
      const stamp = formatTimestampForFilename(entry.time || new Date());
      filename = `QR文本_${entry.session}_${stamp}.txt`;
    }

    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    if (btn && labelEl && restoreLabel) {
      flashButtonSuccess(btn, labelEl, "✓ 已开始下载", restoreLabel, isPrimary);
    }
  }

  els.btnPrimary.addEventListener("click", () => {
    if (!selectedEntry) return;
    if (selectedEntry.kind === "F") {
      triggerDownload(selectedEntry, els.btnPrimary, els.btnPrimaryLabel, `下载 ${selectedEntry.filename}`, true);
    } else {
      triggerCopy(selectedEntry.text, els.btnPrimary, els.btnPrimaryLabel, "复制内容", true);
    }
  });

  els.btnSecondary.addEventListener("click", () => {
    if (!selectedEntry) return;
    if (selectedEntry.kind === "F" && typeof selectedEntry.previewText === "string") {
      triggerCopy(selectedEntry.previewText, els.btnSecondary, els.btnSecondaryLabel, "复制文本", false);
    } else if (selectedEntry.kind !== "F") {
      triggerDownload(selectedEntry, els.btnSecondary, els.btnSecondaryLabel, "下载 .txt", false);
    }
  });

  els.btnCancelBatch.addEventListener("click", cancelActiveBatch);

  function resetClearConfirm() {
    if (clearConfirmTimer) {
      clearTimeout(clearConfirmTimer);
      clearConfirmTimer = null;
    }
    els.btnClear.classList.remove("is-confirm");
    els.btnClear.textContent = "清空全部";
  }

  els.btnClear.addEventListener("click", () => {
    if (!els.btnClear.classList.contains("is-confirm")) {
      els.btnClear.classList.add("is-confirm");
      els.btnClear.textContent = "确认清空？";
      clearConfirmTimer = setTimeout(resetClearConfirm, 3000);
      return;
    }

    resetClearConfirm();
    if (idleSubmitTimer) {
      clearTimeout(idleSubmitTimer);
      idleSubmitTimer = null;
    }

    const snapSessions = new Map(sessions);
    const snapHistory = history.slice();
    const snapActive = activeSession;
    const snapSelected = selectedEntry;
    const clearedCount = snapHistory.length;

    sessions.clear();
    history.length = 0;
    activeSession = null;
    selectedEntry = null;
    plainCapturedBuffer = [];
    els.input.value = "";

    hideInlineFeedback();
    renderProgress();
    renderHistory();
    showResult(null);
    els.input.focus();

    showToast(`已清空 ${clearedCount} 条历史记录`, {
      kind: "info",
      duration: 8000,
      actionLabel: "撤销",
      onAction: () => {
        snapSessions.forEach((v, k) => sessions.set(k, v));
        history.splice(0, history.length, ...snapHistory);
        activeSession = snapActive;
        selectedEntry = snapSelected;
        renderProgress();
        renderHistory();
        showResult(selectedEntry, { animate: true });
        els.input.focus();
      },
    });
  });

  document.addEventListener("keydown", (e) => {
    if (!selectedEntry) return;
    if (e.ctrlKey && e.shiftKey && (e.key === "C" || e.key === "c")) {
      const text = selectedEntry.kind === "F" ? selectedEntry.previewText : selectedEntry.text;
      if (typeof text === "string") {
        e.preventDefault();
        if (selectedEntry.kind === "F") {
          triggerCopy(text, els.btnSecondary, els.btnSecondaryLabel, "复制文本", false);
        } else {
          triggerCopy(text, els.btnPrimary, els.btnPrimaryLabel, "复制内容", true);
        }
      }
    } else if (e.ctrlKey && !e.shiftKey && (e.key === "s" || e.key === "S")) {
      e.preventDefault();
      if (selectedEntry.kind === "F") {
        triggerDownload(selectedEntry, els.btnPrimary, els.btnPrimaryLabel, `下载 ${selectedEntry.filename}`, true);
      } else {
        triggerDownload(selectedEntry, els.btnSecondary, els.btnSecondaryLabel, "下载 .txt", false);
      }
    }
  });

  document.addEventListener("click", (e) => {
    if (
      e.target.closest("button") ||
      e.target.closest("label") ||
      e.target.closest(".toast") ||
      e.target === els.resultText
    ) {
      return;
    }
    els.input.focus();
  });

  window.addEventListener("focus", () => {
    els.input.focus();
    syncFocusState();
  });

  initPreferences();
  if (typeof BrotliDecode !== "function") {
    els.supportWarning.classList.remove("hidden");
  }
  els.input.focus();
  syncFocusState();
  updateGuideVisibility();
}
