"""Natural conversation, web page reading, and file analysis for KRYPTON."""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from .android import normalize_url


HINDI_WORDS = {
    "namaste",
    "namaskar",
    "kaise",
    "kya",
    "hai",
    "ho",
    "haan",
    "nahi",
    "theek",
    "accha",
    "bhai",
    "yaar",
    "krpya",
    "kripya",
    "madad",
    "batao",
    "sunao",
    "kaam",
    "karo",
    "karna",
    "mujhe",
    "mera",
    "meri",
    "aap",
    "tum",
    "kahan",
    "kab",
    "kyun",
    "kyunki",
    "bahut",
    "thik",
    "shukriya",
    "dhanyavad",
}

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
ALLOWED_PAGE_SCHEMES = {"http", "https"}
MAX_PAGE_BYTES = 1_500_000
MAX_TEXT_CHARS = 12_000


def detect_language(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return "en"
    if DEVANAGARI.search(raw):
        return "hi"
    tokens = re.findall(r"[a-zA-Z']+", raw.lower())
    if not tokens:
        return "en"
    hits = sum(1 for token in tokens if token in HINDI_WORDS)
    if hits >= 1 and hits / max(1, len(tokens)) >= 0.18:
        return "hinglish"
    if hits >= 2:
        return "hinglish"
    return "en"


def looks_like_greeting(text: str) -> bool:
    lower = (text or "").strip().lower()
    if re.match(r"^(hello|hi|hey|yo|hola)\b", lower):
        return True
    if DEVANAGARI.search(text or "") and re.search(r"(नमस्ते|नमस्कार|कैसे हो|क्या हाल)", text or ""):
        return True
    return bool(re.search(r"\b(namaste|namaskar|kaise ho|kya haal|hello bhai|hey bhai)\b", lower))


def conversational_reply(message: str) -> str:
    text = (message or "").strip()
    lower = text.lower()
    lang = detect_language(text)

    if looks_like_greeting(text):
        if lang == "hi":
            return "नमस्ते! मैं KRYPTON हूँ। बताइए, आज क्या करना है?"
        if lang == "hinglish":
            return "Hey! Main yahan hoon. Batao, aaj kya kaam hai?"
        return "Hey! I'm here. What are we working on?"

    if re.search(r"\b(how are you|how's it going|how r u|kaise ho|kya haal)\b", lower) or "कैसे हो" in text:
        if lang == "hi":
            return "मैं ठीक हूँ और तैयार हूँ। आप कैसे हैं? मैं मदद के लिए यहाँ हूँ।"
        if lang == "hinglish":
            return "Main theek hoon, ready hoon. Aap kaise ho? Batao kya chahiye."
        return "I'm doing well and ready. How about you? What should we take on?"

    if re.search(r"\b(say something|bolo kuch|kuch bolo|talk to me|speak)\b", lower) or "कुछ बोलो" in text:
        if lang == "hi":
            return "ज़रूर। मैं आपका व्यक्तिगत AI सहायक हूँ — बात कर सकते हैं, वेब देख सकते हैं, फ़ाइलें पढ़ सकते हैं, कोड बना सकते हैं, या 3D होलोग्राम तैयार कर सकते हैं।"
        if lang == "hinglish":
            return "Zaroor. Main aapka personal AI assistant hoon. Baat karo, web search, files, code, ya 3D hologram — jo chahiye wo try karta hoon."
        return "Sure. I'm KRYPTON, your personal AI. We can talk, search the web, read files, write code, or build a hologram. What sounds useful?"

    if re.search(r"\b(who are you|what are you|tum kaun|aap kaun)\b", lower) or "कौन हो" in text:
        if lang == "hi":
            return "मैं KRYPTON हूँ — आपका लोकल-फर्स्ट AI साथी। क्लाउड API जोड़ सकते हैं, लेकिन बिना उसके भी मैं यहाँ काम करता हूँ।"
        if lang == "hinglish":
            return "Main KRYPTON hoon, aapka local-first AI partner. Cloud API optional hai — uske bina bhi main yahin kaam karta hoon."
        return (
            "I'm KRYPTON, your local-first AI partner. I can talk, search, read files, "
            "create 3D holograms, and build small projects. A cloud API is optional — I still work locally."
        )

    if re.search(r"\b(help|tools|what can you do|kya kar sakte)\b", lower):
        return (
            "I can chat, search the web, read accessible pages, explain news, remember facts, "
            "analyze files, use the camera when you allow it, generate holograms, and build small web projects. "
            "Tell me what you want in plain language."
        )

    if re.search(r"\b(thank|thanks|shukriya|dhanyavad)\b", lower) or "धन्यवाद" in text:
        if lang in {"hi", "hinglish"}:
            return "Anytime. Aur kuch chahiye to bol dena."
        return "Anytime. What should we do next?"

    if lang == "hi":
        return "समझ गया। मैं सीधे मदद करने की कोशिश करूँगा — वेब, फ़ाइल, कोड, होलोग्राम, या साधारण बातचीत। आप क्या चाहते हैं?"
    if lang == "hinglish":
        return "Samajh gaya. Main try karta hoon — baat, search, files, code, ya hologram. Batao exactly kya chahiye."
    return (
        "Got it. I can keep talking, search for current information, read a page, "
        "look at a file, write code, or build a hologram. What would you like to do?"
    )


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html or "")
    text = re.sub(r"(?is)<br\s*/?>", "\n", text)
    text = re.sub(r"(?is)</p>", "\n", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def fetch_webpage(url: str, timeout: float = 12.0) -> dict[str, Any]:
    raw = (url or "").strip()
    if not raw:
        return {"status": "error", "error": "A URL is required.", "url": raw}
    try:
        normalized = normalize_url(raw)
    except Exception:
        normalized = raw
    parsed = urlparse(normalized)
    if parsed.scheme not in ALLOWED_PAGE_SCHEMES:
        return {
            "status": "blocked",
            "url": normalized,
            "error": "Only http and https pages can be opened.",
        }
    headers = {"User-Agent": "KRYPTON/22.0 (personal assistant; +https://localhost)"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            response = client.get(normalized)
            response.raise_for_status()
            content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
            data = response.content[:MAX_PAGE_BYTES]
    except Exception as exc:
        return {
            "status": "error",
            "url": normalized,
            "error": f"I could not open that page: {exc}",
            "accessed": False,
        }
    if content_type.startswith("image/"):
        return {
            "status": "unsupported",
            "url": str(response.url),
            "content_type": content_type,
            "accessed": True,
            "error": "This is an image. I don't have vision analysis unless a cloud vision model is configured.",
        }
    if "pdf" in content_type:
        text = data.decode("latin-1", errors="ignore")
        extracted = re.findall(r"\(([^)]{4,80})\)", text)
        body = " ".join(extracted)[:MAX_TEXT_CHARS]
        return {
            "status": "ok" if body else "empty",
            "url": str(response.url),
            "title": parsed.path.rsplit("/", 1)[-1] or "PDF",
            "content_type": content_type,
            "text": body,
            "accessed": True,
            "note": "Extracted readable PDF strings only. Layout and images were not reconstructed.",
        }
    html = data.decode(response.encoding or "utf-8", errors="ignore")
    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    title = _strip_html(title_match.group(1) if title_match else "") or str(response.url)
    text = _strip_html(html)[:MAX_TEXT_CHARS]
    if not text:
        return {
            "status": "empty",
            "url": str(response.url),
            "title": title,
            "content_type": content_type,
            "accessed": True,
            "error": "The page opened but I could not extract readable text.",
        }
    return {
        "status": "ok",
        "url": str(response.url),
        "title": title[:180],
        "content_type": content_type or "text/html",
        "text": text,
        "snippet": text[:420],
        "accessed": True,
        "length": len(text),
    }


def summarize_text(text: str, limit: int = 520) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if len(clean) <= limit:
        return clean
    clipped = clean[:limit]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped + "…"


def analyze_bytes(filename: str, payload: bytes, mime: str = "") -> dict[str, Any]:
    name = (filename or "attachment").strip() or "attachment"
    kind = (mime or "").lower()
    lower_name = name.lower()
    if kind.startswith("image/") or lower_name.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
        return {
            "status": "unsupported",
            "filename": name,
            "kind": "image",
            "summary": "This is an image. I don't have on-device vision, so I won't invent what it shows. I can still store it or use it as a camera capture.",
        }
    if lower_name.endswith(".pdf") or "pdf" in kind:
        text = payload.decode("latin-1", errors="ignore")
        extracted = " ".join(re.findall(r"\(([^)]{4,120})\)", text))
        extracted = re.sub(r"\s+", " ", extracted).strip()
        if not extracted:
            return {
                "status": "limited",
                "filename": name,
                "kind": "pdf",
                "summary": "I opened the PDF but could not extract readable text from this file.",
            }
        return {
            "status": "ok",
            "filename": name,
            "kind": "pdf",
            "text": extracted[:MAX_TEXT_CHARS],
            "summary": summarize_text(extracted),
        }
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = payload.decode("latin-1")
        except Exception:
            return {
                "status": "unsupported",
                "filename": name,
                "kind": "binary",
                "summary": f"I can't analyze `{name}` as text. Try PDF, TXT, CSV, JSON, or a supported document.",
            }
    if lower_name.endswith(".json") or kind.endswith("json"):
        try:
            parsed = json.loads(text)
            preview = json.dumps(parsed, indent=2)[:MAX_TEXT_CHARS]
            return {
                "status": "ok",
                "filename": name,
                "kind": "json",
                "text": preview,
                "summary": summarize_text(preview, 460),
            }
        except json.JSONDecodeError as exc:
            return {"status": "error", "filename": name, "kind": "json", "summary": f"JSON could not be parsed: {exc}"}
    if lower_name.endswith(".csv") or "csv" in kind:
        reader = csv.reader(io.StringIO(text))
        rows = []
        for index, row in enumerate(reader):
            rows.append(row)
            if index >= 40:
                break
        header = ", ".join(rows[0][:12]) if rows else "(empty)"
        return {
            "status": "ok",
            "filename": name,
            "kind": "csv",
            "rows": min(len(text.splitlines()), 5000),
            "columns": header,
            "text": text[:MAX_TEXT_CHARS],
            "summary": f"CSV `{name}` with columns {header}. Showing the first rows as text.",
        }
    return {
        "status": "ok",
        "filename": name,
        "kind": "text",
        "text": text[:MAX_TEXT_CHARS],
        "summary": summarize_text(text),
    }


def extract_url(message: str) -> str:
    match = URL_RE.search(message or "")
    return match.group(0) if match else ""
