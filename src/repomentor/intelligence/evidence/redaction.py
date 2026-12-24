"""Mask common credential literals while retaining source line addresses."""

import os
import re

_KEY = r"(?:[a-z0-9]+[_-])*(?:api[_-]?key|token|password|passwd|secret|private[_-]?key)"
ASSIGNMENT = re.compile(
    rf"""(?im)((?<![\w-])["']?{_KEY}["']?[ \t]*[:=][ \t]*)"""
    r"""(?:(["'])(?:\\[^\r\n]|(?!\2)[^\\\r\n])*\2|([\w./+=:@%-]{4,}))"""
)
BEARER = re.compile(r"(?i)\b(Bearer|Basic)[ \t]+[\w./+=~-]{6,}")
URL_AUTH = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^\s/@:]+:[^\s/@]+@")
TOKEN = re.compile(
    r"\b(?:sk-or-v1-[A-Za-z0-9_-]{12,}|sk-(?:proj-)?[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})"
)


def redact(text: str) -> str:
    for name in ("OPENROUTER_API_KEY", "OPENAI_API_KEY"):
        key = os.getenv(name, "").strip()
        if key and len(key) >= 8 and "\n" not in key and "\r" not in key:
            text = text.replace(key, "[redacted]")
    text = URL_AUTH.sub(r"\1[redacted]@", text)
    text = BEARER.sub(r"\1 [redacted]", text)
    text = ASSIGNMENT.sub(r"\1\2[redacted]\2", text)
    return TOKEN.sub("[redacted]", text)
