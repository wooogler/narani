"""PDF 색 표시 복원 — 글자색·형광펜·채움을 본문 `<span class="pdfc …">`로, 양식 색은 거른다."""

from __future__ import annotations

import re

import pytest

from narani import pdfmarks
from narani.extract import color_marks as cm
from narani.extract import emphasis as em

BLUE = ("text", (29, 78, 216))
TABLE = [BLUE, ("hl", (255, 255, 0))]
_HDR = "## 1 Introduction\n\n"


def _stream(*parts):
    """[(PDF 글자, 표시 번호)] → 문서 글자열·표시 (추출기와 같은 정규화, 공백 없음)."""
    chars, marks = [], []
    for text, mk in parts:
        for ch in text:
            for c in em._norm_char(ch):
                chars.append(c)
                marks.append(mk)
    return "".join(chars), marks


def _apply(line, *parts, table=TABLE, head=_HDR):
    stream, marks = _stream(*parts)
    out, n = cm.apply(head + line + "\n", stream, marks, table)
    return out[len(head):].rstrip("\n"), n


def _blue(s):
    return pdfmarks.wrap(s, *BLUE)


# --- 줄에 넣기: 낱말 다잡기·강조와 겹치기 ------------------------------------------------------------


def test_partial_word_snaps_to_whole_word_and_punctuation_stays_out():
    line = "We now ask how people revise their drafts in practice."
    out, n = _apply(line, ("We now ask how people re", 0), ("vise their drafts", 1), (" in practice.", 0))
    assert out == f"We now ask how people {_blue('revise their drafts')} in practice."
    assert n == 1


def test_one_word_mark():
    line = "Participants reported more activity during the second week of the study."
    out, _ = _apply(line, ("Participants reported more ", 0), ("activity", 1), (" during the second week of the study.", 0))
    assert out == f"Participants reported more {_blue('activity')} during the second week of the study."


def test_span_wraps_whole_emphasis_instead_of_crossing_it():
    line = "We call this **Decision Points** and study them closely here."
    out, _ = _apply(line, ("We call this ", 0), ("Decision Points and study them", 1), (" closely here.", 0))
    assert out == f"We call this {_blue('**Decision Points** and study them')} closely here."


def test_span_never_crosses_an_emphasis_boundary():
    line = "We call this **Decision Points** and study them closely here."
    out, n = _apply(line, ("We call this Decision ", 0), ("Points and study", 1), (" them closely here.", 0))
    # 강조 안쪽 끝에서 시작해 밖으로 나간다 → 강조 경계에서 둘로 나눈다
    assert out == f"We call this **Decision {_blue('Points')}** {_blue('and study')} them closely here."
    assert n == 2
    for m in pdfmarks.SPAN_RE.finditer(out):
        assert m.group("body").count("**") % 2 == 0


def test_link_glyphs_bridge_but_never_start_a_mark():
    line = "Prior work [12] found that users rarely revise [7] in practice."
    out, n = _apply(line, ("Prior work ", 0), ("[12]", cm.NEUTRAL), (" found that users rarely revise ", 1),
                    ("[7]", cm.NEUTRAL), (" in practice.", 1))
    # 끝의 마침표도 PDF에서 파랗다 → 안에 둔다 (첫 인용은 중립이라 표시를 시작하지 않는다)
    assert out == "Prior work [12] " + _blue("found that users rarely revise [7] in practice.")
    assert n == 1


def test_inline_math_inside_a_run_is_kept_whole():
    line = "For each block we set $k = 3$ and repeat the procedure twice."
    out, n = _apply(line, ("For each block ", 0), ("we set k=3 and repeat", 1), (" the procedure twice.", 0))
    assert out == f"For each block {_blue('we set $k = 3$ and repeat')} the procedure twice."
    assert n == 1


def test_span_does_not_cut_an_html_element():
    line = 'This changed in the revision.<sup class="md-fn"><a href="#fn-1">1</a></sup> Nothing else did.'
    out, _ = _apply(line, ("This ", 0), ("changed in the revision.1", 1), (" Nothing else did.", 0))
    for m in pdfmarks.SPAN_RE.finditer(out):
        body = m.group("body")
        assert body.count("<sup") == body.count("</sup>")
    assert "changed in the revision" in pdfmarks.strip(out)
    assert pdfmarks.strip(out) == line


def test_spans_add_no_characters():
    line = "We now ask how people **revise** their drafts in [practice](https://x.org) today."
    out, _ = _apply(line, ("We now ask how people ", 0), ("revise their drafts in practice today.", 1))
    assert pdfmarks.strip(out) == line
    assert "\n" not in out  # 표기는 한 줄 안에서 열고 닫는다


@pytest.mark.parametrize("line", [
    "# 2 Revised Heading Text Here",
    "**Figure 3:** A caption that was revised in blue here.",
    "| a revised cell | another revised cell |",
    "$$x = y + revised$$",
])
def test_headings_captions_tables_math_are_left_alone(line):
    out, n = _apply(line, (re.sub(r"[#*|$]", "", line), 1))
    assert n == 0 and out == line


