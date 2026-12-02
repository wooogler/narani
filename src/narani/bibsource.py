"""정확한 BibTeX를 논문 API에서 **가져온다** — 우리가 PDF에서 읽은 값으로 조립하지 않고.

`bibtex.py`는 `paper_meta.json`(LLM이 front matter에서 읽은 제목·저자·연도·venue)으로 항목을
조립한다. 그 방식의 한계가 실측으로 드러났다 — NIRVANA 프로젝트의 `references.bib` 57개 항목:

| 증상 | 개수 |
|---|---|
| venue가 아예 없음(`@misc`로 떨어짐) | 30 |
| venue가 논문 각주의 약칭(`CHI '24`, `L@S '19`) | 7 |
| 그중 `@article`로 잘못 분류(학회인데 `journal =`) | 5 |
| DOI·pages·volume·publisher | **0** |
| 연도가 틀림(출판사 기록과 대조) | 6 |
| 제목·저자에 추출 손상(`HaLLMark Efect`, `Scafolding`) | 2 |

PDF 1페이지에 없는 것은 LLM도 만들어 낼 수 없다. `enrich.py`가 빈 연도·venue를 채우긴 하지만
그건 **paper_meta의 빈칸 메우기**이고, BibTeX 항목이 필요로 하는 pages·publisher·DOI·정확한
booktitle은 애초에 그 스키마에 없다. 그래서 서지 항목은 조립 대신 **출판 기록을 받아온다**.

## 두 단계로 나눈다 — 신원 확인과 서지 원본은 다른 일이다

1. **신원**: 제목으로 "이 논문이 어느 것인가"를 찾는다. Ai2의 Semantic Scholar가 제일 잘 찾는다
   (실측 63편 중 51편을 `search/match` 한 번에, 추출 오타가 있는 제목까지 — `HaLLMark Efect`
   → 유사도 0.996으로 정본을 찾아냈다).
2. **서지 원본**: 찾은 DOI로 **Crossref**에서 출판사가 등록한 항목을 그대로 받는다.

**두 단계를 나눈 이유가 이 모듈의 핵심이다.** Semantic Scholar의 `year`는 그 논문이 세상에
처음 나온 해(주로 arXiv 프리프린트)라 출판 연도와 다르다 — 실측: Crossref 기록이 있는 48편 중
**10편(21%)에서 연도가 어긋났고, 어긋날 때마다 Crossref가 맞았다**(CHI '26 논문을 2025로,
HaLLMark를 2023으로, AI Ghostwriter를 2023으로). 그러니 S2는 **찾는 데만** 쓰고 값은 쓰지 않는다.

DBLP도 후보였으나 뺐다. booktitle에 개최지·날짜가 박혀 있고(`{CHI} '22: ... New Orleans, LA,
USA, 29 April 2022 - 5 May 2022`), 무엇보다 S2가 준 DBLP 키가 **형제 레코드를 가리킨 실측 사고**가
있다(CS50 논문이 SIGCSE 본문 대신 Volume 2 초록 레코드로 연결됐다). 출처를 늘리는 것보다
출판사 기록 하나를 제대로 쓰는 편이 낫다.

## 제목이 비슷하다고 같은 논문이 아니다 — 게이트가 이 모듈에서 제일 조심스러운 부분

`enrich.py`가 쓰는 "유사도 0.90 이상이면 채택"은 **충분하지 않다**. 실측:

- `"...Grammarly to Improve Students' Writing Skills"`(2020, ICDEL)와
  `"...Grammarly to Improve Saudi Students' Writing Skills"`(2024, 다른 저널)의 유사도는
  **0.9595** — 단어 하나 차이로 게이트를 통과한다. 잘못된 연도가 조용히 들어온다.
- 반대로 `"Keystroke Logging in Writing Research"`(출판사 기록)와 우리가 읽은 부제 포함 제목의
  유사도는 **0.5606** — 같은 논문인데 거절된다.

그래서 제목 하나로 판단하지 않고 **저자 성**과 **연도**로 교차 확인한다(`matches`). 그리고
후보를 하나만 받지 않는다 — Crossref는 순위 1위가 정답이 아닐 때가 있어(위 Grammarly 사례에서
1위가 오답, 2위가 정답) 여러 개를 받아 **유사도가 가장 높은 것**을 고른다.

## 받아온 문자열을 그대로 쓰지 않는다

Crossref BibTeX는 LaTeX가 아니라 유니코드·HTML을 섞어 준다 (실측: `’` 44회, `–` 38회,
`&amp;` 2회, `pages={1–15}`). 그대로 .bib에 넣으면 pdflatex+bibtex에서 깨진다. `normalize`가
타이포그래피를 BibTeX 관례로 바꾸고(`–`→`--`), 나머지 이스케이프는 `bibtex._escape`에 맡긴다.
"""

from __future__ import annotations

import re

from narani.enrich import (
    MIN_TITLE_WORDS,
    USER_AGENT,
    clean_venue,
    similarity,
    usable_title,
)

S2_MATCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search/match"
S2_FIELDS = "title,year,venue,publicationVenue,authors,externalIds,publicationTypes,journal"
CROSSREF_URL = "https://api.crossref.org/works"
OPENALEX_URL = "https://api.openalex.org/works"
TIMEOUT = 20.0

# 제목만으로 확신할 수 있는 선 — 추출 오타(‘Efect’→‘Effect’)는 0.99대라 이 아래로 내려가지 않는다.
STRONG_SIMILARITY = 0.97
# 저자·연도로 교차 확인하면 받아들이는 선 (enrich의 0.90과 같은 값이지만 여기서는 단독 근거가 아니다)
MIN_SIMILARITY = 0.90
# 부제가 잘린 기록을 구제할 때 요구하는 최소 길이 — 짧은 제목의 부분일치는 우연일 수 있다
MIN_CONTAINED_LEN = 25
# Crossref에서 받아 볼 후보 수. 1위가 정답이 아닌 실측 사례가 있어 여러 개를 보고 고르는데,
# **5개로는 모자란다**: Emig 1977의 원본(CCC)은 Crossref 순위 **8위**로 나오고 1·2위는 2020·2024년
# 재수록본이다. 12개까지 보면 원본이 들어오고 `_best`의 연도 비교가 제대로 고를 수 있다.
# 요청 수는 그대로(한 번)라 비용 차이가 없다 — 걸러내는 일은 게이트가 어차피 후보마다 한다.
CANDIDATES = 12

# arXiv가 발급하는 DataCite DOI. Crossref에는 없으므로 조회하지 않고 프리프린트로 취급한다.
_ARXIV_DOI_PREFIX = "10.48550/"
_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")
# 출판사가 철회한 논문은 제목 앞에 그렇게 적어 준다 (실측: Crossref가 "RETRACTED ARTICLE: …").
# 제목에서 지우지 않는다 — 참고문헌 목록에 그대로 찍혀야 눈에 띈다. 다만 표시용으로 따로 기록한다.
_RETRACTED_RE = re.compile(r"^\s*(retracted|withdrawn)\b[\s:.\-–]*", re.I)
# 저장소는 학회·저널이 아니다. S2는 프리프린트의 venue를 "ArXiv"로 주는데, 그걸 booktitle에 적으면
# 프리프린트가 'ArXiv에서 발표된 것'처럼 보인다 — eprint 필드로 적어야 할 정보다.
# (enrich.py가 OpenAlex에서 `from_repository`로 가려내는 것과 같은 구분이다.)
_REPOSITORY_RE = re.compile(
    r"^(arxiv(\.org)?|biorxiv|medrxiv|chemrxiv|ssrn|research\s*square|preprints?(\.org)?|"
    r"zenodo|osf(\.io)?|hal|techrxiv|corr)$", re.I)

# 출판 기록에서 그대로 옮겨 적는 필드. 여기 없는 것은 **의도적으로 버린다**:
#   url        — doi가 있으면 중복이다 (biblatex가 doi로 링크를 만든다)
#   collection — Crossref 전용으로 series와 같은 값이다 (BibTeX 표준 필드가 아니다)
#   copyright/language/abstract — 인용에 쓰이지 않고 항목만 길어진다
_COPIED = ("pages", "volume", "number", "publisher", "series", "address", "editor",
           "school", "institution", "edition", "isbn", "issn", "note")

