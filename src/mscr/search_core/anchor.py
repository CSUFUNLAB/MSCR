"""Execution-validated sufficient-anchor acquisition."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping
from .contracts import RecoveryEvaluation, RecoveryEvaluationStatus, RecoveryEvaluator, Scope, guarded_evaluation
from .envelope import RecoveryEnvelopeLadder
class SufficientAnchorStatus(str, Enum):
    ANCHOR_FOUND="anchor_found"; NO_SUFFICIENT_ANCHOR="no_sufficient_anchor"; ANCHOR_INDETERMINATE="anchor_indeterminate"; ANCHOR_INVALID="anchor_invalid"
@dataclass(frozen=True)
class SufficientAnchorResult:
    status:SufficientAnchorStatus; anchor_scope:Scope|None; anchor_envelope_id:str|None; evaluations:tuple[RecoveryEvaluation,...]; widening_steps:int; termination_reason:str; certificate_eligible:bool; metadata:Mapping[str,Any]=field(default_factory=dict)
    def __post_init__(self)->None:
        found=self.status is SufficientAnchorStatus.ANCHOR_FOUND
        if found != (self.anchor_scope is not None and self.anchor_envelope_id is not None and self.certificate_eligible): raise ValueError("anchor_result_fields_inconsistent")
        if found and (not self.evaluations or self.evaluations[-1].status is not RecoveryEvaluationStatus.PASS): raise ValueError("anchor_found_requires_final_pass")
        if not found and self.certificate_eligible: raise ValueError("no_anchor_cannot_be_certificate_eligible")
def acquire_sufficient_anchor(ladder:RecoveryEnvelopeLadder,evaluate_candidate:RecoveryEvaluator,*,metadata:Mapping[str,Any]|None=None)->SufficientAnchorResult:
    evaluations=[]
    for index,envelope in enumerate(ladder.envelopes):
        evaluation=guarded_evaluation(evaluate_candidate,envelope.scope); evaluations.append(evaluation)
        if evaluation.status is RecoveryEvaluationStatus.PASS: return SufficientAnchorResult(SufficientAnchorStatus.ANCHOR_FOUND,envelope.scope,envelope.envelope_id,tuple(evaluations),index,"FIRST_SUFFICIENT_ENVELOPE",True,metadata or {})
        if evaluation.status is RecoveryEvaluationStatus.REJECTED: continue
        status=SufficientAnchorStatus.ANCHOR_INDETERMINATE if evaluation.status is RecoveryEvaluationStatus.INDETERMINATE else SufficientAnchorStatus.ANCHOR_INVALID
        return SufficientAnchorResult(status,None,None,tuple(evaluations),index,"FAIL_CLOSED_"+evaluation.status.value.upper(),False,metadata or {})
    return SufficientAnchorResult(SufficientAnchorStatus.NO_SUFFICIENT_ANCHOR,None,None,tuple(evaluations),max(0,len(evaluations)-1),"ALL_VALID_ENVELOPES_REJECTED",False,metadata or {})
