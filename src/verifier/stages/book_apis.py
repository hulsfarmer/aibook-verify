"""무료 도서 API — Google Books + Open Library로 사실 검증"""

import json
import logging
import re
import urllib.request
import urllib.parse
from typing import Optional

logger = logging.getLogger(__name__)

GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
OPEN_LIBRARY_SEARCH_URL = "https://openlibrary.org/search.json"
OPEN_LIBRARY_INSIDE_URL = "https://openlibrary.org/search/inside.json"


def _http_get(url: str, timeout: int = 10) -> Optional[dict]:
    """간단한 HTTP GET → JSON 파싱"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AIBookVerifier/0.1"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        logger.debug(f"HTTP 요청 실패: {url[:80]}... → {e}")
        return None


def search_google_books(query: str, max_results: int = 5) -> list[dict]:
    """Google Books API로 검색. 반환: [{title, authors, snippet, preview_link}, ...]"""
    params = urllib.parse.urlencode({"q": query, "maxResults": max_results, "printType": "books"})
    url = f"{GOOGLE_BOOKS_URL}?{params}"
    data = _http_get(url)

    if not data or "items" not in data:
        return []

    results = []
    for item in data["items"]:
        info = item.get("volumeInfo", {})
        search_info = item.get("searchInfo", {})
        results.append({
            "source": "google_books",
            "title": info.get("title", ""),
            "authors": info.get("authors", []),
            "publisher": info.get("publisher", ""),
            "published_date": info.get("publishedDate", ""),
            "snippet": search_info.get("textSnippet", ""),
            "description": info.get("description", ""),
            "preview_link": info.get("previewLink", ""),
            "info_link": info.get("infoLink", ""),
        })

    return results


def search_google_books_fulltext(query: str, max_results: int = 3) -> list[dict]:
    """Google Books 전문 검색 (본문 내용 검색)"""
    # intext: 연산자로 본문 내 검색
    escaped = query.replace('"', '')
    params = urllib.parse.urlencode({
        "q": f'intext:"{escaped}"',
        "maxResults": max_results,
        "printType": "books",
    })
    url = f"{GOOGLE_BOOKS_URL}?{params}"
    data = _http_get(url)

    if not data or "items" not in data:
        return []

    results = []
    for item in data["items"]:
        info = item.get("volumeInfo", {})
        search_info = item.get("searchInfo", {})
        snippet = search_info.get("textSnippet", "")
        if snippet:
            results.append({
                "source": "google_books_fulltext",
                "title": info.get("title", ""),
                "authors": info.get("authors", []),
                "snippet": snippet,
                "preview_link": info.get("previewLink", ""),
            })

    return results


def search_open_library(query: str, max_results: int = 5) -> list[dict]:
    """Open Library 메타데이터 검색"""
    params = urllib.parse.urlencode({"q": query, "limit": max_results, "language": "eng"})
    url = f"{OPEN_LIBRARY_SEARCH_URL}?{params}"
    data = _http_get(url)

    if not data or "docs" not in data:
        return []

    results = []
    for doc in data["docs"][:max_results]:
        results.append({
            "source": "open_library",
            "title": doc.get("title", ""),
            "authors": [a for a in doc.get("author_name", [])],
            "first_publish_year": doc.get("first_publish_year"),
            "subject": doc.get("subject", [])[:5],
            "key": doc.get("key", ""),
            "has_fulltext": doc.get("has_fulltext", False),
        })

    return results


def search_open_library_inside(query: str, max_results: int = 3) -> list[dict]:
    """Open Library 'Search Inside' — 책 본문 내용 검색"""
    params = urllib.parse.urlencode({"q": query, "limit": max_results})
    url = f"{OPEN_LIBRARY_INSIDE_URL}?{params}"
    data = _http_get(url)

    if not data or "hits" not in data:
        return []

    results = []
    hits = data["hits"].get("hits", [])
    for hit in hits[:max_results]:
        fields = hit.get("fields", {})
        highlight = hit.get("highlight", {})
        text_snippets = highlight.get("text", [])
        results.append({
            "source": "open_library_inside",
            "title": fields.get("title", ""),
            "author": fields.get("author", ""),
            "snippet": " ... ".join(text_snippets) if text_snippets else "",
            "ia_id": fields.get("ia", ""),
        })

    return results


def build_search_queries(claim_text: str, source_mentioned: str = None) -> list[str]:
    """주장에서 검색 키워드 생성"""
    queries = []

    # 원문 출처가 있으면 그것으로 검색
    if source_mentioned:
        queries.append(source_mentioned)

    # 주장에서 핵심 키워드 추출 (숫자, 고유명사 중심)
    # 따옴표 안의 인용문
    quotes = re.findall(r'["\u201c\u201d](.+?)["\u201c\u201d]', claim_text)
    for q in quotes:
        if len(q) > 5:
            queries.append(q[:100])

    # 영어 단어/이름이 포함되어 있으면 추출
    english_words = re.findall(r'[A-Za-z][A-Za-z\s]{2,30}', claim_text)
    for w in english_words:
        w = w.strip()
        if len(w) > 3:
            queries.append(w)

    # 전체 주장을 짧게 줄여서 (한국어 → 영어 키워드 가능한 것)
    # 숫자 + 주변 단어
    numbers = re.findall(r'[\d,]+[\d.%년월일]?', claim_text)
    if numbers:
        # 숫자가 포함된 문장의 핵심 부분
        short = claim_text[:80]
        queries.append(short)

    # 기본: 전체 주장 (짧게)
    if not queries:
        queries.append(claim_text[:100])

    return queries[:5]  # 최대 5개


def verify_with_books(claim_text: str, source_mentioned: str = None) -> dict:
    """무료 도서 API로 주장 검증 시도.

    반환:
        {
            "found": bool,          # 관련 정보를 찾았는가
            "evidence": str,        # 발견된 증거 요약
            "sources": [str],       # 출처 URL/링크
            "confidence": float,    # 0.0~1.0 (책에서 찾은 증거의 신뢰도)
            "search_queries": [str],
        }
    """
    queries = build_search_queries(claim_text, source_mentioned)
    all_results = []
    all_sources = []

    for query in queries:
        # Google Books 전문 검색
        gb_results = search_google_books_fulltext(query)
        for r in gb_results:
            all_results.append(r)
            if r.get("preview_link"):
                all_sources.append(r["preview_link"])

        # Google Books 일반 검색
        if not gb_results:
            gb_general = search_google_books(query, max_results=3)
            for r in gb_general:
                if r.get("snippet") or r.get("description"):
                    all_results.append(r)
                    if r.get("info_link"):
                        all_sources.append(r["info_link"])

        # Open Library 본문 검색
        ol_inside = search_open_library_inside(query)
        for r in ol_inside:
            all_results.append(r)
            if r.get("ia_id"):
                all_sources.append(f"https://archive.org/details/{r['ia_id']}")

    if not all_results:
        return {
            "found": False,
            "evidence": "",
            "sources": [],
            "confidence": 0.0,
            "search_queries": queries,
        }

    # 증거 요약 생성
    snippets = []
    for r in all_results[:5]:
        snippet = r.get("snippet", "") or r.get("description", "")
        if snippet:
            title = r.get("title", "")
            source = r.get("source", "")
            snippets.append(f"[{source}] {title}: {snippet[:200]}")

    evidence = " | ".join(snippets)

    return {
        "found": True,
        "evidence": evidence[:500],
        "sources": list(set(all_sources))[:5],
        "confidence": 0.6,  # 책 검색 결과는 중간 수준 신뢰도 (LLM 판단 필요)
        "search_queries": queries,
    }
