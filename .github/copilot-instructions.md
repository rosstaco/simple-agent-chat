# Copilot instructions for Simple Agent Chat

Streaming chat sidebar: a vanilla-JS frontend renders live tokens and tool-call
cards from a Python FastAPI backend that drives a Microsoft Agent Framework (MAF)
agent against an Azure AI Foundry model over Server-Sent Events (SSE).

## Commands

`uv` is the package manager; `just` is the task runner. Recipes live in `justfile`.

- **Run locally:** `just run` — one command that signs in (`az login` if needed),
  discovers/writes `backend/.env`, syncs deps, and serves API + frontend at
  http://localhost:8000. Manual equivalent: `cd backend && uv sync && uv run uvicorn app:app --reload --port 8000`.
- **Tests (offline, no Azure needed):** `just test` runs the SSE and persistence
  checks. These are **plain script-style tests** (`assert` + `if __name__ == "__main__"`),
  not pytest. Run a single one directly: `cd backend && uv run python test_sse.py`
  (or `test_persistence.py`). `test_foundry_discovery.py` is a `unittest` module
  that imports the `utils/` package, so run it under that env:
  `uv run --project utils/ python backend/test_foundry_discovery.py` (single case:
  `cd backend && uv run --project ../utils/ python -m unittest test_foundry_discovery.FoundryDiscoveryTests.test_normalize_account_maps_resource_graph_row`).
- **Lint / format:** `just lint` / `just fmt` (`uvx ruff check|format backend`).

## Architecture

Three independent parts; the backend serves the frontend statically at `/`.

- `backend/` — FastAPI app (`app.py`), MAF agent, function tools (`tools.py`).
- `frontend/` — vanilla JS/CSS/HTML, **no framework and no build step**.
- `utils/` — a *separate* uv/setuptools package (`foundry-discovery`) used only
  for onboarding (`uv run --project utils/ foundry_discovery`). It is never
  imported by the server; it has its own `pyproject.toml` and deps.

**The SSE frame schema is the contract between backend and frontend.** Backend
`content_to_frames()` maps MAF `Content` items → SSE events
(`text_delta`, `tool_call_start`, `tool_call_args_delta/done`, `tool_call_result`,
`done`, `error`); `frontend/app.js` consumes them. Changing streaming behavior
means updating this mapping on both sides — keep the schema stable. The frame
table is documented in `README.md` ("SSE contract").

**Frontend parses SSE manually** via `fetch()` + `res.body.getReader()` (a POST
body is required, so `EventSource` is not used).

**Persistence is two layers keyed by the same `conversationId`:** the browser
(`localStorage`) holds the visible transcript and resumes on reload; the server
holds the agent's memory via `FileHistoryProvider` (one JSONL file per
conversation under `SESSIONS_DIR`, default `backend/.sessions`). A turn is tied
to memory by passing `AgentSession(session_id=conversationId)` to `agent.run`.

**The agent is built lazily** in `get_agent()` on the first chat request, so the
server (and `/health`) start fine without credentials configured.

**Auth is Azure-credential only, never API keys.** `AzureCliCredential`
(`az login`) for local dev; set `USE_DEFAULT_CREDENTIAL=1` to use
`DefaultAzureCredential` (managed identity) in production. Keep credentials
server-side; never expose them to the browser.

## Conventions

- **MAF is pinned** to `agent-framework-foundry==1.8.1`. It moves fast with
  breaking minor releases — don't bump casually, and verify the API against the
  installed version rather than assuming.
- Use `Agent(client=FoundryChatClient(...))` (code-owned tools), **not**
  `FoundryAgent` (server-managed, locked definition).
- **Tools** are plain Python functions in `backend/tools.py`: decorate with
  `@tool(name=..., description=...)`, annotate params with
  `Annotated[type, Field(description=...)]`, and add them to the `TOOLS` list.
  MAF auto-executes them and surfaces the call + result in the stream.
- **`aiohttp` is an explicit backend dependency** (azure-core's async transport
  needs it and it is not pulled in transitively) — do not remove it.
- Python: `from __future__ import annotations`, full type hints, module
  docstrings. Each Python package (`backend/`, `utils/`) is its own uv project —
  run commands with `uv run --project <dir>` or from inside that directory.
