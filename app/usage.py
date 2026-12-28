"""Token counts for the model calls made while one chat turn is handled."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    embedding_tokens: int = 0


# A context variable, so turns handled at the same time never add to each other's counts.
_current: ContextVar[TokenUsage | None] = ContextVar("token_usage", default=None)


@contextmanager
def track_usage() -> Iterator[TokenUsage]:
    usage = TokenUsage()
    reset = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(reset)


def add_usage(*, input_tokens: int = 0, output_tokens: int = 0, embedding_tokens: int = 0) -> None:
    usage = _current.get()
    if usage is not None:
        usage.input_tokens += input_tokens
        usage.output_tokens += output_tokens
        usage.embedding_tokens += embedding_tokens


def model_cost_usd(
    usage: TokenUsage,
    *,
    input_price: float,
    output_price: float,
    embedding_price: float,
) -> float:
    """Estimated model charges. Prices are US dollars per million tokens."""
    return (
        usage.input_tokens * input_price
        + usage.output_tokens * output_price
        + usage.embedding_tokens * embedding_price
    ) / 1_000_000
