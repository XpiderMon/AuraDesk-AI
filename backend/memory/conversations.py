"""Conversation history persistence and search in SQLite."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from backend.database.db import Database

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConversationService:
    """Manages local conversation threads and messages in SQLite."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create_conversation(
        self,
        title: str = "New Conversation",
        character_id: str = "default",
        ai_provider: str | None = None,
        ai_model: str | None = None,
    ) -> dict[str, Any]:
        now = _now_iso()
        clean_title = title.strip() or "New Conversation"
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO conversations (title, character_id, ai_provider, ai_model, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (clean_title, character_id.strip() or "default", ai_provider, ai_model, now, now),
            )
            conv_id = int(cur.lastrowid)
        return self.get_conversation(conv_id)  # type: ignore[return-value]

    def list_conversations(
        self, query: str = "", limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        q = query.strip()
        if q:
            like = f"%{q}%"
            rows = self._db.query_all(
                """
                SELECT DISTINCT c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.title LIKE ? OR m.content LIKE ?
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ? OFFSET ?
                """,
                (like, like, max(1, min(200, limit)), max(0, offset)),
            )
        else:
            rows = self._db.query_all(
                """
                SELECT c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                FROM conversations c
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ? OFFSET ?
                """,
                (max(1, min(200, limit)), max(0, offset)),
            )
        return [dict(r) for r in rows]

    def get_conversation(self, conversation_id: int) -> dict[str, Any] | None:
        row = self._db.query_one(
            """
            SELECT c.*,
                (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
            FROM conversations c
            WHERE c.id = ?
            """,
            (conversation_id,),
        )
        if row is None:
            return None
        conv = dict(row)
        conv["messages"] = self.get_messages(conversation_id)
        return conv

    def get_messages(self, conversation_id: int, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._db.query_all(
            """
            SELECT * FROM messages
            WHERE conversation_id = ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (conversation_id, max(1, min(1000, limit))),
        )
        return [dict(r) for r in rows]

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        clean_role = role.strip().lower()
        if clean_role not in {"user", "assistant", "system"}:
            raise ValueError(f"Invalid role '{role}'. Must be user, assistant, or system.")
        cleaned_content = content.strip()
        if not cleaned_content:
            raise ValueError("Message content cannot be empty.")

        conv = self._db.query_one("SELECT id, title FROM conversations WHERE id = ?", (conversation_id,))
        if conv is None:
            raise LookupError(f"Conversation #{conversation_id} not found.")

        now = _now_iso()
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, provider, model, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, clean_role, cleaned_content, provider, model, now),
            )
            msg_id = int(cur.lastrowid)

            # Auto-title new conversations from the first user message
            if conv["title"] == "New Conversation" and clean_role == "user":
                auto_title = cleaned_content[:60] + ("..." if len(cleaned_content) > 60 else "")
                conn.execute(
                    "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                    (auto_title, now, conversation_id),
                )
            else:
                conn.execute(
                    "UPDATE conversations SET updated_at = ?, ai_provider = COALESCE(?, ai_provider), ai_model = COALESCE(?, ai_model) WHERE id = ?",
                    (now, provider, model, conversation_id),
                )

        row = self._db.query_one("SELECT * FROM messages WHERE id = ?", (msg_id,))
        return dict(row)  # type: ignore[arg-type]

    def rename_conversation(self, conversation_id: int, title: str) -> dict[str, Any] | None:
        cleaned = title.strip()
        if not cleaned:
            raise ValueError("Conversation title cannot be empty.")
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (cleaned, _now_iso(), conversation_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_conversation(conversation_id)

    def delete_conversation(self, conversation_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return cur.rowcount > 0

    def clear_all(self, confirm: bool = False) -> int:
        if not confirm:
            raise ValueError("Clearing all conversations requires confirm=True.")
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM conversations")
            return cur.rowcount
