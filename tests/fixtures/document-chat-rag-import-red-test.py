import subprocess
import sys


def test_importing_the_package_does_not_import_the_app():
    probe = (
        "import sys, python_ai;"
        "print('fastapi' in sys.modules, 'python_ai.main' in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    assert result.stdout.strip() == "False False", result.stdout + result.stderr
