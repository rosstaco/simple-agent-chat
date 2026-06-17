# Backend — MAF + Azure AI Foundry, FastAPI SSE

Python backend that runs a Microsoft Agent Framework agent against an Azure AI
Foundry model and streams the response to the browser as Server-Sent Events.

## Requirements

- [uv](https://docs.astral.sh/uv/) (Python project + venv manager)
- An Azure AI Foundry project with a model deployment (e.g. `gpt-4o`)
- `az login` with an identity that has the **Azure AI Developer** role on the project

## Setup & run

```bash
uv sync                       # install pinned deps into .venv
cp .env.example .env          # fill in FOUNDRY_PROJECT_ENDPOINT + FOUNDRY_MODEL
az login
uv run uvicorn app:app --reload --port 8000
```

The server serves the API and mounts the static `../frontend` at `/`, so the
whole app is at <http://localhost:8000>.

Production (no reload, multiple workers):

```bash
uv run uvicorn app:app --host 0.0.0.0 --port 8000 --workers 2
```

## Environment variables

| Var | Required | Description |
|---|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | yes | `https://<project>.services.ai.azure.com` (Foundry portal -> Overview -> Endpoint) |
| `FOUNDRY_MODEL` | no | Model deployment name (default `gpt-4o`) |
| `USE_DEFAULT_CREDENTIAL` | no | Set to `1` to use `DefaultAzureCredential` (managed identity) instead of `AzureCliCredential` |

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
`content_to_frames()` in `app.py` and is covered by `test_sse.py`.

## Tools

Local function tools are defined in `tools.py` with the `@tool` decorator and
passed to the agent. MAF auto-executes them and surfaces both the call and the
result in the stream. To use Foundry **hosted** tools (web search, code
interpreter, file search) instead, add them via `FoundryChatClient` factory
methods — the SSE mapper already handles their `*_tool_call` / `*_tool_result`
content types.

## Tests

```bash
uv run python test_sse.py     # offline; verifies the SSE mapping, no Azure needed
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
