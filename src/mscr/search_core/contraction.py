"""Original greedy/restart mechanics; qualified neighborhood, fail-closed exits."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping
from .anchor import SufficientAnchorResult, SufficientAnchorStatus
from .certificate import BOUNDED_CLAIM, BoundedMinimalityCertificate
from .contracts import RecoveryEvaluation, RecoveryEvaluationStatus, RecoveryEvaluator, Scope, normalize_scope, guarded_evaluation
from .errors import ContractionContractError

class ContractionTermination(str, Enum):
    COMPLETE = 'complete'
    SEARCH_BUDGET_EXHAUSTED = 'search_budget_exhausted'
    INVALID_CANDIDATE = 'invalid_candidate'
    INDETERMINATE = 'indeterminate'

@dataclass(frozen=True)
class ContractionResult:
    selected_scope: Scope
    selected_scope_evaluation: RecoveryEvaluation
    candidate_evaluations: tuple[RecoveryEvaluation, ...]
    search_complete: bool
    known_sufficient: bool
    termination_reason: ContractionTermination
    certificate: BoundedMinimalityCertificate
    warnings: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

def validate_neighborhood(scope: Scope, neighborhood: tuple[str, ...], pinned: tuple[str, ...]) -> None:
    for items in (neighborhood, pinned):
        if (not isinstance(items, tuple) or any(not isinstance(u, str) or not u for u in items)
                or len(set(items)) != len(items)):
            raise ContractionContractError('invalid_frozen_deletion_neighborhood')
    if not set(pinned) <= set(scope) or set(neighborhood) != set(scope) - set(pinned):
        raise ContractionContractError('incomplete_or_illegal_frozen_deletion_neighborhood')

def contract_sufficient_anchor(anchor: SufficientAnchorResult, evaluate_candidate: RecoveryEvaluator,
                              deletion_neighborhood: tuple[str, ...], *, budget: int | None = None,
                              non_removable_units: tuple[str, ...] = (),
                              metadata: Mapping[str, Any] | None = None) -> ContractionResult:
    if anchor.status is not SufficientAnchorStatus.ANCHOR_FOUND or anchor.anchor_scope is None or not anchor.evaluations:
        raise ContractionContractError('contraction_requires_recorded_sufficient_anchor')
    current = normalize_scope(anchor.anchor_scope)
    witness = anchor.evaluations[-1]
    if witness.status is not RecoveryEvaluationStatus.PASS or witness.candidate_scope != current:
        raise ContractionContractError('contraction_requires_matching_pass_evidence')
    validate_neighborhood(current, deletion_neighborhood, non_removable_units)
    if budget is not None and (not isinstance(budget, int) or isinstance(budget, bool) or budget < 0):
        raise ContractionContractError('budget_must_be_nonnegative_int_or_none')
    evaluations = []
    accepted_deletions = []
    def result(reason, final_rejections=()):
        complete = reason is ContractionTermination.COMPLETE
        blockers = () if complete else (reason.value.upper(),)
        cert = BoundedMinimalityCertificate(complete, BOUNDED_CLAIM if complete else None, deletion_neighborhood, blockers)
        details = dict(metadata or {}, non_removable_units=non_removable_units,
                       legal_domain='nonempty_subsets_of_recorded_anchor_retaining_pinned_units',
                       accepted_deletions=tuple(accepted_deletions),
                       final_rejected_neighbors=tuple(final_rejections),
                       deletion_evaluation_count=len(evaluations),
                       invalid_count=sum(e.status is RecoveryEvaluationStatus.INVALID for e in evaluations),
                       indeterminate_count=sum(e.status is RecoveryEvaluationStatus.INDETERMINATE for e in evaluations))
        return ContractionResult(current, witness, tuple(evaluations), complete, True, reason, cert,
                                 () if complete else ('no_certificate_' + reason.value,), details)
    while True:
        removed = False
        final_rejections = []
        for unit in deletion_neighborhood:
            if unit not in current or len(current) == 1:
                continue
            if budget is not None and len(evaluations) >= budget:
                return result(ContractionTermination.SEARCH_BUDGET_EXHAUSTED)
            candidate = tuple(item for item in current if item != unit)
            evaluation = guarded_evaluation(evaluate_candidate, candidate)
            evaluations.append(evaluation)
            if evaluation.status is RecoveryEvaluationStatus.PASS:
                accepted_deletions.append(dict(removed_unit=unit, from_scope=current, to_scope=candidate,
                                              pass_evaluation_index=len(evaluations)-1))
                current, witness, removed = candidate, evaluation, True
                break
            if evaluation.status is RecoveryEvaluationStatus.REJECTED:
                final_rejections.append(dict(removed_unit=unit, scope=candidate, evaluation_index=len(evaluations)-1))
                continue
            return result(ContractionTermination.INDETERMINATE if evaluation.status is RecoveryEvaluationStatus.INDETERMINATE
                          else ContractionTermination.INVALID_CANDIDATE)
        if not removed:
            return result(ContractionTermination.COMPLETE, final_rejections)
