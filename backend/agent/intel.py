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
    "karo",
    "bana",
    "banao",
    "banana",
    "dikhao",
    "dikha",
    "kholo",
    "khol",
    "sunao",
    "chalu",
    "khabar",
    "samachar",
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
        return "Sure. I'm KRYPTON, your personal AI. We can talk, search the web, read files, write code, or build a hologram."

    if re.search(r"\b(who are you|what are you|tum kaun|aap kaun)\b", lower) or "कौन हो" in text:
        if lang == "hi":
            return "मैं KRYPTON हूँ — आपका लोकल-फर्स्ट AI साथी। क्लाउड API जोड़ सकते हैं, लेकिन बिना उसके भी मैं यहाँ काम करता हूँ।"
        if lang == "hinglish":
            return "Main KRYPTON hoon, aapka local-first AI partner. Cloud API optional hai — uske bina bhi main yahin kaam karta hoon."
        return (
            "I'm KRYPTON, your local-first AI partner. I can talk, search, read files, "
            "create 3D holograms, and build small projects. A cloud API is optional — I still work locally."
        )

    if re.search(r"\b(help|tools|what can you do|kya kar sakte|kya-kya|kyakya)\b", lower) or "क्या-क्या" in text or "क्या क्या" in text:
        if lang == "hi":
            return (
                "मैं बात कर सकता हूँ, वेब खोज सकता हूँ, पेज पढ़ सकता हूँ, फ़ाइलें और फ़ोटो देख सकता हूँ, "
                "कोड बनाकर चला सकता हूँ, और होलोग्राम/3D सीन बना सकता हूँ। सीधे कहिए क्या चाहिए।"
            )
        if lang == "hinglish":
            return (
                "Main baat kar sakta hoon, web search, page padhna, files/photos analyze karna, "
                "code likh ke run karna, aur hologram banaana. Seedha bolo kya chahiye."
            )
        return (
            "I can chat, search the web, read accessible pages, analyze files and photos, "
            "remember facts, write and run code in the workspace, and build holograms. Just tell me the task."
        )

    if re.search(r"\b(thank|thanks|shukriya|dhanyavad)\b", lower) or "धन्यवाद" in text:
        if lang in {"hi", "hinglish"}:
            return "Anytime. Aur kuch ho to bol dena."
        return "Anytime."

    if lang == "hi":
        return "समझ गया। मैं इसी बात पर काम करूँगा — और जानकारी चाहिए तो पूछिए।"
    if lang == "hinglish":
        return "Samajh gaya. Main isi pe kaam karta hoon — extra detail chahiye to pooch lena."
    return "Got it. I’ll work from that — ask if you want more detail."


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


def _image_dimensions(payload: bytes) -> tuple[int, int] | None:
    data = payload or b""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if len(data) >= 10 and data[:6] in {b"GIF87a", b"GIF89a"}:
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if data[:2] == b"\xff\xd8":
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in {0xC0, 0xC1, 0xC2}:
                height = int.from_bytes(data[index + 5 : index + 7], "big")
                width = int.from_bytes(data[index + 7 : index + 9], "big")
                return width, height
            if marker in {0xD8, 0xD9}:
                index += 2
                continue
            length = int.from_bytes(data[index + 2 : index + 4], "big")
            index += 2 + max(length, 0)
        return None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        if data[12:16] == b"VP8 " and len(data) >= 30:
            width = int.from_bytes(data[26:28], "little") & 0x3FFF
            height = int.from_bytes(data[28:30], "little") & 0x3FFF
            return width, height
        if data[12:16] == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if data[12:16] == b"VP8X" and len(data) >= 30:
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            return width, height
    return None


