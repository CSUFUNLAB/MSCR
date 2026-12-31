"""Bounded—not global—minimality certificates."""
from __future__ import annotations
from dataclasses import dataclass
BOUNDED_CLAIM="BOUNDED_DELETION_1_MINIMAL_WITHIN_FROZEN_DOMAIN"
@dataclass(frozen=True)
class BoundedMinimalityCertificate:
    issued:bool; claim:str|None; frozen_neighborhood:tuple[str,...]; blockers:tuple[str,...]
    def __post_init__(self)->None:
        if self.issued != (self.claim == BOUNDED_CLAIM and not self.blockers): raise ValueError("bounded_certificate_fields_inconsistent")
