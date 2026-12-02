"""어느 판본을 인용하는가 — 프리프린트 대 출판본, 저자 표기, 출판 기록 없는 보고서, 키 연도.

다섯 사례 모두 RYLAI CHI 2027 데모 저장소의 `references.bib`에서 실측한 오류다. Crossref 제목
검색·BibTeX 변환과 Semantic Scholar(Qwen·SERI) 응답은 2026-12에 실제로 받은 것을 줄여 옮겼다.
`relation.is-preprint-of` 응답만 지어낸 것이다 — 이 TechRxiv 기록에는 실제로 관계가 없다(그래서
제목 검색에서 출판본을 고르는 게 실제로 일한 경로다). 네트워크는 쓰지 않는다.

1. Guo 외 2023 — Crossref 제목 검색 1위가 TechRxiv 프리프린트, 출판본(IEEE ICTAI)은 3위
2. 같은 논문 — 프리프린트 기록의 저자 순서가 틀렸다(Wang 먼저, PDF는 Guo 먼저)
3. Qwen2.5 Technical Report — S2가 'Qwen: An Yang'을 'Qwen An Yang'으로, SERI의 'Lifu'를 'Li-Fu'로
4. O'Connell 2003·SERI 2021 — DOI 없는 보고서가 저자·제목·연도뿐인 @misc가 됐다
5. Qwen2.5 — 파일 키는 2025인데 항목은 arXiv 2412.15115의 2024
"""

import json
import re

import pytest

from narani import bibsource, bibtex, paper_meta
from narani.workdir import WorkDir

_GUO = "Authentic Dialogue Generation to Improve Youth’s Awareness of Cybergrooming for Online Safety"
_GUO_PDF_AUTHORS = ["Zhen Guo", "Pei Wang", "Lifu Huang", "Jin-Hee Cho"]
_TECHRXIV = "10.36227/techrxiv.22102466"
_ICTAI = "10.1109/ictai59109.2023.00017"


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch):
    monkeypatch.setattr(bibsource, "_BACKOFF", ())
    bibsource.reset_sources()