def test_front_matter_and_references_are_left_alone_but_abstract_is_marked():
    md = ("# A Title In Blue\n\nAlice Author, Bob Author\n\n## Abstract\n\nWe present a revised system for drafts.\n\n"
          "## 1 Introduction\n\nBody text that stays black here.\n\n## References\n\n[1] A revised reference entry.\n")
    stream, marks = _stream(("ATitleInBlue", 1), ("AliceAuthor,BobAuthor", 1), ("Abstract", 0),
                            ("We present a revised system for drafts.", 1), ("1Introduction", 0),
                            ("Body text that stays black here.", 0), ("References", 0),
                            ("[1] A revised reference entry.", 1))
    out, n = cm.apply(md, stream, marks, TABLE)
    assert n == 1
    assert _blue("We present a revised system for drafts.") in out
    assert "# A Title In Blue" in out and "Alice Author, Bob Author\n" in out
    assert "[1] A revised reference entry." in out


def test_unpaired_stars_leave_the_line_alone():
    line = "Significance is marked p < 0.05* in the revised table notes."
    out, n = _apply(line, ("Significance is marked p < 0.05* in the revised table notes.", 1))
    assert n == 0 and out == line


def test_reapplying_is_idempotent():
    line = "We now ask how people revise their drafts in practice."
    parts = (("We now ask how people ", 0), ("revise their drafts", 1), (" in practice.", 0))
    once, _ = _apply(line, *parts)
    twice, n = _apply(once, *parts)
    assert twice == once and n == 0


# --- 팔레트·표기 ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("rgb", "hue"), [
    ((0, 0, 255), "blue"), ((29, 78, 216), "blue"), ((255, 0, 0), "red"), ((21, 128, 61), "green"),
    ((255, 255, 0), "yellow"), ((126, 34, 206), "purple"), ((255, 165, 0), "orange"),
    ((102, 102, 102), "gray"), ((0, 160, 200), "blue"), ((255, 105, 180), "purple"), ((200, 0, 30), "red"),
])
def test_palette_maps_to_nearest_hue(rgb, hue):
    assert pdfmarks.hue(rgb) == hue


def test_markup_form_and_strip():
    s = pdfmarks.wrap("revised", "text", (0, 0, 255))
    assert s == '<span class="pdfc pdfc-blue" data-k="text" data-c="#0000ff">revised</span>'
    assert pdfmarks.OPEN_RE.match(s) and pdfmarks.count("a " + s + " b " + s) == 2
    assert pdfmarks.strip("a " + s + " b") == "a revised b"


def test_css_has_light_and_dark_variants_and_off_switch():
    css = pdfmarks.css()
    assert ".pdfc-blue" in css and "prefers-color-scheme: dark" in css
    assert ".pdfc-off" in css
    # 글자색 표시는 밑줄, 형광펜·채움은 배경 — 사용자 하이라이트(mark.md-anno)와 다른 모양
    assert "underline" in css and "rgba(var(--pdfc-b)" in css and "md-anno" not in css


# --- 합성 PDF: 링크·줄 번호·그림 글자·양식 색·형광펜·채움 ----------------------------------------------


