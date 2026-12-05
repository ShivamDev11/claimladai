#!/usr/bin/env python
"""
scripts/list_embedding_models.py — List Gemini models that support embeddings.

Prints model names whose supported_actions include "embedContent".
Never prints the API key.

Usage:
    python scripts/list_embedding_models.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import os


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY environment variable is not set.")
        print("Set it in your .env file or export it.")
        sys.exit(1)

    try:
        from google import genai
    except ImportError:
        print("Error: google-genai package is not installed.")
        print("Run: pip install google-genai")
        sys.exit(1)

    client = genai.Client(api_key=api_key)

    print("Gemini models supporting embeddings:\n")
    found = False
    for model in client.models.list():
        actions = getattr(model, "supported_actions", None) or []
        if "embedContent" in actions:
            print(f"  {model.name}")
            found = True

    if not found:
        print("  (none found — check your API key and network)")

    print()


if __name__ == "__main__":
    main()