class _Resp:
    def __init__(self, payload, status=200, text=""):
        self._payload, self.status_code, self.text = payload, status, text or ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Client:
    """URL 조각 → 응답. **먼저 적은 조각이 이긴다** — 구체적인 경로를 앞에 둔다."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, timeout=None, headers=None):  # noqa: ANN001, ARG002
        self.calls.append(url)
        for fragment, resp in self.routes.items():
            if fragment in url:
                return resp
        return _Resp({}, status=404)


def _cr_item(title, year, doi, families, kind, venue=""):
    return {"title": [title], "issued": {"date-parts": [[year]]}, "container-title": [venue],
            "DOI": doi, "type": kind,
            "author": [{"given": g, "family": f} for g, f in families]}


_GUO_FAMILIES_PREPRINT = [("Pei", "Wang"), ("Zhen", "Guo"), ("Lifu", "Huang"), ("Jin-Hee", "Cho")]
_GUO_FAMILIES = [("Zhen", "Guo"), ("Pei", "Wang"), ("Lifu", "Huang"), ("Jin-Hee", "Cho")]

# 실측 순서 그대로: 프리프린트 두 건(버전 DOI 포함)이 출판본보다 앞에 온다
_GUO_SEARCH = _Resp({"message": {"items": [
    _cr_item(_GUO, 2023, _TECHRXIV, _GUO_FAMILIES_PREPRINT, "posted-content"),
    _cr_item(_GUO.replace("’", "'"), 2023, _TECHRXIV + ".v1", _GUO_FAMILIES_PREPRINT,
             "posted-content"),
    _cr_item(_GUO, 2023, _ICTAI, _GUO_FAMILIES, "proceedings-article",
             "2023 IEEE 35th International Conference on Tools with Artificial Intelligence (ICTAI)"),
    _cr_item("UK young adults' safety awareness online", 2013, "10.1080/13676261.2012.710741",
             [("Sarah", "Pedersen")], "journal-article", "Journal of Youth Studies"),
]}})

# 실제 Crossref 변환 응답 그대로 (2026-12)
_ICTAI_BIB = (
    " @inproceedings{Guo_2023, title={Authentic Dialogue Generation to Improve Youth’s Awareness of "
    "Cybergrooming for Online Safety}, url={http://dx.doi.org/10.1109/ictai59109.2023.00017}, "
    "DOI={10.1109/ictai59109.2023.00017}, booktitle={2023 IEEE 35th International Conference on "
    "Tools with Artificial Intelligence (ICTAI)}, publisher={IEEE}, author={Guo, Zhen and Wang, Pei "
    "and Huang, Lifu and Cho, Jin-Hee}, year={2023}, month=Nov, pages={64–69} }")

_TECHRXIV_BIB = (
    " @article{Wang_2023, title={Authentic Dialogue Generation to Improve Youth’s Awareness of "
    "Cybergrooming for Online Safety}, url={http://dx.doi.org/10.36227/techrxiv.22102466}, "
    "DOI={10.36227/techrxiv.22102466}, publisher={Institute of Electrical and Electronics Engineers "
    "(IEEE)}, author={Wang, Pei and Guo, Zhen and Huang, Lifu and Cho, Jin-Hee}, year={2023}, "
    "month=Feb }")


# --- 1. 프리프린트보다 출판본 ------------------------------------------------


def test_the_published_version_beats_a_preprint_ranked_above_it():
    """실측 — Crossref 1·2위가 TechRxiv 프리프린트, 3위가 ICTAI 출판본. 제목·연도가 똑같다."""
    client = _Client({"semanticscholar": _Resp({"data": []}), "api.crossref.org": _GUO_SEARCH})
    got = bibsource.resolve(_GUO, authors=_GUO_PDF_AUTHORS, year=2023, client=client,
                            sources=("crossref",))

    assert got["doi"] == _ICTAI
    assert got["kind"] == "inproceedings"


def test_the_fetched_entry_is_the_conference_paper_with_its_pages():
    client = _Client({
        "semanticscholar": _Resp({"data": []}),
        f"{_ICTAI}/transform": _Resp(None, text=_ICTAI_BIB),
        f"{_TECHRXIV}/transform": _Resp(None, text=_TECHRXIV_BIB),
        "api.crossref.org/works": _GUO_SEARCH,
    })
    got = bibsource.fetch(_GUO, authors=_GUO_PDF_AUTHORS, year=2023, client=client)
    entry = bibtex.fields_from_meta(bibsource.reconcile_authors(got, _GUO_PDF_AUTHORS), "k")

    assert entry["ENTRYTYPE"] == "inproceedings"
    assert entry["doi"] == _ICTAI and entry["pages"] == "64--69"
    assert "Tools with Artificial Intelligence" in entry["booktitle"]
    assert entry["author"].startswith("Guo, Zhen")
    assert bibtex.REVIEW_FIELD not in entry  # 출판본은 순서가 맞으니 검토할 게 없다


def test_a_preprint_found_first_keeps_looking_for_the_published_version():
    """S2가 프리프린트를 먼저 주면 사다리를 멈추지 않고 Crossref에서 출판본을 찾는다."""
    client = _Client({
        "semanticscholar": _Resp({"data": [{
            "title": _GUO, "year": 2023, "externalIds": {"DOI": _TECHRXIV},
            "authors": [{"name": n} for n in ("Pei Wang", "Zhen Guo")],
            "publicationVenue": {}, "journal": {}}]}),
        "api.crossref.org": _GUO_SEARCH,
    })
    got = bibsource.resolve(_GUO, authors=_GUO_PDF_AUTHORS, year=2023, client=client,
                            look_further=True)  # `fetch`가 쓰는 방식

    assert got["doi"] == _ICTAI
    assert got["preprint_doi"] == _TECHRXIV  # 무엇을 버렸는지 기록에 남긴다
    assert not any("openalex" in c for c in client.calls)  # 종량제 출처는 출판본 찾기에 안 쓴다


def test_a_crossref_preprint_relation_points_to_the_published_doi():
    """제목 검색으로 못 찾아도 프리프린트 기록의 `relation.is-preprint-of`가 출판본을 가리킨다."""

    class _Routed(_Client):  # 같은 /works 경로를 params(제목 검색 여부)로 가른다
        def get(self, url, params=None, timeout=None, headers=None):  # noqa: ANN001, ARG002
            self.calls.append(url)
            if "semanticscholar" in url:
                return _Resp({"data": []})
            if (params or {}).get("query.bibliographic"):  # 제목 검색엔 프리프린트만 나온다
                return _Resp({"message": {"items": [
                    _cr_item(_GUO, 2023, _TECHRXIV, _GUO_FAMILIES_PREPRINT, "posted-content")]}})
            if url.endswith(f"/works/{_TECHRXIV}"):
                return _Resp({"message": {"type": "posted-content", "relation": {
                    "is-preprint-of": [{"id-type": "doi", "id": _ICTAI}]}}})
            return _Resp({}, status=404)

    client = _Routed({})
    got = bibsource.resolve(_GUO, authors=_GUO_PDF_AUTHORS, year=2023, client=client,
                            sources=("s2", "crossref"), look_further=True)

    assert got["doi"] == _ICTAI and got["preprint_doi"] == _TECHRXIV


def test_a_cached_preprint_record_renders_as_misc_and_asks_for_a_new_lookup():
    """이 규칙 전에 받아 둔 기록(실측: Guo의 TechRxiv 기록, kind=article)도 항목은 @misc로."""
    cached = {"title": _GUO, "kind": "article", "doi": _TECHRXIV, "month": "feb",
              "author_latex": "Wang, Pei and Guo, Zhen and Huang, Lifu and Cho, Jin-Hee",
              "authors": ["Pei Wang", "Zhen Guo", "Lifu Huang", "Jin-Hee Cho"]}
    got = bibsource.reconcile_authors(bibsource.settle_preprint(cached), _GUO_PDF_AUTHORS)
    entry = bibtex.fields_from_meta(got, "k")

    assert entry["ENTRYTYPE"] == "misc"
    assert f"cites the preprint {_TECHRXIV}" in entry[bibtex.REVIEW_FIELD]
    assert entry["author"].startswith("Guo, Zhen")
    # arXiv 프리프린트는 표시하지 않는다 — 출판되지 않는 게 흔하다
    assert "review" not in bibsource.settle_preprint({"title": "RoBERTa", "arxiv": "1907.11692"})


def test_a_preprint_with_no_published_version_is_a_misc_entry_not_an_article():
    """Crossref는 TechRxiv 프리프린트를 @article로 준다(실측) — 실린 저널이 없으니 @misc다."""
    client = _Client({
        "semanticscholar": _Resp({"data": []}),
        f"{_TECHRXIV}/transform": _Resp(None, text=_TECHRXIV_BIB),
        "api.crossref.org/works": _Resp({"message": {"items": [
            _cr_item(_GUO, 2023, _TECHRXIV, _GUO_FAMILIES_PREPRINT, "posted-content")]}}),
    })
    got = bibsource.fetch(_GUO, authors=_GUO_PDF_AUTHORS, year=2023, client=client)

    assert got["doi"] == _TECHRXIV and got["kind"] == "misc"


def test_a_published_paper_by_the_same_authors_does_not_beat_our_preprint():
    """출판본 우선은 '같은 제목 무리' 안에서만 — 같은 저자의 다른 논문이 프리프린트를 이기면 안 된다."""
    ours = "Large Language Models for Simulating Online Grooming Conversations"
    sequel = "Large Language Models for Simulating Online Grooming Conversations in Games"
    cands = [
        {"title": ours, "authors": ["Zhen Guo"], "year": 2024, "doi": "10.48550/arXiv.2401.00001"},
        {"title": sequel, "authors": ["Zhen Guo"], "year": 2024, "doi": "10.1145/1", "kind": "article"},
    ]
    got = bibsource._best(ours, cands, authors=["Zhen Guo"], year=2024)
    assert got["doi"] == "10.48550/arXiv.2401.00001"


def test_refetching_a_different_version_does_not_inherit_the_old_versions_fields():
    old = {"title": _GUO, "doi": _TECHRXIV, "month": "feb", "publisher": "IEEE", "kind": "article"}
    new = {"title": _GUO, "doi": _ICTAI, "kind": "inproceedings", "pages": "64–69"}
    assert "month" not in bibsource.keep_old_values(new, old)
    # 같은 판본을 다시 받았을 때 빈 칸 채우기는 그대로
    assert bibsource.keep_old_values({**new, "venue": ""}, {**new, "venue": "ICTAI"})["venue"] == "ICTAI"


@pytest.mark.parametrize(("doi", "preprint"), [
    ("10.36227/techrxiv.22102466", True), ("10.48550/arXiv.2412.15115", True),
    ("10.2139/ssrn.2211242", True), ("10.31219/osf.io/abcde", True),
    ("10.1101/2020.03.01.123456", True), ("10.1101/gr.123456.111", False),  # Genome Research
    ("10.1109/ictai59109.2023.00017", False),
])
def test_preprint_dois_are_told_apart_from_journal_dois(doi, preprint):
    assert bibsource.is_preprint({"doi": doi}) is preprint


# --- 2. 첫 저자 -------------------------------------------------------------


def test_a_record_with_the_authors_out_of_order_follows_the_pdf_and_says_so():
    """같은 사람들인데 순서만 다르면 PDF 순서 — 출판사의 이름 표기는 지키고 검토 표시를 단다."""
    record = {"title": _GUO, "authors": ["Pei Wang", "Zhen Guo", "Lifu Huang", "Jin-Hee Cho"],
              "author_latex": "Wang, Pei and Guo, Zhen and Huang, Lifu and Cho, Jin-Hee"}
    got = bibsource.reconcile_authors(record, _GUO_PDF_AUTHORS)

    assert got["author_latex"] == "Guo, Zhen and Wang, Pei and Huang, Lifu and Cho, Jin-Hee"
    assert got["authors"][0] == "Zhen Guo"
    assert "author order follows the PDF" in got["review"][0]
    entry = bibtex.fields_from_meta(got, "k")
    assert "Pei Wang first" in entry[bibtex.REVIEW_FIELD]
    assert bibtex.verify(bibtex.render(entry), entry)[0]


def test_a_different_first_author_with_different_people_is_only_flagged():
    record = {"title": "T", "authors": ["Ann Other", "Zhen Guo"]}
    got = bibsource.reconcile_authors(record, ["Zhen Guo", "Pei Wang"])

    assert got["authors"] == ["Ann Other", "Zhen Guo"]  # 어느 쪽이 맞는지 모르니 바꾸지 않는다
    assert got["review"] == ["first author differs: the PDF has Zhen Guo, "
                             "the online record has Ann Other"]


def test_matching_first_authors_add_no_review_note():
    record = {"authors": ["Zhen Guo", "Pei Wang"], "author_latex": "Guo, Zhen and Wang, Pei"}
    assert "review" not in bibsource.reconcile_authors(record, ["Zhen Guo", "Pei Wang"])


# --- 3. 단체 저자·지어낸 하이픈 -------------------------------------------------


# 실제 S2 응답에서 저자를 44명 중 셋만 남겼다 (2026-12)
_QWEN_S2 = _Resp({"data": [{
    "title": "Qwen2.5 Technical Report", "year": 2024,
    "externalIds": {"ArXiv": "2412.15115", "DBLP": "journals/corr/abs-2412-15115",
                    "DOI": "10.48550/arXiv.2412.15115", "CorpusId": 274859421},
    "authors": [{"name": n} for n in ("Qwen An Yang", "Bao-Song Yang", "Bei-Chen Zhang")],
    "publicationVenue": {"name": "arXiv.org", "alternate_names": ["ArXiv"]},
    "journal": {"name": "ArXiv", "volume": "abs/2412.15115"}, "venue": "arXiv.org"}]})


def test_a_team_author_from_the_pdf_becomes_one_braced_name():
    client = _Client({"semanticscholar": _QWEN_S2, "api.crossref.org": _Resp({"message": {}})})
    got = bibsource.fetch("Qwen2.5 Technical Report", authors=["Qwen Team"], year=2025,
                          client=client)
    entry = bibtex.fields_from_meta(bibsource.reconcile_authors(got, ["Qwen Team"]), "k")

    assert entry["author"] == "{Qwen Team}"  # .bib에서 author = {{Qwen Team}}
    assert re.search(r"author\s*= \{\{Qwen Team\}\},", bibtex.render(entry))
    assert entry["ENTRYTYPE"] == "misc" and entry["eprint"] == "2412.15115"
    assert entry["year"] == "2024"


def test_team_names_are_kept_whole_even_without_a_record():
    assert bibtex.fields_from_meta({"title": "T", "authors": ["Gemini Team"]}, "k")["author"] \
        == "{Gemini Team}"
    assert bibtex._author("Meta AI") == "{Meta AI}"
    # 사람 이름은 그대로 접는다 — 'Ai' 성, 'Group'이 아닌 이름
    assert bibtex._author("Qingyao Ai") == "Ai, Qingyao"
    assert bibtex._author("Lifu Huang") == "Huang, Lifu"


def test_without_a_publisher_record_the_pdf_author_names_are_used():
    """실측 — SERI는 DOI가 없어 S2 기록만 남았고, S2는 'Lifu Huang'을 'Li-Fu Huang'으로 줬다."""
    client = _Client({
        "semanticscholar": _Resp({"data": [{
            "title": "SERI: Generative Chatbot Framework for Cybergrooming Prevention",
            "year": 2021, "externalIds": {"CorpusId": 251498190}, "venue": "",
            "authors": [{"name": n} for n in ("Pei Wang", "Zhen Guo", "Li-Fu Huang", "Jin-Hee Cho")],
            "publicationVenue": None, "journal": None}]}),
    })
    pdf = ["Pei Wang", "Zhen Guo", "Lifu Huang", "Jin-Hee Cho"]
    got = bibsource.fetch("SERI: Generative Chatbot Framework for Cybergrooming Prevention",
                          authors=pdf, year=2021, client=client)

    assert got["authors"] == pdf


def test_a_hyphen_the_source_invented_is_undone_but_real_corrections_are_kept():
    """이미 받아 둔 기록(옛 버전이 S2 이름을 저장한 것)도 항목을 만들 때 PDF 표기로 돌아간다."""
    cached = {"authors": ["Pei Wang", "Zhen Guo", "Li-Fu Huang", "Jin-Hee Cho"]}
    got = bibsource.reconcile_authors(cached, ["Pei Wang", "Zhen Guo", "Lifu Huang", "Jin-Hee Cho"])
    assert got["authors"][2] == "Lifu Huang"
    assert "Huang, Lifu" in bibtex.fields_from_meta(got, "k")["author"]

    latex = {"authors": ["Bao-Song Yang"], "author_latex": "Yang, Bao-Song"}
    assert bibsource.reconcile_authors(latex, ["Baosong Yang"])["author_latex"] == "Yang, Baosong"

    # 하이픈·띄어쓰기 말고 다른 차이는 출판사가 맞다 (철자 교정, 가운데 이름)
    fixed = {"authors": ["Tasfia Mashiat", "Cecilia D. Shelton"]}
    assert bibsource.reconcile_authors(fixed, ["Tasfa Mashiat", "Cecilia Shelton"])["authors"] \
        == ["Tasfia Mashiat", "Cecilia D. Shelton"]


# --- 4. 출판 기록 없는 보고서 ------------------------------------------------


def test_a_document_without_any_record_becomes_a_techreport_with_its_institution():
    """실측 — O'Connell 2003. PDF에 'technical report'라는 말은 없고 소속만 있다."""
    meta = {"title": "A Typology of Child Cybersexploitation and Online Grooming Practices",
            "authors": ["Rachel O'Connell"], "year": 2003, "venue": ""}
    got = bibsource.guess_report(
        meta, affiliations=["Cyberspace Research Unit University of Central Lancashire"])
    entry = bibtex.fields_from_meta(got, "k")

    assert entry["ENTRYTYPE"] == "techreport"
    assert entry["institution"] == "Cyberspace Research Unit University of Central Lancashire"
    assert "@techreport is a guess" in entry[bibtex.REVIEW_FIELD]
    assert bibtex.verify(bibtex.render(entry), entry)[0]


