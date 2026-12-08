"""PDF 색 표시의 번역 — 짧은 짝 표지로 넘기고 짝이 맞는 것만 되살린다. 잃어도 번역은 통과한다."""

from __future__ import annotations

import re

from narani import pdfmarks
from narani.llm import FakeProvider
from narani.translate import engine

BLUE = pdfmarks.open_tag("text", (0, 0, 255))
HL = pdfmarks.open_tag("hl", (255, 255, 0))
SRC = f"We now ask how people {BLUE}revise their drafts</span> in {HL}practice</span>.\n"


def _body(user: str) -> str:
    lines = user.split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith(("=== 번역할 본문", "=== Text to translate")):
            return "\n".join(lines[i + 1:])
    return user


def _provider(fn):
    seen = {}

    def complete(system, user):
        seen["system"], seen["user"] = system, user
        return fn(_body(user))

    return FakeProvider(complete_fn=complete), seen


def _korean(text: str) -> str:
    """가짜 번역가 — 낱말을 바꾸고 어순을 뒤집되 표지는 해당 번역어에 붙여 둔다."""
    m1 = re.search(r"<m1>(.*?)</m1>", text)
    m2 = re.search(r"<m2>(.*?)</m2>", text)
    assert m1 and m2 and m1.group(1) == "revise their drafts" and m2.group(1) == "practice"
    return "우리는 이제 사람들이 <m2>실제로</m2> 어떻게 <m1>초안을 고치는지</m1> 묻는다.\n"


def test_shrink_expand_roundtrip():
    short, table = pdfmarks.shrink(SRC)
    assert "pdfc" not in short and "<m1>revise their drafts</m1>" in short and "<m2>practice</m2>" in short
    assert pdfmarks.expand(short, table) == SRC


def test_spans_carry_onto_translated_words():
    p, seen = _provider(_korean)
    out, missing = engine.translate_chunk(p, "SYS", SRC)
    assert missing == []
    assert "pdfc" not in seen["user"]  # 모델은 긴 태그를 보지 않는다
    assert out == (f"우리는 이제 사람들이 {HL}실제로</span> 어떻게 {BLUE}초안을 고치는지</span> 묻는다.\n")


def test_marks_rule_only_for_chunks_with_marks():
    p, seen = _provider(lambda b: b)
    engine.translate_chunk(p, "SYS", "No colour here.\n")
    assert seen["system"] == "SYS"  # 고정 프롬프트는 그대로 (옛 캐시 키·프롬프트 캐싱)
    engine.translate_chunk(p, "SYS", SRC)
    assert seen["system"].startswith("SYS") and "<m1>" in seen["system"]
    engine.translate_chunk(p, "SYS", SRC, lang="ja")
    assert "Color marks" in seen["system"]


def test_dropped_or_mangled_marks_degrade_without_failing():
    cases = {
        "우리는 사람들이 실제로 어떻게 초안을 고치는지 묻는다.\n": [],  # 표지를 통째로 버림
        "우리는 사람들이 <m2>실제로 어떻게 <m1>초안을 고치는지</m1> 묻는다.\n": [BLUE],  # 닫힘 하나 잃음
        "우리는 <m1>사람들이</m2> 실제로 <m9>어떻게</m9> 고친다.\n": [],  # 짝 어긋남·모르는 번호
        "<m1>우리는</m1> <m1>사람들이</m1> 묻는다.\n": [BLUE],  # 같은 번호 두 번 — 처음 것만
        "<m1>우리는 <m2>사람들이</m1> 묻는다</m2>.\n": [BLUE],  # 엇갈림 — 먼저 닫힌 것만
        "<m2>우리는 <m1>사람들이</m1> 묻는다</m2>.\n": [BLUE],  # 포갬 — 안쪽만 (span은 포개지 않는다)
    }
    for reply, opens in cases.items():
        p, _ = _provider(lambda b, r=reply: r)
        text, status, problems = engine.translate_with_retry(p, "SYS", SRC)
        assert status == "ok" and problems == [], reply  # 색 표지 때문에 재시도·영어 통과하지 않는다
        assert not re.search(r"</?m\d", text)
        assert [m.group(0) for m in pdfmarks.OPEN_RE.finditer(text)] == opens
        assert text.count("<span") == text.count("</span>")


def test_spans_inside_protected_links_and_math_survive():
    src = f"{BLUE}see [the appendix](#sec-a) where $k = 3$</span> holds.\n"
    p, seen = _provider(lambda b: b)
    out, missing = engine.translate_chunk(p, "SYS", src)
    assert missing == [] and out == src
    assert "⟦MD4_" in seen["user"] and "<m1>" in seen["user"]


def test_context_tail_is_stripped_of_marks():
    p, seen = _provider(lambda b: b)
    engine.translate_chunk(p, "SYS", "Plain.\n", context_tail=f"Earlier {BLUE}revised</span> text.")
    assert "pdfc" not in seen["user"] and "<m" not in seen["user"].split("===")[1]


def test_literal_m_tags_in_text_without_marks_are_untouched():
    p, _ = _provider(lambda b: b)
    out, _ = engine.translate_chunk(p, "SYS", "Use the <m1> token in the template.\n")
    assert out == "Use the <m1> token in the template.\n"


def test_export_targets():
    md = f"A {BLUE}revised</span> word.\n"
    assert pdfmarks.for_export(md, "notion") == "A revised word.\n"
    obs = pdfmarks.for_export(md, "obsidian")
    assert 'style="color:#0000ff' in obs and re.sub(r"<[^>]+>", "", obs) == "A revised word.\n"


def test_run_translate_end_to_end_keeps_spans(tmp_path):
    from narani import pipeline
    from narani.ir import GlossaryList
    from narani.translate.apply import run_translate
    from narani.workdir import WorkDir

    src = tmp_path / "p.md"
    src.write_text("# A Paper\n\n## Abstract\n\nWe study drafts.\n\n## 1 Introduction\n\n" + SRC
                   + "\nAnother plain paragraph.\n", encoding="utf-8")
    wd = WorkDir(tmp_path / "p.md4")
    pipeline.convert(src, wd)
    users = []

    def complete(system, user):
        users.append(user)
        return _body(user)

    p = FakeProvider(complete_fn=complete, parse_fn=lambda s, u, schema: GlossaryList(entries=[]), model="m")
    summary = run_translate(wd, p, "해라체", workers=1)
    assert summary["passthrough"] == 0
    ko = wd.ko_md.read_text(encoding="utf-8")
    assert SRC.strip() in ko  # 같은 표기로 돌아왔다
    assert not any("pdfc" in u for u in users)
    assert "pdfc" not in wd.context_md.read_text(encoding="utf-8")
