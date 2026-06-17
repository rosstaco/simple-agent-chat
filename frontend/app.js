// Minimal streaming chat client.
// POSTs to the Python backend and parses Server-Sent Events from the response
// body (fetch + ReadableStream — EventSource can't POST a JSON body).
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

function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function addMessage(role) {
  const wrap = document.createElement("div");
  wrap.className = `msg msg--${role}`;
  const label = document.createElement("div");
  label.className = "msg__role";
  label.textContent = role === "user" ? "You" : "Assistant";
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  wrap.append(label, bubble);
  messagesEl.append(wrap);
  scrollToBottom();
  return { wrap, bubble };
}

// Tool-call card, keyed by callId, inserted before the assistant bubble.
function makeToolCard(assistantWrap, callId, toolName) {
  const card = document.createElement("div");
  card.className = "tool";
  card.dataset.status = "running";
  card.dataset.callId = callId;

  const head = document.createElement("div");
  head.className = "tool__head";
  head.innerHTML = `
    <span class="tool__icon">🔧</span>
    <span class="tool__name">${escapeHtml(toolName)}</span>
    <span class="tool__spinner"></span>
    <span class="tool__status" data-status="running">running…</span>
    <span class="tool__caret" aria-hidden="true">▾</span>`;
  head.addEventListener("click", () => card.classList.toggle("collapsed"));

  const body = document.createElement("div");
  body.className = "tool__body";
  body.innerHTML = `
    <div>
      <div class="tool__label">Arguments</div>
      <pre class="tool__args"></pre>
    </div>
    <div class="tool__result-wrap" hidden>
      <div class="tool__label">Result</div>
      <pre class="tool__result"></pre>
    </div>`;

  card.append(head, body);
  // Insert the card just before the assistant bubble so tools appear inline.
  assistantWrap.insertBefore(card, assistantWrap.querySelector(".bubble"));
  scrollToBottom();
  return card;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );
}

async function send(message) {
  addMessage("user").bubble.textContent = message;
  const assistant = addMessage("assistant");
  const tools = new Map(); // callId -> { card, args }

  let res;
  try {
    res = await fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
  } catch (e) {
    assistant.bubble.innerHTML = `<span class="error">Network error: ${escapeHtml(e.message)}</span>`;
    return;
  }

  if (!res.ok || !res.body) {
    assistant.bubble.innerHTML = `<span class="error">HTTP ${res.status}</span>`;
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE frames are separated by a blank line.
    let idx;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      handleFrame(parseFrame(raw), assistant, tools);
    }
  }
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

function handleFrame({ event, data }, assistant, tools) {
  switch (event) {
    case "text_delta":
      assistant.bubble.textContent += data.delta || "";
      scrollToBottom();
      break;

    case "tool_call_start": {
      const card = makeToolCard(assistant.wrap, data.callId, data.toolName);
      tools.set(data.callId, { card, args: "" });
      break;
    }

    case "tool_call_args_delta": {
      const t = tools.get(data.callId);
      if (t) {
        t.args += data.delta || "";
        t.card.querySelector(".tool__args").textContent = t.args;
      }
      break;
    }

    case "tool_call_args_done": {
      const t = tools.get(data.callId);
      if (t) t.card.querySelector(".tool__args").textContent = data.arguments || t.args;
      break;
    }

    case "tool_call_result": {
      const t = tools.get(data.callId);
      if (t) {
        t.card.dataset.status = "done";
        const status = t.card.querySelector(".tool__status");
        status.textContent = "done";
        status.dataset.status = "done";
        const wrap = t.card.querySelector(".tool__result-wrap");
        wrap.hidden = false;
        wrap.querySelector(".tool__result").textContent = formatResult(data.result);
        // Auto-collapse once the tool call is finished (click the header to expand).
        t.card.classList.add("collapsed");
        scrollToBottom();
      }
      break;
    }

    case "error":
      assistant.bubble.innerHTML += `<span class="error">${escapeHtml(data.message || "Error")}</span>`;
      break;

    case "done":
      setBusy(false);
      break;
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

function setBusy(busy) {
  sendEl.disabled = busy;
  inputEl.disabled = busy;
  if (!busy) inputEl.focus();
}

formEl.addEventListener("submit", (e) => {
  e.preventDefault();
  const message = inputEl.value.trim();
  if (!message) return;
  inputEl.value = "";
  autoSize();
  setBusy(true);
  send(message).finally(() => setBusy(false));
});

// Enter to send, Shift+Enter for newline; textarea auto-grows.
inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    formEl.requestSubmit();
  }
});
function autoSize() {
  inputEl.style.height = "auto";
  inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
}
inputEl.addEventListener("input", autoSize);
inputEl.focus();
