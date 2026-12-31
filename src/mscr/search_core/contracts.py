"""A trial must return a decision for exactly the requested scope."""
from dataclasses import dataclass, field
from .errors import EvaluationContractError


def normalize_scope(scope):
    if (not isinstance(scope, tuple) or not scope
            or not all(isinstance(x, str) and x for x in scope)
            or len(set(scope)) != len(scope)):
        raise EvaluationContractError("invalid scope")
    return scope


@dataclass(frozen=True)
class RecoveryEvaluation:
    candidate_scope: tuple
    sufficient: bool
    provider_calls: int = 0
    candidate_cost: float = 0
    evidence: dict = field(default_factory=dict)

    def __post_init__(self):
        normalize_scope(self.candidate_scope)
        if (type(self.sufficient) is not bool or type(self.provider_calls) is not int
                or self.provider_calls < 0 or not self.candidate_cost >= 0):
            raise EvaluationContractError("invalid trial")


def passed(scope):
    return RecoveryEvaluation(scope, True)


def rejected(scope):
    return RecoveryEvaluation(scope, False)


def evaluate(probe, scope):
    # A failed call cannot count as a rejected neighbor.
    result = probe(scope)
    if not isinstance(result, RecoveryEvaluation) or result.candidate_scope != scope:
        raise EvaluationContractError("missing or mismatched evidence")
    return result
