"""3단계: 외부 검증 — 도서 API + LLM 지식으로 검증 (web_search 미사용)"""

import json
import logging
import re
import time
from anthropic import Anthropic, RateLimitError
from verifier.config import (
    ANTHROPIC_API_KEY, CLAUDE_MODEL, LLM_TEMPERATURE,
    VERIFY_MAX_TOKENS, COST_INPUT_PER_M, COST_OUTPUT_PER_M,
)
from verifier.models import ClassifiedClaim, VerifiedClaim
from verifier.stages.book_apis import verify_with_books

logger = logging.getLogger(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)

VERIFY_SYSTEM = """당신은 팩트 체커입니다. 주장의 사실 여부를 판단합니다.

중요한 원칙:
- 당신이 확실히 아는 사실만 "verified" 또는 "contradicted"로 판정하세요.
- 확실하지 않으면 "insufficient"로 판정하세요.
- "contradicted"는 명백히 틀린 경우에만 사용하세요.
- 도서 검색 결과가 제공되면 참고하되, 당신의 지식도 함께 사용하세요."""

VERIFY_TEMPLATE = """다음 주장을 검증하세요.

주장: "{claim_text}"
맥락: "{context_snippet}"
{source_line}
{book_evidence_section}

당신의 지식과 위 정보를 종합하여 판정하세요.

응답 형식 (JSON만):
{{
  "verdict": "verified | contradicted | insufficient",
  "confidence": 0.0~1.0,
  "evidence_summary": "판단 근거 1~2문장",
  "reasoning": "상세 설명"
}}"""


def _parse_json(text: str) -> dict:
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


def verify_single_claim(claim: ClassifiedClaim) -> VerifiedClaim:
    """단일 주장 검증: 도서 API 증거 + LLM 지식"""
    # 도서 API로 증거 수집 (무료)
    book_result = verify_with_books(claim.claim_text, claim.source_mentioned)

    source_line = f'출처: "{claim.source_mentioned}"' if claim.source_mentioned else ""
    if book_result["found"]:
        book_section = f"도서 검색 결과:\n{book_result['evidence']}"
    else:
        book_section = "도서 검색 결과: 관련 정보 없음. 당신의 지식만으로 판단하세요."

    prompt = VERIFY_TEMPLATE.format(
        claim_text=claim.claim_text,
        context_snippet=claim.context_snippet,
        source_line=source_line,
        book_evidence_section=book_section,
    )

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=512,
                temperature=LLM_TEMPERATURE,
                system=VERIFY_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )

            cost = (response.usage.input_tokens / 1_000_000) * COST_INPUT_PER_M + \
                   (response.usage.output_tokens / 1_000_000) * COST_OUTPUT_PER_M

            result = _parse_json(response.content[0].text)
            verdict = result.get("verdict", "insufficient")
            if verdict not in ("verified", "contradicted", "insufficient"):
                verdict = "insufficient"

            sources = book_result["sources"] if book_result["found"] else []

            return VerifiedClaim(
                **claim.model_dump(),
                verdict=verdict,
                confidence=min(max(result.get("confidence", 0.5), 0.0), 1.0),
                evidence_summary=result.get("evidence_summary", ""),
                search_queries_used=book_result.get("search_queries", []),
                sources_found=sources,
                cost_usd=cost,
            )

        except RateLimitError:
            wait = 30 * (attempt + 1)
            logger.warning(f"Rate limit, {wait}초 대기 (시도 {attempt + 1}/3)")
            time.sleep(wait)
        except Exception as e:
            logger.error(f"검증 실패 (시도 {attempt + 1}/3): {e}")
            if attempt == 2:
                return VerifiedClaim(
                    **claim.model_dump(),
                    verdict="insufficient",
                    confidence=0.0,
                    evidence_summary=f"검증 실패: {e}",
                    cost_usd=0.0,
                )

    return VerifiedClaim(**claim.model_dump(), verdict="insufficient")


def verify_all_claims(claims: list[ClassifiedClaim]) -> list[VerifiedClaim]:
    """검증 가능한 주장만 필터링하여 검증"""
    verified = []
    to_verify = [c for c in claims if c.verifiable and c.priority in ("high", "medium")]
    skip = [c for c in claims if not c.verifiable or c.priority == "low"]

    logger.info(f"검증 대상: {len(to_verify)}개, 건너뜀: {len(skip)}개")

    for i, claim in enumerate(to_verify):
        logger.info(f"  [{i + 1}/{len(to_verify)}] {claim.claim_text[:50]}...")
        result = verify_single_claim(claim)
        verified.append(result)
        logger.info(f"    → {result.verdict} (신뢰도: {result.confidence:.2f}, ${result.cost_usd:.4f})")

        # Rate limit 방지
        if i < len(to_verify) - 1:
            time.sleep(3)

    for claim in skip:
        verified.append(VerifiedClaim(
            **claim.model_dump(),
            verdict="not_checked",
            confidence=0.0,
            evidence_summary="검증 대상 아님 (low priority 또는 검증 불가)",
        ))

    total_cost = sum(c.cost_usd for c in verified)
    logger.info(f"검증 완료. 총 비용: ${total_cost:.4f}")
    return verified
