"""PDF 색 표시 — 마크다운 안의 표기 하나와, 그것을 읽고·옮기고·지우는 도구 (NiceGUI·PDF 무관).

심사용 수정본은 바뀐 글을 파란 글자로, 읽던 사람은 형광펜으로 표시한다. Docling은 그 색을 버리므로
추출(§extract/color_marks)이 PDF에서 되살려 본문에 이렇게 남긴다:

    <span class="pdfc pdfc-blue" data-k="text" data-c="#1d4ed8">바뀐 글</span>

  - data-k: 표시 종류 — text(글자색)·hl(형광펜·밑줄 주석)·bg(글자 뒤 채움 사각형)
  - data-c: PDF의 원래 색
  - pdfc-<hue>: 원래 색에서 가장 가까운 팔레트 색상(blue·red·green·yellow·purple·orange·gray).
    표기 안에 미리 적어 두는 이유: CSS만으로 그릴 수 있어야 읽기 그리드(markdown2)·편집 프리뷰(markdown-it)·
    편집기 라이브 프리뷰(CodeMirror)·폰 리더·내보낸 파일이 같은 규칙을 JS 없이 따른다. CSS는 data-c에서
    색상을 계산하지 못하고, 렌더러마다 태그를 고쳐 쓰는 길은 네 군데가 어긋나기 쉽다.

span은 **글자를 더하지 않는다** — 하이라이트·메모가 붙는 셀 평문(§ui/annotations)이 그대로다. 표기 하나는
언제나 한 줄 안에서 열리고 닫힌다(줄 단위 조립·인용·3-way 병합이 깨지지 않게).
"""

from __future__ import annotations

import colorsys
import re

KINDS = ("text", "hl", "bg")
HUES = ("blue", "red", "green", "yellow", "purple", "orange", "gray")

# 열기 태그 — 추출이 쓰는 꼴 그대로(속성 순서 고정). 번역·내보내기·세기가 이 하나를 본다.
OPEN_RE = re.compile(
    r'<span class="pdfc pdfc-(?P<h>[a-z]+)" data-k="(?P<k>text|hl|bg)" data-c="(?P<c>#[0-9a-f]{6})">')
CLOSE = "</span>"
# 한 줄 안의 표기 하나 (안에 다른 span은 넣지 않으므로 처음 만나는 </span>이 짝이다)
SPAN_RE = re.compile(OPEN_RE.pattern + r"(?P<body>.*?)</span>")


def hue(rgb: tuple[int, int, int]) -> str:
    """원래 색 → 가장 가까운 팔레트 색상. 채도가 낮으면 gray."""
    r, g, b = (v / 255 for v in rgb)
    h, lum, s = colorsys.rgb_to_hls(r, g, b)
    chroma = max(r, g, b) - min(r, g, b)
    if chroma < 0.15:
        return "gray"
    deg = h * 360
    if deg < 15 or deg >= 345:
        return "red"
    if deg < 42:
        return "orange"
    if deg < 70:
        return "yellow"
    if deg < 170:
        return "green"
    if deg < 255:
        return "blue"
    return "purple"


def hex_of(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb)


def open_tag(kind: str, rgb: tuple[int, int, int]) -> str:
    return f'<span class="pdfc pdfc-{hue(rgb)}" data-k="{kind}" data-c="{hex_of(rgb)}">'


def wrap(text: str, kind: str, rgb: tuple[int, int, int]) -> str:
    return open_tag(kind, rgb) + text + CLOSE


def strip(text: str) -> str:
    """표기를 걷고 안의 글만 남긴다 (LLM에 넘기는 참고 글·평문 비교용)."""
    if "pdfc" not in text:
        return text
    return SPAN_RE.sub(lambda m: m.group("body"), text)


def count(text: str) -> int:
    return len(OPEN_RE.findall(text))


