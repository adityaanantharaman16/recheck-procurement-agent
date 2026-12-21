"""Errors with a specific recovery path in the recommendation workflow."""

from core.store import LedgerError


class InvalidAdvice(LedgerError):
    """A completed model response failed validation. Use a fixed, safe message.

    Missing credentials, transport errors and other service failures must propagate
    separately so an evaluation can stop before another model request.
    """
