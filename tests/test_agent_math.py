"""에이전트 답의 수식 — `\\[…\\]`·`\\(…\\)`·`$…$`가 MathML로, 금액·코드는 그대로, 위험한 태그는 막는다."""

from narani.ui.agent import cites


def test_display_brackets_render_as_block_math():
    t = "비율:\n\n\\[\n\\text{작성 비율}\n=\n\\frac{a}{b} \\times 100\n\\]\n\n끝."
    h = cites.render_html(t, [])
    assert '<div class="math block">' in h and "<mfrac>" in h
    assert "<h1>" not in h and "\\[" not in h          # '=' 줄이 setext 제목이 되지 않는다


def test_inline_parens_and_dollars():
    h = cites.render_html("값 \\(x^2\\) 와 $y_1$ 이다.", [])
    assert h.count('<span class="math inline">') == 2 and "<msup>" in h and "<msub>" in h


def test_money_and_code_untouched():
    h = cites.render_html("비용은 $0.12와 $0.50, 코드 `\\[a\\]`.\n\n```\n\\[ keep \\]\n```", [])
    assert "math" not in h
    assert "$0.12" in h and "<code>\\[a\\]</code>" in h and "\\[ keep \\]" in h


def test_html_inside_text_is_not_injected():
    h = cites.render_html("\\(\\text{<img src=x onerror=alert(1)>}\\)", [])
    assert "<img" not in h and "&lt;img" in h


def test_citations_still_work_next_to_math():
    h = cites.render_html("식 $a+b$ 입니다. [[r3]]", [("t" * 12, 3)])
    assert "math inline" in h


def test_partial_holds_back_unclosed_math():
    assert "frac" not in cites.render_partial("앞 \\[ \\frac{a}{", [], [])
    assert "frac" not in cites.render_partial("앞\n\n$$\n\\frac{a}{", [], [])
