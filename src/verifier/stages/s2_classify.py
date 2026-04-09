"""2단계: 검증 가능성 분류 — 각 주장의 priority와 verifiable 판단"""

import json
import logging
import re
from anthropic import Anthropic
from verifier.config import ANTHROPIC_API_KEY, CLAUDE_MODEL, LLM_TEMPERATURE, CLASSIFY_MAX_TOKENS
from verifier.models import ExtractedClaim, ClassifiedClaim
from verifier.prompts.classify import SYSTEM, USER_TEMPLATE

logger = logging.getLogger(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)

BATCH_SIZE = 20  # 한 번에 분류할 주장 수


def classify_batch(claims: list[ExtractedClaim]) -> list[dict]:
    """주장 배치를 분류"""
    claims_json = json.dumps(
        [{"index": i, "claim_text": c.claim_text, "claim_type": c.claim_type,
          "source_mentioned": c.source_mentioned}
         for i, c in enumerate(claims)],
        ensure_ascii=False, indent=2,
    )
    prompt = USER_TEMPLATE.format(json_claims=claims_json)

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=CLASSIFY_MAX_TOKENS,
                temperature=LLM_TEMPERATURE,
                system=SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )

            raw = response.content[0].text.strip()
            if raw.startswith("```"):
                raw = re.sub(r'^```\w*\n?', '', raw)
                raw = re.sub(r'\n?```$', '', raw)

            return json.loads(raw)

        except json.JSONDecodeError as e:
            logger.warning(f"분류 JSON 파싱 실패 (시도 {attempt + 1}/3): {e}")
        except Exception as e:
            logger.error(f"분류 API 오류 (시도 {attempt + 1}/3): {e}")

    # 실패 시 기본값 반환
    return [{"index": i, "priority": "medium", "verifiable": True, "reasoning": "분류 실패, 기본값"}
            for i in range(len(claims))]


def classify_all_claims(claims: list[ExtractedClaim]) -> list[ClassifiedClaim]:
    """모든 주장을 분류 (메인 진입점)"""
    logger.info(f"{len(claims)}개 주장 분류 시작")

    classified = []
    for start in range(0, len(claims), BATCH_SIZE):
        batch = claims[start:start + BATCH_SIZE]
        results = classify_batch(batch)

        # 결과를 인덱스로 매핑
        result_map = {r.get("index", i): r for i, r in enumerate(results)}

        for i, claim in enumerate(batch):
            r = result_map.get(i, {"priority": "medium", "verifiable": True, "reasoning": ""})
            classified.append(ClassifiedClaim(
                **claim.model_dump(),
                priority=r.get("priority", "medium"),
                verifiable=r.get("verifiable", True),
                reasoning=r.get("reasoning", ""),
            ))

    verifiable_count = sum(1 for c in classified if c.verifiable)
    high_count = sum(1 for c in classified if c.priority == "high")
    logger.info(f"분류 완료: {verifiable_count}개 검증가능, {high_count}개 high priority")
    return classified
