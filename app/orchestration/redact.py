"""Strip things that look like secrets before they are stored, logged or sent to a model.

Pattern matching catches common shapes only. It is a safety net, not a data-loss control.
"""

from __future__ import annotations

import re
from typing import Any

from app.orchestration.catalog import EMAIL_ADDRESS

_SECRETS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
                re.DOTALL), "[redacted private key]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[redacted key]"),
    (re.compile(r"\b(?:sk|ghp|gho|ghs|github_pat|xox[abpr])[-_][A-Za-z0-9_-]{16,}"),
     "[redacted key]"),
    (re.compile(r"\b([a-z][a-z0-9+.-]*://)[^\s/@:]+:[^\s/@]+@"), r"\1[redacted]@"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{16,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_ -]?key)\b(\s*(?:[:=]|is)\s*)\S+"),
     r"\1\2[redacted]"),
    # Card-shaped numbers only. A run of digits inside a longer ID must be left alone.
    (re.compile(r"(?<![\w-])(?:(?:\d{4}[ -]?){3}\d{1,4}|\d{4}[ -]?\d{6}[ -]?\d{5})(?![\w-])"),
     "[redacted number]"),
)


def redact_secrets(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


def redact(value: Any) -> Any:
    """For audit records and results: secrets and email addresses, however deeply nested."""
    if isinstance(value, str):
        return EMAIL_ADDRESS.sub("[redacted email]", redact_secrets(value))
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    return value
