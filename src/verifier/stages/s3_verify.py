"""3단계: 외부 검증 — 무료 도서 API 우선, web_search 보조"""

import json
import logging
import re
from anthropic import Anthropic
from verifier.config import (
    ANTHROPIC_API_KEY, CLAUDE_MODEL, LLM_TEMPERATURE,
    VERIFY_MAX_TOKENS, COST_INPUT_PER_M, COST_OUTPUT_PER_M, COST_WEB_SEARCH,
)
from verifier.models import ClassifiedClaim, VerifiedClaim
from verifier.prompts.verify import SYSTEM, USER_TEMPLATE
from verifier.stages.book_apis import verify_with_books

logger = logging.getLogger(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)

WEB_SEARCH_TOOL = {
    "type": "web_search_20250305",
    "name": "web_search",
    "max_uses": 5,
}

# 도서 API에서 찾은 증거를 LLM이 판단하는 프롬프트
JUDGE_SYSTEM = "당신은 팩트 체커입니다. 주어진 증거를 바탕으로 주장의 사실 여부를 판단합니다."

JUDGE_TEMPLATE = """다음 주장과 도서 검색으로 찾은 증거를 비교하여 판정하세요.

주장: "{claim_text}"
맥락: "{context_snippet}"

도서 검색 결과:
{book_evidence}

위 증거를 바탕으로 판정하세요. 증거가 불충분하면 "insufficient"로 판정하세요.

응답 형식 (JSON만):
{{
  "verdict": "verified | contradicted | insufficient",
  "confidence": 0.0~1.0,
  "evidence_summary": "판단 근거 1~2문장",
  "reasoning": "상세 설명"
}}"""


def _calc_cost(response) -> float:
    """API 응답에서 비용 계산"""
    usage = response.usage
    input_cost = (usage.input_tokens / 1_000_000) * COST_INPUT_PER_M
    output_cost = (usage.output_tokens / 1_000_000) * COST_OUTPUT_PER_M
    search_count = sum(1 for b in response.content if b.type == "server_tool_use")
    return input_cost + output_cost + (search_count * COST_WEB_SEARCH)


def _extract_json_from_response(response) -> dict:
    """응답에서 최종 JSON 추출"""
    for block in reversed(response.content):
        if block.type == "text":
            raw = block.text.strip()
            if "```" in raw:
                match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', raw, re.DOTALL)
                if match:
                    raw = match.group(1)
            match = re.search(r'\{[^{}]*"verdict"[^{}]*\}', raw, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError:
                    pass
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                continue
    return {}


def _parse_json_text(text: str) -> dict:
    """텍스트에서 JSON 추출"""
    raw = text.strip()
    if "```" in raw:
        match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', raw, re.DOTALL)
        if match:
            raw = match.group(1)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r'\{[^{}]*"verdict"[^{}]*\}', raw, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
    return {}


def verify_with_books_and_llm(claim: ClassifiedClaim) -> VerifiedClaim | None:
    """1차: 무료 도서 API로 증거 수집 → LLM이 판정. 증거 부족 시 None 반환."""
    book_result = verify_with_books(claim.claim_text, claim.source_mentioned)

    if not book_result["found"]:
        logger.debug(f"  도서 API: 관련 정보 없음")
        return None

    # LLM에게 도서 증거로 판정 요청 (web_search 없이, 저렴한 호출)
    prompt = JUDGE_TEMPLATE.format(
        claim_text=claim.claim_text,
        context_snippet=claim.context_snippet,
        book_evidence=book_result["evidence"],
    )

    try:
        response = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=512,
            temperature=LLM_TEMPERATURE,
            system=JUDGE_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )

        cost = (response.usage.input_tokens / 1_000_000) * COST_INPUT_PER_M + \
               (response.usage.output_tokens / 1_000_000) * COST_OUTPUT_PER_M

        result = _parse_json_text(response.content[0].text)
        verdict = result.get("verdict", "insufficient")

        if verdict == "insufficient":
            # 도서 증거로 판단 불가 → web_search 필요
            logger.debug(f"  도서 API: 증거 부족, web_search로 전환")
            return None

        return VerifiedClaim(
            **claim.model_dump(),
            verdict=verdict,
            confidence=min(max(result.get("confidence", 0.5), 0.0), 1.0),
            evidence_summary=result.get("evidence_summary", ""),
            search_queries_used=book_result["search_queries"],
            sources_found=book_result["sources"],
            cost_usd=cost,
        )

    except Exception as e:
        logger.warning(f"  도서 API 판정 실패: {e}")
        return None


