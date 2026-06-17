# copilot-sdk-js-chat

An Aspire-dashboard-style **streaming chat**: a vanilla-JS frontend that renders
live tokens and **tool-call cards**, backed by a **Python** server using the
**Microsoft Agent Framework (MAF)** with an **Azure AI Foundry** model.

```
Browser (vanilla JS)  ──fetch + SSE──►  Python FastAPI server  ──►  MAF Agent  ──►  Azure AI Foundry
  app.js renders text                    /chat/stream emits          FoundryChatClient    (gpt-4o, tools)
  deltas + tool-call cards               stable SSE frames           auto tool loop
```

- **Auth:** `az login` (AzureCliCredential) locally, DefaultAzureCredential / managed identity in prod. **No API keys.**
- **Tool calls** (local Python functions and Foundry hosted tools) stream through to the UI as cards showing name, arguments, and result.

## Layout

```
backend/    Python (uv) — MAF agent + FastAPI SSE endpoint
frontend/   Static JS UI (served by the backend at /)
```

## Quick start

```bash
# 1. Backend deps (uv)
cd backend
uv sync

# 2. Configure Foundry + sign in
cp .env.example .env        # edit FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL
az login                    # the signed-in identity needs the Azure AI Developer role on the project

# 3. Run (serves the API *and* the frontend)
uv run uvicorn app:app --reload --port 8000

# 4. Open the UI
open http://localhost:8000
```

See [`backend/README.md`](backend/README.md) for details, the SSE contract, and troubleshooting.

## Dev Container

`.devcontainer/` provides an **Ubuntu Noble (24.04)** environment with everything needed:

- **uv** — required (Python backend; installed via Astral's official script)
- **Node LTS** — optional for running (the frontend is static HTML/JS served by the
  backend), included for JS tooling / an alternate dev server
- **Azure CLI** — so `az login` works inside the container for credential auth

On create it runs `uv sync --project backend --locked`. After the container starts:

```bash
cd backend && cp .env.example .env   # fill in your Foundry endpoint
az login
uv run uvicorn app:app --reload --port 8000   # forwarded on port 8000
```