def _synthetic_pdf(path):
    pytest.importorskip("pypdf")
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject,
                               NumberObject, TextStringObject)

    def arr(*v):
        return ArrayObject([FloatObject(x) for x in v])

    w = PdfWriter()
    page = w.add_blank_page(612, 792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica"),
                             NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    img = DecodedStreamObject()
    img.set_data(b"\x80")
    img.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(1), NameObject("/Height"): NumberObject(1),
                NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8)})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)}),
        NameObject("/XObject"): DictionaryObject({NameObject("/Im1"): w._add_object(img)}),
    })

    def text(x, y, s, rgb=(0, 0, 0)):
        return f"BT {rgb[0]/255:.3f} {rgb[1]/255:.3f} {rgb[2]/255:.3f} rg /F1 10 Tf {x} {y} Td ({s}) Tj ET\n"

    ops = []
    filler = ["Body text keeps a plain black color so the reader can follow the argument.",
              "Every paragraph here is set in the same face and size as the rest of it.",
              "We repeat a few lines so that the page has enough ordinary body glyphs."]
    y = 740
    for i in range(4):  # 본문색·여백을 정할 평범한 줄 + 왼쪽 여백의 빨간 줄 번호
        ops.append(text(30, y, str(i + 1), (255, 0, 0)))
        ops.append(text(72, y, filler[i % 3]))
        y -= 14
    # (1) 파란 수정 + 링크 낀 인용: "people revise [12] their drafts"
    ops.append(text(30, 680, "5", (255, 0, 0)))
    ops.append(text(72, 680, "We now ask how people "))
    ops.append(text(180, 680, "revise", (29, 78, 216)))
    ops.append(text(214, 680, "[12]", (29, 78, 216)))
    ops.append(text(236, 680, "their drafts", (29, 78, 216)))
    ops.append(text(296, 680, "in practice today."))
    # (2) 파란 링크만 — 표시 아님: "see the appendix [7] for details"
    ops.append(text(72, 660, "Further results are in the appendix "))
    ops.append(text(250, 660, "[7]", (29, 78, 216)))
    ops.append(text(268, 660, "for the curious reader."))
    # (3) 형광펜 주석 아래 글자 (검정)
    ops.append(text(72, 640, "This is an "))
    ops.append(text(130, 640, "important finding"))
    ops.append(text(230, 640, "that we report."))
    # (4) 글자 뒤 주황 채움
    ops.append("q 1 0.8 0.6 rg 70 617 80 14 re f Q\n")
    ops.append(text(72, 620, "boxed note"))
    ops.append(text(160, 620, "sits inside a colored box here."))
    # (5) 그림 위 초록 글자 (Docling이 그림 글자를 본문으로 흘렸다고 치자)
    ops.append("q 300 0 0 80 72 500 cm /Im1 Do Q\n")
    ops.append(text(80, 540, "Accuracy rises with more data", (21, 128, 61)))
    # (6) 양식 색: 보라 "see below"가 여러 번 되풀이
    for k in range(5):
        ops.append(text(72, 470 - 14 * k, f"Item number {k} is described"))
        ops.append(text(220, 470 - 14 * k, "see below", (126, 34, 206)))
    content = DecodedStreamObject()
    content.set_data("".join(ops).encode("latin-1"))
    page.replace_contents(content)

    def annot(sub, rect, **extra):
        d = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject(sub),
                              NameObject("/Rect"): arr(*rect)})
        for k, v in extra.items():
            d[NameObject("/" + k)] = v
        return w._add_object(d)

    uri = DictionaryObject({NameObject("/S"): NameObject("/URI"), NameObject("/URI"): TextStringObject("https://x.org")})
    page[NameObject("/Annots")] = ArrayObject([
        annot("/Link", (213, 677, 234, 690), A=uri, Border=arr(0, 0, 0)),
        annot("/Link", (249, 657, 266, 670), A=uri, Border=arr(0, 0, 0)),
        annot("/Highlight", (128, 636, 220, 650), QuadPoints=arr(128, 650, 220, 650, 128, 636, 220, 636),
              C=arr(1, 1, 0)),
    ])
    with open(path, "wb") as fh:
        w.write(fh)


MD = """# Synthetic Paper

## 1 Introduction

1 Body text keeps a plain black color so the reader can follow the argument.

5 We now ask how people revise [12] their drafts in practice today.

Further results are in the appendix [7] for the curious reader.

This is an important finding that we report.

boxed note sits inside a colored box here.

Accuracy rises with more data and more compute in our runs.

Item number 3 is described see below in the table of items.
"""


@pytest.fixture(scope="module")
def marked(tmp_path_factory):
    pytest.importorskip("pypdfium2")
    pdf = tmp_path_factory.mktemp("pdfc") / "s.pdf"
    _synthetic_pdf(pdf)
    out, n = cm.restore(MD, pdf)
    return out, n, pdf


def _spans(md):
    return [(m.group("k"), m.group("c"), m.group("body")) for m in pdfmarks.SPAN_RE.finditer(md)]


def test_pdf_blue_revision_bridges_the_linked_citation(marked):
    out, _, _ = marked
    assert ("text", "#1d4ed8", "revise [12] their drafts") in _spans(out)


def test_pdf_link_only_is_not_a_mark(marked):
    out, _, _ = marked
    assert "appendix [7] for the curious reader." in out
    assert not any("[7]" in b for _, _, b in _spans(out))


def test_pdf_highlight_annotation_becomes_hl(marked):
    out, _, _ = marked
    assert ("hl", "#ffff00", "important finding") in _spans(out)


def test_pdf_fill_behind_text_becomes_bg(marked):
    out, _, _ = marked
    kinds = {(k, b) for k, _, b in _spans(out)}
    assert ("bg", "boxed note") in kinds


def test_pdf_line_numbers_figure_text_and_template_color_are_excluded(marked):
    out, n, _ = marked
    bodies = " ".join(b for _, _, b in _spans(out))
    assert "#ff0000" not in out  # 빨간 줄 번호
    assert "Accuracy" not in bodies  # 그림 위 글자
    assert "see below" not in bodies and "#7e22ce" not in out  # 되풀이되는 양식 색
    assert n == len(_spans(out)) == 3
    assert pdfmarks.strip(out) == MD


def test_pdf_template_rules_directly():
    seq = [(c, ("text", (255, 0, 0)), True) for c in "12345678"]
    seq += [(c, ("text", (0, 0, 255)), True) for c in "revisedtext"]
    seq += [(c, ("text", (0, 128, 0)), False) for c in "Badge"]
    bad = cm._template_colors(seq)
    assert ("text", (255, 0, 0)) in bad  # 숫자뿐인 색 = 줄 번호
    assert ("text", (0, 128, 0)) in bad  # 본문과 다른 글꼴로만 칠한 색 = 배지·범례
    assert ("text", (0, 0, 255)) not in bad


def test_unreadable_pdf_is_not_fatal(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    assert cm.restore(MD, bad) == (MD, 0)
