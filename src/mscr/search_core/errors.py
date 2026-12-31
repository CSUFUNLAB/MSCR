"""Typed errors for the offline state-preserving MSCR contract."""

class StatePreservingMSCError(ValueError):
    """Base class for contract violations; never denotes scientific rejection."""

class EvaluationContractError(StatePreservingMSCError): pass
class EnvelopeContractError(StatePreservingMSCError): pass
class AnchorContractError(StatePreservingMSCError): pass
class ContractionContractError(StatePreservingMSCError): pass
class CommitContractError(StatePreservingMSCError): pass
