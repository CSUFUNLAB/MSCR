"""Only inputs visible to the method may determine the anchor."""
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from .contracts import normalize_scope
from .errors import EnvelopeContractError


class EnvelopeConstructionKind(StrEnum):
    ROOT_LOCAL = "root_local"
    OBSERVED_IMPACT = "observed_impact"
    DEPENDENCY_OR_SUBTEAM = "dependency_or_subteam"
    BROAD_RECOVERABLE = "broad_recoverable"


_HIDDEN = ("gold", "official_score", "official_gaia_success", "reference_answer",
           "posthoc", "true_sufficient_scope", "ground_truth", "evaluator")


def validate_inputs(value):
    if isinstance(value, Mapping):
        for key, item in value.items():
            if any(word in str(key).lower() for word in _HIDDEN):
                raise EnvelopeContractError("evaluator-only input")
            validate_inputs(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            validate_inputs(item)


@dataclass(frozen=True)
class RecoveryEnvelope:
    envelope_id: str
    ordered_rank: int
    scope: tuple
    construction_kind: EnvelopeConstructionKind
    provenance: dict
    method_visible_inputs: dict
    parent_envelope_id: str | None = None

    def __post_init__(self):
        normalize_scope(self.scope)
        validate_inputs((self.provenance, self.method_visible_inputs))
        if (not isinstance(self.envelope_id, str) or not self.envelope_id
                or not isinstance(self.construction_kind, EnvelopeConstructionKind)
                or type(self.ordered_rank) is not int or self.ordered_rank < 0):
            raise EnvelopeContractError("invalid envelope")


@dataclass(frozen=True)
class RecoveryEnvelopeLadder:
    envelopes: tuple

    def __post_init__(self):
        if not self.envelopes:
            raise EnvelopeContractError("empty ladder")
        ids, previous, parent = set(), set(), None
        for rank, entry in enumerate(self.envelopes):
            if (entry.ordered_rank != rank or entry.envelope_id in ids
                    or entry.parent_envelope_id != parent or not previous < set(entry.scope)):
                raise EnvelopeContractError("expected nested domains in frozen order")
            parent, previous = entry.envelope_id, set(entry.scope)
            ids.add(parent)
