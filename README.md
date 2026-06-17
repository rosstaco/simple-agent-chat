# Simple Agent Chat

A lightweight **chat sidebar panel** inspired by the Aspire Copilot Chat
experience: a vanilla-JS frontend that renders live tokens and **tool-call
cards**, backed by a **Python** server using the **Microsoft Agent Framework
(MAF)** with an **Azure AI Foundry** model. Designed to dock into a dashboard.

```mermaid
flowchart LR
    browser["Browser<br/>vanilla JS"] -->|fetch + SSE| api["Python FastAPI server<br/>/chat/stream"]
    api -->|MAF agent call| client["FoundryChatClient<br/>(gpt-5.2, tools)"]
    client --> azure["Azure AI Foundry"]
```

- **Auth:** `az login` (AzureCliCredential) locally, DefaultAzureCredential / managed identity in prod. **No API keys.**
- **Tool calls** (local Python functions and Foundry hosted tools) stream through to the UI as cards showing name, arguments, and result.
- **Persistent, multi-conversation chat:** the browser (localStorage) keeps each
  conversation's transcript and resumes on reload; the server keeps the agent's
  memory per conversation (`FileHistoryProvider`), keyed by the same id. Switch or
  delete conversations from the panel's History popover.

## Layout

```mermaid
flowchart TB
    backend["backend/<br/>Python + FastAPI + MAF agent"]
    frontend["frontend/<br/>Static JS UI served at /"]
    backend --> frontend
```

## Quick start

To get started, you literally only need **one command**:

```bash
just run
```

That's it. :tada: On the first run, `just run` does everything for you:

1. **Signs you in** with `az login` (only if you aren't already)
2. **Discovers** your Azure AI Foundry accounts across every subscription *and*
   tenant you can access, lets you pick one, and writes `backend/.env`
3. **Installs** the Python dependencies
4. **Starts** the server (API *and* frontend) at <http://localhost:8000>

On every run after that, it skips the setup and goes straight to serving.

```bash
just open   # open the UI in your default browser
```

Prefer to do the one-time setup explicitly first? `just setup` runs steps 1-3
without starting the server.

Useful helpers:

- `just test` — run the offline SSE + persistence checks
- `just lint` / `just fmt` — lint and format the backend
- `just config` — show the current Foundry config
- `just clear-history` — wipe server-side conversation memory

The sections below cover the manual workflow, environment variables, the SSE
contract, and troubleshooting.

## Dev Container

`.devcontainer/` uses **devcontainer features** instead of a post-create install step:

- **Copilot CLI** — available immediately for local AI tooling
- **uv** — Python backend dependency management
- **Azure CLI** — so `az login` works inside the container for credential auth
- **just** — the recommended task runner for setup and local runs

No extra post-create install script is required. After the container starts, just
run:

```bash
just run   # forwarded on port 8000
```

If you prefer the manual path, see [Manual setup & run](#manual-setup--run) below.

## Requirements

- [uv](https://docs.astral.sh/uv/) (Python project + venv manager)
- An Azure AI Foundry project with a model deployment (e.g. `gpt-5.2`)
- `az login` with an identity that has the **Azure AI Developer** role on the project

## Manual setup & run

`just run` is the recommended path, but the equivalent manual commands are:

```bash
cd backend
uv sync
# Create .env with your Foundry values (or let the discovery helper write it):
#   FOUNDRY_PROJECT_ENDPOINT="https://<project>.services.ai.azure.com"
#   FOUNDRY_MODEL="gpt-5.2"
printf 'FOUNDRY_PROJECT_ENDPOINT="..."\nFOUNDRY_MODEL="gpt-5.2"\n' > .env
az login
uv run uvicorn app:app --reload --port 8000
```

The server serves the API and mounts the static `frontend/` at `/`, so the whole
app is at <http://localhost:8000>.

Production (no reload, multiple workers):

```bash
uv run uvicorn app:app --host 0.0.0.0 --port 8000 --workers 2
```

## Environment variables

| Var | Required | Description |
|---|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | yes | `https://<project>.services.ai.azure.com` (Foundry portal -> Overview -> Endpoint) |
| `FOUNDRY_MODEL` | no | Model deployment name (default `gpt-5.2`) |
| `USE_DEFAULT_CREDENTIAL` | no | Set to `1` to use `DefaultAzureCredential` (managed identity) instead of `AzureCliCredential` |
| `SESSIONS_DIR` | no | Directory for per-conversation history files (default `backend/.sessions`) |

## Persistence

Conversation memory is durable per conversation id:

- `POST /chat/stream` takes `{"message": "...", "conversationId": "..."}`. The id is
  used as the `AgentSession` id, and `FileHistoryProvider` stores one JSON Lines
  file per conversation under `SESSIONS_DIR`, so the agent remembers prior turns
  across requests and restarts.
- `DELETE /chat/{conversationId}` removes that conversation's server-side history
  file (best-effort).

The browser keeps the visible transcript in `localStorage` (and resumes it on
reload); the server only keeps the agent's memory. Both are keyed by the same id.

## SSE contract (server -> browser)

`POST /chat/stream` with `{"message": "..."}` returns `text/event-stream`:

| Event | Data | Frontend action |
|---|---|---|
| `response_start` | `{}` | start of a response |
| `text_delta` | `{delta}` | append streamed token to the assistant bubble |
| `text_done` | `{}` | text complete |
| `tool_call_start` | `{callId, toolName}` | create a tool-call card |
| `tool_call_args_delta` | `{callId, delta}` | append streamed JSON args |
| `tool_call_args_done` | `{callId, arguments}` | finalize args |
| `tool_call_result` | `{callId, toolName, result}` | fill the card's result, mark done |
| `done` | `{}` | re-enable the composer |
| `error` | `{message}` | show an error |

The mapping from MAF `Content` items to these frames lives in
`content_to_frames()` in `backend/app.py` and is covered by `backend/test_sse.py`.

## Tools

Local function tools are defined in `backend/tools.py` with the `@tool` decorator
and passed to the agent. MAF auto-executes them and surfaces both the call and the
result in the stream. To use Foundry **hosted** tools (web search, code
interpreter, file search) instead, add them via `FoundryChatClient` factory
methods — the SSE mapper already handles their `*_tool_call` / `*_tool_result`
content types.

## Tests

```bash
just test   # runs both checks below

# or individually, from backend/
uv run python test_sse.py          # SSE mapping (offline, no Azure needed)
uv run python test_persistence.py  # durable conversation history (offline)
```

## Notes / gotchas

- **Pin the MAF version.** `agent-framework-foundry` is pinned to `==1.8.1`; the
  framework moves fast and minor releases carry breaking changes. Read the
  [2026 upgrade guide](https://learn.microsoft.com/en-us/agent-framework/support/upgrade/python-2026-significant-changes)
  before bumping it.
- **Use `Agent(client=FoundryChatClient(...))`** (code-owned tools), not
  `FoundryAgent` (server-managed, locked definition).
- The agent is built lazily on the first chat request, so the server starts (and
  `/health` works) even without credentials configured.
- Keep `DefaultAzureCredential` server-side only — never ship Azure credentials
  to the browser.

