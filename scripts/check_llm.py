"""
scripts/check_llm.py — Smoke-test the configured LLM.

Sends "Reply with OK" to the model and prints the reply.
On failure, prints the exception class, HTTP status code (if any), and
exception message. The API key is NEVER printed.

Usage:
    python scripts/check_llm.py
"""
from __future__ import annotations

import sys
import os

# Allow running from the project root without installing the package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings  # noqa: E402  (import after sys.path fix)

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402


def main() -> None:
    print(f"Model: {settings.llm_model}")
    print("Sending: 'Reply with OK'")

    client = genai.Client(api_key=settings.gemini_api_key)
    try:
        response = client.models.generate_content(
            model=settings.llm_model,
            contents=[types.Part.from_text(text="Reply with OK")],
            config=types.GenerateContentConfig(temperature=0),
        )
        print(f"Response: {response.text}")
    except Exception as exc:
        exc_class = type(exc).__name__
        http_status: int | None = None
        for attr in ("status_code", "code", "status"):
            val = getattr(exc, attr, None)
            if isinstance(val, int):
                http_status = val
                break
        status_part = f" (HTTP {http_status})" if http_status is not None else ""
        # Print class + status + message; never print the key
        print(f"ERROR: {exc_class}{status_part}: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
