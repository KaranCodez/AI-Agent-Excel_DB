"""Server-side audio -> text.

Groq and OpenAI both expose the same OpenAI-style transcription endpoint, so a
single ``openai`` client handles both — we only swap the base URL + key. Pick
the provider with one env flag, no code change:

    VOICE_BACKEND=groq    -> whisper-large-v3-turbo   (free tier, default)
    VOICE_BACKEND=openai  -> gpt-4o-mini-transcribe

We deliberately bypass LiteLLM here: litellm.transcription has a habit of
dropping the key on the audio endpoint and 401-ing, whereas the raw SDK is
dependable. Keys live only on the server — the browser ships raw bytes to our
own route (see voice_endpoint.py) and never sees a credential.
"""

import io
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(override=True)

VOICE_BACKEND = os.getenv("VOICE_BACKEND", "groq").lower()

GROQ_AUDIO_URL = "https://api.groq.com/openai/v1"
OPENAI_AUDIO_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

# Whisper/OpenAI sniff the format from the filename, so map MIME -> extension.
_MIME_EXTENSIONS = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/flac": "flac",
}


def _client_for_backend() -> tuple[OpenAI, str]:
    """Return a configured client + model id for the selected backend."""
    if VOICE_BACKEND == "openai":
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=OPENAI_AUDIO_URL)
        return client, os.getenv("OPENAI_VOICE_MODEL", "gpt-4o-mini-transcribe")

    client = OpenAI(api_key=os.getenv("GROQ_API_KEY"), base_url=GROQ_AUDIO_URL)
    return client, os.getenv("GROQ_VOICE_MODEL", "whisper-large-v3-turbo")


def speech_to_text(audio: bytes, mime: str = "audio/webm") -> str:
    """Transcribe recorded audio bytes into text (stripped; '' if silent)."""
    if not audio:
        return ""

    client, model = _client_for_backend()

    # Browsers send things like "audio/webm;codecs=opus" — keep the base type.
    base = mime.split(";")[0].strip().lower()
    ext = _MIME_EXTENSIONS.get(base, "webm")
    name = f"audio.{ext}"

    stream = io.BytesIO(audio)
    stream.name = name  # the SDK reads .name to detect the format

    result = client.audio.transcriptions.create(
        model=model,
        file=(name, audio, base or "audio/webm"),
    )
    return (getattr(result, "text", "") or "").strip()
