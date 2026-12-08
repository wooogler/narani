"""PDF 색 표시 그리기 — 그리드·프리뷰·편집기·폰·내보내기, 하이라이트 앵커 평문 불변, 논문별 숨기기 상태."""

from __future__ import annotations

import html
import re

import pytest

from narani import export_format, pdfmarks

BLUE = pdfmarks.open_tag("text", (29, 78, 216))
HL = pdfmarks.open_tag("hl", (255, 235, 59))
PLAIN = ("We now ask how people **revise their drafts** in practice [12](#ref-12), and how often "
         "$k = 3$ holds.<sup class=\"md-fn\"><a href=\"#fn-1\">1</a></sup>")
MARKED = ("We now ask how people " + BLUE + "**revise their drafts** in practice</span> [12](#ref-12), and how "
          + HL + "often</span> $k = 3$ holds.<sup class=\"md-fn\"><a href=\"#fn-1\">1</a></sup>")
GRID_EXTRAS = ["fenced-code-blocks", "tables", "latex"]  # app.py grid_view의 _md


def _text(h: str) -> str:
    """브라우저 textContent 흉내 — 태그를 걷고 엔티티를 푼다."""
    return html.unescape(re.sub(r"<[^>]+>", "", h))


def test_marked_markdown_strips_back_to_plain():
    assert pdfmarks.strip(MARKED) == PLAIN


@pytest.mark.parametrize("whole", [False, True])
def test_grid_cell_plain_text_is_unchanged_so_highlight_anchors_do_not_shift(whole):
    """하이라이트·메모 앵커는 셀 평문 오프셋이다(§ui/annotations) — span은 글자를 더하지 않는다."""
    markdown2 = pytest.importorskip("markdown2")
    from narani import formula_fix

    src = (BLUE + PLAIN + "</span>") if whole else MARKED
    a = markdown2.markdown(formula_fix.literal_dollars(PLAIN), extras=GRID_EXTRAS)
    b = markdown2.markdown(formula_fix.literal_dollars(src), extras=GRID_EXTRAS)
    assert _text(a) == _text(b)
    assert 'class="pdfc pdfc-blue"' in b and "<strong>revise their drafts</strong>" in b
    assert "**" not in _text(b)  # 강조가 글자로 남지 않는다


def test_edit_preview_renders_span_and_same_text():
    from narani.ui import mdrender

    a, b = mdrender.render(PLAIN), mdrender.render(MARKED)
    assert _text(a) == _text(b)
    assert 'data-k="hl"' in b and "<strong>revise their drafts</strong>" in b


def test_live_preview_decorates_pdfc_spans():
    from narani.ui import live_preview

    js = live_preview.live_preview_js(1, "tok")
    assert 'class="pdfc (pdfc-[a-z]+)" data-k="(text|hl|bg)"' in js and "'data-k': pdfc.k" in js


def test_phone_reader_css_and_render():
    pytest.importorskip("nicegui")
    from narani.ui import mobile

    assert ".pdfc-blue" in mobile._CSS and "prefers-color-scheme: dark" in mobile._CSS


def test_export_targets_apply():
    md = "# T\n\n" + MARKED + "\n"
    assert "pdfc" not in export_format.to_export_target(md, "notion")
    obs = export_format.to_export_target(md, "obsidian")
    assert 'style="color:#1d4ed8' in obs and 'style="background:#ffeb3b33"' in obs
    uni = export_format.to_export_target(md, "universal")
    assert 'data-c="#1d4ed8"' in uni


def test_viewer_state_is_per_paper(tmp_path):
    from narani.ui import pdf_marks_ui
    from narani.workdir import WorkDir

    a, b = WorkDir(tmp_path / "a.md4"), WorkDir(tmp_path / "b.md4")
    a.root.mkdir()
    b.root.mkdir()
    assert pdf_marks_ui.load_state(a) == {"hidden": False, "off": []}
    pdf_marks_ui.save_state(a, {"hidden": True, "off": ["red", "nope", "red"]})
    assert pdf_marks_ui.load_state(a) == {"hidden": True, "off": ["red"]}
    assert pdf_marks_ui.load_state(b) == {"hidden": False, "off": []}
    pdf_marks_ui.save_state(a, {"hidden": False, "off": []})  # 기본값이면 파일을 남기지 않는다
    assert not (a.root / pdf_marks_ui.STATE_FILE).exists()
    (b.root / pdf_marks_ui.STATE_FILE).write_text("{broken", encoding="utf-8")
    assert pdf_marks_ui.load_state(b) == {"hidden": False, "off": []}


def test_viewer_widget_strings_are_in_every_catalog():
    import json
    from pathlib import Path

    from narani.ui import pdf_marks_ui

    js = pdf_marks_ui._js()
    keys = set(re.findall(r"md4T\('([^']+)'\)", js))
    assert {"색 표시 목록", "다음 색 표시", "색 표시 숨기기", "녹색"} <= keys
    for lang in ("en", "ja", "zh-Hans", "es"):
        cat = json.loads((Path(pdf_marks_ui.__file__).parents[1] / "locales" / f"{lang}.json").read_text("utf-8"))
        assert all(cat.get(k) for k in keys), lang
    assert "title=" not in js  # 조용하게 — 툴팁 없이 aria-label만
    assert "aria-label" in js
