"""SQLite CRUD — 검증 결과 저장 및 조회"""

import sqlite3
import json
import hashlib
from pathlib import Path
from datetime import datetime
from verifier.config import DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DATABASE_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """DB 테이블 생성"""
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL UNIQUE,
            char_count INTEGER NOT NULL,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL DEFAULT 'pending',
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL REFERENCES books(id),
            claim_text TEXT NOT NULL,
            claim_type TEXT NOT NULL,
            source_mentioned TEXT,
            chapter TEXT,
            context_snippet TEXT NOT NULL,
            priority TEXT NOT NULL,
            verifiable INTEGER NOT NULL DEFAULT 1,
            extracted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            extraction_model TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS verifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id INTEGER NOT NULL REFERENCES claims(id),
            verdict TEXT NOT NULL,
            confidence REAL,
            evidence_summary TEXT,
            search_queries_used TEXT,
            sources_found TEXT,
            verification_model TEXT NOT NULL,
            verified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            cost_usd REAL
        );

        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL REFERENCES books(id),
            total_claims INTEGER NOT NULL,
            verified_claims INTEGER NOT NULL,
            contradicted_claims INTEGER NOT NULL,
            insufficient_claims INTEGER NOT NULL,
            overall_score REAL NOT NULL,
            pass_status TEXT NOT NULL,
            summary TEXT,
            total_cost_usd REAL,
            generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()
    conn.close()


def file_hash(filepath: Path) -> str:
    return hashlib.sha256(filepath.read_bytes()).hexdigest()


def insert_book(title: str, filename: str, fhash: str, char_count: int, notes: str = "") -> int:
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO books (title, filename, file_hash, char_count, notes) VALUES (?, ?, ?, ?, ?)",
        (title, filename, fhash, char_count, notes),
    )
    book_id = cur.lastrowid
    conn.commit()
    conn.close()
    return book_id


def update_book_status(book_id: int, status: str):
    conn = get_connection()
    conn.execute("UPDATE books SET status = ? WHERE id = ?", (status, book_id))
    conn.commit()
    conn.close()


def insert_claim(book_id: int, claim: dict, model: str) -> int:
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO claims (book_id, claim_text, claim_type, source_mentioned, chapter,
           context_snippet, priority, verifiable, extraction_model)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            book_id,
            claim["claim_text"],
            claim.get("claim_type", "other"),
            claim.get("source_mentioned"),
            claim.get("chapter"),
            claim.get("context_snippet", ""),
            claim.get("priority", "medium"),
            1 if claim.get("verifiable", True) else 0,
            model,
        ),
    )
    claim_id = cur.lastrowid
    conn.commit()
    conn.close()
    return claim_id


def insert_verification(claim_id: int, verification: dict, model: str) -> int:
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO verifications (claim_id, verdict, confidence, evidence_summary,
           search_queries_used, sources_found, verification_model, cost_usd)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            claim_id,
            verification["verdict"],
            verification.get("confidence", 0.0),
            verification.get("evidence_summary", ""),
            json.dumps(verification.get("search_queries_used", []), ensure_ascii=False),
            json.dumps(verification.get("sources_found", []), ensure_ascii=False),
            model,
            verification.get("cost_usd", 0.0),
        ),
    )
    vid = cur.lastrowid
    conn.commit()
    conn.close()
    return vid


def insert_report(book_id: int, report: dict) -> int:
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO reports (book_id, total_claims, verified_claims, contradicted_claims,
           insufficient_claims, overall_score, pass_status, summary, total_cost_usd)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            book_id,
            report["total_claims"],
            report["verified_claims"],
            report["contradicted_claims"],
            report["insufficient_claims"],
            report["overall_score"],
            report["pass_status"],
            report.get("summary", ""),
            report.get("total_cost_usd", 0.0),
        ),
    )
    rid = cur.lastrowid
    conn.commit()
    conn.close()
    return rid


def get_book_by_hash(fhash: str) -> dict | None:
    conn = get_connection()
    row = conn.execute("SELECT * FROM books WHERE file_hash = ?", (fhash,)).fetchone()
    conn.close()
    return dict(row) if row else None
