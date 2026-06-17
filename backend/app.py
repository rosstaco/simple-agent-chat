"""Aspire-style streaming chat backend.

A Microsoft Agent Framework (MAF) agent backed by an Azure AI Foundry model,
exposed to a JavaScript frontend over Server-Sent Events (SSE). Streamed text
and tool-call activity are mapped onto a stable SSE frame schema so the frontend
can render live tokens and tool-call cards (like the .NET Aspire dashboard chat).

Auth: DefaultAzureCredential / AzureCliCredential (`az login`) — no API keys.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

from agent_framework import Agent, AgentSession, Content, FileHistoryProvider
from agent_framework.foundry import FoundryChatClient
from azure.identity import AzureCliCredential, DefaultAzureCredential
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from tools import TOOLS

load_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

# Durable per-conversation agent memory. One JSON Lines file per conversation id,
# loaded before each run and saved after, keyed by AgentSession.session_id.
SESSIONS_DIR = os.environ.get("SESSIONS_DIR", str(Path(__file__).resolve().parent / ".sessions"))
HISTORY = FileHistoryProvider(SESSIONS_DIR)

INSTRUCTIONS = (
    "You are an Aspire-style dashboard assistant that helps a developer diagnose "
    "and understand their distributed application. Use the available tools to look "
    "up service health and resource metrics when they are relevant to the question. "
    "Be concise and practical."
)

_agent: Agent | None = None


def get_agent() -> Agent:
    """Build the MAF agent lazily on first use (so the server can start without creds)."""
    global _agent
    if _agent is None:
        endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
        if not endpoint:
            raise RuntimeError(
                "FOUNDRY_PROJECT_ENDPOINT is not set. Run `just setup` (or the Foundry "
                "discovery helper) to create backend/.env, and run `az login`."
            )
        # AzureCliCredential is best for local dev (`az login`). In production prefer a
        # specific credential (e.g. ManagedIdentityCredential) to avoid probing latency.
        credential = (
            DefaultAzureCredential()
            if os.environ.get("USE_DEFAULT_CREDENTIAL")
            else AzureCliCredential()
        )
        _agent = Agent(
            client=FoundryChatClient(
                project_endpoint=endpoint,
                model=os.environ.get("FOUNDRY_MODEL", "gpt-4o"),
                credential=credential,
            ),
            name="AspireStyleAssistant",
            instructions=INSTRUCTIONS,
            tools=TOOLS,
            context_providers=[HISTORY],
        )
    return _agent


# --------------------------------------------------------------------------- #
# SSE frame schema (kept stable so the JS frontend never has to change):
#   response_start        {}
#   text_delta            {delta}
#   text_done             {}
#   tool_call_start       {callId, toolName}
#   tool_call_args_delta  {callId, delta}
#   tool_call_args_done   {callId, arguments}
#   tool_call_result      {callId, toolName, result}
#   done                  {}
#   error                 {message}
# --------------------------------------------------------------------------- #


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _args_to_str(args: Any) -> str:
    if args is None:
        return ""
    if isinstance(args, str):
        return args
    return json.dumps(args)


def _result_to_str(result: Any) -> str:
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)


def content_to_frames(
    content: Content, pending: dict[str, dict[str, str]]
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Map one MAF ``Content`` item to zero or more SSE (event, data) frames.

    ``pending`` tracks in-flight tool calls by call_id so we can accumulate
    streamed argument fragments and emit a final ``tool_call_args_done``.
    """
    ctype = content.type

    if ctype == "text":
        if content.text:
            yield "text_delta", {"delta": content.text}
        return

    # Local Python function tools (auto-executed by MAF).
    if ctype == "function_call":
        call_id = content.call_id or ""
        fragment = _args_to_str(content.arguments)
        if call_id not in pending:
            pending[call_id] = {"toolName": content.name or "", "args": ""}
            yield "tool_call_start", {"callId": call_id, "toolName": content.name or ""}
        pending[call_id]["args"] += fragment
        if fragment:
            yield "tool_call_args_delta", {"callId": call_id, "delta": fragment}
        return

    if ctype == "function_result":
        call_id = content.call_id or ""
        info = pending.pop(call_id, {})
        if info:
            yield "tool_call_args_done", {"callId": call_id, "arguments": info.get("args", "")}
        yield "tool_call_result", {
            "callId": call_id,
            "toolName": info.get("toolName", ""),
            "result": _result_to_str(content.result),
        }
        return

    # Foundry server-side hosted tools (web search, code interpreter, mcp, image gen).
    if ctype.endswith("_tool_call"):
        call_id = content.call_id or ""
        tool_name = content.tool_name or ctype[: -len("_tool_call")]
        args = _args_to_str(content.arguments) or "{}"
        if call_id not in pending:
            pending[call_id] = {"toolName": tool_name, "args": args}
            yield "tool_call_start", {"callId": call_id, "toolName": tool_name}
        yield "tool_call_args_done", {"callId": call_id, "arguments": args}
        return

    if ctype.endswith("_tool_result"):
        call_id = content.call_id or ""
        info = pending.pop(call_id, {})
        result = content.result if content.result is not None else content.outputs
        yield "tool_call_result", {
            "callId": call_id,
            "toolName": info.get("toolName", ctype[: -len("_tool_result")]),
            "result": _result_to_str(result),
        }
        return


async def stream_chat(user_message: str, conversation_id: str) -> AsyncIterator[str]:
    pending: dict[str, dict[str, str]] = {}
    yield _sse("response_start", {})
    try:
        agent = get_agent()
        # AgentSession ties this turn to durable history for the conversation.
        session = AgentSession(session_id=conversation_id)
        async for update in agent.run(user_message, stream=True, session=session):
            for content in update.contents or []:
                for event, data in content_to_frames(content, pending):
                    yield _sse(event, data)

        # Flush any tool calls that never produced a result (defensive).
        for call_id, info in pending.items():
            yield _sse("tool_call_args_done", {"callId": call_id, "arguments": info.get("args", "")})

        yield _sse("text_done", {})
        yield _sse("done", {})
    except Exception as exc:  # noqa: BLE001 - surface any failure to the client
        yield _sse("error", {"message": str(exc)})


# --------------------------------------------------------------------------- #
# HTTP app
# --------------------------------------------------------------------------- #


class ChatRequest(BaseModel):
    message: str
    conversationId: str = "default"


app = FastAPI(title="Aspire-style Foundry Chat")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # dev only; tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "agentConfigured": bool(os.environ.get("FOUNDRY_PROJECT_ENDPOINT")),
    }


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    return StreamingResponse(
        stream_chat(req.message, req.conversationId),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.delete("/chat/{conversation_id}")
def delete_chat(conversation_id: str) -> dict[str, Any]:
    """Best-effort removal of a conversation's server-side history file."""
    removed = False
    try:
        path_fn = getattr(HISTORY, "_session_file_path", None)
        if path_fn is not None:
            path = path_fn(conversation_id)
            if path.exists():
                path.unlink()
                removed = True
    except Exception:  # noqa: BLE001 - deletion is best-effort
        pass
    return {"deleted": removed}


# Serve the static frontend at "/" (declared last so the API routes win).
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
