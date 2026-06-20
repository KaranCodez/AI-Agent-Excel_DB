"""Chainlit front door for Lumen.

Spins up an agent per chat session, streams its answer token-by-token, and shows
a shimmering status line while tools are running. Importing voice_endpoint wires
up the speech-to-text route.
"""

import asyncio

import chainlit as cl

from engine.agent_factory import CHAT_BACKEND, assemble_agent, extract_text
from engine.sheet_loader import load_roadmap
import engine.voice_endpoint  # noqa: F401 — import registers POST /api/voice

# Friendly status text shown per tool while we wait for the answer.
STATUS_BY_TOOL = {
    "lookup_name": "Resolving the name",
    "execute_sql": "Reading the roadmap",
}


def _glow(text: str) -> str:
    return f'<span class="status-glow">{text}</span>'


@cl.on_chat_start
async def start():
    try:
        frame = await asyncio.to_thread(load_roadmap)
        count = len(frame)
    except Exception as err:
        await cl.Message(content=f"⚠️ Couldn't load the roadmap: {err}").send()
        return

    cl.user_session.set("agent", await asyncio.to_thread(assemble_agent))

    await cl.Message(
        content=(
            f"Hey — I'm **Lumen**, your copilot for the **delivery roadmap** "
            f"({count} initiatives). Model: `{CHAT_BACKEND}`.\n\n"
            "A few things you could ask:\n"
            "- *What's slipping right now, and what's the holdup?*\n"
            "- *Anything shipping before month-end?*\n"
            "- *HDFC Bank ka update kya hai?*\n\n"
            "_Type `sync` to pull the latest from the sheet._"
        )
    ).send()


@cl.on_message
async def handle(message: cl.Message):
    agent = cl.user_session.get("agent")
    if agent is None:
        await cl.Message(
            content="Session isn't ready yet — reload the page to begin a new chat."
        ).send()
        return

    if message.content.strip().lower() == "sync":
        await asyncio.to_thread(load_roadmap, True)
        await cl.Message(content="✅ Synced — latest data is loaded.").send()
        return

    reply = cl.Message(content="")
    await reply.send()

    shown_status = None

    async def show_status(label: str):
        nonlocal shown_status
        if label != shown_status:
            shown_status = label
            reply.content = _glow(label)
            await reply.update()

    await show_status("Working it out")

    captured_result = None
    streaming = False
    tool_ids = set()
    tool_count = 0

    try:
        async for event in agent.stream_async(message.content):
            if "data" in event:
                if not streaming:
                    streaming = True
                    reply.content = ""
                    await reply.update()
                await reply.stream_token(event["data"])

            elif "current_tool_use" in event and not streaming:
                call = event["current_tool_use"]
                tid, tname = call.get("toolUseId"), call.get("name")
                if tid and tname and tid not in tool_ids:
                    tool_ids.add(tid)
                    tool_count += 1
                    await show_status(STATUS_BY_TOOL.get(tname, "On it"))

            elif "start" in event and tool_count and not streaming:
                await show_status("Wrapping up — reading the results")

            elif "result" in event:
                captured_result = event["result"]
    except Exception as err:
        if not streaming:
            reply.content = ""
        await reply.stream_token(f"\n\nHmm, that didn't work: {err}")

    if not streaming and captured_result is not None:
        reply.content = extract_text(captured_result)

    await reply.update()