def test_the_institution_is_cut_out_of_a_department_affiliation():
    """실측 — SERI의 네 저자 모두 'Computer Science, Virginia Tech, VA, USA'."""
    got = bibsource.guess_report(
        {"title": "SERI", "kind": "", "authors": ["Pei Wang"], "year": 2021},
        affiliations=["Computer Science, Virginia Tech, VA, USA"] * 4)
    assert got["kind"] == "techreport" and got["institution"] == "Virginia Tech"


def test_a_report_stated_in_the_pdf_is_noted_as_such():
    got = bibsource.guess_report(
        {"title": "A Study of Things", "authors": ["A B"]},
        affiliations=["Department of CS, Stanford University"],
        front_text="# A Study of Things\n\nTechnical Report CS-TR-2019-04\n")
    assert got["institution"] == "Stanford University"
    assert "the PDF calls itself a report" in got["review"][0]


@pytest.mark.parametrize("record", [
    {"title": "Qwen2.5 Technical Report", "kind": "misc", "arxiv": "2412.15115"},  # 프리프린트
    {"title": "T", "doi": "10.1145/1"},  # 출판 기록이 있다
    {"title": "T", "venue": "Proceedings of CHI"},  # 학회가 있다
    {"title": "T", "kind": "article"},  # 종류가 이미 정해졌다
])
def test_records_with_a_venue_doi_or_arxiv_are_not_turned_into_reports(record):
    got = bibsource.guess_report(record, affiliations=["MIT"],
                                 front_text="# Qwen2.5 Technical Report\n")
    assert got == record


