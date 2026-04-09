"""설정 관리 — 모든 설정값은 여기서만 관리"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# 프로젝트 루트
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# API
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-4-5-20251001")  # 추출/분류용
CLAUDE_MODEL_VERIFY = os.getenv("CLAUDE_MODEL_VERIFY", "claude-sonnet-4-6")  # 검증용 (환경변수로 opus 선택 가능)

# DB
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(PROJECT_ROOT / "data" / "verification.db")))

# 로깅
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_DIR = PROJECT_ROOT / "data" / "logs"

# 리포트
REPORT_DIR = PROJECT_ROOT / "data" / "reports"

# LLM 설정
LLM_TEMPERATURE = 0.2
LLM_MAX_RETRIES = 3

# 파이프라인 설정
CHUNK_MAX_CHARS = 15000  # 장이 너무 길 때 분할 기준 (약 5000 토큰)
EXTRACT_MAX_TOKENS = 4096
CLASSIFY_MAX_TOKENS = 4096
VERIFY_MAX_TOKENS = 2048

# 비용 추적 (USD per 1M tokens)
COST_INPUT_PER_M_HAIKU = 0.80
COST_OUTPUT_PER_M_HAIKU = 4.0
COST_INPUT_PER_M_SONNET = 3.0
COST_OUTPUT_PER_M_SONNET = 15.0
COST_INPUT_PER_M_OPUS = 15.0
COST_OUTPUT_PER_M_OPUS = 75.0
