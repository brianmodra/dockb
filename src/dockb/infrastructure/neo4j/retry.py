"""Repeats database work that Neo4j ended for a temporary reason."""

import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

from neo4j.exceptions import TransientError

logger = logging.getLogger(__name__)

T = TypeVar("T")

ATTEMPTS = 5

_FIRST_PAUSE_SECONDS = 0.05


def retry_transient_errors(work: Callable[[], T]) -> T:
    """Run *work*, a whole transaction, again when Neo4j ends it with a temporary error.

    Two writes that wait for each other are the usual cause: Neo4j ends one of them. It
    rolls back everything that transaction wrote, so *work* must repeat all of it.
    """
    for attempt in range(1, ATTEMPTS):
        try:
            return work()
        except TransientError as error:
            logger.info("Neo4j ended a transaction for a temporary reason (attempt %d of %d): %s", attempt, ATTEMPTS, error.code)
        # The pause is random so that two transactions that collided do not collide again.
        time.sleep(_FIRST_PAUSE_SECONDS * 2 ** (attempt - 1) * random.uniform(0.5, 1.5))
    return work()