def test_a_thesis_is_not_guessed_to_be_a_report():
    got = bibsource.guess_report({"title": "Teen Safety Online", "authors": ["A B"]},
                                 affiliations=["Virginia Tech"],
                                 front_text="A dissertation submitted to the faculty")
    assert got.get("kind") != "techreport"


# --- 5. 키 연도 = 항목 연도 ---------------------------------------------------


@pytest.fixture()
def qwen_wd(tmp_path):
    work = WorkDir(tmp_path / "2025_Qwen25TechnicalReport_Team" / "2025_Qwen25TechnicalReport_Team.md4")
    work.ensure()
    work.paper_meta_json.write_text(json.dumps(
        {"title": "Qwen2.5 Technical Report", "authors": ["Qwen Team"], "year": 2025,
         "venue": "", "short_title": "Qwen25TechnicalReport"}), encoding="utf-8")
    return work


def test_the_naming_rule_uses_the_year_of_the_cited_version(qwen_wd):
    assert paper_meta.cited_year(qwen_wd) == 2025  # 기록이 없으면 PDF 연도
    client = _Client({"semanticscholar": _QWEN_S2})
    bibsource.update_workdir(qwen_wd, client=client)

    assert paper_meta.cited_year(qwen_wd) == 2024
    assert paper_meta.naming_meta(qwen_wd)["year"] == 2024
    assert paper_meta.folder_base(paper_meta.naming_meta(qwen_wd), "{year}_{title}_{author}") \
        == "2024_Qwen25TechnicalReport_Team"


