"""Offline test for durable conversation history (no Azure credentials required).

Exercises FileHistoryProvider directly to prove per-conversation persistence and
isolation. Run with:  uv run python test_persistence.py
"""

from __future__ import annotations

import asyncio
import tempfile

from agent_framework import FileHistoryProvider, Message


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        history = FileHistoryProvider(tmp)
        conv = "conv-abc"

        # Empty to start.
        assert await history.get_messages(conv) == [], "expected no history yet"

        # Save a turn.
        await history.save_messages(
            conv,
            [Message("user", ["What is the health of api-service?"]), Message("assistant", ["It's healthy."])],
        )

        # A fresh provider instance (simulating a server restart) still sees it.
        reopened = FileHistoryProvider(tmp)
        msgs = await reopened.get_messages(conv)
        assert len(msgs) == 2, f"expected 2 persisted messages, got {len(msgs)}"
        assert msgs[0].text == "What is the health of api-service?", msgs[0].text
        assert msgs[1].text == "It's healthy.", msgs[1].text

        # A different conversation id is isolated.
        assert await reopened.get_messages("conv-other") == [], "conversations must be isolated"

    print("All persistence tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
