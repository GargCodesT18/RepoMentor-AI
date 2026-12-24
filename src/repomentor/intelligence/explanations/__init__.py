"""Optional evidence-constrained OpenAI-compatible interpretation."""

from .grounding import (
    SYSTEM,
    Claim,
    ExplanationResult,
    Interpretation,
    explain,
)
from .provider import ExplanationSettings, OpenRouter, Provider

__all__ = [
    "Claim",
    "ExplanationResult",
    "ExplanationSettings",
    "Interpretation",
    "OpenRouter",
    "Provider",
    "SYSTEM",
    "explain",
]
