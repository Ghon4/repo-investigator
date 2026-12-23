import subprocess
from pathlib import Path

PROBE = "import sys, python_ai; print('fastapi' in sys.modules, 'python_ai.main' in sys.modules)"


def test_importing_the_package_does_not_import_the_app():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["uv", "run", "python", "-c", PROBE],
        cwd=str(root), capture_output=True, text=True,
    )
    assert result.stdout.strip() == "False False", result.stdout + result.stderr
