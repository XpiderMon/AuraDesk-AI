"""Free live internet search engine (DDGS multi-engine + Open-Meteo + Wikipedia Infobox + Google News RSS)."""

from __future__ import annotations

import asyncio
import html
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx

logger = logging.getLogger(__name__)

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_APP_UA = "AuraDeskAI/1.0 (https://github.com/XpiderMon/AuraDesk-AI)"

_EXPLICIT_SEARCH_RE = re.compile(
    r"^(?:please\s+)?(?:(?:search|sreach|serach|seach)(?:\s+the\s+web|\s+online|\s+google|\s+in\s+google|\s+for)?|"
    r"google|look\s+up|find\s+online|web\s+search)\s*[:\-]?\s+(.*)$",
    re.IGNORECASE,
)

_FOLLOWUP_SEARCH_ONLY_RE = re.compile(
    r"^(?:please\s+)?(?:(?:search|sreach|serach|seach|google|look\s+up|check)(?:\s+(?:it|this|that))?"
    r"(?:\s+(?:in|on|from)\s+(?:google|web|internet|online))?)\s*[?!.]*$",
    re.IGNORECASE,
)

_PERSONAL_CHAT_RE = re.compile(
    r"\b(?:how are you|what(?:'s| is) up|sup|how(?:'s| is) it going|how are things|"
    r"who are you|what(?:'s| is) your name|i love you|love u|miss you|can you laugh|"
    r"what do you remember|do you remember|remember this|forget this|thank you|thanks|"
    r"good morning|good night|good evening|how have you been)\b",
    re.IGNORECASE,
)

_FACTUAL_TRIGGERS_RE = re.compile(
    r"\b(?:weather|temperature|forecast|news|headline|today|latest|current|currently|right now|"
    r"price|stock|bitcoin|crypto|exchange rate|currency|score|match|winner|won|"
    r"population|capital|president|prime minister|pm|chief minister|cm|mp|ceo|founder|release date|version|"
    r"meaning of|define|who is|who was|who's|what is|what's|when did|when is|where is|"
    r"how many|how much|how tall|how old|distance between|time in|tell me about)\b",
    re.IGNORECASE,
)

_WEATHER_QUERY_RE = re.compile(
    r"\b(?:weather|temperature|forecast)\b(?:\s+(?:today|now|currently|right now))*"
    r"(?:\s+(?:in|for|at|of)\s+([a-zA-Z\s,.-]{2,50}))?",
    re.IGNORECASE,
)

_LIVE_NEWS_RE = re.compile(
    r"\b(?:news|latest|today|current|currently|right now|price|score|match|winner|won|2025|2026|2027)\b",
    re.IGNORECASE,
)

_PRESENT_OFFICEHOLDER_RE = re.compile(
    r"\b(?:who is|who's|current|present)\b.*\b(?:pm|prime minister|president|mp|member of parliament|cm|chief minister|ceo|mayor|governor)\b",
    re.IGNORECASE,
)

_QUERY_PREFIX_STRIP_RE = re.compile(
    r"^(?:who is|who was|who's|what is|what are|what's|where is|when did|when is|tell me about|explain|define)\s+(?:the\s+)?",
    re.IGNORECASE,
)

_ABBREVIATIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bpm\b", re.IGNORECASE), "Prime Minister"),
    (re.compile(r"\bcm\b", re.IGNORECASE), "Chief Minister"),
    (re.compile(r"\bpres\b", re.IGNORECASE), "President"),
    (re.compile(r"\bbd\b", re.IGNORECASE), "Bangladesh"),
    (re.compile(r"\bkernaig[ou]?i?nj\b|\bkeranigonj\b|\bkerniganj\b", re.IGNORECASE), "Keraniganj"),
    (re.compile(r"\bu\.?s\.?a\.?\b", re.IGNORECASE), "United States"),
    (re.compile(r"\b(of|in|from)\s+us\b", re.IGNORECASE), r"\1 United States"),
    (re.compile(r"\bu\.?k\.?\b", re.IGNORECASE), "United Kingdom"),
]

_INFOBOX_PRIORITY_KEYS = (
    "incumbent",
    "acting",
    "incumbent_since",
    "members",
    "party",
    "leader_title1",
    "leader_name1",
    "leader_title2",
    "leader_name2",
    "president",
    "prime_minister",
    "chancellor",
    "monarch",
    "ceo",
    "key_people",
    "founder",
    "capital",
    "largest_city",
    "population_estimate",
    "population_census",
    "currency",
    "released",
    "developer",
)

_WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime fog",
    51: "Light drizzle",
    61: "Light rain",
    63: "Moderate rain",
    65: "Heavy rain",
    80: "Rain showers",
    95: "Thunderstorm",
}


@dataclass(frozen=True)
class WebSearchResult:
    title: str
    snippet: str
    url: str = ""
    source: str = "web"


def expand_search_query(query: str) -> str:
    """Expand common country/role abbreviations and common phonetic typos."""
    out = " ".join(query.strip().split())
    for pattern, repl in _ABBREVIATIONS:
        out = pattern.sub(repl, out)
    return out


def is_followup_search_command(user_message: str) -> bool:
    """Return True if the user asked to search the previous question (e.g. 'search in google?')."""
    return bool(_FOLLOWUP_SEARCH_ONLY_RE.match(" ".join(user_message.strip().split())))


def _clean_ddg_url(href: str) -> str:
    href = href.strip()
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        uddg = qs.get("uddg")
        if uddg:
            return unquote(uddg[0])
    return href


class _DDGHtmlParser(HTMLParser):
    """Lightweight stdlib HTML parser for DuckDuckGo HTML search results."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[WebSearchResult] = []
        self._in_title = False
        self._in_snippet = False
        self._title_depth = 0
        self._snippet_depth = 0
        self._cur_title: list[str] = []
        self._cur_snippet: list[str] = []
        self._cur_url: str = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        classes = set(cls.split())

        if tag == "a" and "result__a" in classes:
            self._in_title = True
            self._title_depth = 1
            self._cur_title = []
            self._cur_url = _clean_ddg_url(attr_map.get("href") or "")
            return

        if self._in_title:
            self._title_depth += 1

        if "result__snippet" in classes:
            self._in_snippet = True
            self._snippet_depth = 1
            self._cur_snippet = []
            return

        if self._in_snippet:
            self._snippet_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self._in_title:
            self._title_depth -= 1
            if self._title_depth <= 0:
                self._in_title = False

        if self._in_snippet:
            self._snippet_depth -= 1
            if self._snippet_depth <= 0:
                self._in_snippet = False
                title = " ".join("".join(self._cur_title).split()).strip()
                snippet = " ".join("".join(self._cur_snippet).split()).strip()
                if title or snippet:
                    self.results.append(
                        WebSearchResult(title=title, snippet=snippet, url=self._cur_url, source="duckduckgo")
                    )
                self._cur_title = []
                self._cur_snippet = []
                self._cur_url = ""

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title.append(data)
        elif self._in_snippet:
            self._cur_snippet.append(data)


def parse_ddg_html(raw_html: str, max_results: int = 4) -> list[WebSearchResult]:
    parser = _DDGHtmlParser()
    parser.feed(raw_html)
    parser.close()
    cleaned: list[WebSearchResult] = []
    for item in parser.results:
        if not item.snippet and not item.title:
            continue
        cleaned.append(
            WebSearchResult(
                title=html.unescape(item.title)[:140],
                snippet=html.unescape(item.snippet)[:320],
                url=item.url,
                source="duckduckgo",
            )
        )
        if len(cleaned) >= max_results:
            break
    return cleaned


def _clean_wikitext_value(raw: str) -> str:
    txt = re.sub(r"<!--.*?-->", "", raw, flags=re.DOTALL)
    txt = re.sub(r"<ref[^>]*>.*?</ref>", "", txt, flags=re.DOTALL | re.IGNORECASE)
    txt = re.sub(r"<ref[^>]*/>", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", txt)
    txt = re.sub(r"\[\[([^\]]+)\]\]", r"\1", txt)
    for _ in range(3):
        txt = re.sub(r"\{\{(?:ubl|plainlist|hlist|nowrap|small)\|([^}]+)\}\}", r"\1", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\{\{[^{}]*\}\}", "", txt)
    txt = txt.replace("|", ", ").replace("*", " ")
    txt = " ".join(txt.split()).strip(" ,;")
    return txt


def extract_infobox_facts(wikitext: str, page_title: str = "") -> str:
    """Extract current officeholder / key structured facts in plain English."""
    if not wikitext:
        return ""
    found: dict[str, str] = {}
    for line in wikitext.splitlines():
        m = re.match(r"^\s*\|\s*([a-zA-Z0-9_]+)\s*=\s*(.+)$", line)
        if not m:
            continue
        key = m.group(1).strip().lower()
        if key not in _INFOBOX_PRIORITY_KEYS:
            continue
        val = _clean_wikitext_value(m.group(2))
        if val:
            found[key] = val

    if not found:
        return ""

    sentences: list[str] = []
    incumbent = found.get("incumbent") or found.get("acting") or found.get("members")
    since = found.get("incumbent_since")
    if incumbent:
        role = page_title or "this position"
        since_part = f" (in office since {since})" if since else ""
        if found.get("members") and not found.get("incumbent"):
            sentences.append(f"The current Member of Parliament for {role} is {incumbent}.")
        else:
            sentences.append(f"The current {role} is {incumbent}{since_part}.")
    for k in _INFOBOX_PRIORITY_KEYS:
        if k in {"incumbent", "acting", "incumbent_since", "members"} or k not in found:
            continue
        sentences.append(f"{k.replace('_', ' ')}: {found[k]}")
    return " ".join(sentences[:5])


def _extract_topic_keywords(query: str) -> str:
    expanded = expand_search_query(query)
    stripped = expanded.strip().rstrip("?.!")
    stripped = _QUERY_PREFIX_STRIP_RE.sub("", stripped).strip()
    stripped = re.sub(r"^(?:current|latest|today's|today)\s+", "", stripped, flags=re.IGNORECASE).strip()
    return stripped or expanded.strip()


def should_search_web(user_message: str) -> tuple[bool, str]:
    """Determine if a user message should trigger a live internet search."""
    text = " ".join(user_message.strip().split())
    if not text or len(text) < 4:
        return False, text

    explicit = _EXPLICIT_SEARCH_RE.match(text)
    if explicit:
        body = explicit.group(1).strip(" ?!.")
        body = re.sub(r"^(?:in|on|from)\s+google\s*", "", body, flags=re.IGNORECASE).strip()
        if body:
            return True, expand_search_query(body)
        return False, text

    if _PERSONAL_CHAT_RE.search(text):
        return False, text

    if _FACTUAL_TRIGGERS_RE.search(text):
        if re.search(r"\b(?:my|mine)\b", text, re.IGNORECASE) and not re.search(
            r"\b(?:weather|news|price|score|city|country)\b", text, re.IGNORECASE
        ):
            return False, text
        return True, expand_search_query(text)

    if text.endswith("?") and len(text.split()) >= 4:
        if not re.search(r"\b(?:am i|i am|i'm|i|you|your|me|my)\b", text, re.IGNORECASE):
            return True, expand_search_query(text)

    return False, text


def format_web_context(query: str, results: list[WebSearchResult]) -> str:
    """Format compact web search snippets for LLM grounding."""
    if not results:
        return ""
    today = datetime.now().strftime("%Y-%m-%d")
    lines = [
        f"Live Internet Facts (today is {today}) for '{query}':",
    ]
    for idx, res in enumerate(results, start=1):
        lines.append(f"{idx}. {res.title}: {res.snippet}")
    lines.append(
        "CRITICAL FACTUAL RULE: Your pre-training memory is outdated. "
        "Answer strictly using the Live Internet Facts above in 1-2 short natural sentences. "
        "Never use older names from memory if the live facts give a current name. "
        "If the results mention a related lead/constituency without the exact answer, summarize honestly what the live results show."
    )
    return "\n".join(lines)


class WebSearchEngine:
    """Free multi-engine web search (DDGS metasearch, Open-Meteo, Wikipedia Infobox, Google News RSS)."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 6.5,
    ) -> None:
        self._transport = transport
        self._timeout = timeout_seconds
        self._cached_city: str | None = None

    async def _detect_local_city(self, client: httpx.AsyncClient) -> str:
        if self._cached_city:
            return self._cached_city
        try:
            resp = await client.get(
                "http://ip-api.com/json/?fields=city,country",
                headers={"User-Agent": _APP_UA},
                timeout=3.0,
            )
            if resp.status_code == 200:
                city = str(resp.json().get("city") or "").strip()
                if city:
                    self._cached_city = city
                    return city
        except Exception:
            pass
        return ""

    async def _search_weather(self, client: httpx.AsyncClient, query: str) -> list[WebSearchResult]:
        if not re.search(r"\b(?:weather|temperature|forecast)\b", query, re.IGNORECASE):
            return []
        match = _WEATHER_QUERY_RE.search(query)
        city = (match.group(1) or "").strip() if match else ""
        city = re.sub(r"\b(?:today|now|currently|right now|here|outside)\b", "", city, flags=re.IGNORECASE)
        city = expand_search_query(city.strip(" ?.,!"))
        if not city:
            city = await self._detect_local_city(client)
        if not city:
            return []

        try:
            geo = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1},
                headers={"User-Agent": _APP_UA},
            )
            if geo.status_code != 200:
                return []
            loc_items = geo.json().get("results") or []
            if not loc_items:
                return []
            loc = loc_items[0]
            wx = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": loc["latitude"],
                    "longitude": loc["longitude"],
                    "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                },
                headers={"User-Agent": _APP_UA},
            )
            if wx.status_code != 200:
                return []
            cur = wx.json().get("current") or {}
            temp = cur.get("temperature_2m")
            hum = cur.get("relative_humidity_2m")
            wind = cur.get("wind_speed_10m")
            code = cur.get("weather_code")
            cond = _WMO_CODES.get(code, "Mixed conditions")
            place = ", ".join(p for p in [loc.get("name"), loc.get("country")] if p)
            snippet = f"{cond}, temperature {temp}°C, humidity {hum}%, wind {wind} km/h."
            return [
                WebSearchResult(
                    title=f"Current Weather in {place}",
                    snippet=snippet,
                    url="https://open-meteo.com/",
                    source="open-meteo",
                )
            ]
        except Exception as exc:
            logger.debug("Weather lookup failed (%s)", exc)
            return []

    def _run_ddgs_sync(self, query: str, max_results: int) -> list[WebSearchResult]:
        try:
            from ddgs import DDGS
        except ImportError:
            return []

        search_q = query
        year = str(datetime.now().year)
        if _PRESENT_OFFICEHOLDER_RE.search(query) and year not in query:
            search_q = f"{query} {year}"

        try:
            items = list(DDGS().text(search_q, region="us-en", max_results=max_results + 2))
            query_has_bangla = any("\u0980" <= ch <= "\u09ff" for ch in query)
            out: list[WebSearchResult] = []
            for item in items:
                title = str(item.get("title") or "").strip()
                body = str(item.get("body") or "").strip()
                href = str(item.get("href") or "").strip()
                if not query_has_bangla and any("\u0980" <= ch <= "\u09ff" for ch in f"{title} {body}"):
                    continue
                if title or body:
                    out.append(
                        WebSearchResult(
                            title=title[:140],
                            snippet=body[:320],
                            url=href,
                            source="web-search",
                        )
                    )
            return out[:max_results]
        except Exception as exc:
            logger.debug("DDGS web search failed (%s)", exc)
            return []

    async def _search_duckduckgo_html(
        self, client: httpx.AsyncClient, query: str, max_results: int
    ) -> list[WebSearchResult]:
        try:
            resp = await client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": query},
                headers={"User-Agent": _BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"},
            )
            if resp.status_code == 200 and resp.text:
                return parse_ddg_html(resp.text, max_results=max_results)
        except Exception as exc:
            logger.debug("DuckDuckGo HTML search skipped (%s)", exc)
        return []

    async def _search_duckduckgo_ia(
        self, client: httpx.AsyncClient, query: str, max_results: int
    ) -> list[WebSearchResult]:
        try:
            ia = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
                headers={"User-Agent": _APP_UA},
            )
            if ia.status_code == 200:
                data = ia.json()
                fallback: list[WebSearchResult] = []
                abstract = str(data.get("AbstractText") or "").strip()
                if abstract:
                    fallback.append(
                        WebSearchResult(
                            title=str(data.get("Heading") or query),
                            snippet=abstract[:320],
                            url=str(data.get("AbstractURL") or ""),
                            source="duckduckgo-ia",
                        )
                    )
                for topic in data.get("RelatedTopics") or []:
                    if isinstance(topic, dict) and topic.get("Text"):
                        fallback.append(
                            WebSearchResult(
                                title=query,
                                snippet=str(topic["Text"])[:280],
                                url=str(topic.get("FirstURL") or ""),
                                source="duckduckgo-ia",
                            )
                        )
                        if len(fallback) >= max_results:
                            break
                return fallback[:max_results]
        except Exception as exc:
            logger.debug("DuckDuckGo Instant Answer fallback failed (%s)", exc)
        return []

    async def _search_wikipedia(
        self, client: httpx.AsyncClient, query: str, max_results: int
    ) -> list[WebSearchResult]:
        topic = _extract_topic_keywords(query)
        try:
            wp = await client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": topic,
                    "format": "json",
                    "utf8": 1,
                    "srlimit": max_results,
                },
                headers={"User-Agent": _APP_UA},
            )
            if wp.status_code != 200:
                return []
            items = wp.json().get("query", {}).get("search", [])
            results: list[WebSearchResult] = []
            if items:
                top_title = str(items[0].get("title") or "").strip()
                if top_title:
                    infobox_facts = ""
                    intro_text = ""
                    try:
                        detail = await client.get(
                            "https://en.wikipedia.org/w/api.php",
                            params={
                                "action": "query",
                                "titles": top_title,
                                "prop": "revisions|extracts",
                                "rvprop": "content",
                                "rvsection": "0",
                                "exintro": 1,
                                "explaintext": 1,
                                "redirects": 1,
                                "format": "json",
                            },
                            headers={"User-Agent": _APP_UA},
                        )
                        if detail.status_code == 200:
                            pages = detail.json().get("query", {}).get("pages", {})
                            page = next(iter(pages.values()), {})
                            revs = page.get("revisions") or []
                            if revs:
                                wikitext = str(revs[0].get("*") or "")
                                infobox_facts = extract_infobox_facts(wikitext, page_title=top_title)
                            intro_text = " ".join(str(page.get("extract") or "").split())[:220]
                    except Exception:
                        pass

                    combined_snippet = " | ".join(p for p in [infobox_facts, intro_text] if p)
                    if combined_snippet:
                        results.append(
                            WebSearchResult(
                                title=top_title,
                                snippet=combined_snippet[:380],
                                url=f"https://en.wikipedia.org/wiki/{quote(top_title.replace(' ', '_'))}",
                                source="wikipedia",
                            )
                        )

            for item in items[:max_results]:
                title = str(item.get("title") or "").strip()
                if any(r.title == title for r in results):
                    continue
                snippet = re.sub(r"<[^>]+>", "", str(item.get("snippet") or ""))
                snippet = html.unescape(" ".join(snippet.split())).strip()
                if title and snippet:
                    results.append(
                        WebSearchResult(
                            title=title,
                            snippet=snippet[:280],
                            url=f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                            source="wikipedia",
                        )
                    )
                if len(results) >= max_results:
                    break
            return results
        except Exception as exc:
            logger.debug("Wikipedia search failed (%s)", exc)
            return []

    async def _search_google_news_rss(
        self, client: httpx.AsyncClient, query: str, max_results: int
    ) -> list[WebSearchResult]:
        topic = _extract_topic_keywords(query)
        try:
            resp = await client.get(
                "https://news.google.com/rss/search",
                params={"q": topic, "hl": "en-US", "gl": "US", "ceid": "US:en"},
                headers={"User-Agent": _APP_UA},
            )
            if resp.status_code != 200 or not resp.text:
                return []
            root = ET.fromstring(resp.text)
            results: list[WebSearchResult] = []
            for item in root.findall(".//item")[:max_results]:
                title = html.unescape(item.findtext("title") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                link = (item.findtext("link") or "").strip()
                if title:
                    results.append(
                        WebSearchResult(
                            title=title[:160],
                            snippet=f"Published {pub}" if pub else title[:240],
                            url=link,
                            source="google-news",
                        )
                    )
            return results
        except Exception as exc:
            logger.debug("Google News RSS search failed (%s)", exc)
            return []

    async def search(self, query: str, max_results: int = 4) -> list[WebSearchResult]:
        clean_q = expand_search_query(" ".join(query.strip().split()))
        if not clean_q:
            return []

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                follow_redirects=True,
            ) as client:
                # 1. Live weather (Open-Meteo + auto GeoIP city if no city named)
                weather_results = await self._search_weather(client, clean_q)
                if weather_results:
                    return weather_results

                # 2. Live multi-engine web search (DDGS) when running live (not mocked httpx transport)
                ddgs_results: list[WebSearchResult] = []
                if self._transport is None:
                    ddgs_results = await asyncio.to_thread(self._run_ddgs_sync, clean_q, max_results)
                    if ddgs_results:
                        return ddgs_results

                # 3. Live news queries (headlines/news/scores)
                if _LIVE_NEWS_RE.search(clean_q):
                    wiki = await self._search_wikipedia(client, clean_q, max_results=2)
                    news = await self._search_google_news_rss(client, clean_q, max_results=2)
                    combined = (wiki + news)[:max_results]
                    if combined:
                        return combined

                # 4. Wikipedia API + Live Infobox facts & DuckDuckGo HTML
                wiki = await self._search_wikipedia(client, clean_q, max_results=max_results)
                ddg_html = await self._search_duckduckgo_html(client, clean_q, max_results=2)
                combined = (wiki[:2] + ddg_html)[:max_results] if wiki else ddg_html[:max_results]
                if combined:
                    return combined

                # 5. DuckDuckGo Instant Answer + Google News RSS fallback
                ia = await self._search_duckduckgo_ia(client, clean_q, max_results=max_results)
                if ia:
                    return ia

                return await self._search_google_news_rss(client, clean_q, max_results=max_results)
        except Exception as exc:
            logger.warning("Web search unavailable (%s)", exc)
            return []