def test_a_year_the_user_typed_wins_over_the_record(qwen_wd):
    bibsource.update_workdir(qwen_wd, client=_Client({"semanticscholar": _QWEN_S2}))
    meta = json.loads(qwen_wd.paper_meta_json.read_text(encoding="utf-8"))
    qwen_wd.paper_meta_json.write_text(json.dumps({**meta, "user_fields": ["year"]}),
                                       encoding="utf-8")
    assert paper_meta.cited_year(qwen_wd) == 2025


def test_an_entry_whose_key_year_disagrees_is_flagged_until_renamed(qwen_wd):
    bibsource.update_workdir(qwen_wd, client=_Client({"semanticscholar": _QWEN_S2}))
    key, text = bibtex.entry_for(qwen_wd)

    assert key == "2025_Qwen25TechnicalReport_Team"  # 키는 몰래 바뀌지 않는다
    assert "year          = {2024}" in text or "= {2024}" in text
    assert "citation key year 2025 differs from entry year 2024" in text
    assert "{{Qwen Team}}" in text


def test_entry_for_turns_a_recordless_report_into_a_techreport(tmp_path):
    """오프라인 경로 — 기록 없이 paper_meta와 추출 단계의 authors.json만으로."""
    work = WorkDir(tmp_path / "2003_CybersexploitationGrooming_OConnell" / "2003_CybersexploitationGrooming_OConnell.md4")
    work.ensure()
    work.paper_meta_json.write_text(json.dumps(
        {"title": "A Typology of Child Cybersexploitation and Online Grooming Practices",
         "authors": ["Rachel O'Connell"], "year": 2003, "venue": ""}), encoding="utf-8")
    work.authors_json.parent.mkdir(parents=True, exist_ok=True)
    work.authors_json.write_text(json.dumps([{
        "name": "Rachel O'Connell", "emails": ["ro-connell@uclan.ac.uk"],
        "affiliations": ["Cyberspace Research Unit University of Central Lancashire"]}]),
        encoding="utf-8")
    key, text = bibtex.entry_for(work)

    assert text.startswith("@techreport{2003_CybersexploitationGrooming_OConnell,")
    assert "University of Central Lancashire" in text and "x-review" in text
    assert "citation key year" not in text  # 2003 = 2003


