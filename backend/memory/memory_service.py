"""Long-term SQLite memory CRUD, relevance retrieval, and manual command execution."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from backend.database.db import Database
from backend.memory.commands import parse_memory_command
from backend.memory.extractor import extract_candidate_memories
from backend.memory.safety import contains_sensitive_info

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "am", "be", "been", "to", "of",
    "in", "on", "at", "for", "with", "and", "or", "but", "do", "does", "did",
    "what", "who", "where", "when", "why", "how", "you", "your", "me", "my", "i",
    "it", "this", "that", "about", "can", "could", "would", "should", "please",
}

VALID_CATEGORIES = {"preference", "project", "instruction", "fact", "personal", "manual"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _tokenize(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9\u0980-\u09ff]{2,}", text.lower()))
    return {t for t in tokens if t not in _STOPWORDS}


class SensitiveContentError(ValueError):
    """Raised when attempting to save sensitive credentials or API keys into memory."""


class MemoryService:
    """Manages persistent long-term memories in SQLite."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def add_memory(
        self,
        content: str,
        category: str = "manual",
        source: str = "manual",
        importance: int = 3,
    ) -> dict[str, Any]:
        cleaned = content.strip()
        if not cleaned:
            raise ValueError("Memory content cannot be empty.")

        is_sensitive, reason = contains_sensitive_info(cleaned)
        if is_sensitive:
            raise SensitiveContentError(
                f"Refused to store sensitive information ({reason}) in memory."
            )

        cat = category.strip().lower() if category.strip().lower() in VALID_CATEGORIES else "fact"
        imp = max(1, min(5, int(importance)))
        norm = _normalize(cleaned)
        now = _now_iso()

        existing = self._db.query_one(
            "SELECT * FROM memories WHERE normalized_content = ?",
            (norm,),
        )
        if existing is not None:
            with self._db.transaction() as conn:
                conn.execute(
                    """
                    UPDATE memories
                    SET importance = MAX(importance, ?), category = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (imp, cat, now, existing["id"]),
                )
            return self.get_memory(existing["id"])  # type: ignore[return-value]

        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO memories (content, normalized_content, category, source, importance, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (cleaned, norm, cat, source, imp, now, now),
            )
            memory_id = cur.lastrowid

        logger.info("Saved memory #%s [%s/%s]", memory_id, cat, source)
        return self.get_memory(int(memory_id))  # type: ignore[return-value]

    def get_memory(self, memory_id: int) -> dict[str, Any] | None:
        row = self._db.query_one("SELECT * FROM memories WHERE id = ?", (memory_id,))
        return dict(row) if row is not None else None

    def list_memories(
        self,
        query: str = "",
        category: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if query.strip():
            clauses.append("content LIKE ?")
            params.append(f"%{query.strip()}%")
        if category and category.strip().lower() != "all":
            clauses.append("category = ?")
            params.append(category.strip().lower())

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM memories {where} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([max(1, min(500, limit)), max(0, offset)])
        return [dict(r) for r in self._db.query_all(sql, tuple(params))]

    def update_memory(
        self,
        memory_id: int,
        content: str | None = None,
        category: str | None = None,
        importance: int | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_memory(memory_id)
        if existing is None:
            return None

        new_content = existing["content"]
        new_norm = existing["normalized_content"]
        if content is not None:
            cleaned = content.strip()
            if not cleaned:
                raise ValueError("Memory content cannot be empty.")
            is_sensitive, reason = contains_sensitive_info(cleaned)
            if is_sensitive:
                raise SensitiveContentError(
                    f"Refused to store sensitive information ({reason}) in memory."
                )
            new_content = cleaned
            new_norm = _normalize(cleaned)

        new_cat = existing["category"]
        if category is not None and category.strip().lower() in VALID_CATEGORIES:
            new_cat = category.strip().lower()

        new_imp = existing["importance"]
        if importance is not None:
            new_imp = max(1, min(5, int(importance)))

        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE memories
                SET content = ?, normalized_content = ?, category = ?, importance = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_content, new_norm, new_cat, new_imp, _now_iso(), memory_id),
            )
        return self.get_memory(memory_id)

    def delete_memory(self, memory_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    def delete_matching(self, text: str) -> list[dict[str, Any]]:
        """Delete memories matching keywords from a 'Forget this' directive."""
        target = text.strip()
        if not target:
            return []

        tokens = _tokenize(target)
        all_rows = self._db.query_all("SELECT * FROM memories ORDER BY updated_at DESC")
        matched: list[dict[str, Any]] = []
        target_lower = target.lower()

        for row in all_rows:
            content_lower = row["content"].lower()
            if target_lower in content_lower:
                matched.append(dict(row))
                continue
            if tokens:
                row_tokens = _tokenize(row["content"])
                overlap = tokens & row_tokens
                if len(overlap) >= max(1, min(2, len(tokens))):
                    matched.append(dict(row))

        if matched:
            ids = [m["id"] for m in matched]
            placeholders = ",".join("?" for _ in ids)
            with self._db.transaction() as conn:
                conn.execute(f"DELETE FROM memories WHERE id IN ({placeholders})", tuple(ids))
        return matched

    def clear_all(self, confirm: bool = False) -> int:
        if not confirm:
            raise ValueError("Clearing all memories requires confirm=True.")
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM memories")
            return cur.rowcount

    def export_all(self) -> dict[str, Any]:
        items = self.list_memories(limit=500, offset=0)
        return {
            "exported_at": _now_iso(),
            "count": len(items),
            "memories": items,
        }

    def retrieve_relevant(self, query: str, limit: int = 6) -> list[dict[str, Any]]:
        """Retrieve only the most relevant subset of memories for an AI prompt."""
        cap = max(1, min(25, limit))
        rows = self._db.query_all("SELECT * FROM memories ORDER BY updated_at DESC LIMIT 300")
        if not rows:
            return []

        query_tokens = _tokenize(query)
        query_lower = query.strip().lower()
        scored: list[tuple[float, dict[str, Any]]] = []

        for idx, row in enumerate(rows):
            item = dict(row)
            score = float(item["importance"]) * 0.6

            if item["category"] == "instruction":
                score += 1.5

            if query_tokens:
                mem_tokens = _tokenize(item["content"])
                overlap = query_tokens & mem_tokens
                if overlap:
                    score += (len(overlap) / len(query_tokens)) * 6.0 + len(overlap) * 1.2
                elif item["category"] != "instruction":
                    # Non-matching non-instruction memories get lower priority
                    score *= 0.25

            if query_lower and query_lower in item["content"].lower():
                score += 4.0

            # Mild recency tie-breaker
            score += max(0.0, (300 - idx) * 0.002)
            scored.append((score, item))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        # Filter out completely irrelevant low-score items when query has specific tokens
        selected: list[dict[str, Any]] = []
        for score, item in scored:
            if len(selected) >= cap:
                break
            if query_tokens and score < 1.5 and item["category"] != "instruction":
                continue
            selected.append(item)

        if selected:
            now = _now_iso()
            ids = [m["id"] for m in selected]
            placeholders = ",".join("?" for _ in ids)
            with self._db.transaction() as conn:
                conn.execute(
                    f"UPDATE memories SET last_accessed_at = ? WHERE id IN ({placeholders})",
                    (now, *ids),
                )

        return selected

    def format_for_prompt(self, memories: list[dict[str, Any]]) -> str:
        if not memories:
            return ""
        lines = [f"- [{m['category']}] {m['content']}" for m in memories]
        return "Relevant Long-Term Memories:\n" + "\n".join(lines)

    def auto_extract_and_save(self, user_text: str) -> list[dict[str, Any]]:
        """Detect and persist useful durable facts from a user message."""
        candidates = extract_candidate_memories(user_text)
        saved: list[dict[str, Any]] = []
        for cand in candidates:
            try:
                saved.append(
                    self.add_memory(
                        content=cand.content,
                        category=cand.category,
                        source="auto",
                        importance=cand.importance,
                    )
                )
            except SensitiveContentError:
                continue
        return saved

    def handle_command(self, text: str) -> dict[str, Any]:
        """Execute a manual memory directive ('Remember this', 'Forget this', 'What do you remember')."""
        cmd = parse_memory_command(text)
        if cmd is None:
            return {"matched": False, "action": None, "message": "", "memories": []}

        if cmd.action == "remember":
            saved = self.add_memory(
                content=cmd.target,
                category="manual",
                source="manual",
                importance=5,
            )
            return {
                "matched": True,
                "action": "remember",
                "message": f"Remembered: {saved['content']}",
                "memories": [saved],
            }

        if cmd.action == "forget":
            removed = self.delete_matching(cmd.target)
            if not removed:
                return {
                    "matched": True,
                    "action": "forget",
                    "message": f"No saved memory matched '{cmd.target}'.",
                    "memories": [],
                }
            return {
                "matched": True,
                "action": "forget",
                "message": f"Forgot {len(removed)} matching memory item(s).",
                "memories": removed,
            }

        # recall
        items = self.list_memories(limit=50)
        return {
            "matched": True,
            "action": "recall",
            "message": f"Found {len(items)} saved memory item(s)." if items else "I have no saved memories yet.",
            "memories": items,
        }