def verify_with_websearch(claim: ClassifiedClaim) -> VerifiedClaim:
    """2차: web_search로 검증 (기존 방식)"""
    source_line = f'출처: "{claim.source_mentioned}"' if claim.source_mentioned else ""
    prompt = USER_TEMPLATE.format(
        claim_text=claim.claim_text,
        context_snippet=claim.context_snippet,
        source_line=source_line,
    )

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=VERIFY_MAX_TOKENS,
                temperature=LLM_TEMPERATURE,
                system=SYSTEM,
                tools=[WEB_SEARCH_TOOL],
                messages=[{"role": "user", "content": prompt}],
            )

            result = _extract_json_from_response(response)
            cost = _calc_cost(response)

            verdict = result.get("verdict", "insufficient")
            if verdict not in ("verified", "contradicted", "insufficient"):
                verdict = "insufficient"

            return VerifiedClaim(
                **claim.model_dump(),
                verdict=verdict,
                confidence=min(max(result.get("confidence", 0.5), 0.0), 1.0),
                evidence_summary=result.get("evidence_summary", ""),
                search_queries_used=result.get("search_queries", []),
                sources_found=result.get("sources", []),
                cost_usd=cost,
            )

        except Exception as e:
            logger.error(f"web_search 검증 실패 (시도 {attempt + 1}/3): {e}")
            if attempt == 2:
                return VerifiedClaim(
                    **claim.model_dump(),
                    verdict="insufficient",
                    confidence=0.0,
                    evidence_summary=f"검증 실패: {e}",
                    cost_usd=0.0,
                )

    return VerifiedClaim(**claim.model_dump(), verdict="insufficient")


def verify_single_claim(claim: ClassifiedClaim) -> VerifiedClaim:
    """단일 주장 검증: 무료 API 우선 → web_search fallback"""
    # 1차: Google Books + Open Library (무료)
    result = verify_with_books_and_llm(claim)
    if result:
        logger.info(f"    → [도서API] {result.verdict} (${result.cost_usd:.4f})")
        return result

    # 2차: web_search (유료)
    logger.info(f"    → [web_search 전환]")
    result = verify_with_websearch(claim)
    logger.info(f"    → [web_search] {result.verdict} (${result.cost_usd:.4f})")
    return result


def verify_all_claims(claims: list[ClassifiedClaim]) -> list[VerifiedClaim]:
    """검증 가능한 주장만 필터링하여 검증 (메인 진입점)"""
    verified = []
    to_verify = [c for c in claims if c.verifiable and c.priority in ("high", "medium")]
    skip = [c for c in claims if not c.verifiable or c.priority == "low"]

    logger.info(f"검증 대상: {len(to_verify)}개, 건너뜀: {len(skip)}개")

    book_hits = 0
    web_hits = 0

    for i, claim in enumerate(to_verify):
        logger.info(f"  [{i + 1}/{len(to_verify)}] {claim.claim_text[:50]}...")
        result = verify_single_claim(claim)
        verified.append(result)

        if result.sources_found and any("google" in s or "archive" in s for s in result.sources_found):
            book_hits += 1
        else:
            web_hits += 1

    # 건너뛴 주장은 not_checked로 추가
    for claim in skip:
        verified.append(VerifiedClaim(
            **claim.model_dump(),
            verdict="not_checked",
            confidence=0.0,
            evidence_summary="검증 대상 아님 (low priority 또는 검증 불가)",
        ))

    total_cost = sum(c.cost_usd for c in verified)
    logger.info(f"검증 완료. 도서API: {book_hits}건, web_search: {web_hits}건, 총 비용: ${total_cost:.4f}")
    return verified
