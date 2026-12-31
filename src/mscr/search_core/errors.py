"""Contract errors stop search without certifying a deletion."""


class EvaluationContractError(ValueError):
    pass


class EnvelopeContractError(ValueError):
    pass


class ContractionContractError(ValueError):
    pass
