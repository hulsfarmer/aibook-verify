"""1단계: 주장 추출 프롬프트"""

SYSTEM = "당신은 학술적 사실 검증자입니다. 한국어 텍스트에서 검증 가능한 사실 주장만 정확하게 추출합니다."

USER_TEMPLATE = """다음 한국어 텍스트에서 '검증 가능한 사실 주장(verifiable factual claims)'을 모두 추출해주세요.

검증 가능한 사실 주장이란:
- 특정 숫자, 통계, 날짜가 포함된 진술
- 특정 인물의 직접 인용
- 특정 사건, 보고서, 논문의 언급
- 객관적으로 확인 가능한 역사적·과학적 사실

검증 불가능한 것 (제외):
- 저자의 의견, 해석, 전망
- 일반적 설명, 추상적 진술
- 수사적 표현, 비유

각 주장에 대해 다음을 JSON 형식으로 출력하세요:
{{
  "claim_text": "주장 본문 (원문 그대로 또는 거의 그대로)",
  "claim_type": "statistic | quote | event | definition | other",
  "source_mentioned": "본문에 명시된 출처 (없으면 null)",
  "context_snippet": "주장 앞뒤 1~2문장의 문맥",
  "extraction_confidence": "high | medium | low"
}}

JSON 배열로만 응답하세요. 다른 설명은 하지 마세요.

--- 텍스트 시작 ---
{chapter_text}
--- 텍스트 끝 ---"""
