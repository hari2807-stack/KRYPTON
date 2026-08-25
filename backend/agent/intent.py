"""Deterministic KRYPTON intent router.

Routes a user request to one named intent so local/fast work never waits on Gemini.
"""

from __future__ import annotations

import re
from typing import Any

from .projects import detect_project_kind
from .scene import plan_scene_steps

CHAT = "CHAT"
CALCULATOR = "CALCULATOR"
PYTHON = "PYTHON"
CODING = "CODING"
WEB = "WEB"
NEWS = "NEWS"
VISION = "VISION"
SCENE_3D = "3D"
VOICE = "VOICE"
MEMORY = "MEMORY"
NAVIGATION = "NAVIGATION"

LOCAL_FAST = {CALCULATOR, PYTHON, CODING, WEB, NEWS, SCENE_3D, NAVIGATION}

_CALC_RE = re.compile(
    r"\b(calculate|what(?:'s| is) \d|current time|what time)\b|"
    r"^\s*[\d\.\s\+\-\*\/\%\^\(\)×÷]+\s*$",
    re.I,
)
_NEWS_RE = re.compile(
    r"\b(latest news|top stories|headlines|official news|today'?s news|what(?:'s| is) the news)\b",
    re.I,
)
_VISION_RE = re.compile(
    r"\b(this image|this photo|this picture|analyze (?:this |the )?(?:image|photo|picture)|what(?:'s| is) in this)\b",
    re.I,
)
_MEMORY_RE = re.compile(r"\b(remember|recall|forget|list memory|what do you know about me)\b", re.I)
_NAV_RE = re.compile(
    r"\b(open (?:chat|3d|coding|files|settings|memory|web)|go to (?:chat|3d studio|coding studio))\b",
    re.I,
)
_PYTHON_RUN_RE = re.compile(r"\b(python calculator|run the python|run calculator)\b", re.I)


def route_intent(message: str, *, has_attachment: bool = False) -> str:
    text = (message or "").strip()
    if not text and has_attachment:
        return VISION
    if has_attachment or _VISION_RE.search(text):
        return VISION
    kind = detect_project_kind(text)
    if kind == "python_calculator" or _PYTHON_RUN_RE.search(text):
        return PYTHON
    if kind in {"webapp", "landing", "portfolio", "dashboard", "typescript"}:
        return WEB
    if kind:
        return CODING
    if plan_scene_steps(text):
        return SCENE_3D
    if _NEWS_RE.search(text):
        return NEWS
    if _CALC_RE.search(text):
        return CALCULATOR
    if _MEMORY_RE.search(text):
        return MEMORY
    if _NAV_RE.search(text):
        return NAVIGATION
    return CHAT


def is_local_fast_intent(message: str, *, has_attachment: bool = False) -> bool:
    return route_intent(message, has_attachment=has_attachment) in LOCAL_FAST


def intent_payload(message: str, **kwargs: Any) -> dict[str, Any]:
    intent = route_intent(message, **kwargs)
    return {"intent": intent, "local_fast": intent in LOCAL_FAST}
