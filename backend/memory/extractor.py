"""Automatic detection of durable user facts, preferences, projects, and instructions."""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.memory.safety import contains_sensitive_info


@dataclass(frozen=True)
class CandidateMemory:
    content: str
    category: str
    importance: int


_TRIVIAL_EXACT = {
    "hi",
    "hello",
    "hey",
    "ok",
    "okay",
    "thanks",
    "thank you",
    "good morning",
    "good night",
    "bye",
    "yes",
    "no",
    "cool",
    "nice",
}

_RULES: list[tuple[re.Pattern[str], str, int]] = [
    # Standing instructions
    (re.compile(r"\b(always|never|from now on|please always|call me)\b.{4,180}", re.IGNORECASE), "instruction", 5),
    # Ongoing projects
    (re.compile(r"\b(i am working on|i'm working on|i am building|i'm building|my project is|currently developing|working on a project)\b.{3,180}", re.IGNORECASE), "project", 4),
    # Preferences
    (re.compile(r"\b(i prefer|my favorite|i really like|i love|i dislike|i hate)\b.{3,180}", re.IGNORECASE), "preference", 4),
    # Personal / system facts
    (re.compile(r"\b(my name is|i live in|i am from|i'm from|i use|my pc has|my computer has|i speak)\b.{2,180}", re.IGNORECASE), "fact", 4),
]

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def extract_candidate_memories(user_text: str) -> list[CandidateMemory]:
    """Extract safe, useful facts from user input while skipping ordinary chatter and secrets."""
    cleaned = user_text.strip()
    if not cleaned or len(cleaned) < 8:
        return []
    if cleaned.lower().rstrip(".!?") in _TRIVIAL_EXACT:
        return []

    candidates: list[CandidateMemory] = []
    seen: set[str] = set()

    for sentence in _SENTENCE_SPLIT.split(cleaned):
        part = sentence.strip()
        if not part or len(part) < 8 or len(part) > 280:
            continue
        # Skip pure questions without self-disclosure
        if part.endswith("?") and not re.search(r"\b(remember|my name|i prefer|i am working)\b", part, re.IGNORECASE):
            continue

        is_sensitive, _ = contains_sensitive_info(part)
        if is_sensitive:
            continue

        for pattern, category, importance in _RULES:
            if pattern.search(part):
                norm = " ".join(part.lower().split())
                if norm not in seen:
                    seen.add(norm)
                    candidates.append(
                        CandidateMemory(content=part, category=category, importance=importance)
                    )
                break

    return candidates
