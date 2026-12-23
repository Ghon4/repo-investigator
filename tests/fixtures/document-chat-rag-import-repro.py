"""Prints the marker when importing the package drags the whole app in."""

import subprocess
import sys

PROBE = "import sys, python_ai; print('fastapi' in sys.modules)"

result = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True)
if result.stdout.strip() == "True":
    print("DOCUMENT_CHAT_RAG_HEAVY_IMPORT")
    sys.exit(255)
