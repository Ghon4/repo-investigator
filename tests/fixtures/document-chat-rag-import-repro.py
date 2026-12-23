"""Prints the marker when importing the package drags the whole app in.

The import is checked in the repository's own environment, the one its tests
run in, rather than in whatever interpreter happens to be running this file.
"""

import subprocess
import sys
from pathlib import Path

PROBE = "import sys, python_ai; print('fastapi' in sys.modules)"

root = Path(__file__).resolve().parent
result = subprocess.run(
    ["uv", "run", "python", "-c", PROBE],
    cwd=str(root), capture_output=True, text=True,
)
if result.stdout.strip() == "True":
    print("DOCUMENT_CHAT_RAG_HEAVY_IMPORT")
    sys.exit(255)
