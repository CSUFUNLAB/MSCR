"""Use the first scope that passes execution."""
from typing import NamedTuple
from .contracts import evaluate


class SufficientAnchorResult(NamedTuple):
    anchor_scope: tuple | None
    evaluations: tuple


def acquire_sufficient_anchor(ladder, evaluate_candidate):
    trials = []
    for entry in ladder.envelopes:
        trial = evaluate(evaluate_candidate, entry.scope)
        trials.append(trial)
        if trial.sufficient:
            return SufficientAnchorResult(entry.scope, tuple(trials))
    return SufficientAnchorResult(None, tuple(trials))
