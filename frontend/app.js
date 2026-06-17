// Streaming chat client with browser-persisted, multi-conversation history.
// Built as a dockable dashboard sidebar panel (à la GitHub Copilot chat).
//
// Persistence model:
//   - The browser (localStorage) owns the *visible transcript* for every
//     conversation (user/assistant text + tool-call cards), keyed by id.
//   - The server owns the *agent's memory* (FileHistoryProvider), keyed by the
//     same conversation id, so the model remembers prior turns.
//
// SSE frame schema (must match the backend):
//   response_start | text_delta | text_done
//   tool_call_start | tool_call_args_delta | tool_call_args_done | tool_call_result
//   done | error

const API = "/chat/stream";

const messagesEl = document.getElementById("messages");
const formEl = document.getElementById("composer");
const inputEl = document.getElementById("input");
const sendEl = document.getElementById("send");
const newChatBtn = document.getElementById("new-chat");
const historyBtn = document.getElementById("history-btn");
const historyEl = document.getElementById("history");
const convListEl = document.getElementById("conv-list");
const panelEl = document.getElementById("chat-panel");
const fabEl = document.getElementById("panel-toggle");
const closeBtn = document.getElementById("panel-close");
const resizerEl = document.getElementById("panel-resizer");

// ---- localStorage store -----------------------------------------------------

const LS = {
  convs: "chat.convs", // [{ id, title, updatedAt }]
  active: "chat.active", // id
  msgs: (id) => `chat.msgs.${id}`, // Message[]
  panelOpen: "chat.panelOpen", // "1" | "0"
  panelWidth: "chat.panelWidth", // px
};

// Message = { role: "user"|"assistant", text: string, tools?: ToolCard[] }
// ToolCard = { callId, toolName, args, result, status: "running"|"done" }

