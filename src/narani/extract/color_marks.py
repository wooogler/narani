"""PDF 색 표시 복원 — 글자색·형광펜 주석·글자 뒤 채움을 본문에 `<span class="pdfc …">`로 되살린다.

심사용 수정본은 바뀐 글을 파란 글자로 낸다. Docling은 색을 마크다운까지 넘기지 않아 그 표시가 사라진다.
강조 복원(§emphasis)과 같은 길로 되살린다: PDF 텍스트 레이어의 글자마다 표시를 달고(①), 마크다운 본문 줄을
문서 글자열에 맞대어 표시를 옮기고(②), 낱말 단위로 다잡아 구간을 감싼다(③). 표기는 §narani.pdfmarks.

① 글자 하나의 표시 (우선순위 순)
   - 링크 주석 사각형 안 → **중립**(템플릿의 colorlinks 인용·URL). 표시를 시작하지는 않지만, 양옆이 같은
     표시면 그 사이를 잇는다 — 인용 다섯 개가 낀 수정 문단이 여섯 조각이 되지 않게.
   - 그림(이미지 객체) 위 → 표시 없음.
   - 형광펜·밑줄·물결 주석(QuadPoints) 안 → hl.
   - 본문색과 다른 유채색 글자 → text. 본문색·무채색(회색)·아주 밝은 색(어두운 그림 위 흰 글자)은 아니다.
   - 글자보다 먼저 그려진 유채색 채움 사각형 안 → bg.
   - 본문보다 많이 작은 글자(그림 라벨·첨자)는 표시가 있어도 중립.
② 템플릿 색은 표시가 아니다 — 색마다 문서 전체를 보고 거른다.
   - 글자 대부분이 숫자인 색: 심사용 줄 번호.
   - 같은 글이 되풀이되는 색: 머리말·"Figure" 라벨 같은 양식.
   - 여백(본문 단 바깥)의 숫자.
③ 줄에 넣기 — 제목·캡션·표·수식·참고문헌·앞부분(초록은 넣는다)은 강조처럼 건너뛴다. **강조 다음에** 돈다: 강조가 `<`로
   시작하는 줄과 태그 낀 낱말을 건너뛰므로, 먼저 span을 넣으면 수정 문단의 굵게·기울임이 사라진다.
   span 경계는 `**`·`*` 짝을 가로지르지 않는다(가로지르면 markdown2가 강조를 글자로 남긴다) — 강조 구간을
   통째로 감싸거나, 강조 안에서만 열고 닫거나, 그 경계에서 둘로 나눈다. 수식·태그·링크도 반쯤 감싸지 않는다.
확신이 없으면 그대로 둔다.
"""

from __future__ import annotations

import colorsys
import ctypes
import re
import statistics
from collections import Counter

from narani import pdfmarks
from narani.extract.emphasis import (
    _ABSTRACT_HDR, _BODY_HDR, _LIST_PREFIX, _NO_EMPH_HDR, _SKIP_LINE, _SPLIT, _TAG, _line_bits, _norm_char,
)
from narani.extract.inline_math import _MATH_FONT, _PROTECT, _page_glyphs, norm

NEUTRAL = -1  # 링크 글자·작은 글자 — 표시를 시작하지 않지만 같은 표시 사이를 잇는다

_BODY_DIST = 60  # 본문색과 이만큼(RGB 거리) 가까우면 본문색으로 본다
_MIN_CHROMA = 0.15  # 이보다 채도가 낮으면 무채색 — 글자색 표시로 보지 않는다
_MAX_LIGHT = 0.85  # 이보다 밝은 글자색은 흰 바탕에 쓴 표시가 아니다
_SMALL = 0.75  # 본문 크기의 이 배 미만 글자는 그림 라벨·첨자
_DIGIT_COLOR = 0.8  # 글자 이만큼이 숫자인 색은 줄 번호
_REPEAT_RUNS = 4  # 되풀이 판정에 필요한 최소 구간 수
_REPEAT_FRAC = 0.6  # 구간의 이만큼이 같은 글을 되풀이하면 양식
_FAMILY_MIN = 0.3  # 글자색 표시 글자 중 본문 글꼴 계열이 이보다 적으면 양식(다른 글꼴로 칠한 라벨·용어)
_BG_MAX_AREA = 0.3  # 쪽 넓이의 이만큼보다 큰 채움은 배경 그림·바탕색