def analyze_bytes(filename: str, payload: bytes, mime: str = "") -> dict[str, Any]:
    name = (filename or "attachment").strip() or "attachment"
    kind = (mime or "").lower().split(";")[0].strip()
    lower_name = name.lower()
    image_name = lower_name.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))
    if kind.startswith("image/") and kind not in {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}:
        return {
            "status": "unsupported",
            "filename": name,
            "kind": "binary",
            "summary": f"Unsupported image type `{kind}`. Use PNG, JPEG, WebP, or GIF.",
        }
    if kind.startswith("image/") or image_name:
        dims = _image_dimensions(payload)
        size = len(payload or b"")
        if size and not dims and payload[:2] != b"\xff\xd8" and payload[:8] != b"\x89PNG\r\n\x1a\n" and payload[:6] not in {b"GIF87a", b"GIF89a"} and payload[8:12] != b"WEBP":
            return {
                "status": "error",
                "filename": name,
                "kind": "image",
                "vision": "invalid",
                "summary": f"`{name}` could not be decoded as an image.",
            }
        fmt = "JPEG" if payload[:2] == b"\xff\xd8" or lower_name.endswith((".jpg", ".jpeg")) else (
            "PNG" if payload[:8] == b"\x89PNG\r\n\x1a\n" or lower_name.endswith(".png") else (
            "GIF" if payload[:6] in {b"GIF87a", b"GIF89a"} else (
            "WEBP" if payload[8:12] == b"WEBP" else "image"
            )
        )
        )
        dim_text = f"{dims[0]}×{dims[1]}" if dims else "unknown size"
        kb = max(1, round(size / 1024)) if size else 0
        summary = (
            f"I loaded `{name}` as a {dim_text} {fmt} ({kb} KB). "
            "On-device I can report format, dimensions, and file size only."
        )
        return {
            "status": "ok",
            "filename": name,
            "kind": "image",
            "format": fmt,
            "bytes": size,
            "width": dims[0] if dims else None,
            "height": dims[1] if dims else None,
            "summary": summary,
            "vision": "metadata",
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


def describe_image_with_cloud(ctx: Any, filename: str, payload: bytes, mime: str = "") -> dict[str, Any] | None:
    """Send actual image bytes to the configured cloud model. Never invent a description."""
    if not payload:
        return None
    settings = getattr(ctx, "settings", None)
    if settings is None or not getattr(settings, "llm_configured", False):
        return None
    last_state = ""
    try:
        last_state = str(ctx.settings_file.load().get("cloud_last_state") or "")
    except Exception:
        last_state = ""
    if last_state in {"RATE_LIMITED", "AUTH_ERROR", "NETWORK_ERROR", "MODEL_ERROR"}:
        return {
            "status": "error",
            "vision": "quota" if last_state == "RATE_LIMITED" else "unavailable",
            "description": (
                "Image understanding is temporarily unavailable because Cloud AI is rate limited."
                if last_state == "RATE_LIMITED"
                else "Image understanding is unavailable until Cloud AI recovers."
            ),
            "summary": "Vision is temporarily unavailable.",
        }
    try:
        from .llm import LLMClient
    except Exception:
        return None
    client = LLMClient(settings)
    if not client.available:
        return None
    import base64

    kind = (mime or "image/jpeg").split(";")[0] or "image/jpeg"
    b64 = base64.b64encode(payload[:4_000_000]).decode("ascii")
    content = [
        {
            "type": "text",
            "text": (
                f"Describe the attached image `{filename}` accurately. "
                "If you cannot see the pixels, say so. Do not invent objects."
            ),
        },
        {"inlineData": {"mimeType": kind, "data": b64}},
        {"type": "image_url", "image_url": {"url": f"data:{kind};base64,{b64}"}},
    ]
    try:
        result = client.chat([{"role": "user", "content": content}], [])
    except Exception as exc:
        text = str(exc).lower()
        if any(
            token in text
            for token in (
                "does not support",
                "inline data",
                "inlinedata",
                "image input",
                "unsupported mime",
                "invalid mime",
                "multimodal",
            )
        ):
            return {
                "status": "error",
                "vision": "unsupported",
                "description": "Current Gemini model does not support image understanding.",
                "summary": "Current Gemini model does not support image understanding.",
            }
        if "429" in text or "quota" in text or "resource_exhausted" in text:
            return {
                "status": "error",
                "vision": "quota",
                "description": "Image understanding is temporarily unavailable because Cloud AI is rate limited.",
                "summary": "Vision is temporarily unavailable.",
            }
        return None
    text = str(result.get("content") or "").strip()
    if not text:
        return None
    return {
        "status": "ok",
        "vision": "cloud",
        "description": text,
        "summary": text,
        "provider": result.get("provider"),
        "model": result.get("model"),
    }


def extract_url(message: str) -> str:
    match = URL_RE.search(message or "")
    return match.group(0) if match else ""
