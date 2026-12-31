"""KnowledgeGuard AI SQLite foundation.

This module stores application metadata and audit events. Original documents
remain as files under the project's document-storage directory; SQLite stores
paths, hashes, versions and processing/review metadata.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

BASE_DIR = Path(
    os.getenv("KNOWLEDGEGUARD_DIR", Path(__file__).resolve().parent)
).resolve()
DATA_DIR = BASE_DIR / "data"
DATABASE_DIR = DATA_DIR / "database"
DATABASE_PATH = DATABASE_DIR / "knowledgeguard.db"

ROLES = {"administrator", "reviewer", "viewer"}
PASSWORD_ITERATIONS = 600_000


def utc_now() -> str:
    """Return an unambiguous UTC timestamp for audit records."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> Path:
    """Create the schema if it does not already exist. Safe to run repeatedly."""
    schema = """
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL COLLATE NOCASE UNIQUE,
        full_name TEXT NOT NULL,
        password_salt TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('administrator','reviewer','viewer')),
        is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
        created_at TEXT NOT NULL,
        created_by INTEGER REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS documents (
        document_id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        document_type TEXT NOT NULL DEFAULT 'Policy',
        owner_department TEXT,
        description TEXT,
        status TEXT NOT NULL DEFAULT 'active'
            CHECK (status IN ('active','archived')),
        created_at TEXT NOT NULL,
        created_by INTEGER REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS document_versions (
        version_id INTEGER PRIMARY KEY AUTOINCREMENT,
        document_id INTEGER NOT NULL REFERENCES documents(document_id),
        version_number INTEGER NOT NULL,
        original_filename TEXT NOT NULL,
        stored_path TEXT NOT NULL,
        file_extension TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        effective_date TEXT,
        uploaded_at TEXT NOT NULL,
        uploaded_by INTEGER REFERENCES users(user_id),
        extracted_text_path TEXT,
        processing_status TEXT NOT NULL DEFAULT 'uploaded'
            CHECK (processing_status IN ('uploaded','queued','processing','completed','failed')),
        processing_error TEXT,
        is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0,1)),
        UNIQUE(document_id, version_number)
    );

    CREATE INDEX IF NOT EXISTS idx_versions_document
        ON document_versions(document_id, version_number);
    CREATE INDEX IF NOT EXISTS idx_versions_hash ON document_versions(sha256);

    CREATE TABLE IF NOT EXISTS alerts (
        alert_pk INTEGER PRIMARY KEY AUTOINCREMENT,
        alert_id TEXT NOT NULL UNIQUE,
        finding_id TEXT,
        older_version_id INTEGER REFERENCES document_versions(version_id),
        newer_version_id INTEGER REFERENCES document_versions(version_id),
        alert_title TEXT NOT NULL,
        alert_description TEXT,
        alert_priority TEXT NOT NULL,
        detection_method TEXT NOT NULL,
        old_statement TEXT,
        new_statement TEXT,
        old_value TEXT,
        new_value TEXT,
        change_type TEXT,
        nli_relationship TEXT,
        similarity_score REAL,
        system_review_status TEXT,
        created_at TEXT NOT NULL,
        created_by_job INTEGER
    );

    CREATE INDEX IF NOT EXISTS idx_alerts_finding ON alerts(finding_id);
    CREATE INDEX IF NOT EXISTS idx_alerts_priority ON alerts(alert_priority);

    CREATE TABLE IF NOT EXISTS review_events (
        review_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        alert_pk INTEGER NOT NULL REFERENCES alerts(alert_pk),
        action TEXT NOT NULL CHECK (action IN
            ('decision_created','decision_edited','decision_undone','decision_restored')),
        previous_decision TEXT,
        new_decision TEXT,
        reviewer_id INTEGER REFERENCES users(user_id),
        reviewer_name_snapshot TEXT NOT NULL,
        comments TEXT,
        reason TEXT,
        reverses_event_id INTEGER REFERENCES review_events(review_event_id),
        created_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_review_alert
        ON review_events(alert_pk, review_event_id);

    CREATE TABLE IF NOT EXISTS processing_jobs (
        job_id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_type TEXT NOT NULL,
        document_version_id INTEGER REFERENCES document_versions(version_id),
        status TEXT NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued','running','completed','failed','cancelled')),
        progress INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
        message TEXT,
        started_at TEXT,
        finished_at TEXT,
        created_at TEXT NOT NULL,
        created_by INTEGER REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS audit_events (
        audit_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER REFERENCES users(user_id),
        username_snapshot TEXT,
        event_type TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id TEXT,
        details TEXT,
        created_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_audit_created_at
        ON audit_events(created_at);

    CREATE TABLE IF NOT EXISTS runs(run_id INTEGER PRIMARY KEY, created_at TEXT, settings TEXT, findings INTEGER);
    CREATE TABLE IF NOT EXISTS alert_run(alert_id TEXT PRIMARY KEY, run_id INTEGER, chronology TEXT);
    CREATE TABLE IF NOT EXISTS version_meta(version_id INTEGER PRIMARY KEY, revision_date TEXT);
    """
    schema += """
    CREATE TABLE IF NOT EXISTS runs(run_id INTEGER PRIMARY KEY, created_at TEXT, settings TEXT, findings INTEGER,
        status TEXT NOT NULL DEFAULT 'completed', last_version INTEGER);
    CREATE TABLE IF NOT EXISTS alert_run(alert_id TEXT PRIMARY KEY, run_id INTEGER, chronology TEXT);
    CREATE TABLE IF NOT EXISTS version_meta(version_id INTEGER PRIMARY KEY, revision_date TEXT);
    """
    with get_connection() as conn:
        conn.executescript(schema)
        # Upgrade a runs table made by the previous version.
        have = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
        for column, kind in [("status", "TEXT NOT NULL DEFAULT 'completed'"), ("last_version", "INTEGER")]:
            if column not in have:
                conn.execute(f"ALTER TABLE runs ADD COLUMN {column} {kind}")
    return DATABASE_PATH