# 줄에서 반쯤 감싸면 안 되는 덩어리 — 수식·코드·이미지·주석(_PROTECT), 짝 맞는 HTML 요소, 홀 태그, 링크
_ELEMENT = re.compile(r"<([A-Za-z][\w-]*)\b[^>]*>.*?</\1\s*>", re.S)
_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\([^)\n]*\)")
_STARS = re.compile(r"\*+")


# --- ① PDF에서 글자마다 표시 -----------------------------------------------------------------------------


def _chroma_light(rgb: tuple[int, int, int]) -> tuple[float, float]:
    r, g, b = (v / 255 for v in rgb)
    _, light, _ = colorsys.rgb_to_hls(r, g, b)
    return max(r, g, b) - min(r, g, b), light


def _dist(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _annot_color(annot, default: tuple[int, int, int]) -> tuple[int, int, int]:  # noqa: ANN001
    """주석 색 — /C가 있으면 그것. 겉모양(AP)이 있는 주석은 pdfium이 /C를 안 읽어 주므로 AP의 채움색."""
    import pypdfium2.raw as C

    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if C.FPDFAnnot_GetColor(annot, C.FPDFANNOT_COLORTYPE_Color, r, g, b, a):
        return r.value, g.value, b.value
    for k in range(C.FPDFAnnot_GetObjectCount(annot)):
        obj = C.FPDFAnnot_GetObject(annot, k)
        if obj and (C.FPDFPageObj_GetFillColor(obj, r, g, b, a) or C.FPDFPageObj_GetStrokeColor(obj, r, g, b, a)):
            return r.value, g.value, b.value
    return default


def _page_marks(page) -> dict:  # noqa: ANN001 — pypdfium2 PdfPage
    """쪽 하나의 링크 사각형·형광펜 사각형·그림 상자·채움 사각형(그리는 순서와 함께)."""
    import pypdfium2.raw as C

    links: list[tuple[float, float, float, float]] = []
    quads: list[tuple[tuple[float, float, float, float], tuple[int, int, int]]] = []
    rect = C.FS_RECTF()
    qp = C.FS_QUADPOINTSF()
    for k in range(C.FPDFPage_GetAnnotCount(page)):
        an = C.FPDFPage_GetAnnot(page, k)
        if not an:
            continue
        try:
            sub = C.FPDFAnnot_GetSubtype(an)
            if sub == C.FPDF_ANNOT_LINK:
                if C.FPDFAnnot_GetRect(an, rect):
                    links.append((min(rect.left, rect.right), min(rect.bottom, rect.top),
                                  max(rect.left, rect.right), max(rect.bottom, rect.top)))
            elif sub in (C.FPDF_ANNOT_HIGHLIGHT, C.FPDF_ANNOT_UNDERLINE, C.FPDF_ANNOT_SQUIGGLY):
                color = _annot_color(an, (255, 235, 59) if sub == C.FPDF_ANNOT_HIGHLIGHT else (220, 38, 38))
                boxes = []
                for q in range(C.FPDFAnnot_CountAttachmentPoints(an)):
                    if C.FPDFAnnot_GetAttachmentPoints(an, q, qp):
                        xs = (qp.x1, qp.x2, qp.x3, qp.x4)
                        ys = (qp.y1, qp.y2, qp.y3, qp.y4)
                        boxes.append((min(xs), min(ys), max(xs), max(ys)))
                if not boxes and C.FPDFAnnot_GetRect(an, rect):
                    boxes.append((min(rect.left, rect.right), min(rect.bottom, rect.top),
                                  max(rect.left, rect.right), max(rect.bottom, rect.top)))
                quads.extend((b, color) for b in boxes)
        finally:
            C.FPDFPage_CloseAnnot(an)

    images: list[tuple[float, float, float, float]] = []
    fills: list[tuple[int, tuple[float, float, float, float], tuple[int, int, int]]] = []
    order: dict[int, int] = {}
    w, h = page.get_size()
    l, b, r, t = (ctypes.c_float() for _ in range(4))
    cr, cg, cb, ca = (ctypes.c_uint() for _ in range(4))
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    for i in range(C.FPDFPage_CountObjects(page)):
        obj = C.FPDFPage_GetObject(page, i)
        typ = C.FPDFPageObj_GetType(obj)
        if typ == C.FPDF_PAGEOBJ_TEXT:
            order[ctypes.cast(obj, ctypes.c_void_p).value or 0] = i
            continue
        if typ not in (C.FPDF_PAGEOBJ_IMAGE, C.FPDF_PAGEOBJ_PATH):
            continue
        if not C.FPDFPageObj_GetBounds(obj, l, b, r, t):
            continue
        box = (l.value, b.value, r.value, t.value)
        if typ == C.FPDF_PAGEOBJ_IMAGE:
            images.append(box)
            continue
        bw, bh = box[2] - box[0], box[3] - box[1]
        if bw < 3 or bh < 3 or bw * bh > _BG_MAX_AREA * w * h:
            continue
        if not (C.FPDFPath_GetDrawMode(obj, mode, stroke) and mode.value):
            continue
        if not C.FPDFPageObj_GetFillColor(obj, cr, cg, cb, ca) or ca.value < 20:
            continue
        rgb = (cr.value, cg.value, cb.value)
        chroma, light = _chroma_light(rgb)
        if chroma >= _MIN_CHROMA and light < 0.97:
            fills.append((i, box, rgb))
    return {"links": links, "quads": quads, "images": images, "fills": fills, "order": order}


def _inside(x: float, y: float, box: tuple[float, float, float, float], pad: float = 0.5) -> bool:
    return box[0] - pad <= x <= box[2] + pad and box[1] - pad <= y <= box[3] + pad


def _raw_mark(g, info: dict, body_rgb, body_size: float):  # noqa: ANN001,ANN202 — Glyph → (kind, rgb) | NEUTRAL | None
    cx, cy = (g.x0 + g.x1) / 2, (g.bottom + g.top) / 2 if g.top > g.bottom else g.y + 0.3 * g.size
    if any(_inside(cx, cy, bx) for bx in info["links"]):
        return NEUTRAL
    if any(_inside(cx, cy, bx, 0) for bx in info["images"]):
        return None
    mark = None
    for bx, rgb in info["quads"]:
        if _inside(cx, cy, bx):
            mark = ("hl", rgb)
            break
    if mark is None and g.rgb is not None and _dist(g.rgb, body_rgb) > _BODY_DIST:
        chroma, light = _chroma_light(g.rgb)
        if chroma >= _MIN_CHROMA and light <= _MAX_LIGHT:
            mark = ("text", g.rgb)
    if mark is None and info["fills"]:
        z = info["order"].get(g.obj, 1 << 30)  # 폼 안의 글자(순서를 모름)는 채움 뒤에 그려졌다고 본다
        for i, bx, rgb in info["fills"]:
            if i < z and _inside(cx, cy, bx, 0):
                mark = ("bg", rgb)  # 나중에 그린(위에 있는) 채움이 보이는 색 — 끝까지 본다
    if mark is not None and mark[0] != "hl" and g.size < _SMALL * body_size:
        return NEUTRAL
    return mark


def _family(font: str) -> str:
    """글꼴 계열 — 굵게·기울임 변형을 하나로 (LinLibertineT/TB/TI → linl, Times-Roman/-Bold → time)."""
    return re.sub(r"[^a-z]", "", font.lower())[:4]


def _template_colors(glyph_marks: list[tuple[str, object, bool]]) -> set:
    """양식으로 쓰인 표시(줄 번호 색·되풀이 글·다른 글꼴의 라벨) — [(글자, 표시, 본문 계열?)] 스트림 순서."""
    runs: dict[object, list[str]] = {}
    digits: Counter = Counter()
    alnum: Counter = Counter()
    family: Counter = Counter()
    prev, cur = None, []
    for ch, mk, fam in [*glyph_marks, ("", None, False)]:
        if mk != prev:
            if prev is not None and isinstance(prev, tuple) and cur:
                runs.setdefault(prev, []).append("".join(cur))
            cur = []
            prev = mk
        if isinstance(mk, tuple) and ch:
            cur.append(ch)
            if ch.isalnum():
                alnum[mk] += 1
                digits[mk] += ch.isdigit()
                family[mk] += fam
    bad = set()
    for mk, texts in runs.items():
        if mk[0] == "hl":
            continue  # 손으로 칠한 형광펜은 양식이 아니다
        if alnum[mk] and digits[mk] / alnum[mk] > _DIGIT_COLOR:
            bad.add(mk)
            continue
        if mk[0] == "text" and alnum[mk] and family[mk] / alnum[mk] < _FAMILY_MIN:
            bad.add(mk)  # 본문과 다른 글꼴로만 칠한 색 — 조건 이름 배지·그림 범례 같은 양식
            continue
        keys = [re.sub(r"[^0-9a-z]+", "", t.lower()) for t in texts]
        keys = [k for k in keys if k]
        if len(keys) >= _REPEAT_RUNS:
            c = Counter(keys)
            if sum(1 for k in keys if c[k] > 1) >= _REPEAT_FRAC * len(keys):
                bad.add(mk)
    return bad


def _margins(gs: list, body_rgb) -> tuple[float, float] | None:  # noqa: ANN001
    xs0 = sorted(g.x0 for g in gs if g.ch.isalpha() and g.rgb is not None and _dist(g.rgb, body_rgb) <= _BODY_DIST)
    xs1 = sorted(g.x1 for g in gs if g.ch.isalpha() and g.rgb is not None and _dist(g.rgb, body_rgb) <= _BODY_DIST)
    if len(xs0) < 50:
        return None
    return xs0[len(xs0) // 50], xs1[-1 - len(xs1) // 50]


def _doc_stream(pdf) -> tuple[str, list[int], list[tuple[str, tuple[int, int, int]]]]:  # noqa: ANN001
    """문서 전체의 (정규화 글자열, 글자별 표시 번호, 표시 표). 번호: 0 없음 · NEUTRAL · k → 표[k-1]."""
    from narani import pdfio

    pages = []
    with pdfio.open_document(pdf) as doc:
        for pi in range(len(doc)):
            page = doc[pi]
            pages.append((_page_glyphs(page.get_textpage()), _page_marks(page)))
    body_glyphs = [g for gs, _ in pages for g in gs if g.ch.isalpha() and not _MATH_FONT.search(g.font)]
    if not body_glyphs:
        return "", [], []
    body_rgb = statistics.mode(g.rgb for g in body_glyphs if g.rgb is not None) if any(
        g.rgb is not None for g in body_glyphs) else (0, 0, 0)
    body_font = statistics.mode(g.font for g in body_glyphs)
    body_size = statistics.median(g.size for g in body_glyphs if g.font == body_font)
    body_family = _family(body_font)

    seq: list[tuple[str, object, bool]] = []  # (원 글자, 표시, 본문 글꼴 계열?) — 스트림 순서
    for gs, info in pages:
        edges = _margins(gs, body_rgb)
        for g in sorted(gs, key=lambda g: g.idx):
            mk = _raw_mark(g, info, body_rgb, body_size)
            if isinstance(mk, tuple) and g.ch.isdigit() and edges and (g.x1 < edges[0] - 1 or g.x0 > edges[1] + 1):
                mk = None  # 여백의 숫자 — 줄 번호
            seq.append((g.ch, mk, _family(g.font) == body_family))
    bad = _template_colors(seq)
    table: list[tuple[str, tuple[int, int, int]]] = []
    index: dict[object, int] = {}
    chars: list[str] = []
    marks: list[int] = []
    for ch, mk, _ in seq:
        if mk is None or mk in bad:
            code = 0
        elif mk == NEUTRAL:
            code = NEUTRAL
        else:
            if mk not in index:
                table.append(mk)  # type: ignore[arg-type]
                index[mk] = len(table)
            code = index[mk]
        for c in _norm_char(ch):
            chars.append(c)
            marks.append(code)
    return "".join(chars), marks, table


# --- ②③ 마크다운에 넣기 ----------------------------------------------------------------------------------


def _blocked(line: str) -> list[tuple[int, int]]:
    """반쯤 감싸면 안 되는 덩어리들 (겹치면 합친다)."""
    spans = sorted((m.start(), m.end()) for rx in (_PROTECT, _ELEMENT, _TAG, _LINK) for m in rx.finditer(line))
    out: list[list[int]] = []
    for s, e in spans:
        if out and s < out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def _emph_regions(line: str, blocked: list[tuple[int, int]]) -> list[tuple[int, int, int, int]] | None:
    """`**…**`·`*…*` 짝 (여는 표 시작, 여는 표 끝, 닫는 표 시작, 닫는 표 끝). 짝이 안 맞으면 None."""
    stack: list[tuple[int, int]] = []
    out = []
    for m in _STARS.finditer(line):
        if any(s <= m.start() < e for s, e in blocked):
            continue
        if stack and stack[-1][1] - stack[-1][0] == m.end() - m.start():
            o = stack.pop()
            out.append((o[0], o[1], m.start(), m.end()))
        else:
            stack.append((m.start(), m.end()))
    return None if stack else out


def _flat_line(line: str, start: int, blocked: list[tuple[int, int]]) -> tuple[str, list[int]]:
    mask = bytearray(len(line))
    for s, e in blocked:
        mask[s:e] = b"\x01" * (e - s)
    for m in _STARS.finditer(line):
        mask[m.start():m.end()] = b"\x01" * (m.end() - m.start())
    out: list[str] = []
    pos: list[int] = []
    for i in range(start, len(line)):
        if mask[i]:
            continue
        for c in norm(line[i])[0]:
            out.append(c)
            pos.append(i)
    return "".join(out), pos


def _token_mark(line: str, s: int, e: int, at: dict[int, int]) -> int | None:
    """낱말의 표시 — 표시가 있는 글자 과반. 판단할 글자가 없거나 다 중립이면 None(양옆을 따른다)."""
    known = [at[i] for i in range(s, e) if i in at and line[i].isalnum() and at[i] != NEUTRAL]
    if not known:
        return None
    k, n = Counter(known).most_common(1)[0]
    return k if k > 0 and n * 2 > len(known) else 0


def _trim(line: str, s: int, e: int, mark: int, at: dict[int, int], blocked: list[tuple[int, int]],
          regions: list[tuple[int, int, int, int]] = ()) -> tuple[int, int]:
    """구간 양끝 정리 — 덩어리는 통째로 밖으로, 구두점·별표는 PDF에서도 같은 표시일 때만 안에.

    regions를 주면 구간 안에 통째로 든 강조의 여는·닫는 표는 끝에 있어도 남긴다(강조를 감싼 구간)."""
    def region(i: int) -> tuple[int, int] | None:
        return next(((bs, be) for bs, be in blocked if bs <= i < be), None)

    def whole_open(i: int) -> bool:
        return any(os_ <= i < oe and ce <= e for os_, oe, _, ce in regions)

    def whole_close(i: int) -> bool:
        return any(cs <= i < ce and os_ >= s for os_, _, cs, ce in regions)

    while s < e:
        r = region(s)
        if whole_open(s):
            break
        if r:
            s = r[1]
        elif line[s].isspace() or (not line[s].isalnum() and at.get(s) != mark):
            s += 1
        else:
            break
    while e > s:
        r = region(e - 1)
        if whole_close(e - 1):
            break
        if r:
            e = r[0]
        elif line[e - 1].isspace() or (not line[e - 1].isalnum() and at.get(e - 1) != mark):
            e -= 1
        else:
            break
    return s, e


def _fit_emphasis(s: int, e: int, regions: list[tuple[int, int, int, int]]) -> list[tuple[int, int]]:
    """강조 짝을 가로지르지 않게 — 여는/닫는 표 바로 안쪽에 닿은 끝은 표까지 넓히고, 그래도 반쯤 걸치면 나눈다."""
    for os_, oe, cs, ce in regions:
        if os_ <= s <= oe and e > oe:
            s = os_
        if cs <= e <= ce and s < cs:
            e = ce
    pieces = [(s, e)]
    for os_, oe, cs, ce in regions:
        nxt = []
        for a, b in pieces:
            inside = oe <= a and b <= cs
            outside = b <= os_ or a >= ce
            whole = a <= os_ and b >= ce
            if inside or outside or whole:
                nxt.append((a, b))
            elif a < os_ < b:  # 앞에서 들어와 강조 안에서 끝남
                nxt += [(a, os_), (oe, min(b, cs))]
            else:  # 강조 안에서 시작해 밖에서 끝남
                nxt += [(max(a, oe), cs), (ce, b)]
        pieces = nxt
    return pieces


def _valid(s: int, e: int, blocked: list[tuple[int, int]], regions: list[tuple[int, int, int, int]]) -> bool:
    if any(bs < s < be or bs < e < be for bs, be in blocked):
        return False
    for os_, oe, cs, ce in regions:
        inside, outside, whole = oe <= s and e <= cs, e <= os_ or s >= ce, s <= os_ and e >= ce
        if not (inside or outside or whole):
            return False
    return True


def _mark_line(line: str, start: int, at: dict[int, int], table: list) -> tuple[str, int]:
    blocked = _blocked(line)
    regions = _emph_regions(line, blocked)
    if regions is None:
        return line, 0  # 짝 없는 별표 — 강조 경계를 모르면 손대지 않는다
    toks: list[tuple[int, int]] = []
    marks: list[int | None] = []
    for m in _SPLIT.finditer(line, start):
        s, e = m.start(), m.end()
        toks.append((s, e))
        marks.append(None if any(bs < e and s < be for bs, be in blocked) else _token_mark(line, s, e, at))
    for k, mk in enumerate(marks):  # 중립 낱말(구두점·인용·수식)은 양옆이 같은 표시일 때만 잇는다
        if mk is None:
            prev = next((x for x in reversed(marks[:k]) if x is not None), 0)
            nxt = next((x for x in marks[k + 1:] if x is not None), 0)
            marks[k] = prev if prev == nxt and prev > 0 else 0
    runs: list[list[int]] = []  # [시작, 끝, 표시, 마지막 낱말]
    for k, ((s, e), mk) in enumerate(zip(toks, marks)):
        if not mk or mk <= 0:
            continue
        if runs and runs[-1][2] == mk and runs[-1][3] == k - 1:
            runs[-1][1], runs[-1][3] = e, k
        else:
            runs.append([s, e, mk, k])
    edits: list[tuple[int, int, int]] = []
    for s, e, mk, _ in runs:
        s, e = _trim(line, s, e, mk, at, blocked)
        if s >= e:
            continue
        for a, b in _fit_emphasis(s, e, regions):
            a, b = _trim(line, a, b, mk, at, blocked, regions)
            if a < b and any(c.isalnum() for c in line[a:b]) and _valid(a, b, blocked, regions):
                edits.append((a, b, mk))
    for a, b, mk in sorted(edits, reverse=True):
        kind, rgb = table[mk - 1]
        line = line[:a] + pdfmarks.wrap(line[a:b], kind, rgb) + line[b:]
    return line, len(edits)


def apply(md: str, stream: str, marks: list[int], table: list) -> tuple[str, int]:
    """마크다운 본문 줄에 색 표시를 넣는다. 반환: (새 마크다운, 넣은 구간 수)."""
    if not stream or not table:
        return md, 0
    lines = md.split("\n")
    start_hdr = _BODY_HDR if any(_BODY_HDR.match(ln) for ln in lines) else _ABSTRACT_HDR
    in_body = in_abstract = skip_section = fence = False
    total = 0
    for n, line in enumerate(lines):
        st = line.lstrip()
        if st.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        if st.startswith("#"):
            in_body = in_body or bool(start_hdr.match(st))
            # 초록은 앞부분이어도 넣는다 — 수정본은 초록도 고친다. 앞부분 정규화는 블록을 원문 그대로 다시
            # 쌓으므로(§front_matter) span이 살아남고, 강조와 달리 별표로 시작하지 않아 저자 주석으로 오인되지 않는다
            in_abstract = not in_body and bool(_ABSTRACT_HDR.match(st))
            skip_section = bool(_NO_EMPH_HDR.match(st))
            continue
        if not (in_body or in_abstract) or skip_section or not st or _SKIP_LINE.match(line) \
                or 'class="pdfc' in line:
            continue
        m = _LIST_PREFIX.match(line)
        start = m.end() if m else 0
        flat, pos = _flat_line(line, start, _blocked(line))
        got = _line_bits(flat, stream, marks)
        if got is None or not any(b and b > 0 for b in got):
            continue
        at = {pos[i]: b for i, b in enumerate(got) if b is not None}
        lines[n], k = _mark_line(line, start, at, table)
        total += k
    return "\n".join(lines), total


def restore(md: str, pdf) -> tuple[str, int]:  # noqa: ANN001
    """PDF 색 표시를 본문에 되살린다. 텍스트 레이어를 못 읽으면 그대로."""
    try:
        stream, marks, table = _doc_stream(pdf)
    except Exception:  # noqa: BLE001 — 안전망: 못 하면 원문 그대로
        return md, 0
    return apply(md, stream, marks, table)
