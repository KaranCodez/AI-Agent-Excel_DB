"""HTTP route that accepts recorded audio and returns its transcript.

The browser (public/voice_input.js) records audio and POSTs the raw bytes to
``/api/voice``. We transcribe on the server (where the key lives) and return
plain text, which the frontend drops into the composer for the user to send.

Importing this module is what registers the route, so it's imported once for
its side effect from web.py.
"""

import asyncio
import logging

from chainlit.server import app
from fastapi import Request
from fastapi.responses import JSONResponse

from engine.transcriber import speech_to_text

log = logging.getLogger("voice_endpoint")

# Bounce oversized uploads early (Groq caps audio at 25 MB).
_SIZE_LIMIT = 25 * 1024 * 1024


@app.post("/api/voice")
async def voice_route(request: Request):
    """Accept raw audio bytes; respond with {"text": "..."}."""
    audio = await request.body()

    if not audio:
        return JSONResponse({"error": "No audio received."}, status_code=400)

    if len(audio) > _SIZE_LIMIT:
        return JSONResponse(
            {"error": "Recording too long. Keep it under ~25 MB."},
            status_code=413,
        )

    mime = request.headers.get("content-type", "audio/webm")

    try:
        # Blocking network call — offload it so the event loop stays responsive.
        text = await asyncio.to_thread(speech_to_text, audio, mime)
    except Exception as err:  # noqa: BLE001 - report a clean message to the UI
        log.exception("Transcription failed")
        return JSONResponse({"error": f"Transcription failed: {err}"}, status_code=500)

    return JSONResponse({"text": text})