def _password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )


def create_user(
    username: str,
    full_name: str,
    password: str,
    role: str,
    created_by: Optional[int] = None,
) -> int:
    """Create an account. Passwords are salted and PBKDF2-hashed, never stored raw."""
    username = username.strip()
    full_name = full_name.strip()
    if not username or not full_name:
        raise ValueError("Username and full name are required.")
    if role not in ROLES:
        raise ValueError(f"Role must be one of: {', '.join(sorted(ROLES))}.")
    if len(password) < 12:
        raise ValueError("Use a password with at least 12 characters.")

    salt = secrets.token_bytes(16)
    digest = _password_digest(password, salt)
    with get_connection() as conn:
        cursor = conn.execute(
            """INSERT INTO users
               (username, full_name, password_salt, password_hash, role, created_at, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (username, full_name, salt.hex(), digest.hex(), role, utc_now(), created_by),
        )
        user_id = int(cursor.lastrowid)
        conn.execute(
            """INSERT INTO audit_events
               (user_id, username_snapshot, event_type, entity_type, entity_id, details, created_at)
               VALUES (?, ?, 'user_created', 'user', ?, ?, ?)""",
            (user_id, username, str(user_id), f"Created account with role {role}", utc_now()),
        )
        return user_id


def authenticate_user(username: str, password: str) -> Optional[dict]:
    """Return a safe user dictionary on successful authentication; otherwise None."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_active = 1",
            (username.strip(),),
        ).fetchone()
    if row is None:
        return None
    try:
        salt = bytes.fromhex(row["password_salt"])
        expected = bytes.fromhex(row["password_hash"])
    except (ValueError, TypeError):
        return None
    actual = _password_digest(password, salt)
    if not hmac.compare_digest(actual, expected):
        return None
    return {
        "user_id": row["user_id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
    }


def list_users() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT user_id, username, full_name, role, is_active, created_at
               FROM users ORDER BY username"""
        ).fetchall()
    return [dict(row) for row in rows]


def set_user_active(user_id: int, is_active: bool) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET is_active = ? WHERE user_id = ?",
            (1 if is_active else 0, user_id),
        )


def log_audit(
    event_type: str,
    entity_type: str,
    entity_id: str,
    details: str = "",
    user: Optional[dict] = None,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO audit_events
               (user_id, username_snapshot, event_type, entity_type, entity_id, details, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                user.get("user_id") if user else None,
                user.get("username") if user else None,
                event_type,
                entity_type,
                str(entity_id),
                details,
                utc_now(),
            ),
        )


if __name__ == "__main__":
    path = initialize_database()
    print(f"KnowledgeGuard database initialized: {path}")
    print("Tables created: users, documents, document_versions, alerts,")
    print("              review_events, processing_jobs, audit_events")