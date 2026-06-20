"""Assembles the Strands agent: model + system prompt + tools.

LiteLLM is the single gateway in front of both Groq and OpenAI, so swapping
providers is just an env flag (LLM_BACKEND) — no code change.
"""

import os

import litellm
from dotenv import load_dotenv
from strands import Agent
from strands.models.litellm import LiteLLMModel

from engine.instructions import compose_instructions
from engine.query_engine import describe_table
from engine.toolkit import execute_sql, lookup_name

# Quietly discard params a given provider doesn't understand.
litellm.drop_params = True

load_dotenv(override=True)

CHAT_BACKEND = os.getenv("LLM_BACKEND", "groq").lower()


def build_llm() -> LiteLLMModel:
    """Construct the LiteLLM-wrapped model for the configured backend."""
    settings = {"temperature": 0.0, "num_retries": 3}

    if CHAT_BACKEND == "openai":
        name = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o")
        identifier = f"openai/{name}"
        settings["api_key"] = os.getenv("OPENAI_API_KEY")
        settings["api_base"] = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        # Reasoning-style models reject a custom temperature; let them default.
        if name.startswith(("gpt-5", "o1", "o3", "o4")):
            settings.pop("temperature", None)
    else:
        name = os.getenv("GROQ_CHAT_MODEL", "llama-3.3-70b-versatile")
        identifier = f"groq/{name}"
        settings["api_key"] = os.getenv("GROQ_API_KEY")

    return LiteLLMModel(model_id=identifier, params=settings)


def assemble_agent() -> Agent:
    """Build a ready-to-run agent wired with the live schema and tools."""
    prompt = compose_instructions(describe_table())
    return Agent(
        model=build_llm(),
        system_prompt=prompt,
        tools=[execute_sql, lookup_name],
        callback_handler=None,
    )


def extract_text(result) -> str:
    """Pull the plain-text answer out of a non-streamed agent result."""
    try:
        blocks = result.message.get("content", [])
        chunks = [b["text"] for b in blocks if isinstance(b, dict) and "text" in b]
        return "\n".join(chunks).strip() or str(result)
    except Exception:
        return str(result)
