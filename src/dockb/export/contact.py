"""Who the writer is and how a publisher reaches them."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ContactDetails:
    """The writer's own details, left out of ``repr`` so that they cannot reach a log. *address* may have several lines."""

    legal_name: str = field(default="", repr=False)
    address: str = field(default="", repr=False)
    email: str = field(default="", repr=False)
    phone: str = field(default="", repr=False)
