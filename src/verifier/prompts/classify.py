"""2단계: 검증 가능성 분류 프롬프트"""

SYSTEM = "당신은 주장의 검증 가능성을 판단하는 전문가입니다."

USER_TEMPLATE = """각 주장에 대해 다음을 판단하세요:
1. priority (high/medium/low): 검증의 중요도와 용이함
   - high: 구체적 수치, 직접 인용, 명확한 사건/인물. 웹 검색으로 쉽게 확인 가능.
   - medium: 일반화된 사실 주장. 검색으로 어느 정도 확인 가능.
   - low: 의견에 가깝거나 모호함. 검증 어려움.
2. verifiable (true/false): 웹 검색으로 확인 가능한가?

다음은 주장들입니다:
{json_claims}

응답 형식 (JSON 배열):
[
  {{
    "index": 0,
    "priority": "high",
    "verifiable": true,
    "reasoning": "구체적 숫자와 명확한 인물이 포함되어 웹 검색으로 확인 가능"
  }},
  ...
]

JSON 배열로만 응답하세요."""
