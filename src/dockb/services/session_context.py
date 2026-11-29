"""Per-user session context with notification queue and processing state."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dockb.services.semantics.doc_cache import DocCache
    from dockb.services.semantics.job_queue import JobQueue


@dataclass
class Notification:
    """An async notification generated during semantic processing.

    Notifications are stored in the SessionContext queue and delivered to the
    client either piggy-backed on the next API response or via explicit poll.
    """

    type: str
    payload: dict[str, Any] = field(default_factory=dict)


class SessionContext:
    """Holds per-user state for the duration of a logged-in session.

    Bundles the JobQueue, DocCache, and a pending notification queue for
    delivering async results (e.g. sentence splits from ReconstructJob) to
    the client.

    ``created_at`` is when the session began, and is what ``users.credentials_changed_at``
    is compared against to invalidate a session the CLI cannot reach. It is stamped by
    ``SessionManager``, which owns the clock.

    One context serves every device the user is signed in on. Each sign-in adds a random
    session id, which the cookie carries; a cookie whose id is not held here is refused,
    so a cookie kept from before a sign-out stays dead when the user signs in again.
    """

    def __init__(
        self,
        job_queue: JobQueue | None = None,
        doc_cache: DocCache | None = None,
        *,
        created_at: datetime | None = None,
    ) -> None:
        self.job_queue = job_queue
        self.doc_cache = doc_cache
        self._created_at = created_at or datetime.now(timezone.utc)
        self._notifications: list[Notification] = []
        self._session_ids: list[str] = []

    @property
    def created_at(self) -> datetime:
        """When this session began, timezone-aware UTC."""
        return self._created_at

    @property
    def newest_session_id(self) -> str | None:
        """The session id the latest sign-in added, or None before any."""
        return self._session_ids[-1] if self._session_ids else None

    def add_session_id(self, session_id: str) -> None:
        """Accept cookies carrying *session_id*, the id of one sign-in."""
        self._session_ids.append(session_id)

    def has_session_id(self, session_id: str) -> bool:
        """Whether a cookie carrying *session_id* belongs to this context."""
        return session_id in self._session_ids

    def discard_session_id(self, session_id: str) -> bool:
        """Stop accepting *session_id*, and return whether any sign-in is still live."""
        if session_id in self._session_ids:
            self._session_ids.remove(session_id)
        return bool(self._session_ids)

    def add_notification(self, notification: Notification) -> None:
        """Enqueue a notification for delivery to the client."""
        self._notifications.append(notification)

    def pending_notifications(self) -> Sequence[Notification]:
        """Return all pending notifications and clear the queue."""
        pending = list(self._notifications)
        self._notifications.clear()
        return pending
