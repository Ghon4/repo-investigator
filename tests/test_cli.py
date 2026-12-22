from pathlib import Path

from repo_investigator.cli import _le, _load_allowlist, main


def test_a_repo_off_the_allowlist_is_refused(tmp_path: Path, capsys):
    allowlist = tmp_path / "allowlist.txt"
    allowlist.write_text("[own]\nGhon4/document-chat-rag\n", encoding="utf-8")
    code = main(["someone/else", "--runs", str(tmp_path / "runs"), "--allowlist", str(allowlist)])
    assert code == 2
    assert "not on the allowlist" in capsys.readouterr().err


def test_the_allowlist_is_read_in_sections(tmp_path: Path):
    path = tmp_path / "allowlist.txt"
    path.write_text("# comment\n[own]\nGhon4/A\n\n[upstream]\nOwner/B\n", encoding="utf-8")
    sections = _load_allowlist(path)
    assert sections["own"] == {"ghon4/a"}
    assert sections["upstream"] == {"owner/b"}


def test_stage_order_stops_where_asked():
    assert _le("s1", "s0") is True
    assert _le("s1", "s2") is False
    assert _le("s8", "s1") is True
    assert _le("s1", "s8") is False