# --- 번역: 긴 태그를 짧은 짝 표지로 바꿔 모델에 넘기고, 돌아온 뒤 되돌린다 ------------------------------
#
# 모델에게 `<span class=… data-c=…>`를 그대로 보이면 속성을 번역·생략·변형하기 쉽다. `<m1>…</m1>`처럼 짧은
# XML 짝은 모델이 잘 지킨다. ⟦MD4_n⟧ 센티넬과 다른 모양이라 '빠뜨린 플레이스홀더' 재시도에 걸리지 않는다 —
# 표지를 잃으면 색만 사라지고 번역은 그대로 통과한다(섹션을 영어로 남길 만한 일이 아니다).

_SHORT_RE = re.compile(r"<(/?)m(\d{1,3})>")


def shrink(text: str) -> tuple[str, dict[str, str]]:
    """표기 → `<mN>…</mN>`. (바꾼 글, {N: 열기 태그})."""
    if "pdfc" not in text:
        return text, {}
    table: dict[str, str] = {}

    def repl(m: re.Match) -> str:
        n = str(len(table) + 1)
        table[n] = m.group(0)[: m.start("body") - m.start()]
        return f"<m{n}>{m.group('body')}</m{n}>"

    return SPAN_RE.sub(repl, text), table


def expand(text: str, table: dict[str, str]) -> str:
    """`<mN>…</mN>` → 원래 표기. 한 줄 안에서 짝이 맞는 것만 되살리고, 짝을 잃은 표지·모르는 번호는 지운다."""
    if not table:
        return text  # 표지를 보낸 적이 없다 — 원문의 `<m1>` 같은 글자는 그대로 둔다
    out = []
    for line in text.split("\n"):
        out.append(_expand_line(line, table))
    return "\n".join(out)


def _expand_line(line: str, table: dict[str, str]) -> str:
    """한 줄의 표지를 되살린다 — 닫힘을 만나면 같은 번호의 가장 가까운 열림과 짝짓고, 이미 받아들인 짝과
    겹치지 않을 때만(span은 겹치거나 포개지 않는다) 받아들인다. 나머지 표지는 지운다."""
    toks = list(_SHORT_RE.finditer(line))
    if not toks:
        return line
    keep: dict[int, str] = {}  # 표지 시작 위치 → 바꿀 글
    opens: list[re.Match] = []
    taken: list[tuple[int, int]] = []
    used: set[str] = set()
    for m in toks:
        n = m.group(2)
        if not m.group(1):
            opens.append(m)
            continue
        k = next((i for i in range(len(opens) - 1, -1, -1) if opens[i].group(2) == n), None)
        if k is None:
            continue  # 짝 없는 닫힘
        o = opens.pop(k)
        a, b = o.start(), m.end()
        if (n in table and n not in used and line[o.end():m.start()].strip()
                and not any(a < tb and ta < b for ta, tb in taken)):
            keep[o.start()] = table[n]
            keep[m.start()] = CLOSE
            taken.append((a, b))
            used.add(n)
    pieces, last = [], 0
    for m in toks:
        pieces.append(line[last:m.start()])
        pieces.append(keep.get(m.start(), ""))
        last = m.end()
    pieces.append(line[last:])
    return "".join(pieces)


# --- 내보내기 ---------------------------------------------------------------------------------------------


def for_export(md: str, target: str) -> str:
    """범용·Obsidian: 클래스 대신 인라인 스타일(그 뷰어엔 우리 CSS가 없다), Notion: 표기를 걷는다.

    범용(GitHub 등)은 style 속성을 지우므로 색은 못 보이지만 표기가 남아 다시 들여오면 되살아난다.
    Obsidian은 인라인 HTML의 style을 그린다. Notion 가져오기는 HTML span을 글자로 보이므로 걷는다.
    """
    if "pdfc" not in md:
        return md
    if target == "notion":
        return strip(md)

    def repl(m: re.Match) -> str:
        c, k = m.group("c"), m.group("k")
        style = (f"color:{c};text-decoration:underline dotted" if k == "text"
                 else f"background:{c}33")
        return (f'<span class="pdfc pdfc-{m.group("h")}" data-k="{k}" data-c="{c}" style="{style}">'
                f'{m.group("body")}</span>')

    return SPAN_RE.sub(repl, md)


