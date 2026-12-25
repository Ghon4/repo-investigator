# Importing the package loads the whole app, so every tool server pays for it

- repository: `Ghon4/document-chat-rag` at `13d1641`
- compared with: `9de9bac`
- branch: `fix-importing-the-package-loads-the-whole`
- commit message: `Importing the package loads the whole app, so every tool server pays for it`
- diff: 20 lines in 2 file(s), cap 40 / 3

## The defect

python_ai/__init__.py imports the app from python_ai.main at import time, so importing the package pulls in FastAPI, LangGraph and the Sentry SDK. The agent's tool server runs as a child process for every run and imports the package, so it pays for the app it never uses and the tool server depends on the API layer.

The right behaviour: Importing the package stays cheap: the app is resolved on first use, and the console script points at python_ai.main:main instead of an attribute the package no longer imports.

## The reproduction

`stages/s3/repro_fix_9de9bac.py`, pinned to `13d1641`:

```
DOCUMENT_CHAT_RAG_HEAVY_IMPORT
```

exit code 255.

On `9de9bac`:

```
(nothing printed)
```

exit code 0.

## The failing test

`tests/test_import_weight.py` on the pinned commit: None failed, None errors. With the change applied: passed.

## The suite

| | passed | failed | errors |
| --- | --- | --- | --- |
| pinned commit | 1201 | 0 | 0 |
| with the change | 1202 | 0 | 0 |

Failures that were already in the repo, and are not blamed on this change: none

## The change

```diff
diff --git a/pyproject.toml b/pyproject.toml
index 05bcbf3..876e12e 100644
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -15,7 +15,7 @@ dependencies = [
 ]
 
 [project.scripts]
-python-ai = "python_ai:main"
+python-ai = "python_ai.main:main"
 
 [build-system]
 requires = ["uv_build>=0.13.7,<0.14.0"]
diff --git a/src/python_ai/__init__.py b/src/python_ai/__init__.py
index 516310e..8d8614d 100644
--- a/src/python_ai/__init__.py
+++ b/src/python_ai/__init__.py
@@ -1,3 +1,17 @@
-from python_ai.main import app, main
+"""The document chat and its bounded agent.
 
-__all__ = ["app", "main"]
+Importing a submodule stays cheap on purpose. The agent's tool server runs as a
+child process for every run, and it imports this package; it should not pay for
+FastAPI, LangGraph or the Sentry SDK just to answer one search. So the app is
+resolved on first use instead of at import time.
+"""
+
+__all__ = ["app"]
+
+
+def __getattr__(name: str):
+    if name == "app":
+        from python_ai.main import app
+
+        return app
+    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
```

## The run

- run folder: `document-chat-rag-import`
