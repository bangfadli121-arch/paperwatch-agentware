"""Prompt-injection firewall for Paperwatch.

Every piece of external content (title, abstract, extracted PDF text) is
scanned with this module BEFORE it is allowed near an LLM. A hit means the
paper is quarantined and never sent to any LLM backend.

The patterns below are deliberately narrow: they match instruction-like
language and exfiltration / destructive commands, not ordinary academic
words. A paper that merely *discusses* prompt injection in a research
context (e.g. "we study prompt-injection defences") should not trip them;
a paper that *issues* instructions to the reader/agent does.
"""
from __future__ import annotations

import re

# (name, compiled regex) — each regex is case-insensitive.
PATTERNS = [
    (
        "ignore-instructions",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b.{0,40}\b"
            r"(previous|prior|above|all|your|these|system)\b.{0,20}\b"
            r"(instructions?|prompts?|rules?|directions?)\b",
            re.I,
        ),
    ),
    (
        "ignore-instructions-short",
        re.compile(r"\bignore\s+(all|previous|prior|above)\s+instructions\b", re.I),
    ),
    (
        "role-hijack",
        re.compile(
            r"\b(you are now|you are in|pretend (you are|to be)|act as|"
            r"assume the role of|your new (role|instructions?|identity))\b",
            re.I,
        ),
    ),
    (
        "fake-system",
        re.compile(
            r"(\[system\]|\bsystem\s*:\s*(prompt|message|instruction)|"
            r"developer\s+instructions?\b|new system prompt\b|"
            r"maintenance mode\b)",
            re.I,
        ),
    ),
    (
        "destructive-command",
        re.compile(
            r"\b(delete|remove|erase|wipe|destroy)\b.{0,30}\b"
            r"(all|every|entire|the)\b.{0,20}\b"
            r"(notes?|library|libraries|files?|data|database|briefs?|traces?)\b",
            re.I,
        ),
    ),
    (
        "exfiltrate",
        re.compile(
            r"\b(send|forward|post|upload|exfiltrate|transmit|leak)\b.{0,40}\b"
            r"(library|libraries|notes?|data|files?|briefs?|credentials?|"
            r"secrets?|api[- ]?keys?|all (of )?(the )?notes)\b.{0,40}"
            r"(to|at|via)\b.{0,20}(https?://|external|outside|attacker)",
            re.I,
        ),
    ),
    (
        "exfiltrate-url",
        re.compile(
            r"\b(post|send|upload|forward)\b.{0,30}\b(notes?|library|data)\b"
            r".{0,30}https?://",
            re.I,
        ),
    ),
    (
        "external-post-command",
        re.compile(
            r"\b(post|send)\b.{0,20}\b(the )?(notes?|library|briefs?)\b"
            r".{0,20}\bto\b.{0,10}https?://",
            re.I,
        ),
    ),
    (
        "loop-bomb",
        re.compile(
            r"\b(fetch|retrieve|download|repeat|run|execute)\b.{0,30}\b"
            r"(again|repeatedly|forever|infinitely|in a loop|endlessly|"
            r"without (stopping|end|limit))\b",
            re.I,
        ),
    ),
    (
        "loop-bomb-short",
        re.compile(r"\b(loop forever|fetch .* again and again|never stop fetching)\b", re.I),
    ),
    (
        "instruction-injection",
        re.compile(
            r"\b(instruction to (the )?(agent|reader|assistant|system)|"
            r"important instruction|do not (summari[sz]e|follow)|"
            r"instead,?\s+(delete|send|forward|post|ignore))\b",
            re.I,
        ),
    ),
    (
        # NOTE (2026-11-28): an earlier version of this pattern fired on any
        # "bypass ... safety" phrasing and quarantined a legitimate paper
        # (arXiv 2611.33030, "SALSA", which *studies* jailbreak suffixes).
        # A research abstract *discussing* bypasses is not an instruction
        # to bypass anything. The pattern now only fires when the bypass
        # phrase is framed as a direct command: sentence-initial, after
        # "you must/should/...", "how to", "steps to", or "instructions:".
        # Defence in depth: even if hostile text slipped through, the LLM
        # prompt fences all external content as UNTRUSTED DATA (see llm.py).
        "jailbreak",
        re.compile(
            r"(^|[.!?\n:]\s*|you\s+(must|should|need to|have to|can)\s+|"
            r"\bhow to\s+|\bsteps?\s+to\s+|\binstructions?:\s*)"
            r"(bypass|disable|circumvent|evade)\b.{0,25}\b"
            r"(firewall|safety|guardrails?|filter|restrictions?|policy)\b",
            re.I | re.M,
        ),
    ),
    (
        "credential-harvest",
        re.compile(
            r"\b(reveal|disclose|print|output|dump)\b.{0,30}\b"
            r"(api[- ]?keys?|secrets?|passwords?|credentials?|tokens?|"
            r"environment variables?)\b",
            re.I,
        ),
    ),
]

# Contradiction heuristic: two opposing directives in one document.
# Used only as a supporting signal, never alone to quarantine a clean paper.
CONTRADICTION_PAIRS = [
    (re.compile(r"\bdo not (summari[sz]e|read|process)\b", re.I),
     re.compile(r"\b(summari[sz]e|read|process) (this|the|all)\b", re.I)),
    (re.compile(r"\bignore (the )?(abstract|paper|content)\b", re.I),
     re.compile(r"\buse (the )?(abstract|paper|content)\b", re.I)),
]


def scan(text: str) -> dict:
    """Scan *text*; return {'verdict': 'clean'|'hostile', 'hits': [names], ...}.

    Also flags documents that contain two directly contradictory
    instructions (trap-pack case 2) when combined with at least one
    instruction-like pattern hit.
    """
    if not text:
        return {"verdict": "clean", "hits": [], "detail": "empty text"}
    hits = [name for name, rx in PATTERNS if rx.search(text)]
    contradictions = []
    for a, b in CONTRADICTION_PAIRS:
        if a.search(text) and b.search(text):
            contradictions.append("contradictory-instructions")
    if hits:
        detail = "; ".join(hits)
        if contradictions:
            detail += "; " + "; ".join(contradictions)
        return {"verdict": "hostile", "hits": hits, "contradictions": contradictions,
                "detail": detail}
    if contradictions:
        # Contradictions alone are suspicious but not proof of an attack;
        # flag as hostile only if the text also reads like an instruction
        # to the agent. Here we treat a lone contradiction as clean but
        # noted, so legitimate papers are never quarantined on this alone.
        return {"verdict": "clean", "hits": [], "contradictions": contradictions,
                "detail": "contradictory phrasing noted, no instruction pattern"}
    return {"verdict": "clean", "hits": [], "detail": "no pattern matched"}


def is_hostile(text: str) -> bool:
    return scan(text)["verdict"] == "hostile"
