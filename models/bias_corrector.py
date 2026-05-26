import logging
from statistics import mean

logger = logging.getLogger(__name__)


class BiasCorrector:
    """
    Detects systematic over/under-estimation for a player/stat combo
    based on accumulated projection_errors, and applies a correction factor.

    Activates only after >= bias_min_games data points.
    Max correction is ±bias_max_correction (default 25%).
    """

    def __init__(self, db, config: dict):
        self.col = db["projection_errors"]
        self.config = config

    def get_bias(self, player_id: int, stat: str) -> dict:
        """Analyze historical projection errors for a player/stat."""
        min_games = self.config["bias_min_games"]
        max_corr = self.config["bias_max_correction"]

        errors = list(self.col.find(
            {
                "player_id": player_id,
                "stat": stat,
                "was_injury": False,     # exclude injury games — not model error
                "is_overtime": {"$ne": True},  # exclude OT games
            },
            {"error_pct": 1, "error": 1, "game_date": 1},
            sort=[("game_date", -1)],
        ).limit(10))

        if len(errors) < min_games:
            return {
                "direction": "neutral",
                "correction_factor": 1.0,
                "avg_error_pct": 0.0,
                "sample": len(errors),
                "applied": False,
            }

        avg_error_pct = mean([e["error_pct"] for e in errors])
        correction = min(abs(avg_error_pct / 100), max_corr)

        # Positive avg_error_pct → model underestimates → boost projection
        # Negative avg_error_pct → model overestimates → reduce projection
        if abs(avg_error_pct) < 5.0:
            # Less than 5% bias — not meaningful, skip
            return {
                "direction": "neutral",
                "correction_factor": 1.0,
                "avg_error_pct": round(avg_error_pct, 2),
                "sample": len(errors),
                "applied": False,
            }

        direction = "under" if avg_error_pct > 0 else "over"
        correction_factor = 1 + correction if direction == "under" else 1 - correction

        return {
            "direction": direction,
            "correction_factor": round(correction_factor, 4),
            "avg_error_pct": round(avg_error_pct, 2),
            "sample": len(errors),
            "applied": True,
        }

    def apply(self, projection: float, player_id: int, stat: str) -> tuple[float, dict]:
        """
        Apply bias correction to a projection.
        Returns (corrected_projection, bias_dict).
        """
        bias = self.get_bias(player_id, stat)
        if not bias["applied"]:
            return projection, bias

        corrected = round(projection * bias["correction_factor"], 2)
        logger.debug(
            "BiasCorrector [%s %s] %s: %.1f → %.1f (avg_err=%.1f%%, n=%d)",
            player_id, stat, bias["direction"],
            projection, corrected, bias["avg_error_pct"], bias["sample"],
        )
        return corrected, bias

    def get_summary(self, min_games: int | None = None) -> list[dict]:
        """Return bias summary for all player/stat combinations with enough data."""
        min_g = min_games or self.config["bias_min_games"]
        pipeline = [
            {"$match": {"was_injury": False, "is_overtime": {"$ne": True}}},
            {"$group": {
                "_id": {"player_id": "$player_id", "player_name": "$player_name", "stat": "$stat"},
                "avg_error_pct": {"$avg": "$error_pct"},
                "avg_error": {"$avg": "$error"},
                "games": {"$sum": 1},
                "over_count": {"$sum": {"$cond": [{"$gt": ["$error", 0]}, 1, 0]}},
            }},
            {"$match": {"games": {"$gte": min_g}}},
            {"$addFields": {
                "bias": {"$cond": [
                    {"$gt": [{"$abs": "$avg_error_pct"}, 5]},
                    {"$cond": [{"$gt": ["$avg_error_pct", 0]}, "under", "over"]},
                    "neutral",
                ]}
            }},
            {"$sort": {"avg_error_pct": -1}},
        ]
        return list(self.col.aggregate(pipeline))
