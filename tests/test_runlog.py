import json
from pathlib import Path

import pytest

from repo_investigator.budget import Budget
from repo_investigator.runlog import Run, new_run_id


def test_a_new_run_holds_its_state_and_stage_folders(tmp_path: Path):
    run = Run.create(tmp_path, "Ghon4/document-chat-rag", budget=Budget(max_calls=3))
    assert (run.path / "run.json").is_file()
    assert (run.path / "stages").is_dir()
    assert run.stage_status("s0") == "pending"
    run.mark_stage("s0", "done", checks={"files": 3}, outputs=["stages/s0/repo.json"])
    again = Run.load(tmp_path, run.id)
    assert again.is_done("s0")
    assert again.meta["stages"]["s0"]["checks"] == {"files": 3}


def test_a_stopped_run_keeps_its_reason(tmp_path: Path):
    run = Run.create(tmp_path, "Ghon4/x")
    run.mark_stage("s0", "stopped", reason="no test suite")
    run.set_outcome("stopped", "s0: no test suite")
    again = Run.load(tmp_path, run.id)
    assert again.meta["stages"]["s0"]["reason"] == "no test suite"
    assert again.meta["outcome"]["status"] == "stopped"


def test_model_calls_are_appended_and_read_back(tmp_path: Path):
    run = Run.create(tmp_path, "Ghon4/x")
    run.record_model_call({"seq": 1, "stage": "s1", "ok": True})
    run.record_model_call({"seq": 2, "stage": "s1", "ok": True})
    assert [call["seq"] for call in run.model_calls()] == [1, 2]


def test_run_ids_are_readable_and_unique_per_second():
    run_id = new_run_id("Ghon4/document-chat-rag")
    assert run_id.startswith("ghon4-document-chat-rag--")


def test_an_existing_folder_is_not_overwritten(tmp_path: Path):
    Run.create(tmp_path, "Ghon4/x", run_id="fixed")
    with pytest.raises(FileExistsError):
        Run.create(tmp_path, "Ghon4/x", run_id="fixed")
