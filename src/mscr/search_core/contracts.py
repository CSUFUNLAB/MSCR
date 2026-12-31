"""Pure, provider-free contracts used by state-preserving MSCR v1."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Protocol
from .errors import EvaluationContractError

Scope = tuple[str, ...]

class RecoveryEvaluationStatus(str, Enum):
    PASS = "pass"; REJECTED = "rejected"; INDETERMINATE = "indeterminate"; INVALID = "invalid"

class RecoveryReasonCode(str, Enum):
    RECOVERY_CONTRACT_PASS = "recovery_contract_pass"; SCIENTIFICALLY_REJECTED = "scientifically_rejected"
    VERIFIER_INDETERMINATE = "verifier_indeterminate"; VERIFIER_TRANSPORT_FAILURE = "verifier_transport_failure"
    MALFORMED_VERIFIER_OUTPUT = "malformed_verifier_output"; FAILED_STATE_MISMATCH = "failed_state_mismatch"
    ORACLE_LEAKAGE = "oracle_leakage"; RUNTIME_INVALID = "runtime_invalid"; CHECKPOINT_INVALID = "checkpoint_invalid"
    COMMIT_INVALID = "commit_invalid"; NO_SUFFICIENT_ANCHOR = "no_sufficient_anchor"
    SEARCH_BUDGET_EXHAUSTED = "search_budget_exhausted"; CONTRACTION_INDETERMINATE = "contraction_indeterminate"
    CONTRACTION_INVALID = "contraction_invalid"; COMMIT_FIDELITY_FAILURE = "commit_fidelity_failure"

def normalize_scope(scope: object) -> Scope:
    if not isinstance(scope, tuple) or not scope: raise EvaluationContractError("scope_must_be_nonempty_tuple")
    if any(not isinstance(unit, str) or not unit for unit in scope): raise EvaluationContractError("scope_units_must_be_nonempty_strings")
    if len(set(scope)) != len(scope): raise EvaluationContractError("scope_units_must_be_unique")
    return scope

@dataclass(frozen=True)
class RecoveryEvaluation:
    status: RecoveryEvaluationStatus
    candidate_scope: Scope
    sufficient: bool | None
    reason_code: RecoveryReasonCode
    evidence: Mapping[str, Any] = field(default_factory=dict)
    execution_valid: bool = True
    method_visible_only: bool = True
    provider_calls: int = 0
    candidate_cost: int | float = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)
    def __post_init__(self) -> None:
        normalize_scope(self.candidate_scope)
        if not isinstance(self.status, RecoveryEvaluationStatus): raise EvaluationContractError("unknown_recovery_evaluation_status")
        if not isinstance(self.reason_code, RecoveryReasonCode): raise EvaluationContractError("unknown_recovery_reason_code")
        expected = {RecoveryEvaluationStatus.PASS: True, RecoveryEvaluationStatus.REJECTED: False, RecoveryEvaluationStatus.INDETERMINATE: None, RecoveryEvaluationStatus.INVALID: None}[self.status]
        if self.sufficient is not expected: raise EvaluationContractError("evaluation_status_sufficiency_inconsistent")
        if not isinstance(self.execution_valid, bool) or not isinstance(self.method_visible_only, bool): raise EvaluationContractError("evaluation_boolean_fields_invalid")
        if not self.method_visible_only: raise EvaluationContractError("evaluator_only_signal_forbidden")
        if not isinstance(self.provider_calls, int) or self.provider_calls < 0: raise EvaluationContractError("provider_calls_must_be_nonnegative_int")
        if not isinstance(self.candidate_cost, (int, float)) or self.candidate_cost < 0: raise EvaluationContractError("candidate_cost_must_be_nonnegative")
        if self.status is RecoveryEvaluationStatus.INVALID and self.execution_valid: raise EvaluationContractError("invalid_evaluation_requires_execution_valid_false")
        if self.status is not RecoveryEvaluationStatus.INVALID and not self.execution_valid: raise EvaluationContractError("noninvalid_evaluation_requires_execution_valid_true")

class RecoveryEvaluator(Protocol):
    def __call__(self, candidate_scope: Scope) -> RecoveryEvaluation: ...

def require_evaluation(value: object, expected_scope: Scope) -> RecoveryEvaluation:
    if not isinstance(value, RecoveryEvaluation): raise EvaluationContractError("recovery_evaluator_must_return_recovery_evaluation")
    if value.candidate_scope != expected_scope: raise EvaluationContractError("recovery_evaluation_scope_mismatch")
    return value

def passed(scope: Scope) -> RecoveryEvaluation: return RecoveryEvaluation(RecoveryEvaluationStatus.PASS, scope, True, RecoveryReasonCode.RECOVERY_CONTRACT_PASS)
def rejected(scope: Scope) -> RecoveryEvaluation: return RecoveryEvaluation(RecoveryEvaluationStatus.REJECTED, scope, False, RecoveryReasonCode.SCIENTIFICALLY_REJECTED)

def guarded_evaluation(evaluator: RecoveryEvaluator, scope: Scope) -> RecoveryEvaluation:
    """Exceptions are protocol/transport failures, never legal FAIL."""
    try:
        return require_evaluation(evaluator(scope), scope)
    except Exception as exc:
        invalid = isinstance(exc, EvaluationContractError)
        return RecoveryEvaluation(
            RecoveryEvaluationStatus.INVALID if invalid else RecoveryEvaluationStatus.INDETERMINATE,
            scope, None,
            RecoveryReasonCode.RUNTIME_INVALID if invalid else RecoveryReasonCode.VERIFIER_TRANSPORT_FAILURE,
            evidence={'exception_type': type(exc).__name__, 'exception_message': str(exc)},
            execution_valid=not invalid)