# --- 넓게 적용되는 규칙의 오탐 막기 -------------------------------------------


def test_a_same_title_paper_by_other_people_does_not_replace_our_preprint():
    """게이트는 긴 제목이면 제목만으로 통과시킨다 — 프리프린트를 버릴 때는 저자까지 겹쳐야 한다."""
    client = _Client({
        "semanticscholar": _QWEN_S2,
        "api.crossref.org/works": _Resp({"message": {"items": [
            _cr_item("Qwen2.5 Technical Report", 2025, "10.9999/other", [("Ann", "Other")],
                     "journal-article", "Some Journal")]}}),
    })
    got = bibsource.resolve("Qwen2.5 Technical Report", authors=["An Yang"], client=client,
                            look_further=True)
    assert got["arxiv"] == "2412.15115" and got["doi"] == "10.48550/arXiv.2412.15115"


def test_reference_lookups_do_not_spend_extra_requests_on_preprints():
    """`cite.resolve`가 쓰는 기본값은 사다리를 더 내려가지 않는다 (참고문헌 수백 건 × 요청)."""
    client = _Client({"semanticscholar": _QWEN_S2})
    got = bibsource.resolve("Qwen2.5 Technical Report", client=client)
    assert got["arxiv"] == "2412.15115"
    assert client.calls == [bibsource.S2_MATCH_URL]


