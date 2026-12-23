"""Prints the marker when importing the package drags the whole app in."""

import sys

import python_ai  # noqa: F401  (importing it is the whole point)

if "fastapi" in sys.modules:
    print("DOCUMENT_CHAT_RAG_HEAVY_IMPORT")
    sys.exit(255)