# --- 그리기 (모든 렌더러가 같은 CSS) --------------------------------------------------------------------

# 팔레트 — 밝은 화면/어두운 화면 각각 (글자색, 배경). 글자색은 본문 위에서 읽히는 진하기로,
# 배경은 옅게 — 사용자가 직접 칠한 하이라이트(mark.md-anno, 꽉 찬 파스텔)와 헷갈리지 않게 투명도를 낮게 두고
# 아래에 같은 색 얇은 띠를 깐다.
_PALETTE = {
    #          light text, light bg rgba          dark text,  dark bg rgba
    "blue":   ("#1d4ed8", "29,78,216",   "#8ab4ff", "120,160,255"),
    "red":    ("#c0262d", "220,38,38",   "#ff8f8f", "255,120,120"),
    "green":  ("#15803d", "22,163,74",   "#7ddc9a", "110,220,150"),
    "yellow": ("#8a6a00", "234,179,8",   "#f2d06b", "240,200,80"),
    "purple": ("#7e22ce", "147,51,234",  "#cfa6ff", "200,160,255"),
    "orange": ("#c2410c", "234,88,12",   "#ffb07a", "255,170,110"),
    "gray":   ("#57534e", "120,113,108", "#c4c0bb", "190,185,180"),
}


def css(scope: str = "") -> str:
    """색 표시 CSS. scope는 선택자 앞에 붙일 조상(없으면 문서 어디서나).

    `.pdfc-off`가 붙은 조상 안에서는 표시를 그리지 않는다(뷰어의 숨기기 토글).
    """
    p = (scope + " ") if scope else ""
    rules = [
        f"{p}.pdfc[data-k=text] {{ color: var(--pdfc-t); text-decoration: underline dotted;"
        " text-decoration-color: color-mix(in srgb, var(--pdfc-t) 55%, transparent);"
        " text-decoration-thickness: 1px; text-underline-offset: 3px; }",
        f"{p}.pdfc[data-k=hl], {p}.pdfc[data-k=bg] {{ background: rgba(var(--pdfc-b), .16);"
        " box-shadow: inset 0 -2px 0 rgba(var(--pdfc-b), .55); border-radius: 2px;"
        " box-decoration-break: clone; -webkit-box-decoration-break: clone; }",
        f"{p}.pdfc.pdfc-cur {{ outline: 2px solid color-mix(in srgb, var(--pdfc-t) 60%, transparent);"
        " outline-offset: 2px; border-radius: 3px; }",
        f".pdfc-off {p}.pdfc {{ color: inherit; background: none; box-shadow: none;"
        " text-decoration: none; outline: none; }",
    ]
    rules += [f".pdfc-hide-{h} {p}.pdfc-{h} {{ color: inherit; background: none; box-shadow: none;"
              " text-decoration: none; outline: none; }" for h in _PALETTE]  # 뷰어에서 거른 색
    light = [f"{p}.pdfc-{h} {{ --pdfc-t: {t}; --pdfc-b: {b}; }}" for h, (t, b, _, _) in _PALETTE.items()]
    dark = [f"  {p}.pdfc-{h} {{ --pdfc-t: {t}; --pdfc-b: {b}; }}" for h, (_, _, t, b) in _PALETTE.items()]
    return ("\n".join(rules + light) + "\n@media (prefers-color-scheme: dark) {\n" + "\n".join(dark) + "\n}\n")


def swatch(h: str, dark: bool = False) -> str:
    """팔레트 색상의 글자색 (알약의 색 점)."""
    t = _PALETTE.get(h, _PALETTE["gray"])
    return t[2] if dark else t[0]
