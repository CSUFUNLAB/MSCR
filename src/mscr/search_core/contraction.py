"""Greedy deletion with restart and a frozen search budget."""
from enum import StrEnum
from typing import NamedTuple
from .certificate import BOUNDED_CLAIM, BoundedMinimalityCertificate
from .contracts import evaluate, normalize_scope, RecoveryEvaluation
from .errors import ContractionContractError


class ContractionTermination(StrEnum):
    COMPLETE = "complete"
    SEARCH_BUDGET_EXHAUSTED = "search_budget_exhausted"


class ContractionResult(NamedTuple):
    selected_scope: tuple
    selected_scope_evaluation: RecoveryEvaluation
    candidate_evaluations: tuple
    termination_reason: ContractionTermination
    certificate: BoundedMinimalityCertificate

    @property
    def known_sufficient(self):
        return self.selected_scope_evaluation.sufficient


def contract_sufficient_anchor(anchor, evaluate_candidate, deletion_neighborhood, *,
                               budget=None, non_removable_units=()):
    current = normalize_scope(anchor.anchor_scope)
    if not anchor.evaluations:
        raise ContractionContractError("missing witness")
    witness = anchor.evaluations[-1]
    if not witness.sufficient or witness.candidate_scope != current:
        raise ContractionContractError("unverified anchor")

    order = deletion_neighborhood
    pinned = non_removable_units
    if (not isinstance(order, tuple) or not isinstance(pinned, tuple)
            or set(normalize_scope(order + pinned)) != set(current)):
        raise ContractionContractError("incomplete or overlapping domain")
    if budget is not None and (type(budget) is not int or budget < 0):
        raise ContractionContractError("invalid budget")
    trials = []

    def finish(reason):
        complete = reason is ContractionTermination.COMPLETE
        cert = BoundedMinimalityCertificate(
            complete, BOUNDED_CLAIM if complete else None, order,
            () if complete else (reason.value.upper(),))
        return ContractionResult(current, witness, tuple(trials), reason, cert)

    while True:
        for unit in order:
            if unit not in current or len(current) == 1:
                continue
            if budget is not None and len(trials) >= budget:
                return finish(ContractionTermination.SEARCH_BUDGET_EXHAUSTED)
            subset = tuple(k for k in current if k != unit)
            trial = evaluate(evaluate_candidate, subset)
            trials.append(trial)
            if trial.sufficient:
                current, witness = subset, trial
                break  # Recheck all neighbors of the new scope.
        else:
            return finish(ContractionTermination.COMPLETE)
