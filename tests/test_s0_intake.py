import pytest

from repo_investigator.errors import StopRun
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s0_intake


def test_a_repo_that_stops_early_still_writes_what_it_learned(tmp_path):
    run = Run.create(tmp_path, "Ghon4/archived-thing")
    ctx = Context(run=run, repo="Ghon4/archived-thing", owner="Ghon4", name="archived-thing")
    info = {"archived": True, "size": 2048, "html_url": "https://github.com/Ghon4/archived-thing"}
    with pytest.raises(StopRun):
        s0_intake._early_stop(ctx, info, "repository is archived")
    written = ctx.stage_json("s0", "repo")
    assert written["archived"] is True
    assert written["size_mb"] == 2.0
    assert written["stopped"]["reason"] == "repository is archived"
