"""탭 목록은 창마다 따로 (§ui/tabstore.py·§ui/winid.py) — 본 창은 파일, 띄운 창은 메모리."""

from __future__ import annotations

import json
from pathlib import Path

from narani.ui import tabstore, winid


def _paper(base: Path, name: str) -> Path:
    root = base / name / f"{name}.md4"
    (root / "structure").mkdir(parents=True)
    (root / "structure" / "sections.yaml").write_text("sections: []\n", encoding="utf-8")
    return root


def _names(win=None) -> list[str]:  # noqa: ANN001
    return [p.stem for p in tabstore.load(win)]


def _saved() -> list[str]:
    if not tabstore.TABS_PATH.exists():
        return []
    return [Path(t).stem for t in json.loads(tabstore.TABS_PATH.read_text(encoding="utf-8"))["tabs"]]


def test_spawned_window_has_its_own_list(tmp_path):
    a, b, c, d = (_paper(tmp_path, n) for n in "abcd")
    tabstore.open_tab(a)
    tabstore.open_tab(b)
    tabstore.open_tab(c, "w1")          # 논문 창은 그 논문 하나로 시작
    tabstore.open_tab(d, "w1")
    assert _names() == ["a", "b"]
    assert _names("w1") == ["c", "d"]
    assert _names("w2") == []            # 홈 창은 빈 목록
    assert tabstore.is_open(c, "w1") and not tabstore.is_open(c)
    assert _saved() == ["a", "b"]        # 띄운 창 목록은 디스크에 남지 않는다


def test_closing_in_one_window_leaves_the_other(tmp_path):
    a, b = (_paper(tmp_path, n) for n in "ab")
    for win in (None, "w1"):
        tabstore.open_tab(a, win)
        tabstore.open_tab(b, win)
    assert tabstore.close_tab(a, "w1").stem == "b"
    assert _names() == ["a", "b"] and _names("w1") == ["b"]
    tabstore.close_tabs([a, b])
    assert _names() == [] and _names("w1") == ["b"]


def test_unknown_window_never_falls_back_to_main(tmp_path):
    a = _paper(tmp_path, "a")
    tabstore.open_tab(a)
    assert _names("ffff0000ffff") == []   # 서버를 다시 켠 뒤 살아남은 창 — 빈 목록, 본 창 목록이 아니다
    assert tabstore.close_tab(a, "ffff0000ffff") is None
    assert _names() == ["a"]


def test_one_paper_one_tab_per_list(tmp_path):
    a = _paper(tmp_path / "ws", "2018_P")
    copy = _paper(tmp_path / "scratch", "2018_P")
    tabstore.open_tab(a, "w1")
    tabstore.open_tab(copy, "w1")
    assert tabstore.load("w1") == [copy.resolve()]
    tabstore.open_tab(a)                  # 다른 창에선 따로 — 본 창 목록엔 하나만
    assert tabstore.load() == [a.resolve()]


def test_rename_follows_every_window(tmp_path):
    a, b = (_paper(tmp_path, n) for n in "ab")
    tabstore.open_tab(a)
    tabstore.open_tab(b)
    tabstore.open_tab(b, "w1")
    tabstore.open_tab(a, "w1")
    tabstore.open_tab(a, "w2")
    new = tmp_path / "renamed" / "renamed.md4"
    new.parent.mkdir()
    a.rename(new)
    tabstore.rename_tab(a, new)
    assert _names() == ["renamed", "b"]
    assert _names("w1") == ["b", "renamed"]
    assert _names("w2") == ["renamed"]
    assert _saved() == ["renamed", "b"]


def test_window_ids():
    assert winid.resolve(None) is None and winid.resolve("") is None   # 본 창
    a, b = winid.resolve(winid.NEW), winid.resolve(winid.NEW)
    assert a and b and a != b                                       # 같은 링크를 두 번 눌러도 두 창
    assert winid.resolve(a) == a                                    # 다시 불러오기 — 같은 창
    bad = winid.resolve("</script><x>")
    assert bad is not None and bad != "</script><x>"                 # 알아볼 수 없으면 새 창(본 창 아님)
    assert winid.new_window_url("/home") == "/home?win=new"
    assert winid.new_window_url("/review?wd=%2Fx") == "/review?wd=%2Fx&win=new"


def test_head_script_only_for_spawned_windows():
    assert winid.head_html(None) == ""
    h = winid.head_html("abcdef012345")
    assert '"abcdef012345"' in h and "pushState" in h and "replaceState" in h