# HTML 엔티티만 여기서 푼다 (실측: Crossref는 'College Composition &amp; Communication',
# Semantic Scholar는 이중 인코딩된 '&amp;amp;'까지 준다 — 그래서 더 안 풀릴 때까지 반복한다).
# 유니코드 타이포그래피(굽은 따옴표·대시)는 여기서 건드리지 않는다 — 이스케이프와 한 군데서
# 처리해야 어긋나지 않아 `bibtex._escape`가 맡는다(거기 `_TYPO` 주석 참고).
_ENTITIES = (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"),
             ("&#38;", "&"), ("&nbsp;", " "))

# 프리프린트 저장소가 발급하는 DOI. 같은 논문의 출판본이 따로 있으면 **출판본을 인용한다**.
# 실측(RYLAI references.bib): Guo 외 2023은 IEEE ICTAI 2023 논문(10.1109/ICTAI59109.2023.00017)인데
# Crossref 제목 검색 1위가 TechRxiv 프리프린트(10.36227/techrxiv.22102466)였고, 출판본은 3위였다.
# 제목·저자·연도가 똑같아 유사도로는 가를 수 없고, 프리프린트 쪽 저자 순서는 틀려 있었다(Wang 먼저).
# 10.1101은 bioRxiv·medRxiv 외에 Cold Spring Harbor 학술지도 쓰므로 날짜 꼴 접미사만 프리프린트다.
_PREPRINT_DOI_RE = re.compile(
    r"^10\.(?:48550/|36227/|2139/ssrn|31219/|31234/|31235/|31222/|35542/|21203/rs\.|"
    r"20944/preprints|26434/chemrxiv|22541/au\.|1101/\d{4}\.\d\d\.\d\d)", re.I)
# 프리프린트로 찾은 뒤 출판본을 더 찾아볼 출처. OpenAlex는 종량제라 여기서는 묻지 않는다 —
# 출판본은 DOI가 있으니 Crossref(등록기관)와 S2에 있으면 충분하다.
_PUBLISHED_SEARCH = ("s2", "crossref")
# 같은 제목 무리로 보는 유사도 폭 — 이 안에서만 출판본을 프리프린트보다 앞세운다. 폭을 두지 않으면
# 같은 저자의 **다른** 출판 논문(유사도 0.90대, 저자 겹침으로 게이트 통과)이 우리 프리프린트를 이긴다.
_VERSION_SLACK = 0.02

# Crossref/OpenAlex의 type → BibTeX 항목 종류
_TYPE_TO_KIND = {
    "journal-article": "article", "proceedings-article": "inproceedings",
    "book": "book", "monograph": "book", "reference-book": "book",
    "book-chapter": "incollection", "book-section": "incollection",
    "dissertation": "phdthesis", "report": "techreport", "posted-content": "misc",
}
# Semantic Scholar의 publicationVenue.type → 항목 종류 (실측상 가장 믿을 만한 종류 신호)
_VENUE_TYPE_TO_KIND = {"conference": "inproceedings", "journal": "article", "book": "book",
                       "bookseries": "incollection"}


def _venue(name: str) -> str:
    """학회·저널명으로 쓸 값 (자리표시자와 **저장소 이름**은 빈 문자열)."""
    clean = clean_venue(name)
    return "" if _REPOSITORY_RE.match(clean) else clean


