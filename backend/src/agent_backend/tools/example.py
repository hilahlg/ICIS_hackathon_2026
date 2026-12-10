"""Placeholder tools - replace them with your own (call an API, query data, run code, ...)."""

import logging
import random
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


def get_current_time() -> str:
    """Return the current UTC date and time in ISO 8601 format."""
    now = datetime.now(UTC).isoformat()
    logger.info("get_current_time -> %s", now)
    return now


def roll_dice(sides: int = 6, count: int = 1) -> list[int]:
    """Roll `count` dice with `sides` sides each and return the results.

    Args:
        sides: Number of sides per die (2-100).
        count: How many dice to roll (1-20).
    """
    sides = max(2, min(sides, 100))
    count = max(1, min(count, 20))
    return [random.randint(1, sides) for _ in range(count)]
