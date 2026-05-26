import numpy as np


class MinutesAdjuster:
    """
    Normalizes stat projections to per-36 minutes, then scales by expected minutes.
    Replaces the raw weighted average in PropModel._project() when enabled.
    """

    def __init__(self, config: dict):
        self.config = config

    def adjust(
        self,
        stat: str,
        logs: list[dict],
        injury_status: str = "Active",
    ) -> dict:
        """
        Returns adjusted projection and metadata.
        logs must already be the N most-recent game logs (pre-filtered by PropModel).
        """
        cfg = self.config
        dnp_min = cfg["dnp_threshold_min"]

        # Exclude DNPs and garbage-time appearances
        valid = [l for l in logs if (l.get("min") or 0) >= dnp_min]

        if len(valid) < 2:
            return self._passthrough(stat, logs)

        mins = [float(l["min"]) for l in valid]
        stat_vals = [float(l.get(stat, 0)) for l in valid]

        # Per-36 for each game
        per_36_vals = [(sv / m) * 36 for sv, m in zip(stat_vals, mins)]

        # Source-aware weighted average (actuals > nba_api > historical, penalizes OT/outliers)
        weights = self._source_aware_weights(valid[:len(per_36_vals)])
        base_per_36 = float(np.average(per_36_vals, weights=weights))

        # Expected minutes = average of recent valid games × injury modifier
        avg_min = float(np.mean(mins))
        injury_mod = cfg["injury_modifiers"].get(injury_status, 1.0)
        expected_min = avg_min * injury_mod

        # Role classification
        role = self._classify_role(avg_min)
        conf_mod = cfg["confidence_modifiers"][role]

        # High-variance penalty
        if len(mins) >= 3 and float(np.std(mins)) > cfg["high_variance_std_threshold"]:
            conf_mod *= cfg["high_variance_confidence_penalty"]

        adjusted = round(max(0.0, (base_per_36 / 36) * expected_min), 2)

        return {
            "adjusted": adjusted,
            "base_per_36": round(base_per_36, 2),
            "expected_min": round(expected_min, 1),
            "avg_min_l10": round(avg_min, 1),
            "role": role,
            "confidence_modifier": round(conf_mod, 3),
            "applied": True,
        }

    def _classify_role(self, avg_min: float) -> str:
        t = self.config["role_thresholds"]
        if avg_min >= t["starter"]:
            return "starter"
        if avg_min >= t["rotation"]:
            return "rotation"
        return "bench"

    def _passthrough(self, stat: str, logs: list[dict]) -> dict:
        """Not enough data — return neutral result."""
        return {
            "adjusted": 0.0,
            "base_per_36": 0.0,
            "expected_min": 0.0,
            "avg_min_l10": 0.0,
            "role": "unknown",
            "confidence_modifier": 1.0,
            "applied": False,
        }

    @staticmethod
    def _exp_weights(n: int, decay: float = 0.85) -> np.ndarray:
        w = np.array([decay ** (n - 1 - i) for i in range(n)])
        return w / w.sum()

    @staticmethod
    def _source_aware_weights(logs: list[dict], decay: float = 0.85) -> np.ndarray:
        """
        Source-aware weighted average identical to PropModel._source_aware_weights.
        Prioritizes actuals_collector (3.0) > nba_api first 10 (2.0) > historical (1.0),
        scaled by positional decay and log_weight (OT=0.7, outlier=0.5).
        """
        n = len(logs)
        if n == 0:
            return np.array([], dtype=float)
        weights = []
        for i, log in enumerate(logs):
            source = log.get("source", "nba_api")
            if source == "actuals_collector":
                base = 3.0
            elif i < 10:
                base = 2.0
            else:
                base = 1.0
            positional = decay ** (n - 1 - i)
            lw = float(log.get("log_weight", 1.0))
            weights.append(base * positional * lw)
        w = np.array(weights, dtype=float)
        total = w.sum()
        return w / total if total > 0 else np.ones(n, dtype=float) / n
