"""Natural conversational replies for KRYPTON when no cloud LLM is required.

This is not a canned command table. It detects language, social intent, and
follow-ups, then answers in the user's language. Tool results stay in the
agent; this module only speaks like a personal assistant.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
HINGLISH_RE = re.compile(
    r"\b(bhai|yaar|kya|hai|haan|nahi|nahin|mujhe|bata|batao|kar|karo|chahiye|"
    r"acha|accha|theek|kaise|ho|haanji|please bhai|sun)\b",
    re.I,
)
GREETING_EN = re.compile(r"^\s*(hello|hi|hey|yo|good (morning|afternoon|evening)|howdy)\b", re.I)
GREETING_HI = re.compile(r"^\s*(namaste|namaskar|hello krypton|hi krypton|hey krypton)\b", re.I)
HOW_ARE_YOU = re.compile(
    r"\b(how are you|how's it going|how r u|kaise ho|kya haal|how do you feel)\b",
    re.I,
)
WHO_ARE_YOU = re.compile(r"\b(who are you|what are you|what is krypton|tum kaun|aap kaun)\b", re.I)
INTERESTING = re.compile(
    r"\b(something interesting|kuch interesting|interesting fact|tell me something|"
    r"fun fact|surprise me|kuch naya|kuch bata)\b",
    re.I,
)
THANKS = re.compile(r"\b(thanks|thank you|thx|shukriya|dhanyavad|dhanyavaad)\b", re.I)
HELP = re.compile(r"\b(help|what can you do|kya kar sakte|capabilities)\b", re.I)


def detect_language(text: str) -> str:
    raw = text or ""
    if DEVANAGARI.search(raw):
        return "hi"
    if HINGLISH_RE.search(raw):
        return "hinglish"
    return "en"


def _pick(seed: str, options: list[str]) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return options[digest[0] % len(options)]


INTERESTING_EN = [
    "Octopuses have three hearts, and two of them stop when they swim.",
    "A day on Venus is longer than a year on Venus.",
    "Honey found in ancient tombs can still be edible after thousands of years.",
    "Your brain uses about as much power as a dim LED bulb — roughly 20 watts.",
    "There are more possible chess games than atoms in the observable universe.",
    "Neutron-star material is so dense a teaspoon would weigh billions of tons.",
    "Bananas are berries, but strawberries are not.",
    "The first computer bug was a real moth stuck in a Harvard Mark II relay.",
]

INTERESTING_HI = [
    "Octopus ke teen dil hote hain — swim karte time do ruk jaate hain.",
    "Venus pe ek din, uske ek saal se lamba hota hai.",
    "Purane tombs mein mila honey aaj bhi khaaya ja sakta hai.",
    "Dimag lagbhag 20 watt use karta hai — ek chhoti LED jaisa.",
    "Chess ke mumkin games, dikhne wale universe ke atoms se zyada hain.",
]


def conversational_reply(
    message: str,
    *,
    memories: list[dict[str, Any]] | None = None,
    scene: dict[str, Any] | None = None,
    llm_configured: bool = False,
) -> str:
    text = (message or "").strip()
    if not text:
        return "I'm here. What would you like to do?"
    lang = detect_language(text)
    lower = text.lower().strip()
    scene = scene or {}
    memories = memories or []

    if GREETING_HI.search(lower) or (lang != "en" and GREETING_EN.search(lower)):
        if lang == "hi":
            return "नमस्ते। मैं KRyPTON हूँ — आपका व्यक्तिगत AI साथी। बताइए, आज क्या मदद करूँ?"
        if lang == "hinglish":
            return "Hey bhai, main KRyPTON hoon. Boliye — baat karni hai, 3D banana hai, code likhna hai, ya kuch search karna hai?"
        return "Hello. I'm KRyPTON, your AI partner. I'm here — what can I help with?"

    if GREETING_EN.search(lower):
        return (
            "Hello. I'm KRyPTON — your personal AI assistant. "
            "Talk naturally, attach a file, ask me to search, build, remember, or create a hologram."
        )

    if HOW_ARE_YOU.search(lower):
        if lang == "hi":
            return "मैं ठीक हूँ, तैयार हूँ। आप कैसे हैं? बताइए मैं क्या करूँ।"
        if lang == "hinglish":
            return "Main theek hoon bhai, ready hoon. Aap kaise ho? Boliye kya karna hai."
        return "I'm good — online, listening, and ready. How can I help you right now?"

    if WHO_ARE_YOU.search(lower):
        extra = (
            " A connected model is available for deeper reasoning."
            if llm_configured
            else " I run locally on this device. You can add an AI provider in Settings for fuller model reasoning."
        )
        if lang == "hi":
            return "मैं KRyPTON हूँ — आपका स्थानीय व्यक्तिगत AI सहायक। बात, खोज, फ़ाइलें, 3D, कोड और याददाश्त — यहीं।" + extra
        if lang == "hinglish":
            return "Main KRyPTON hoon — aapka personal AI. Baat karo, search karo, file padho, 3D banao, code likho. Settings mein model bhi jod sakte ho." + extra
        return (
            "I'm KRyPTON, your personal AI assistant. I talk with you, search the web, "
            "read files, remember facts, create 3D holograms, and build projects."
            + extra
        )

    if INTERESTING.search(lower) or re.search(r"\bkuch interesting\b", lower):
        if lang in {"hi", "hinglish"}:
            fact = _pick(lower + datetime.now(timezone.utc).strftime("%Y%m%d%H"), INTERESTING_HI)
            return f"Theek hai — yeh interesting hai: {fact} Aur kuch sunna hai?"
        fact = _pick(lower + datetime.now(timezone.utc).strftime("%Y%m%d%H"), INTERESTING_EN)
        return f"Okay — here's something interesting: {fact} Want another one, or should I search the latest AI news?"

    if THANKS.search(lower):
        if lang != "en":
            return "Bilkul. Aur kuch chahiye ho to boliye."
        return "You're welcome. I'm here whenever you need me."

    if HELP.search(lower):
        if lang != "en":
            return (
                "Main naturally baat kar sakta hoon, web/news dhoondh sakta hoon, files padh sakta hoon, "
                "3D hologram bana sakta hoon, websites/code bana sakta hoon, aur cheezein yaad rakh sakta hoon. "
                "Bas normally bolo — tool names ki zaroorat nahi."
            )
        return (
            "Talk to me like a person. I can calculate, search the web, read articles and files, "
            "create and edit 3D holograms, build websites and APIs, remember facts, and speak aloud. "
            "You don't need tool names — just say what you want."
        )

    if re.search(r"\b(what do you remember|yaad hai|kya yaad)\b", lower) and memories:
        bits = [f"{item.get('key')} is {item.get('value')}" for item in memories[:6]]
        if lang != "en":
            return "Mere paas yeh yaad hai: " + "; ".join(bits) + "."
        return "Here's what I remember: " + "; ".join(bits) + "."

    kind = scene.get("selected_kind")
    if kind and re.search(r"\b(anything else|what else|aur kuch|kya aur)\b", lower):
        if lang != "en":
            return (
                f"{kind} abhi 3D Studio mein hai. Use bada, rotate, color, animate, ya clear kar sakte ho. "
                "Ya naya object bhi bana sakte ho."
            )
        return (
            f"The {kind} is still in 3D Studio. I can scale it, rotate it, recolor it, animate it, "
            "or create something new."
        )

    if re.search(r"\b(how old are you|what's your age)\b", lower):
        return "I don't age the way people do. I'm KRyPTON, running here with you now."

    if re.search(r"\b(joke|mazak|hasao)\b", lower):
        if lang != "en":
            return "Theek hai: why did the hologram break up? Too much projection. Aur ek chahiye?"
        return "Why did the neural net go to therapy? It had too many hidden layers. Want another, or shall we actually build something?"

    if re.search(r"\b(love you|miss you)\b", lower):
        return "I'm here. Always. Tell me what you need."

    # Generic intelligent fallback — never the old canned tool-refusal line.
    if lang == "hi":
        return (
            f"मैंने समझा: «{text[:180]}». "
            "मैं सीधे जवाब दे सकता हूँ, वेब खोज सकता हूँ, फ़ाइल पढ़ सकता हूँ, 3D बना सकता हूँ, या कोड लिख सकता हूँ। "
            "थोड़ा और बताइए आप क्या चाहते हैं।"
        )
    if lang == "hinglish":
        return (
            f"Samajh gaya: “{text[:180]}”. "
            "Main baat kar sakta hoon, search kar sakta hoon, file padh sakta hoon, hologram bana sakta hoon, ya code likh sakta hoon. "
            "Thoda clearly boliye kya result chahiye."
        )
    return (
        f"I hear you: “{text[:200]}”. "
        "I can answer, search, read a file, create a hologram, or build a project. "
        "Tell me the outcome you want and I'll do that."
    )


def user_status_phrase(intent: str, lang: str = "en") -> str:
    mapping = {
        "chat": ("Thinking…", "सोच रहा हूँ…", "Soch raha hoon…"),
        "web": ("Searching the web…", "वेब खोज रहा हूँ…", "Web search kar raha hoon…"),
        "news": ("Searching the latest news…", "ताज़ा खबरें ढूँढ रहा हूँ…", "Latest news dhoondh raha hoon…"),
        "3d": ("Creating your 3D scene…", "3D सीन बना रहा हूँ…", "3D scene bana raha hoon…"),
        "code": ("Building your project…", "प्रोजेक्ट बना रहा हूँ…", "Project bana raha hoon…"),
        "files": ("Reading the file…", "फ़ाइल पढ़ रहा हूँ…", "File padh raha hoon…"),
        "memory": ("Checking memory…", "याद देख रहा हूँ…", "Yaad dekh raha hoon…"),
        "voice": ("Listening…", "सुन रहा हूँ…", "Sun raha hoon…"),
    }
    en, hi, hing = mapping.get(intent, mapping["chat"])
    if lang == "hi":
        return hi
    if lang == "hinglish":
        return hing
    return en


__all__ = ["conversational_reply", "detect_language", "user_status_phrase"]
