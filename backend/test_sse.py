"""Offline tests for the SSE mapping logic (no Azure credentials required).

Run with:  uv run python test_sse.py
"""

from __future__ import annotations

from agent_framework import Content

from app import content_to_frames


def _run(contents: list[Content]) -> list[tuple[str, dict]]:
    pending: dict[str, dict[str, str]] = {}
    frames: list[tuple[str, dict]] = []
    for c in contents:
        frames.extend(content_to_frames(c, pending))
    return frames


def test_text_delta() -> None:
    frames = _run([Content(type="text", text="Hello ")])
    assert frames == [("text_delta", {"delta": "Hello "})], frames


def test_function_call_streamed_then_result() -> None:
    frames = _run(
        [
            Content(type="function_call", call_id="c1", name="get_service_health", arguments='{"service'),
            Content(type="function_call", call_id="c1", arguments='_name":"api"}'),
            Content(type="function_result", call_id="c1", result="Service 'api' is Healthy."),
        ]
    )
    events = [e for e, _ in frames]
    assert events == [
        "tool_call_start",
        "tool_call_args_delta",
        "tool_call_args_delta",
        "tool_call_args_done",
        "tool_call_result",
    ], events
    assert frames[0][1] == {"callId": "c1", "toolName": "get_service_health"}
    assert frames[3][1] == {"callId": "c1", "arguments": '{"service_name":"api"}'}
    assert frames[4][1] == {
        "callId": "c1",
        "toolName": "get_service_health",
        "result": "Service 'api' is Healthy.",
    }


def test_hosted_tool_call() -> None:
    frames = _run(
        [
            Content(type="search_tool_call", call_id="s1", tool_name="web_search", arguments={"q": "x"}),
            Content(type="search_tool_result", call_id="s1", result="3 results"),
        ]
    )
    events = [e for e, _ in frames]
    assert events == ["tool_call_start", "tool_call_args_done", "tool_call_result"], events
    assert frames[0][1]["toolName"] == "web_search"
    assert frames[2][1]["result"] == "3 results"


if __name__ == "__main__":
    test_text_delta()
    test_function_call_streamed_then_result()
    test_hosted_tool_call()
    print("All SSE mapping tests passed.")
