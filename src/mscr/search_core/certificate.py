"""A certificate only covers the frozen deletion neighborhood."""
from dataclasses import dataclass

BOUNDED_CLAIM = "BOUNDED_DELETION_1_MINIMAL_WITHIN_FROZEN_DOMAIN"


@dataclass(frozen=True)
class BoundedMinimalityCertificate:
    issued: bool
    claim: str | None
    frozen_neighborhood: tuple
    blockers: tuple

    def __post_init__(self):
        if self.issued != (self.claim == BOUNDED_CLAIM and not self.blockers):
            raise ValueError("inconsistent certificate")