def _norm_name(name: str) -> str:
    """저자 성만 소문자 ASCII로 — 'S{\\"o}llner' · 'Söllner' · 'Soellner'를 견주기 위한 거친 정규화."""
    import unicodedata

    plain = re.sub(r"\\[a-zA-Z]+|[{}\\]", "", str(name or ""))
    last = plain.split(",")[0] if "," in plain else (plain.split()[-1] if plain.split() else "")
    # 악센트는 떼고 비교한다 — 지우면 'Söllner'가 'sllner'가 되어 PDF의 'Sollner'와 어긋난다
    last = "".join(c for c in unicodedata.normalize("NFKD", last) if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", last.lower())


def surnames(authors) -> set[str]:  # noqa: ANN001 — iterable[str]
    """저자 목록 → 성 집합 (교차 확인용). 한 글자짜리는 이니셜이라 뺀다."""
    out = {_norm_name(a) for a in (authors or [])}
    return {s for s in out if len(s) > 1}


def _contained(a: str, b: str) -> bool:
    """한쪽 제목이 다른 쪽의 앞부분인지 — 출판사 기록에 부제가 없을 때(실측: Leijten 2013)."""
    x, y = sorted((_flat(a), _flat(b)), key=len)
    return len(x) >= MIN_CONTAINED_LEN and y.startswith(x)


def _flat(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", str(title or "").lower()).split())


def is_preprint(cand: dict) -> bool:
    """이 신원이 프리프린트인지 — 저장소 DOI, Crossref `posted-content`, 또는 DOI 없이 arXiv 번호만.

    Crossref의 BibTeX 변환은 TechRxiv 프리프린트도 `@article`로 준다(실측) — 항목 종류로는
    가려낼 수 없어서 DOI 접두와 등록 type을 본다.
    """
    if cand.get("preprint"):
        return True
    doi = str(cand.get("doi") or "")
    if doi:
        return bool(_PREPRINT_DOI_RE.match(doi))
    return bool(cand.get("arxiv"))


def matches(title: str, cand: dict, *, authors=None, year: int | None = None) -> bool:  # noqa: ANN001
    """이 후보가 **같은 논문인가**. 제목 하나로 정하지 않는다 (모듈 주석의 두 실측 사례).

    - 유사도 0.97 이상: 제목만으로 확정 (추출 오타를 견딜 만큼은 느슨하고, 단어가 바뀌면 걸린다)
    - 0.90 이상: 저자 성이 겹치거나 연도가 1년 이내여야 채택
    - 그 아래: 한쪽이 다른 쪽의 앞부분(부제 잘림)이고 **저자까지 겹칠 때만** 채택
    """
    sim = similarity(title, cand.get("title"))
    shared = bool(surnames(authors) & surnames(cand.get("authors")))
    cy, close = cand.get("year"), False
    if year and cy:
        close = abs(int(year) - int(cy)) <= 1
    if sim >= STRONG_SIMILARITY:
        # 짧은 제목은 제목만으로 확정하지 않는다 — "Cognitive Offloading"처럼 두 단어면
        # 같은 제목의 다른 글(사설·서평)이 얼마든지 있다.
        return shared or close if len(str(title).split()) < MIN_TITLE_WORDS else True
    if sim >= MIN_SIMILARITY:
        return shared or close
    return _contained(title, cand.get("title") or "") and shared


# --- 조회 (신원 확인) -------------------------------------------------------


# 재시도 대상 상태 코드. 500이 들어 있는 게 중요하다 — Semantic Scholar는 **정상 질의에도**
# 간헐적으로 500을 낸다(실측: 같은 파라미터로 다시 부르면 200). 500을 '못 찾음'으로 처리하면
# 맞는 논문을 조용히 놓친다. 429에는 Retry-After 헤더가 없어(실측) 대기 시간을 우리가 정한다.
_RETRY_STATUS = (429, 500, 502, 503, 504)
# 한 번만, 짧게 기다린다. 예전에는 (4, 10)이었다 — S2가 **유일한** 신원 해결기이던 시절엔 오래
# 기다려서라도 받아 내는 게 이득이었다. 지금은 출처가 셋이고 회로차단기가 있어서, 오래 기다리는
# 건 손해다: 참고문헌을 8스레드로 훑으면 스레드마다 14초씩 태우고서야 차단기가 걸린다
# (실측: 그 탓에 앞 논문 두 편이 34초·31초, 차단된 뒤 논문들은 0.5초).
_BACKOFF = (2.0,)


class RateLimited(Exception):
    """이 출처가 지금은 못 받는다. `hopeless`면 오늘 안에는 안 풀린다(예산 소진 등)."""

    def __init__(self, message: str, *, hopeless: bool = False) -> None:
        super().__init__(message)
        self.hopeless = hopeless


# 기다려도 오늘 안에는 안 풀리는 429의 표시. **OpenAlex가 종량제로 바뀌었다**(실측 응답:
# "Insufficient budget. This request costs $0.001 but you only have $0.0008 remaining.
# Resets at midnight UTC"). 이걸 모르고 재시도하면 실패 한 건마다 백오프로 14초씩 태운다 —
# 참고문헌 수천 건을 훑는 작업에서는 몇 시간 차이가 난다.
_HOPELESS_RE = re.compile(r"insufficient budget|quota|exceeded your|daily limit", re.I)

# 레이트리밋에 걸린 출처는 한동안 건너뛴다 (프로세스 안에서만 기억한다).
_DOWN: dict[str, float] = {}
# 연속 실패 횟수. **한 번 걸렸다고 바로 쉬게 하지 않는다** — 동시 요청이 잠깐 몰리면 429가 하나쯤
# 나오는데, 그걸로 출처를 막아 버리면 그 뒤 논문들이 0.0초에 아무 일도 안 하고 지나간다(실측).
# 성공하면 0으로 돌아가므로, 정말로 막힌 출처만 STRIKES번 만에 쉬게 된다.
_STRIKES: dict[str, int] = {}
STRIKES = 3
# 429에도 두 종류가 있고 쉬는 시간이 달라야 한다.
#  - 예산 소진(OpenAlex 종량제): 자정까지 안 풀린다 → 길게 쉰다.
#  - 그냥 너무 빨리 보냄: 몇 초면 풀린다 → **짧게** 쉰다. 여기를 길게 잡았더니 Crossref까지
#    2분간 막혀 그 뒤 논문들이 0.0초에 아무것도 못 하고 지나갔다(실측). 빠른데 하는 일이 없으면
#    느린 것만 못하다.
COOLDOWN = 900.0
BRIEF_COOLDOWN = 20.0


def source_down(name: str) -> bool:
    """이 출처가 지금 쉬는 중인지 (레이트리밋에 걸려 잠시 건너뛰는 중)."""
    import time

    return _DOWN.get(name, 0.0) > time.monotonic()


def trip_source(name: str, seconds: float = COOLDOWN) -> None:
    """이 출처를 잠시 쉬게 한다 — 같은 벽에 수백 번 부딪히지 않도록."""
    import time

    _DOWN[name] = time.monotonic() + seconds


def reset_sources() -> None:
    """쉬는 중인 출처를 모두 되살린다 (테스트·새 실행 시작)."""
    _DOWN.clear()
    _STRIKES.clear()


def _agent(mailto: str | None = None) -> str:
    """연락처를 밝힌 User-Agent — Crossref polite pool이 이걸 보고 한도를 올려 준다."""
    return f"{USER_AGENT} (mailto:{mailto})" if mailto else USER_AGENT


def _get(client, url: str, params: dict, *, accept: str | None = None,  # noqa: ANN001, ANN202
         mailto: str | None = None):
    import time

    headers = {"User-Agent": _agent(mailto)}
    if accept:
        headers["Accept"] = accept
    for wait in (*_BACKOFF, None):
        resp = client.get(url, params=params, timeout=TIMEOUT, headers=headers)
        if resp.status_code == 429 and _HOPELESS_RE.search(resp.text or ""):
            raise RateLimited(resp.text[:200], hopeless=True)  # 기다릴 이유가 없다
        if resp.status_code not in _RETRY_STATUS or wait is None:
            if resp.status_code == 429:
                raise RateLimited(f"HTTP 429 ({url})")
            resp.raise_for_status()
            return resp
        time.sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover — 위 루프가 항상 반환하거나 raise한다


def _s2(client, title: str) -> dict | None:  # noqa: ANN001
    """Ai2 Semantic Scholar `search/match` — 제목으로 딱 한 편. 없으면 404(예외로 새지 않게 처리)."""
    try:
        resp = _get(client, S2_MATCH_URL, {"query": title, "fields": S2_FIELDS})
    except Exception as exc:  # noqa: BLE001 — 404(매치 없음)와 네트워크 오류를 같이 삼킨다
        if "404" not in str(exc):
            raise
        return None
    data = (resp.json() or {}).get("data") or []
    if not data:
        return None
    r = data[0]
    ex = r.get("externalIds") or {}
    pv = r.get("publicationVenue") or {}
    # 종류는 publicationVenue.type으로 고른다. publicationTypes는 못 쓴다 — 실측: CHI 논문 두 편이
    # 모두 ["Book","JournalArticle","Conference"]를 한꺼번에 달고 나오고, 진짜 단행본은 null이었다.
    kind = _VENUE_TYPE_TO_KIND.get(str(pv.get("type") or "").lower(), "")
    return {
        "title": normalize(r.get("title") or ""),
        "authors": [normalize(a.get("name")) for a in (r.get("authors") or []) if a.get("name")],
        # year는 담되 값으로 쓰지 않는다 — 교차 확인 전용 (모듈 주석: S2 연도는 프리프린트 해)
        "year": r.get("year"),
        # booktitle이 될 만한 건 journal.name이다. venue·publicationVenue.name은 총서 이름
        # ("International Conference on Human Factors in Computing Systems")이라 인용에 어울리지 않는다.
        "venue": _venue(normalize((r.get("journal") or {}).get("name")
                                  or pv.get("name") or r.get("venue") or "")),
        "kind": kind,
        "doi": str(ex.get("DOI") or ""),
        "arxiv": str(ex.get("ArXiv") or ""),
        "source": "semanticscholar",
    }


def _crossref_search(client, title: str, mailto: str | None = None) -> list[dict]:  # noqa: ANN001
    """Crossref 제목 검색 — 후보를 여러 개 받는다 (1위가 정답이 아닌 실측 사례가 있다)."""
    params = {"query.bibliographic": title, "rows": CANDIDATES,
              "select": "title,issued,container-title,DOI,type,author"}
    if mailto:  # polite pool — 연락처를 밝히면 레이트리밋이 훨씬 너그럽다
        params["mailto"] = mailto
    items = ((_get(client, CROSSREF_URL, params, mailto=mailto).json()
              .get("message") or {}).get("items") or [])
    out = []
    for it in items:
        parts = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
        out.append({
            "title": (it.get("title") or [""])[0],
            "authors": [" ".join(x for x in (a.get("given"), a.get("family")) if x)
                        for a in (it.get("author") or [])],
            "year": parts[0] if parts else None,
            "venue": _venue(normalize((it.get("container-title") or [""])[0])),
            "kind": _TYPE_TO_KIND.get(it.get("type") or "", ""),
            "doi": str(it.get("DOI") or ""),
            "arxiv": "",
            "preprint": it.get("type") == "posted-content",
            "source": "crossref",
        })
    return out


def _openalex_search(client, title: str, mailto: str | None) -> list[dict]:  # noqa: ANN001
    params = {"filter": f"title.search:{title}", "per-page": CANDIDATES}
    if mailto:
        params["mailto"] = mailto
    out = []
    for w in (_get(client, OPENALEX_URL, params).json().get("results") or []):
        src = (w.get("primary_location") or {}).get("source") or {}
        out.append({
            "title": w.get("display_name"),
            "authors": [(a.get("author") or {}).get("display_name")
                        for a in (w.get("authorships") or [])],
            "year": w.get("publication_year"),
            "venue": _venue(normalize(src.get("display_name") or "")),
            "kind": _TYPE_TO_KIND.get(w.get("type_crossref") or w.get("type") or "", ""),
            "doi": str(w.get("doi") or "").replace("https://doi.org/", ""),
            "arxiv": "",
            "preprint": w.get("type") == "preprint" or src.get("type") == "repository",
            "source": "openalex",
        })
    return out


def _best(title: str, cands: list[dict], *, authors=None, year=None) -> dict | None:  # noqa: ANN001
    """게이트를 통과한 후보 중 하나를 고른다 — 제목 유사도 먼저, **같은 값이면 연도가 가까운 쪽**.

    연도를 보는 이유는 **재수록본** 때문이다. 실측: Emig의 "Writing as a Mode of Learning"은
    1977년 *College Composition and Communication* 논문인데, Crossref 후보에는 2020년 Routledge
    선집 *Landmark Essays* 재수록본이 함께 나오고 **제목·저자가 똑같아** 유사도만 보면 어느 쪽이
    1등이 될지 알 수 없다. 우리가 변환한 PDF는 그중 한 판본이고, PDF에서 읽은 연도가 어느 판본인지
    말해 준다.

    연도가 가까운 쪽을 **우선**할 뿐 멀다고 버리지는 않는다 — PDF의 연도 자체가 틀린 경우가 있고
    (실측: Flower & Hayes를 2008로 읽었지만 1981이 맞다), 그때는 후보가 하나뿐이라 그게 뽑힌다.

    그보다 앞서 **출판본이 프리프린트를 이긴다** — 단, 유사도가 최고값에서 `_VERSION_SLACK` 안인
    같은 제목 무리 안에서만(모듈 상단 `_PREPRINT_DOI_RE` 주석의 Guo 2023 실측).
    """
    ok = [c for c in cands if c.get("title") and matches(title, c, authors=authors, year=year)]
    if not ok:
        return None

    def sim(c: dict) -> float:
        return round(similarity(title, c["title"]), 3)

    def rank(c: dict) -> tuple[bool, float, float]:
        gap = 0.0
        if year and c.get("year"):
            gap = -abs(int(year) - int(c["year"]))
        # 제목이 같아도 저자가 다르면 다른 글이다 — 출판본 우선은 저자가 겹칠 때만
        return not is_preprint(c) and _shares_author(c, authors), sim(c), gap

    top = max(sim(c) for c in ok)
    return max((c for c in ok if sim(c) >= top - _VERSION_SLACK), key=rank)


SOURCES = ("s2", "crossref", "openalex")  # 기본 사다리 (한 편을 정확히 찾을 때)
# 참고문헌 수십~수백 건을 한 건씩 훑을 때 쓰는 사다리. **Crossref를 먼저** 본다 — DOI 등록기관이라
# 제 일을 하고 레이트리밋도 너그럽다. S2는 뒤에 두되 빼지는 않는다: arXiv 프리프린트는 Crossref에
# 없어서(이 분야 참고문헌에 흔하다) S2가 없으면 영영 못 찾는다. 초당 몇 건에도 429를 내지만
# 그건 이제 회로차단기(`trip_source`)가 처리한다 — 한 번 걸리면 그 실행에서는 건너뛴다.
BULK_SOURCES = ("crossref", "s2", "openalex")


def resolve(title: str, *, authors=None, year: int | None = None,  # noqa: ANN001
            mailto: str | None = None, client=None, sources=SOURCES,  # noqa: ANN001
            look_further: bool = False) -> dict | None:
    """제목(+저자·연도) → 이 논문의 신원 {title, authors, year, venue, kind, doi, arxiv, source}.

    Ai2 Semantic Scholar > Crossref > OpenAlex 순(`sources`로 바꿀 수 있다). 같은 논문으로
    확정되지 않으면 None (억지로 하나 고르지 않는다 — 틀린 서지가 빈 서지보다 나쁘다).

    `look_further`: 프리프린트로 찾았으면 사다리를 계속 내려가 출판본을 찾는다. 논문 한 편의
    서지(`fetch`)는 켜고, 참고문헌 수백 건을 훑는 `cite.resolve`는 끈다 — 건마다 요청이 늘면
    레이트리밋에 더 자주 걸린다. 끈 쪽도 한 출처의 후보들 안에서는 출판본을 고른다(`_best`).
    """
    if client is not None:
        return _resolve_with(client, title, authors, year, mailto, sources, look_further)
    import httpx

    with httpx.Client(follow_redirects=True) as c:
        return _resolve_with(c, title, authors, year, mailto, sources, look_further)


def _shares_author(cand: dict, authors) -> bool:  # noqa: ANN001
    """후보가 이 저자들과 성이 하나라도 겹치는지. 비교할 저자가 없으면 참(확인할 수 없을 뿐)."""
    ours = surnames(authors)
    return not ours or bool(ours & surnames(cand.get("authors")))


def _queryable(title: str, authors) -> bool:  # noqa: ANN001
    """조회를 걸어 볼 만한 제목인지. **모든 조회 경로가 여기를 지난다**(`resolve`도 `fetch`도).

    두 단어짜리 제목("Cognitive Offloading")도 허용하되, 그렇게 짧으면 같은 제목의 다른 글과
    우연히 겹치기 쉬우니 저자로 교차 확인할 수 있을 때만 — 그 확인은 `matches`가 한다.
    """
    if not usable_title(title, min_words=2):
        return False
    return bool(authors) or len(str(title).split()) >= MIN_TITLE_WORDS


def _resolve_with(client, title, authors, year, mailto, sources=SOURCES,  # noqa: ANN001, ANN202
                  look_further=False):  # noqa: ANN001
    if not _queryable(title, authors):
        return None
    steps = {"s2": lambda: [_s2(client, title)],
             "crossref": lambda: _crossref_search(client, title, mailto),
             "openalex": lambda: _openalex_search(client, title, mailto)}
    # 프리프린트로 찾았으면 바로 돌려주지 않고 출판본을 더 찾아본다 — 사다리의 첫 칸에서 멈추면
    # 뒤 출처에 있는 출판본을 영영 못 본다. 끝까지 없으면 이 프리프린트를 쓴다.
    held: dict | None = None
    for name in sources:
        if source_down(name):  # 레이트리밋에 걸린 출처는 건너뛴다
            continue
        if held and name not in _PUBLISHED_SEARCH:
            continue
        try:
            cands = [c for c in steps[name]() if c]
        except RateLimited as exc:
            # 예산 소진은 즉시, 단순 과속은 연속 STRIKES번 만에 쉬게 한다
            if exc.hopeless:
                trip_source(name, COOLDOWN)
            else:
                _STRIKES[name] = _STRIKES.get(name, 0) + 1
                if _STRIKES[name] >= STRIKES:
                    trip_source(name, BRIEF_COOLDOWN)
            continue
        except Exception:  # noqa: BLE001 — 한 출처가 죽어도 다음 출처로 넘어간다
            continue
        _STRIKES[name] = 0  # 한 번 성공하면 지금까지의 실패는 잊는다
        found = _best(title, cands, authors=authors, year=year)
        if not found:
            continue
        if held and not is_preprint(found) and not _shares_author(
                found, list(authors or []) + list(held.get("authors") or [])):
            # 게이트는 긴 제목이면 제목만으로 통과시킨다. 프리프린트를 버리고 갈아탈 때는
            # 저자까지 겹쳐야 한다 — 같은 제목의 남의 논문으로 바꿔치기하지 않도록.
            continue
        if not is_preprint(found) or not look_further:
            return _published_over(found, held)
        held = held or found
    if held:
        return _published_by_relation(client, held, mailto) or held
    return None


def _published_over(found: dict, preprint: dict | None) -> dict:
    """출판본 신원에 버린 프리프린트의 흔적(arXiv 번호·DOI)을 남긴다 — 무엇을 버렸는지 보이게."""
    if not preprint:
        return found
    out = dict(found)
    if not out.get("arxiv") and preprint.get("arxiv"):
        out["arxiv"] = preprint["arxiv"]
    if preprint.get("doi") and preprint.get("doi") != out.get("doi"):
        out["preprint_doi"] = preprint["doi"]
    return out


def _published_by_relation(client, preprint: dict, mailto: str | None) -> dict | None:  # noqa: ANN001
    """프리프린트의 Crossref 기록이 `relation.is-preprint-of`로 가리키는 출판본 (없으면 None).

    제목 검색으로 못 찾은 출판본(제목이 바뀐 경우)을 잡는 마지막 길이다. 저장소가 직접 등록한
    관계라 게이트를 다시 거치지 않는다. arXiv DOI는 DataCite라 Crossref에 없으므로 묻지 않는다.
    """
    doi = str(preprint.get("doi") or "")
    if not doi or doi.startswith(_ARXIV_DOI_PREFIX) or source_down("crossref"):
        return None
    try:
        msg = (_get(client, f"{CROSSREF_URL}/{doi}", {}, mailto=mailto).json() or {}) \
            .get("message") or {}
    except Exception:  # noqa: BLE001 — 관계가 없거나 못 받으면 프리프린트를 그대로 쓴다
        return None
    for rel in (msg.get("relation") or {}).get("is-preprint-of") or []:
        if str(rel.get("id-type") or "").lower() == "doi" and rel.get("id"):
            return {**preprint, "doi": str(rel["id"]), "kind": "", "venue": "",
                    "preprint": False, "preprint_doi": doi}
    return None


# --- 서지 원본 받아오기 (출판사 기록) ---------------------------------------


def _crossref_bibtex(client, doi: str) -> dict | None:  # noqa: ANN001
    """DOI → 출판사가 등록한 BibTeX 항목 dict. arXiv DOI는 Crossref에 없으므로 건너뛴다."""
    if not doi or doi.startswith(_ARXIV_DOI_PREFIX):
        return None
    from narani import bibtex

    url = f"{CROSSREF_URL}/{doi}/transform/application/x-bibtex"
    try:
        text = _get(client, url, {}, accept="application/x-bibtex").text
    except Exception:  # noqa: BLE001 — DOI가 Crossref 것이 아닐 수 있다(DataCite 등)
        return None
    got = bibtex.parse(text)
    return got[0] if got else None


def fetch(title: str, *, authors=None, year: int | None = None,  # noqa: ANN001
          mailto: str | None = None, client=None) -> dict | None:  # noqa: ANN001
    """제목 → 출판 기록으로 채운 서지 dict. 못 찾으면 None.

    반환 형태는 `bibtex.fields_from_meta`가 받는 것과 같은 서지 dict에 필드가 더 붙은 것:
    {title, authors, year, venue, kind, doi, arxiv, pages, volume, number, publisher,
     series, month, editor, address, meta_source}
    """
    if client is not None:
        return _fetch_with(client, title, authors, year, mailto)
    import httpx

    with httpx.Client(follow_redirects=True) as c:
        return _fetch_with(c, title, authors, year, mailto)


def _fetch_with(client, title, authors, year, mailto):  # noqa: ANN001, ANN202
    found = _resolve_with(client, title, authors, year, mailto, look_further=True)
    if not found:
        return None
    record = {k: v for k, v in found.items() if k not in ("source", "preprint")}
    record["meta_source"] = found["source"]
    entry = _crossref_bibtex(client, found.get("doi", ""))
    if entry:
        record.update(_from_publisher(entry))
        record["meta_source"] = f"{found['source']}+crossref"
        if is_preprint(found):
            # 출판본을 끝내 못 찾은 프리프린트. Crossref는 이것도 `@article`로 주지만 실린 저널이
            # 없다(실측: TechRxiv 항목에 journal 없이 publisher만) — 프리프린트 인용은 @misc다.
            record["kind"] = "misc"
    else:
        # 출판 기록이 없다 → 신원 확인에 쓴 출처의 **저자 표기를 쓰지 않는다**. S2는 저자 이름을
        # 지어낸다(실측: PDF의 'Lifu Huang'을 'Li-Fu Huang'으로, arXiv의 'Qwen: An Yang'을
        # 'Qwen An Yang'으로). 출판사 기록이 없으면 PDF에 적힌 이름이 가장 정확하다.
        # 단, **같은 사람들일 때만** 바꾼다 — PDF 저자 추출이 잘렸으면(일부만 읽힘) 출처 명단이
        # 더 낫다. 'Qwen Team' 같은 단체 저자는 항목을 만들 때 `reconcile_authors`가 맞춘다.
        pdf_authors = [str(a).strip() for a in (authors or []) if str(a).strip()]
        theirs = [_norm_name(a) for a in (record.get("authors") or [])]
        if pdf_authors and sorted(theirs) == sorted(_norm_name(a) for a in pdf_authors):
            record["authors"] = pdf_authors
        if found.get("arxiv") and not record.get("venue"):
            # 출판 기록도 학회명도 없다 → 진짜 프리프린트다. **학회명이 있으면 misc로 내리지
            # 않는다** — 실측: 2025년 ACM 논문들은 DOI가 아직 Crossref에 없어 여기로 떨어지는데,
            # 학회는 이미 확정돼 있다. 그걸 @misc로 만들면 학회 발표 논문이 프리프린트 인용으로 둔갑한다.
            record["kind"] = "misc"
        if not record.get("year") and arxiv_id(record):
            record["year"] = 2000 + int(arxiv_id(record)[:2])  # 2412.15115 → 2024 (첫 판 연도)
    record["retracted"] = _RETRACTED_RE.match(str(record.get("title") or "")) is not None
    return record


def _from_publisher(entry: dict) -> dict:
    """Crossref BibTeX 항목 → 우리 서지 dict의 값들 (출판사 기록이 이깁니다 — 연도 포함)."""
    out: dict = {}
    kind = str(entry.get("ENTRYTYPE") or "").lower()
    if kind:
        out["kind"] = kind
    if entry.get("title"):
        out["title"] = normalize(entry["title"])
    if entry.get("author"):
        # 출판사 기록의 저자 문자열은 이미 BibTeX 표기('Waes, Luuk Van and ...')다. **그대로 넘긴다** —
        # '이름 성'으로 폈다가 다시 접으면 전치사가 든 성이 망가진다('van der Berg, Jan'을 펴면
        # 'Jan van der Berg', 다시 접으면 'Berg, Jan van der'가 되어 저자가 바뀐다).
        out["author_latex"] = normalize(entry["author"])
        # 목록 표시·검색이 쓰는 '이름 성' 목록도 함께 (여기서는 되접지 않으니 손실이 없다)
        names = []
        for chunk in re.split(r"\s+and\s+", out["author_latex"]):
            part = chunk.strip()
            if not part:
                continue
            names.append(f"{part.split(',', 1)[1].strip()} {part.split(',', 1)[0].strip()}".strip()
                         if "," in part else part)
        if names:
            out["authors"] = names
    venue = _venue(normalize(entry.get("booktitle") or entry.get("journal") or ""))
    if venue:
        out["venue"] = venue
    if entry.get("year"):
        out["year"] = _int(entry["year"])
    for name in _COPIED:
        value = normalize(entry.get(name) or "")
        if value:
            out[name] = value
    if entry.get("month"):
        out["month"] = normalize(entry["month"]).strip(" .").lower()[:3]
    if entry.get("doi") or entry.get("DOI"):
        out["doi"] = str(entry.get("doi") or entry.get("DOI")).replace("https://doi.org/", "")
    return out


def _int(value) -> int | None:  # noqa: ANN001
    m = re.search(r"(1[6-9]\d\d|20\d\d)", str(value or ""))
    return int(m.group(1)) if m else None


def normalize(text: str) -> str:
    r"""받아온 문자열에서 **마크업만** 걷어낸다 — HTML 엔티티를 풀고 공백을 정리한다.

    LaTeX 이스케이프(`&`→`\&`, 악센트)와 타이포그래피(`’`→`'`)는 여기서 하지 않는다.
    `bibtex._escape`가 항목을 만들 때 한 번에 한다 — 두 군데서 하면 이중 이스케이프가 난다
    (`\&` → `\textbackslash\&`). 엔티티만 여기서 푸는 이유는 그게 **LaTeX 문제가 아니라
    전송 형식 문제**여서다: `&amp;`를 그대로 두면 이스케이프를 거쳐 `\&amp;`라는 글자가 된다.
    """
    out = " ".join(str(text or "").split())
    for _ in range(3):  # 이중 인코딩(&amp;amp;)까지 — 더 안 바뀌면 멈춘다
        before = out
        for src, dst in _ENTITIES:
            out = out.replace(src, dst)
        if out == before:
            break
    return out.strip()


# --- 논문 폴더에 붙이기 -----------------------------------------------------


def load(wd) -> dict | None:  # noqa: ANN001 — WorkDir
    """이 논문에 대해 받아 둔 출판 기록 (없거나 깨졌으면 None). 네트워크를 쓰지 않는다."""
    import json

    if not wd.bib_source_json.exists():
        return None
    try:
        got = json.loads(wd.bib_source_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("title") else None


def save(wd, record: dict) -> None:  # noqa: ANN001 — WorkDir
    """출판 기록을 `bib_source.json`에 쓴다 (받아 온 기록·사용자 수정 반영 모두 이 한 곳으로)."""
    import json

    wd.bib_source_json.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


# 사용자가 고칠 수 있는 서지 칸 중 출판 기록에도 같은 이름으로 있는 것 (short_title은 기록에 없다)
USER_RECORD_FIELDS = ("title", "authors", "year", "venue", "doi")


def apply_user_fields(record: dict, meta: dict | None) -> dict:
    """사용자가 손으로 고친 칸(`meta["user_fields"]`)의 값을 기록 위에 덮어 쓴 새 기록.

    BibTeX 항목은 기록을 paper_meta보다 우선하므로(§bibtex.entry_for), 기록이 사용자 값을
    따라야 고친 제목·저자가 .bib까지 간다. 저자를 덮을 때는 `author_latex`를 버린다 —
    `fields_from_meta`가 그쪽을 먼저 쓰기 때문에 남겨 두면 출판사 저자 표기가 그대로 나간다.
    """
    meta = meta or {}
    fields = [f for f in (meta.get("user_fields") or []) if f in USER_RECORD_FIELDS]
    if not fields:
        return record
    out = dict(record)
    for f in fields:
        out[f] = meta.get(f)
        if f == "authors":
            out.pop("author_latex", None)
    return out


def _empty(value) -> bool:  # noqa: ANN001
    return value is None or (isinstance(value, (str, list, tuple, dict)) and not value)


def keep_old_values(new: dict, old: dict | None) -> dict:
    """다시 받은 기록에서 **비어 있는 칸은 옛 기록 값을 유지**한 새 기록.

    출처(S2·Crossref·OpenAlex)는 조회할 때마다 다른 사다리 칸에서 잡힐 수 있어, 두 번째로 받은
    기록에 venue·pages가 빠지는 일이 있다(실측: '온라인에서 다시 찾기'를 두 번 누르니 venue가
    비어 .bib에서 booktitle이 사라졌다). 새 값이 있으면 새 값이 이기고, 없을 때만 옛 값을 남긴다.
    `author_latex`는 저자와 한 묶음이다 — 새 기록에 저자가 있으면 옛 표기를 끌어오지 않고
    (다른 저자 목록과 섞이면 안 된다), 저자가 비었을 때만 옛 저자·표기를 함께 남긴다.
    """
    if not old:
        return new
    if new.get("doi") and old.get("doi") and str(new["doi"]).lower() != str(old["doi"]).lower():
        # 다른 판본을 받았다(프리프린트 → 출판본). 옛 판본의 month·publisher가 새 판본에 섞이면
        # 어느 쪽도 아닌 항목이 된다(예: 새 기록에 month가 없으면 TechRxiv 프리프린트의 'feb'가 남는다).
        return new
    out = dict(new)
    for key, value in old.items():
        if key == "author_latex" or _empty(value) or isinstance(value, bool):
            continue  # 참/거짓 칸(retracted 등)은 새 기록이 정한다
        if _empty(out.get(key)):
            out[key] = value
            if key == "authors" and old.get("author_latex"):
                out["author_latex"] = old["author_latex"]
    return out


def update_workdir(wd, *, mailto: str | None = None, client=None,  # noqa: ANN001
                   force: bool = False) -> dict | None:  # noqa: ANN001
    """이 논문의 출판 기록을 받아 `bib_source.json`에 저장. 반환: 받은 기록 (못 찾으면 None).

    이미 받아 둔 게 있으면 다시 받지 않는다(`force`로 강제). **여기서만 네트워크를 쓴다** —
    `bibtex.entry_for`는 저장된 것만 읽으므로 내보내기는 언제나 오프라인이고 빠르다.
    새로 받은 기록에는 사용자가 고친 칸을 덮어 쓴 뒤 저장한다(`apply_user_fields`) — 강제
    여부와 무관하게, 처음 받는 기록도 사용자 수정을 따른다. 받아 둔 기록을 강제로 다시 받을
    때는 새 기록에서 빈 칸을 옛 값으로 채운다(`keep_old_values`) — 다시 받았다고 정보가 줄지 않게.
    """
    from narani import paper_meta

    cached = load(wd)
    if cached and not force:
        return cached
    meta = paper_meta.load(wd) or {}
    title = str(meta.get("title") or "").strip()
    if not title:
        return None
    got = fetch(title, authors=meta.get("authors"), year=meta.get("year"),
                mailto=mailto, client=client)
    if not got:
        return None
    got = apply_user_fields(keep_old_values(got, cached), meta)
    save(wd, got)
    return got


def refetch(wd, mailto: str | None = None) -> dict | None:  # noqa: ANN001 — WorkDir
    """'온라인에서 다시 찾기' — 받아 둔 기록이 있어도 새로 받는다. 반환: 저장한 기록 (못 찾으면 None).

    사용자가 고친 칸은 새 기록 위에 다시 덮인다(`update_workdir` 안에서). 기록에 DOI가 있고
    paper_meta에는 아직 없으면(사용자가 DOI 칸을 고친 적이 없을 때만) paper_meta에도 적는다 —
    홈 미리보기의 '서지 ✓'가 paper_meta의 DOI를 보기 때문이다. 폴더 수정시각은 되돌린다
    (다시 찾았다고 목록 맨 위로 튀지 않게).
    """
    from narani import paper_meta
    from narani.ir import StoredPaperMeta

    with paper_meta.keeping_mtime(wd):
        got = update_workdir(wd, mailto=mailto, force=True)
        meta = paper_meta.load(wd)
        if got and got.get("doi") and meta and not meta.get("doi") \
                and "doi" not in (meta.get("user_fields") or []):
            fields = set(StoredPaperMeta.model_fields)
            meta = {k: v for k, v in meta.items() if k in fields}
            paper_meta.save(wd, StoredPaperMeta(**{**meta, "doi": str(got["doi"])}))
    return got


def update_many(roots, *, mailto: str | None = None, force: bool = False,  # noqa: ANN001
                on_progress=None) -> dict:  # noqa: ANN001
    """여러 논문의 출판 기록을 순차로 받는다. 반환: {checked, found, missed}.

    간격을 두는 이유는 Semantic Scholar의 익명 풀이 초당 몇 건에서도 429를 낸다는 실측 때문이다
    (`_get`이 재시도하지만, 애초에 덜 부딪히는 편이 빠르다).
    """
    import time

    import httpx

    from narani.workdir import WorkDir

    counts = {"checked": 0, "found": 0, "missed": 0}
    with httpx.Client(follow_redirects=True) as client:
        for root in roots:
            wd = WorkDir(root)
            counts["checked"] += 1
            try:
                got = update_workdir(wd, mailto=mailto, client=client, force=force)
            except Exception:  # noqa: BLE001 — 한 편이 실패해도 나머지를 계속 받는다
                got = None
            counts["found" if got else "missed"] += 1
            if on_progress:
                on_progress(counts["checked"], root, got)
            time.sleep(1.0)
    return counts


def _is_initial(token: str) -> bool:
    """'Y.' · 'Y' 처럼 이름 한 글자짜리인지 (마침표는 있어도 없어도 된다)."""
    return len(str(token or "").strip().rstrip(".")) == 1


def _abbreviated(theirs: str | None, ours: str | None) -> bool:
    """출판사가 **이름(given name)을 이니셜로 줄였는지** — 'Wu, Y.' vs 'Wu, Yi-Fang Brook'.

    가운데 이름 이니셜은 줄임이 아니다. `Cecilia D. Shelton`은 `Cecilia Shelton`보다 **더**
    자세하므로, 이니셜을 통째로 세면(실측 사고) 출판사 쪽이 줄인 것으로 잘못 읽는다.
    그래서 **첫 이름 토큰만** 견준다.
    """
    t, o = str(theirs or "").split(), str(ours or "").split()
    return bool(t) and bool(o) and _is_initial(t[0]) and not _is_initial(o[0])


def prefer_fuller_authors(record: dict, pdf_authors) -> dict:  # noqa: ANN001
    """같은 저자인데 출판사가 **이름을 이니셜로** 등록해 뒀으면 PDF 쪽 표기를 쓴다.

    출판사 기록이 대체로 정확하지만 저자 이름만은 그렇지 않다 — 이니셜로 등록해 둔 경우가 있다
    (실측: NIRVANA 73항목 중 10항목이 `Wu, Yi-Fang Brook` → `Wu, Y.`로 짧아졌다). 참고문헌
    목록에 이니셜만 남으면 누구인지 알아보기 어렵고, PDF에는 온전한 이름이 있으니 버릴 이유가 없다.

    바꾸는 조건이 두 가지다. **같은 사람들이어야** 하고(성 집합이 같아야 한다), 실제로 **이름이
    이니셜로 줄어든 저자가 있어야** 한다. 둘 중 하나라도 아니면 출판사 기록을 그대로 믿는다 —
    출판사 쪽이 오히려 더 정확할 때가 많다(실측: PDF의 `Tasfa`·`Cecilia`를 출판사는
    `Tasfia`·`Cecilia D.`로 바로잡아 준다).
    """
    ours = [str(a) for a in (pdf_authors or []) if str(a).strip()]
    theirs = [str(a) for a in (record.get("authors") or [])]
    if not ours or not theirs or surnames(ours) != surnames(theirs):
        return record  # 저자 구성이 다르면 출판사 기록을 믿는다
    by_surname = {_norm_name(a): a for a in theirs}
    if not any(_abbreviated(by_surname.get(_norm_name(a)), a) for a in ours):
        return record  # 줄어든 이름이 없다 — 출판사 표기가 더 낫다
    out = dict(record)
    out["authors"] = list(ours)
    out.pop("author_latex", None)  # 우리 이름으로 다시 접게 한다
    return out


def _given(name: str) -> tuple[str, str]:
    """저자 표기 → (성 키, 이름 부분). 'Huang, Li-Fu'·'Li-Fu Huang' 둘 다 ('huang', 'Li-Fu')."""
    text = str(name or "").strip()
    if "," in text:
        given = text.split(",", 1)[1].strip()
    else:
        given = " ".join(text.split()[:-1])
    return _norm_name(text), given


_JOINERS = re.compile(r"[\s\-‐‑–]")


def _only_joined_differently(pdf: str, theirs: str) -> bool:
    """두 이름 부분이 **하이픈·띄어쓰기만** 다른지 ('Lifu' / 'Li-Fu', 'Kwan-Liu' / 'Kwan‐Liu').

    대소문자만 다른 것은 아니다 — PDF가 저자 이름을 전부 대문자로 찍는 양식이 많아서(실측:
    'JAMES B.') 그걸 옮기면 오히려 망가진다. 마침표만 다른 것('Robert L' / 'Robert L.')도 아니다.
    """
    if pdf == theirs or pdf.isupper():
        return False
    a, b = _JOINERS.sub("", pdf), _JOINERS.sub("", theirs)
    return a.lower() == b.lower() and (a != pdf or b != theirs)


def _pdf_given_names(record: dict, ours: list[str]) -> dict:
    """출처의 이름이 PDF 이름과 **하이픈·띄어쓰기·대소문자만** 다르면 PDF 표기를 쓴다.

    실측: S2가 'Lifu Huang'을 'Li-Fu Huang'으로, 'Baosong Yang'을 'Bao-Song Yang'으로 준다 — 중국어
    이름을 음절로 쪼갠 표기를 지어낸 것이다. 자기 이름을 어떻게 쓰는지는 논문 PDF가 정본이다.
    그보다 큰 차이(악센트·철자·가운데 이름)는 건드리지 않는다 — 출판사가 PDF 오타를 바로잡아 준
    경우가 있다(`prefer_fuller_authors`의 'Tasfa' → 'Tasfia').
    """
    pdf: dict[str, list[str]] = {}
    for a in ours:
        key, given = _given(a)
        if key and given:
            pdf.setdefault(key, []).append(given)

    def fix(name: str) -> str:
        key, given = _given(name)
        if not given:
            return name
        same = [g for g in pdf.get(key, []) if _only_joined_differently(g, given)]
        mine = same[0] if same else ""
        if not mine or mine == given:
            return name
        if "," in name:
            return f"{name.split(',', 1)[0].strip()}, {mine}"
        return f"{mine} {name.split()[-1]}"

    out = dict(record)
    if out.get("authors"):
        out["authors"] = [fix(a) for a in out["authors"]]
    if out.get("author_latex"):
        chunks = re.split(r"\s+and\s+", str(out["author_latex"]))
        out["author_latex"] = " and ".join(fix(c) for c in chunks)
    return out


def _pdf_order(record: dict, ours: list[str]) -> dict:
    """첫 저자가 PDF와 다르면: 같은 사람들이면 PDF 순서로 고치고, 아니면 검토 표시만 단다.

    실측: TechRxiv 프리프린트 기록이 Guo 외 2023의 저자를 'Wang, Guo, …' 순으로 등록해 뒀다(PDF와
    출판본은 Guo가 첫 저자). 첫 저자는 인용 표기('Guo et al.')를 정하므로 틀리면 안 된다. 같은
    사람들인데 순서만 다르면 PDF가 맞다 — 그 PDF가 우리가 인용하는 문서다. 구성이 다르면 어느 쪽이
    맞는지 여기서 알 수 없으니 바꾸지 않고 사람에게 넘긴다.
    """
    theirs = [str(a) for a in (record.get("authors") or [])]
    if not theirs or not ours or _norm_name(theirs[0]) == _norm_name(ours[0]):
        return record
    out = dict(record)
    review = list(out.get("review") or [])
    keys_t, keys_o = [_norm_name(a) for a in theirs], [_norm_name(a) for a in ours]
    if sorted(keys_t) == sorted(keys_o) and len(set(keys_t)) == len(keys_t):
        by_key = dict(zip(keys_t, theirs, strict=True))
        out["authors"] = [by_key[k] for k in keys_o]
        chunks = re.split(r"\s+and\s+", str(out.get("author_latex") or "")) \
            if out.get("author_latex") else []
        latex = {_norm_name(c): c for c in chunks}
        if chunks and sorted(latex) == sorted(keys_o):
            out["author_latex"] = " and ".join(latex[k] for k in keys_o)
        else:
            out.pop("author_latex", None)
        review.append(f"author order follows the PDF; the online record listed {theirs[0]} first")
    else:
        review.append(f"first author differs: the PDF has {ours[0]}, "
                      f"the online record has {theirs[0]}")
    out["review"] = review
    return out


def settle_preprint(record: dict) -> dict:
    """프리프린트 기록을 프리프린트답게 — 저널 없는 `@article`는 `@misc`로, 출판본 확인 표시.

    `_fetch_with`가 새로 받는 기록은 이미 이렇게 저장되지만, 이 규칙 전에 받아 둔 기록
    (`bib_source.json`)은 그대로 남아 있다(실측: Guo 2023의 TechRxiv 기록이 `@article`). 항목을
    만들 때 한 번 더 맞춘다. arXiv 프리프린트는 표시하지 않는다 — 출판되지 않는 게 흔하다
    (RoBERTa). 다른 저장소 DOI는 출판본이 따로 있는 경우가 많아 '다시 찾기'를 권한다.
    """
    if not is_preprint(record) or record.get("venue"):
        return record
    out = dict(record)
    out["kind"] = "misc"
    doi = str(out.get("doi") or "")
    if doi and not doi.startswith(_ARXIV_DOI_PREFIX):
        out["review"] = [*(out.get("review") or []),
                         f"cites the preprint {doi}; look online again for a published version"]
    return out


def reconcile_authors(record: dict, pdf_authors) -> dict:  # noqa: ANN001
    """받아 둔 기록의 저자를 PDF 저자와 맞춰 본 새 기록 — 항목을 만들 때마다(오프라인) 부른다.

    1. PDF 저자가 **단체 하나**('Qwen Team')면 그걸 쓴다. 출처가 준 개인 명단은 PDF가 인용을
       청하는 방식이 아니고, S2는 그 명단마저 망가뜨렸다(실측: 'Yang, Qwen An').
    2. 출판사가 이름을 이니셜로 줄였으면 PDF 표기 (`prefer_fuller_authors`)
    3. 하이픈·띄어쓰기만 다른 이름은 PDF 표기 (`_pdf_given_names`)
    4. 첫 저자가 다르면 PDF 순서로 고치거나 검토 표시 (`_pdf_order`)
    """
    from narani import bibtex

    ours = [str(a).strip() for a in (pdf_authors or []) if str(a).strip()]
    if not ours:
        return record
    if len(ours) == 1 and bibtex.is_corporate(ours[0]):
        out = dict(record)
        out["authors"] = ours
        out.pop("author_latex", None)
        return out
    out = prefer_fuller_authors(record, ours)
    out = _pdf_given_names(out, ours)
    return _pdf_order(out, ours)


# --- 출판 기록이 없는 문서: 기술 보고서로 추정 ---------------------------------

# 문서 스스로 보고서라고 밝힌 표기. 제목 안의 'Technical Report'(Qwen2.5 Technical Report)는
# 세지 않는다 — 그건 arXiv 프리프린트의 제목일 뿐이다(`guess_report`가 제목을 지우고 찾는다).
_REPORT_RE = re.compile(r"\btech(?:nical)?\.?\s+rep(?:ort)?\b|\breport\s+no\.?\b|"
                        r"\bworking\s+paper\b|\bTR[-\s]?\d", re.I)
# 학위논문은 보고서가 아니다 — 이 표기가 있으면 추정하지 않는다
_THESIS_RE = re.compile(r"\b(thesis|dissertation)\b", re.I)
# 학회·저널·arXiv에 실린 글의 머리말 흔적. 출판 기록 조회가 실패한 것(레이트리밋·오프라인)과
# '기록이 정말 없는 문서'를 가르는 데 쓴다 — 전자를 보고서로 바꾸면 학회 논문이 첫 저자 대학의
# 보고서로 둔갑한다. 걷어낸 저작권 문구(`frontmatter.txt`)에 주로 들어 있다.
_PUBLISHED_HINT_RE = re.compile(
    r"\b10\.\d{4,9}/\S+|arxiv:\s*\d{4}\.\d{4,5}|©|\bcopyright\b|permission to make digital|"
    r"\bproceedings\b|\bconference\b|\bsymposium\b|\bjournal\b|\bvol(?:ume)?\.?\s*\d|"
    r"\bACM Reference Format\b|\bpublished (?:in|by)\b", re.I)
# 소속 문구에서 기관 이름 조각을 고르는 표지. 앞의 것일수록 기관 이름답다.
_INSTITUTION_RES = (
    re.compile(r"universit|institut|college|polytechni|\btech\b|école|hochschule", re.I),
    re.compile(r"laborator|\blabs?\b|research|centre|center|\bunit\b|inc\.?$|corporation|ltd",
               re.I),
)


def _institution(affiliations: list[str]) -> str:
    """소속 문구들 → 기관 이름 하나. 가장 많이 나온 소속에서 대학·연구소 조각을 고른다.

    'Computer Science, Virginia Tech, VA, USA' → 'Virginia Tech' (학과·주·나라를 뗀다).
    쉼표가 없으면('Cyberspace Research Unit University of Central Lancashire') 통째로 쓴다.
    """
    from collections import Counter

    lines = [" ".join(str(a).split()) for a in affiliations if str(a).strip()]
    lines = [a for a in lines if "@" not in a and len(a) < 160]
    if not lines:
        return ""
    common = Counter(lines).most_common()
    top = [a for a, n in common if n == common[0][1]]
    line = next(a for a in lines if a in top)  # 동률이면 먼저 나온 것
    parts = [p.strip() for p in line.split(",") if p.strip()]
    for pattern in _INSTITUTION_RES:
        hit = [p for p in parts if pattern.search(p)]
        if hit:
            return hit[0] if len(parts) > 1 else line
    return ""


def report_candidate(record: dict) -> bool:
    """보고서로 추정해 볼 만한 기록인지 — 종류가 @misc로 떨어지고 DOI·학회·arXiv가 모두 없다.

    `guess_report`의 첫 관문이자, 항목을 만들 때 PDF를 열지 말지 정하는 값싼 확인이다.
    """
    from narani import bibtex

    venue = " ".join(str(record.get("venue") or "").split())
    kind = str(record.get("kind") or "").lower() or bibtex.entry_kind(venue)
    return kind == "misc" and not venue and not record.get("doi") and not arxiv_id(record)


def guess_report(record: dict, *, affiliations=(), front_text: str = "") -> dict:  # noqa: ANN001
    """출판 기록이 없는 문서를 `@techreport`로 추정한 새 기록 (해당하지 않으면 그대로).

    실측: O'Connell 2003(대학 연구소 보고서)과 SERI 2021(Virginia Tech 보고서)이 DOI도 학회도
    arXiv도 없어 저자·제목·연도만 남은 `@misc`가 됐다. 두 PDF 어디에도 'technical report'라는
    말은 없다 — 그래서 문구만 보지 않고 **'출판 기록이 없고 소속 기관이 적혀 있다'**를 신호로 쓴다.
    추정이므로 항상 검토 표시(`review`)를 단다.

    `front_text`에는 PDF 1페이지 글자까지 넣어야 한다. 실측(서재 404편): 출판 기록이 없는 15편 중
    12편이 사실은 학회 논문·arXiv 프리프린트였고(조회가 안 됐을 뿐), 그 흔적 — arXiv 옆 도장,
    ACM 'Permission to make digital…', DOI — 은 본문 마크다운이 아니라 PDF 1페이지에만 있었다.
    """
    if not report_candidate(record):
        return record
    text = str(front_text or "")
    title = str(record.get("title") or "")
    if len(title) >= MIN_CONTAINED_LEN // 2:  # 짧은 제목을 지우면 본문 단어까지 지워진다
        text = re.sub(re.escape(title), " ", text, flags=re.I)
    if _THESIS_RE.search(text) or _PUBLISHED_HINT_RE.search(text):
        # 학위논문이거나, 출판된 글의 흔적(DOI·arXiv 도장·저작권·학회 문구)이 있다 — 조회가
        # 실패했을 뿐(레이트리밋·오프라인) 보고서가 아닐 가능성이 크다.
        return record
    stated = bool(_REPORT_RE.search(text))
    institution = _institution(list(affiliations or []))
    if not stated and not institution:
        return record
    out = dict(record)
    out["kind"] = "techreport"
    review = list(out.get("review") or [])
    if institution:
        out["institution"] = institution
        why = "the PDF calls itself a report" if stated else \
            "no publisher record; guessed from the PDF affiliation"
        review.append(f"entry type @techreport is a guess ({why}); check institution and number")
    else:
        review.append("entry type @techreport is a guess; institution not found in the PDF")
    out["review"] = review
    return out


def arxiv_id(record: dict) -> str:
    """이 기록의 arXiv 번호 (없으면 빈 문자열). DOI가 `10.48550/arXiv.NNNN.NNNNN` 꼴일 때도 캔다."""
    raw = str(record.get("arxiv") or "")
    if not raw and str(record.get("doi") or "").startswith(_ARXIV_DOI_PREFIX):
        raw = str(record["doi"])
    m = _ARXIV_ID_RE.search(raw)
    return m.group(1) if m else ""