def test_a_truncated_pdf_author_list_does_not_replace_the_source_list():
    client = _Client({"semanticscholar": _Resp({"data": [{
        "title": "SERI: Generative Chatbot Framework for Cybergrooming Prevention", "year": 2021,
        "externalIds": {}, "venue": "", "publicationVenue": None, "journal": None,
        "authors": [{"name": n} for n in ("Pei Wang", "Zhen Guo", "Li-Fu Huang", "Jin-Hee Cho")]}]})})
    got = bibsource.fetch("SERI: Generative Chatbot Framework for Cybergrooming Prevention",
                          authors=["Pei Wang", "Zhen Guo"], year=2021, client=client)
    assert len(got["authors"]) == 4


@pytest.mark.parametrize("front", [
    "Permission to make digital or hard copies of all or part of this work ... © 2024 ACM",
    "arXiv:2401.01234v2 [cs.CL] 3 Jan 2024",
    "https://doi.org/10.1145/3613904.3642000",
    "In Proceedings of the 2024 Conference on Empirical Methods",
])
def test_a_published_looking_paper_whose_lookup_failed_is_not_called_a_report(front):
    """조회가 실패한 것(레이트리밋·오프라인)과 기록이 정말 없는 것을 머리말의 흔적으로 가른다."""
    got = bibsource.guess_report({"title": "A Study of Things", "authors": ["A B"]},
                                 affiliations=["Virginia Tech"], front_text=front)
    assert got.get("kind") != "techreport" and "review" not in got


