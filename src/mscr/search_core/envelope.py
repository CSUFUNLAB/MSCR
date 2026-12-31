"""Method-visible, ordered recovery-envelope contracts."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping
from .contracts import Scope, normalize_scope
from .errors import EnvelopeContractError

class EnvelopeConstructionKind(str, Enum):
    ROOT_LOCAL = "root_local"; OBSERVED_IMPACT = "observed_impact"; DEPENDENCY_OR_SUBTEAM = "dependency_or_subteam"; BROAD_RECOVERABLE = "broad_recoverable"
_FORBIDDEN = frozenset({"gold", "official_score", "official_gaia_success", "reference_answer", "posthoc", "true_sufficient_scope", "ground_truth", "evaluator"})
def _contains_forbidden(value: object) -> bool:
    if isinstance(value, Mapping): return any(any(term in str(key).lower() for term in _FORBIDDEN) or _contains_forbidden(item) for key,item in value.items())
    if isinstance(value, (tuple,list)): return any(_contains_forbidden(item) for item in value)
    return False
@dataclass(frozen=True)
class RecoveryEnvelope:
    envelope_id: str; ordered_rank: int; scope: Scope; construction_kind: EnvelopeConstructionKind
    provenance: Mapping[str, Any]; method_visible_inputs: Mapping[str, Any]; parent_envelope_id: str | None = None; metadata: Mapping[str, Any] = field(default_factory=dict)
    def __post_init__(self) -> None:
        if not isinstance(self.envelope_id,str) or not self.envelope_id: raise EnvelopeContractError("envelope_id_required")
        if not isinstance(self.ordered_rank,int) or self.ordered_rank < 0: raise EnvelopeContractError("envelope_rank_invalid")
        normalize_scope(self.scope)
        if not isinstance(self.construction_kind,EnvelopeConstructionKind): raise EnvelopeContractError("unknown_envelope_construction_kind")
        if _contains_forbidden(self.provenance) or _contains_forbidden(self.method_visible_inputs): raise EnvelopeContractError("evaluator_only_envelope_input_forbidden")
@dataclass(frozen=True)
class RecoveryEnvelopeLadder:
    envelopes: tuple[RecoveryEnvelope,...]
    def __post_init__(self) -> None:
        if not self.envelopes: raise EnvelopeContractError("recovery_envelope_ladder_must_be_nonempty")
        if len({x.envelope_id for x in self.envelopes}) != len(self.envelopes): raise EnvelopeContractError("duplicate_envelope_id")
        if [x.ordered_rank for x in self.envelopes] != list(range(len(self.envelopes))): raise EnvelopeContractError("envelope_ladder_must_have_consecutive_frozen_order")
        prior=None; effective=set()
        for n,item in enumerate(self.envelopes):
            current=frozenset(item.scope)
            if current in effective: raise EnvelopeContractError("duplicate_effective_envelope_scope")
            effective.add(current)
            if prior is not None and not prior < current: raise EnvelopeContractError("envelope_ladder_must_be_strictly_nested")
            if (n == 0 and item.parent_envelope_id is not None) or (n and item.parent_envelope_id != self.envelopes[n-1].envelope_id): raise EnvelopeContractError("invalid_envelope_parent")
            prior=current