function readJSON(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

let convs = [];
let activeId = null;
let messages = []; // in-memory mirror of the active conversation
let busy = false;

function uid() {
  return crypto.randomUUID
    ? crypto.randomUUID()
    : "c-" + Date.now() + "-" + Math.random().toString(16).slice(2);
}

function saveConvs() {
  localStorage.setItem(LS.convs, JSON.stringify(convs));
}

function persistActive() {
  localStorage.setItem(LS.msgs(activeId), JSON.stringify(messages));
  const conv = convs.find((c) => c.id === activeId);
  if (conv) conv.updatedAt = Date.now();
  convs.sort((a, b) => b.updatedAt - a.updatedAt);
  saveConvs();
  renderConvList();
}

// ---- conversation lifecycle -------------------------------------------------

function setActive(id) {
  activeId = id;
  localStorage.setItem(LS.active, id);
  messages = readJSON(LS.msgs(id), []);
  renderConvList();
  renderMessages();
}

function newConversation() {
  const id = uid();
  convs.unshift({ id, title: "New chat", updatedAt: Date.now() });
  saveConvs();
  localStorage.setItem(LS.msgs(id), "[]");
  setActive(id);
  closeHistory();
  if (panelEl.classList.contains("open")) inputEl.focus();
}

function deleteConversation(id) {
  convs = convs.filter((c) => c.id !== id);
  saveConvs();
  localStorage.removeItem(LS.msgs(id));
  fetch(`/chat/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
  if (activeId === id) {
    if (convs.length) setActive(convs[0].id);
    else newConversation();
  } else {
    renderConvList();
  }
}

// ---- history popover --------------------------------------------------------

function openHistory() {
  historyEl.hidden = false;
  historyBtn.setAttribute("aria-expanded", "true");
}
function closeHistory() {
  historyEl.hidden = true;
  historyBtn.setAttribute("aria-expanded", "false");
}
function toggleHistory() {
  historyEl.hidden ? openHistory() : closeHistory();
}

// ---- panel open/close + resize ----------------------------------------------

function openPanel() {
  panelEl.classList.add("open");
  panelEl.setAttribute("aria-hidden", "false");
  fabEl.classList.add("hidden");
  localStorage.setItem(LS.panelOpen, "1");
  inputEl.focus();
}

function closePanel() {
  panelEl.classList.remove("open");
  panelEl.setAttribute("aria-hidden", "true");
  fabEl.classList.remove("hidden");
  closeHistory();
  localStorage.setItem(LS.panelOpen, "0");
}

const MIN_PANEL_W = 320;
function maxPanelW() {
  return Math.min(window.innerWidth - 40, 900);
}
function applyPanelWidth(px) {
  const w = Math.max(MIN_PANEL_W, Math.min(px, maxPanelW()));
  document.documentElement.style.setProperty("--panel-width", w + "px");
  return w;
}

let resizing = false;
function beginResize(e) {
  resizing = true;
  resizerEl.classList.add("active");
  panelEl.classList.add("resizing");
  resizerEl.setPointerCapture(e.pointerId);
  e.preventDefault();
}
function moveResize(e) {
  if (resizing) applyPanelWidth(window.innerWidth - e.clientX);
}
function endResize() {
  if (!resizing) return;
  resizing = false;
  resizerEl.classList.remove("active");
  panelEl.classList.remove("resizing");
  const w = parseInt(
    getComputedStyle(document.documentElement).getPropertyValue("--panel-width"),
    10
  );
  if (w) localStorage.setItem(LS.panelWidth, String(w));
}

// ---- rendering --------------------------------------------------------------

function el(tag, className) {
  const n = document.createElement(tag);
  if (className) n.className = className;
  return n;
}

function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function renderConvList() {
  convListEl.innerHTML = "";
  for (const c of convs) {
    const li = el("li", "conv" + (c.id === activeId ? " conv--active" : ""));
    const title = el("span", "conv__title");
    title.textContent = c.title || "New chat";
    const del = el("button", "conv__delete");
    del.type = "button";
    del.textContent = "🗑";
    del.title = "Delete conversation";
    del.addEventListener("click", (e) => {
      e.stopPropagation();
      if (busy) return;
      deleteConversation(c.id);
    });
    li.append(title, del);
    li.addEventListener("click", () => {
      if (busy) return;
      if (c.id !== activeId) setActive(c.id);
      closeHistory();
    });
    convListEl.append(li);
  }
}

function renderMessages() {
  messagesEl.innerHTML = "";
  for (const m of messages) messagesEl.append(renderMessageNode(m).wrap);
  scrollToBottom();
}

function renderMessageNode(m) {
  const wrap = el("div", `msg msg--${m.role}`);
  const label = el("div", "msg__role");
  label.textContent = m.role === "user" ? "You" : "Assistant";
  wrap.append(label);

  if (m.role === "assistant" && Array.isArray(m.tools)) {
    for (const t of m.tools) wrap.append(buildToolCard(t).card);
  }

  const bubble = el("div", "bubble");
  bubble.textContent = m.text || "";
  wrap.append(bubble);
  return { wrap, bubble };
}

function buildToolCard(t) {
  const card = el("div", "tool");
  card.dataset.callId = t.callId;

  const head = el("div", "tool__head");
  head.innerHTML = `
    <span class="tool__icon">🔧</span>
    <span class="tool__name"></span>
    <span class="tool__spinner"></span>
    <span class="tool__status"></span>
    <span class="tool__caret" aria-hidden="true">▾</span>`;
  head.querySelector(".tool__name").textContent = t.toolName || "";
  head.addEventListener("click", () => card.classList.toggle("collapsed"));

  const body = el("div", "tool__body");
  body.innerHTML = `
    <div><div class="tool__label">Arguments</div><pre class="tool__args"></pre></div>
    <div class="tool__result-wrap" hidden>
      <div class="tool__label">Result</div><pre class="tool__result"></pre>
    </div>`;

  card.append(head, body);
  const refs = {
    card,
    statusEl: head.querySelector(".tool__status"),
    argsPre: body.querySelector(".tool__args"),
    resultWrap: body.querySelector(".tool__result-wrap"),
    resultPre: body.querySelector(".tool__result"),
  };
  applyToolState(refs, t);
  return refs;
}

function applyToolState(refs, t) {
  refs.card.dataset.status = t.status || "running";
  refs.argsPre.textContent = t.args || "";
  if (t.status === "done") {
    refs.statusEl.textContent = "done";
    refs.statusEl.dataset.status = "done";
    refs.card.classList.add("collapsed");
  } else {
    refs.statusEl.textContent = "running…";
    refs.statusEl.dataset.status = "running";
  }
  if (t.result != null && t.result !== "") {
    refs.resultWrap.hidden = false;
    refs.resultPre.textContent = formatResult(t.result);
  }
}

function formatResult(result) {
  if (typeof result === "string") return result;
  try {
    return JSON.stringify(result, null, 2);
  } catch {
    return String(result);
  }
}

// ---- sending + streaming ----------------------------------------------------

async function send(text) {
  const userMsg = { role: "user", text };
  messages.push(userMsg);
  messagesEl.append(renderMessageNode(userMsg).wrap);

  const conv = convs.find((c) => c.id === activeId);
  if (conv && (!conv.title || conv.title === "New chat")) {
    conv.title = text.length > 40 ? text.slice(0, 40) + "…" : text;
  }
  persistActive();
  scrollToBottom();

  const asstMsg = { role: "assistant", text: "", tools: [] };
  messages.push(asstMsg);
  const asst = renderMessageNode(asstMsg);
  messagesEl.append(asst.wrap);
  const toolRefs = new Map(); // callId -> { refs, model }
  scrollToBottom();

  let res;
  try {
    res = await fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, conversationId: activeId }),
    });
  } catch (e) {
    asstMsg.text = `[Network error: ${e.message}]`;
    asst.bubble.textContent = asstMsg.text;
    persistActive();
    return;
  }
  if (!res.ok || !res.body) {
    asstMsg.text = `[HTTP ${res.status}]`;
    asst.bubble.textContent = asstMsg.text;
    persistActive();
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      handleFrame(parseFrame(raw), asstMsg, asst, toolRefs);
    }
  }
  persistActive();
}

function parseFrame(raw) {
  let event = "message";
  const dataLines = [];
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  let data = {};
  try {
    data = JSON.parse(dataLines.join("\n") || "{}");
  } catch {
    /* ignore malformed */
  }
  return { event, data };
}

function handleFrame({ event, data }, asstMsg, asst, toolRefs) {
  switch (event) {
    case "text_delta":
      asstMsg.text += data.delta || "";
      asst.bubble.textContent = asstMsg.text;
      scrollToBottom();
      break;

    case "tool_call_start": {
      const model = {
        callId: data.callId,
        toolName: data.toolName,
        args: "",
        result: null,
        status: "running",
      };
      asstMsg.tools.push(model);
      const refs = buildToolCard(model);
      asst.wrap.insertBefore(refs.card, asst.bubble);
      toolRefs.set(data.callId, { refs, model });
      scrollToBottom();
      break;
    }

    case "tool_call_args_delta": {
      const e = toolRefs.get(data.callId);
      if (e) {
        e.model.args += data.delta || "";
        e.refs.argsPre.textContent = e.model.args;
      }
      break;
    }

    case "tool_call_args_done": {
      const e = toolRefs.get(data.callId);
      if (e) {
        e.model.args = data.arguments || e.model.args;
        e.refs.argsPre.textContent = e.model.args;
      }
      break;
    }

    case "tool_call_result": {
      const e = toolRefs.get(data.callId);
      if (e) {
        e.model.result = data.result;
        e.model.status = "done";
        applyToolState(e.refs, e.model);
        persistActive();
        scrollToBottom();
      }
      break;
    }

    case "error":
      asstMsg.text += (asstMsg.text ? "\n" : "") + `[Error: ${data.message || "unknown"}]`;
      asst.bubble.textContent = asstMsg.text;
      persistActive();
      break;

    case "done":
      persistActive();
      break;
  }
}

// ---- input wiring -----------------------------------------------------------

function setBusy(b) {
  busy = b;
  sendEl.disabled = b;
  inputEl.disabled = b;
  newChatBtn.disabled = b;
  if (!b) inputEl.focus();
}

formEl.addEventListener("submit", (e) => {
  e.preventDefault();
  if (busy) return;
  const text = inputEl.value.trim();
  if (!text) return;
  inputEl.value = "";
  autoSize();
  setBusy(true);
  send(text).finally(() => setBusy(false));
});

newChatBtn.addEventListener("click", () => {
  if (!busy) newConversation();
});

fabEl.addEventListener("click", openPanel);
closeBtn.addEventListener("click", closePanel);

resizerEl.addEventListener("pointerdown", beginResize);
resizerEl.addEventListener("pointermove", moveResize);
resizerEl.addEventListener("pointerup", endResize);
resizerEl.addEventListener("pointercancel", endResize);
resizerEl.addEventListener("dblclick", () => {
  applyPanelWidth(380);
  localStorage.setItem(LS.panelWidth, "380");
});

// Keep the panel width within bounds when the window is resized.
window.addEventListener("resize", () => {
  const cur = parseInt(
    getComputedStyle(document.documentElement).getPropertyValue("--panel-width"),
    10
  );
  if (cur) applyPanelWidth(cur);
});

historyBtn.addEventListener("click", (e) => {
  e.stopPropagation();
  toggleHistory();
});

// Close the history popover when clicking outside it.
document.addEventListener("click", (e) => {
  if (!historyEl.hidden && !historyEl.contains(e.target) && e.target !== historyBtn) {
    closeHistory();
  }
});

// Escape closes the history popover first, then the panel.
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!historyEl.hidden) closeHistory();
  else if (panelEl.classList.contains("open")) closePanel();
});

inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    formEl.requestSubmit();
  }
});

function autoSize() {
  inputEl.style.height = "auto";
  inputEl.style.height = Math.min(inputEl.scrollHeight, 140) + "px";
}
inputEl.addEventListener("input", autoSize);

// ---- init -------------------------------------------------------------------

function init() {
  // Restore saved panel width before showing anything.
  const savedWidth = parseInt(localStorage.getItem(LS.panelWidth), 10);
  if (savedWidth) applyPanelWidth(savedWidth);

  convs = readJSON(LS.convs, []);
  activeId = localStorage.getItem(LS.active);
  if (!convs.length) {
    newConversation();
  } else {
    if (!activeId || !convs.find((c) => c.id === activeId)) activeId = convs[0].id;
    setActive(activeId);
  }

  // Start closed (FAB only); reopen if it was open last time.
  if (localStorage.getItem(LS.panelOpen) === "1") openPanel();
}

init();
