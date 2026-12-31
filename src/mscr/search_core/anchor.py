"""Use the first scope that passes execution."""
from typing import NamedTuple
from .contracts import evaluate

class Anchor(NamedTuple):
  anchor_scope: tuple | None
  evaluations: tuple

def acquire_sufficient_anchor(ladder, evaluate_candidate):
  trials = []
  for entry in ladder.envelopes:
    trial = evaluate(evaluate_candidate, entry.scope)
    trials.append(trial)
    if trial.sufficient:
      return Anchor(entry.scope, tuple(trials))
  return Anchor(None, tuple(trials))
