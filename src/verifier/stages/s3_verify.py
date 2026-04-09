"""3단계: 외부 검증 — web_search 도구로 주장의 사실 여부 확인"""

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

logger = logging.getLogger(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)

WEB_SEARCH_TOOL = {
    "type": "web_search_20250305",
    "name": "web_search",
    "max_uses": 5,
}


def _calc_cost(response) -> float:
    """API 응답에서 비용 계산"""
    usage = response.usage
    input_cost = (usage.input_tokens / 1_000_000) * COST_INPUT_PER_M
    output_cost = (usage.output_tokens / 1_000_000) * COST_OUTPUT_PER_M
    # web_search 횟수 추정 (server_tool_use 블록 수)
    search_count = sum(1 for b in response.content if b.type == "server_tool_use")
    return input_cost + output_cost + (search_count * COST_WEB_SEARCH)


def _extract_json_from_response(response) -> dict:
    """응답에서 최종 JSON 추출"""
    # 마지막 text 블록에서 JSON 추출
    for block in reversed(response.content):
        if block.type == "text":
            raw = block.text.strip()
            # 코드블록 제거
            if "```" in raw:
                match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', raw, re.DOTALL)
                if match:
                    raw = match.group(1)
            # JSON 객체 추출
            match = re.search(r'\{[^{}]*"verdict"[^{}]*\}', raw, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError:
                    pass
            # 전체 시도
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                continue
    return {}


def verify_single_claim(claim: ClassifiedClaim) -> VerifiedClaim:
    """단일 주장 검증"""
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
            logger.error(f"검증 실패 (시도 {attempt + 1}/3): {e}")
            if attempt == 2:
                return VerifiedClaim(
                    **claim.model_dump(),
                    verdict="insufficient",
                    confidence=0.0,
                    evidence_summary=f"검증 실패: {e}",
                    cost_usd=0.0,
                )

    # unreachable but type-safe
    return VerifiedClaim(**claim.model_dump(), verdict="insufficient")


def verify_all_claims(claims: list[ClassifiedClaim]) -> list[VerifiedClaim]:
    """검증 가능한 주장만 필터링하여 검증 (메인 진입점)"""
    verified = []
    to_verify = [c for c in claims if c.verifiable and c.priority in ("high", "medium")]
    skip = [c for c in claims if not c.verifiable or c.priority == "low"]

    logger.info(f"검증 대상: {len(to_verify)}개, 건너뜀: {len(skip)}개")

    for i, claim in enumerate(to_verify):
        logger.info(f"  [{i + 1}/{len(to_verify)}] {claim.claim_text[:50]}...")
        result = verify_single_claim(claim)
        verified.append(result)
        logger.info(f"    → {result.verdict} (신뢰도: {result.confidence:.2f}, ${result.cost_usd:.4f})")

    # 건너뛴 주장은 not_checked로 추가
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
