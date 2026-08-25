"""Instant spoken stall lines while the real answer is still generating."""
import hashlib
import re
import time

_RECENT = []
_RECENT_MAX = 10

_TOPIC_RULES = (
    (r"\b(rf|antenna|microwave|impedance|vswr|s-parameter)\b", "RF antenna work"),
    (r"\b(pcb|gerber|kicad|altium|layout|stack-?up|drc)\b", "PCB design"),
    (r"\b(firmware|embedded|stm32|mcu|rtos|bare[- ]metal)\b", "embedded firmware"),
    (r"\b(spice|matlab|simulation|thermal|emi|emc)\b", "board-level analysis"),
    (r"\b(api|rest|microservice|backend|database|sql)\b", "backend systems"),
    (r"\b(react|frontend|javascript|typescript|css)\b", "frontend work"),
    (r"\b(leetcode|algorithm|complexity|binary tree|array|graph)\b", "algorithms"),
    (r"\b(system design|scal(e|ing)|distributed|load balanc)\b", "system design"),
    (r"\b(python|django|flask|fastapi)\b", "Python"),
    (r"\b(java|spring|kotlin)\b", "Java"),
    (r"\b(aws|azure|gcp|kubernetes|docker)\b", "cloud infrastructure"),
    (r"\b(ml|machine learning|model|neural|llm)\b", "ML work"),
    (r"\b(test|qa|selenium|pytest)\b", "testing"),
    (r"\b(team|lead|conflict|stakeholder|deadline)\b", "that kind of situation"),
)

_URDU_HINT = re.compile(r"[\u0600-\u06FF]")

_GENERIC = [
    "Yeah, I've actually worked on this  -  let me walk you through how I'd approach it.",
    "That's a good pickup. This sits right in my field, so I'll start from the practical side.",
    "Nice question. I've handled this before, so give me a second and I'll lay out the approach.",
    "Yeah I have experience here. I'll talk through the way I'd actually do it.",
    "Good one  -  this is close to work I've shipped. I'll start with the core idea.",
    "I like this question. It's very related to my background, so I'll keep it concrete.",
    "Yeah, this is familiar territory. Let me start from the constraints and then the design.",
    "Solid question. I've been in this exact discussion on a project, so I'll walk it the same way.",
    "Sure  -  I've done this in production. I'll start with the short version, then the details.",
    "That's right in my wheelhouse. I'll talk through it the way I'd explain it on a real board.",
    "Yeah, I've got hands-on experience with this. Let me start from first principles.",
    "Good catch of a question. I'll keep it conversational and then go into the actual answer.",
    "I've seen this come up a lot in interviews and on the job. Let me walk you through my take.",
    "Yeah, this maps to work I've already done. I'll start with what I'd do first.",
    "That's a fair question. I'm comfortable here  -  I'll start from the goal, then the design.",
    "I was hoping we'd get into this. Let me talk through a clean way to approach it.",
    "Yep, this is related to my recent work. I'll start with the practical answer.",
    "Good question. I'll take a breath and walk it step by step, the way I'd do it for real.",
    "Yeah, I've been in this exact problem space. Let me start with the key trade-off.",
    "This is a strong question. I'll answer it from experience, not just theory.",
]

_TOPIC_LINES = [
    "Yeah, I've got real experience with {topic}  -  let me walk you through it.",
    "That's a good pickup, and {topic} is actually right in my field.",
    "Nice, {topic} is something I've shipped before. I'll start from the practical side.",
    "Yeah I have experience in {topic}. Give me a second and I'll lay out the approach.",
    "Good question  -  {topic} is close to my day-to-day work, so I'll keep this concrete.",
    "I've handled {topic} on a real project. I'll talk through it the same way I did there.",
    "This is familiar. {topic} is in my wheelhouse, so I'll start with the key constraint.",
    "Sure  -  {topic} is related to work I've already done. I'll start with the short version.",
]

_URDU = [
    "جی ہاں، اس پر میرا practical تجربہ ہے  -  میں approach بتا دیتا ہوں۔",
    "اچھا سوال ہے، یہ میرے field سے related ہے، میں step by step بتاؤں گا۔",
    "Yeah، اس پہ میں نے کام کیا ہوا ہے، پہلے مختصر approach بتا دیتا ہوں۔",
    "یہ سوال میرے recent work سے ملتا ہے، میں practical طور پہ explain کرتا ہوں۔",
]


def _topic(question: str) -> str:
    q = (question or "").lower()
    for pattern, label in _TOPIC_RULES:
        if re.search(pattern, q, re.I):
            return label
    words = re.findall(r"[A-Za-z][A-Za-z0-9+\-]{2,}", question or "")
    skip = {
        "how", "what", "why", "when", "where", "which", "would", "could",
        "should", "tell", "explain", "describe", "design", "the", "for",
        "and", "with", "from", "this", "that", "have", "does", "doing",
    }
    keep = [w for w in words if w.lower() not in skip][:4]
    if keep:
        return " ".join(keep[:3])
    return "this"


def _is_urdu(text: str) -> bool:
    return bool(_URDU_HINT.search(text or ""))


def spoken_bridge(question: str) -> str:
    """One unique sentence the candidate can say immediately."""
    if _is_urdu(question):
        pool = list(_URDU)
    else:
        topic = _topic(question)
        pool = [line.format(topic=topic) for line in _TOPIC_LINES] + list(_GENERIC)

    digest = hashlib.sha1(f"{question}|{len(_RECENT)}|{int(time.time() * 10)}".encode("utf-8")).hexdigest()
    start = int(digest[:8], 16)
    for i in range(len(pool)):
        line = pool[(start + i) % len(pool)]
        if line not in _RECENT:
            _RECENT.append(line)
            del _RECENT[:-_RECENT_MAX]
            return line
    line = pool[start % len(pool)]
    _RECENT.append(line)
    del _RECENT[:-_RECENT_MAX]
    return line
