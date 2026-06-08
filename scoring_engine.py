import math


class ScoringEngine:
    LOGISTIC_K = 0.02

    @staticmethod
    def compute(evaluation_results: dict) -> int:
        raw_score = evaluation_results["total"]
        normalized = int(100 * (1 - math.exp(-ScoringEngine.LOGISTIC_K * raw_score)))
        return min(100, max(0, normalized))


compute_score = ScoringEngine.compute