def test_person_names_are_not_mistaken_for_teams():
    for name in ("The Anh Han", "Qingyao Ai", "Kevin Groupe"):
        assert not bibtex.is_corporate(name)
    for name in ("Qwen Team", "Gemini Team", "The SciPy Community", "Meta AI"):
        assert bibtex.is_corporate(name)


def test_a_lost_diacritic_is_not_a_different_first_author():
    record = {"authors": ["Kathrin Söllner", "Ann Other"]}
    assert "review" not in bibsource.reconcile_authors(record, ["Kathrin Sollner", "Ann Other"])


def test_bulk_naming_keeps_the_year_an_existing_key_already_uses(qwen_wd):
    """일괄 정리는 원고가 이미 `\\cite`하는 키를 이 규칙 때문에 바꾸지 않는다 — 한 편씩 바꾼다."""
    bibsource.update_workdir(qwen_wd, client=_Client({"semanticscholar": _QWEN_S2}))
    assert paper_meta.naming_meta(qwen_wd, keep_key_year=True)["year"] == 2025  # PDF 연도 키 유지
    assert paper_meta.naming_meta(qwen_wd)["year"] == 2024  # 한 편 이름 바꾸기·힌트는 인용 연도


def test_all_caps_or_period_only_pdf_names_do_not_replace_the_record():
    """실측(서재 404편 비교): PDF가 'JAMES B.'처럼 대문자로 찍거나 마침표만 다른 경우는 옮기지 않는다."""
    record = {"authors": ["James B. Avey", "Robert L Bangert-Drowns"],
              "author_latex": "Avey, James B. and Bangert-Drowns, Robert L"}
    got = bibsource.reconcile_authors(record, ["JAMES B. AVEY", "Robert L. Bangert-Drowns"])
    assert got["author_latex"] == "Avey, James B. and Bangert-Drowns, Robert L"


def test_entry_for_reads_the_pdf_first_page_before_guessing_a_report(tmp_path, monkeypatch):
    """조회가 안 된 학회 논문(ChainForge, CHI '24 실측)은 ACM 문구가 PDF 1페이지에만 있다."""
    work = WorkDir(tmp_path / "2024_ChainForge_Arawjo" / "2024_ChainForge_Arawjo.md4")
    work.ensure()
    work.paper_meta_json.write_text(json.dumps(
        {"title": "ChainForge: A Visual Toolkit for Prompt Engineering", "authors": ["Ian Arawjo"],
         "year": 2024, "venue": ""}), encoding="utf-8")
    work.authors_json.parent.mkdir(parents=True, exist_ok=True)
    work.authors_json.write_text(json.dumps([{"name": "Ian Arawjo",
                                              "affiliations": ["Harvard University"]}]))
    monkeypatch.setattr(paper_meta, "_pdf_head", lambda wd, limit=700: (
        "Permission to make digital or hard copies of all or part of this work for personal"))
    assert bibtex.entry_for(work)[1].startswith("@misc{")
