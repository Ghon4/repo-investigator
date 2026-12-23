import sys


def test_importing_the_package_does_not_import_the_app():
    import python_ai  # noqa: F401  (importing it is the whole point)

    assert "fastapi" not in sys.modules
    assert "python_ai.main" not in sys.modules
