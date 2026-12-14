"""End-to-end chat orchestration: identity + relevant memories + history + hybrid AI."""

from __future__ import annotations

import logging
from typing import Any

from backend.ai.emotion import detect_emotion, prepare_speech_text
from backend.ai.router import HybridAIRouter
from backend.ai.types import AIProviderError
from backend.ai.web_search import (
    WebSearchEngine,
    WebSearchResult,
    expand_search_query,
    format_web_context,
    is_followup_search_command,
    should_search_web,
)
from backend.config import IdentityManager, SecretsManager, SettingsManager
from backend.memory import ConversationService, MemoryService, SensitiveContentError
from backend.state import CompanionState, RuntimeState

logger = logging.getLogger(__name__)


class ChatService:
    """Handles user turns across manual memory commands, SQLite persistence, and Hybrid AI."""

    def __init__(
        self,
        settings_manager: SettingsManager,
        identity_manager: IdentityManager,
        secrets_manager: SecretsManager,
        memory_service: MemoryService,
        conversation_service: ConversationService,
        ai_router: HybridAIRouter,
        runtime_state: RuntimeState,
        web_search: WebSearchEngine | None = None,
    ) -> None:
        self._settings = settings_manager
        self._identity = identity_manager
        self._secrets = secrets_manager
        self._memory = memory_service
        self._conversations = conversation_service
        self._router = ai_router
        self._runtime = runtime_state
        self._web_search = web_search or WebSearchEngine()

    async def process_user_message(
        self,
        message: str,
        conversation_id: int | None = None,
    ) -> dict[str, Any]:
        cleaned = message.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")

        settings = self._settings.get()

        # Ensure conversation exists
        if conversation_id is None:
            conv = self._conversations.create_conversation(
                title="New Conversation",
                character_id=settings.character.active_character_id,
            )
            conv_id = int(conv["id"])
        else:
            existing = self._conversations.get_conversation(conversation_id)
            if existing is None:
                raise LookupError(f"Conversation #{conversation_id} not found.")
            conv_id = conversation_id

        # 1. Check manual memory directives before calling LLM
        try:
            cmd_res = self._memory.handle_command(cleaned)
        except SensitiveContentError as exc:
            self._conversations.add_message(conv_id, "user", cleaned)
            reply_text = f"I cannot store sensitive credentials or API keys in memory. ({exc})"
            self._conversations.add_message(
                conv_id, "assistant", reply_text, provider="memory_system", model="sqlite"
            )
            return {
                "conversation_id": conv_id,
                "reply": reply_text,
                "provider": "memory_system",
                "model": "sqlite",
                "fallback_used": False,
                "fallback_reason": None,
                "auto_saved_memories": [],
                "retrieved_memories_count": 0,
                "memory_command": {"matched": True, "action": "blocked"},
            }

        if cmd_res["matched"]:
            self._conversations.add_message(conv_id, "user", cleaned)
            if cmd_res["action"] == "recall" and cmd_res["memories"]:
                bullets = "\n".join(f"- [{m['category']}] {m['content']}" for m in cmd_res["memories"][:15])
                reply_text = f"{cmd_res['message']}\n{bullets}"
            else:
                reply_text = cmd_res["message"]

            self._conversations.add_message(
                conv_id, "assistant", reply_text, provider="memory_system", model="sqlite"
            )
            await self._runtime.ws_manager.broadcast(
                "chat_reply",
                {
                    "conversation_id": conv_id,
                    "user_message": cleaned,
                    "reply": reply_text,
                    "provider": "memory_system",
                    "model": "sqlite",
                },
            )
            return {
                "conversation_id": conv_id,
                "reply": reply_text,
                "provider": "memory_system",
                "model": "sqlite",
                "fallback_used": False,
                "fallback_reason": None,
                "auto_saved_memories": [],
                "retrieved_memories_count": len(cmd_res["memories"]),
                "memory_command": cmd_res,
            }

        # 2. Save user message & auto-extract durable facts
        self._conversations.add_message(conv_id, "user", cleaned)
        auto_saved = []
        if settings.memory.auto_memory_enabled:
            auto_saved = self._memory.auto_extract_and_save(cleaned)

        # 3. Retrieve relevant memories (subset only, never full DB)
        retrieved = self._memory.retrieve_relevant(
            cleaned, limit=settings.memory.max_retrieved_memories
        )
        memory_block = self._memory.format_for_prompt(retrieved)

        # 4. Build system prompt from hot-reloadable identity.txt + relationship/humor + language rule + memories
        identity = self._identity.get(auto_reload=True)
        system_prompt = identity.to_system_prompt()

        rel_mode = (settings.ai.relationship_mode or "friend").strip().lower()
        humor = (settings.ai.humor_style or "funny").strip().lower()
        rel_rules = {
            "friend": (
                "Persona Mode: Talk like a genuine close friend—warm, casual, and real."
            ),
            "girlfriend": (
                "Persona Mode: Talk like the user's affectionate, warm, playful girlfriend—caring, genuine, and sweet."
            ),
            "boyfriend": (
                "Persona Mode: Talk like the user's warm, caring, playful boyfriend—supportive, genuine, and affectionate."
            ),
            "custom": "",
        }
        humor_rules = {
            "funny": "Humor: Add light natural wit only when it fits what the user actually said.",
            "playful": "Humor: Keep a light, teasing, upbeat tone without going off-topic.",
            "chill": "Humor: Keep the vibe calm, relaxed, and natural.",
            "sweet": "Humor: Be warm, affectionate, and sincere.",
        }
        grounding_rule = (
            "Reply Rules: Stay strictly on topic and reply ONLY to what the user just said or asked. "
            "Do NOT invent fake events (like just getting home, being hungry, or wanting snacks), "
            "and do NOT add random unrelated questions or filler small talk. "
            "Never refer to yourself as an AI, language model, chatbot, or assistant, never say you have no feelings, "
            "never say 'How can I assist you?', and avoid markdown bullets, asterisks, or stage actions like *laughs*, *smiles*, or (laughing) — "
            "express feelings directly in spoken words like 'Haha!', 'Hehe!', 'Aww!', or 'Whoa!'. "
            "Keep replies concise (1-2 natural spoken sentences) unless the user asks for details."
        )
        if rel_mode != "custom":
            persona_block = (
                f"{rel_rules.get(rel_mode, rel_rules['friend'])}\n"
                f"{humor_rules.get(humor, humor_rules['funny'])}\n"
                f"{grounding_rule}"
            )
            if settings.ai.clean_language_filter:
                persona_block += "\nSafety: Keep all humor and affection wholesome/PG-13—no explicit adult content or nudity."
            system_prompt = f"{system_prompt}\n\n{persona_block}"
        else:
            system_prompt = f"{system_prompt}\n\n{grounding_rule}"

        lang_pref = (settings.voice.language or "auto").strip().lower()
        lang_rules = {
            "en": "Response Language: Always reply in natural, fluent English.",
            "bn": "Response Language: Always reply in natural Bangla using Bengali script (বাংলা).",
            "banglish": (
                "Response Language: Always reply in natural Banglish — Bangla words written clearly in "
                "English/Roman letters mixed naturally with English (for example: 'Ami bhalo achi! Tumi ki korcho?'). "
                "Do not use Bengali Unicode script unless specifically requested."
            ),
            "auto": "Response Language: Match the user's language naturally (English, Bangla, or Banglish).",
        }
        system_prompt = f"{system_prompt}\n\n{lang_rules.get(lang_pref, lang_rules['auto'])}"
        if memory_block:
            system_prompt = f"{system_prompt}\n\n{memory_block}"

        # 4b. Optional free live internet search (including follow-up "search in google?")
        history = self._conversations.get_messages(conv_id, limit=200)
        web_results: list[WebSearchResult] = []
        used_followup_search = False
        if settings.ai.web_search_enabled:
            do_search, search_query = should_search_web(cleaned)
            if not do_search and is_followup_search_command(cleaned):
                prev_user_msgs = [
                    m["content"]
                    for m in history[:-1]
                    if m.get("role") == "user" and not is_followup_search_command(m.get("content", ""))
                ]
                if prev_user_msgs:
                    do_search = True
                    used_followup_search = True
                    search_query = expand_search_query(prev_user_msgs[-1])

            if do_search:
                await self._runtime.set_companion_state(
                    CompanionState.THINKING, "Searching the internet..."
                )
                web_results = await self._web_search.search(search_query, max_results=3)
                if web_results:
                    web_context = format_web_context(search_query, web_results)
                    system_prompt = f"{system_prompt}\n\n{web_context}"
                    logger.info(
                        "Injected %d live web search result(s) for query '%s'",
                        len(web_results),
                        search_query,
                    )

        # 5. Build recent history context window
        # For fresh web-grounded factual queries, isolate from stale chat history so 1B models don't mix prior entities.
        llm_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if web_results and not used_followup_search:
            facts = "; ".join(f"{r.title}: {r.snippet}" for r in web_results[:2])
            llm_messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[Verified Live Web Data — answer strictly about '{search_query}' using this data: {facts}]\n"
                        f"User question: {cleaned}"
                    ),
                }
            )
        else:
            recent = history[-min(settings.ai.max_context_messages, 8) :]
            last_assistant = None
            for idx, msg in enumerate(recent):
                if msg["role"] not in {"user", "assistant"}:
                    continue
                content = msg["content"]
                if msg["role"] == "assistant":
                    if content == last_assistant and idx < len(recent) - 1:
                        continue
                    last_assistant = content
                if web_results and idx == len(recent) - 1 and msg["role"] == "user":
                    facts = "; ".join(f"{r.title}: {r.snippet}" for r in web_results[:2])
                    target_q = search_query if used_followup_search else cleaned
                    content = (
                        f"[Verified Live Web Data — answer strictly about '{target_q}' using this data: {facts}]\n"
                        f"User question: {target_q}"
                    )
                llm_messages.append({"role": msg["role"], "content": content})

        # 6. Execute Hybrid AI call with real-time state updates
        await self._runtime.set_companion_state(CompanionState.THINKING, "Thinking...")
        try:
            ai_resp = await self._router.generate(
                messages=llm_messages,
                settings=settings,
                openrouter_api_key=self._secrets.get_openrouter_api_key(),
            )
        except AIProviderError as exc:
            await self._runtime.set_companion_state(CompanionState.ERROR, str(exc))
            raise

        emotion = detect_emotion(ai_resp.text)
        self._conversations.add_message(
            conv_id,
            "assistant",
            ai_resp.text,
            provider=ai_resp.provider,
            model=ai_resp.model,
        )
        self._runtime.current_emotion = emotion
        await self._runtime.set_companion_state(
            CompanionState.IDLE,
            f"Answered via {ai_resp.provider}",
            provider=ai_resp.provider,
        )
        web_sources = [
            {"title": r.title, "url": r.url, "source": r.source} for r in web_results
        ]
        await self._runtime.ws_manager.broadcast(
            "chat_reply",
            {
                "conversation_id": conv_id,
                "user_message": cleaned,
                "reply": ai_resp.text,
                "emotion": emotion,
                "provider": ai_resp.provider,
                "model": ai_resp.model,
                "fallback_used": ai_resp.fallback_used,
                "web_search_used": bool(web_sources),
                "web_sources": web_sources,
            },
        )

        return {
            "conversation_id": conv_id,
            "reply": ai_resp.text,
            "emotion": emotion,
            "provider": ai_resp.provider,
            "model": ai_resp.model,
            "fallback_used": ai_resp.fallback_used,
            "fallback_reason": ai_resp.fallback_reason,
            "latency_ms": ai_resp.latency_ms,
            "auto_saved_memories": auto_saved,
            "retrieved_memories_count": len(retrieved),
            "web_search_used": bool(web_sources),
            "web_results_count": len(web_sources),
            "web_sources": web_sources,
            "memory_command": {"matched": False},
        }
