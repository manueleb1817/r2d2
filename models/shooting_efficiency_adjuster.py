import numpy as np


class ShootingEfficiencyAdjuster:
    """
    Adjusts pts projection based on recent TS% vs season TS%.
    Only applies to 'pts' — never modifies 'reb' or 'ast'.
    """

    def __init__(self, config: dict):
        self.config = config

    def adjust(self, logs: list[dict]) -> dict:
        """
        logs: all available game logs (season + playoffs), most-recent first.
        Returns modifier dict — actual multiplication done by PropModel.
        """
        cfg = self.config
        min_sample = cfg["min_sample_games"]
        recent_n = cfg["recent_window"]

        ts_all = self._ts_values(logs)
        if len(ts_all) < min_sample:
            return self._neutral()

        ts_season = float(np.mean(ts_all))
        ts_recent = float(np.mean(ts_all[:recent_n]))
        ts_deviation = ts_recent - ts_season

        streak_class = self._classify(ts_deviation)

        return {
            "pts_modifier": cfg["pts_modifiers"][streak_class],
            "confidence_modifier": cfg["confidence_modifiers"][streak_class],
            "streak_class": streak_class,
            "ts_deviation": round(ts_deviation, 4),
            "ts_season": round(ts_season, 4),
            "ts_l5": round(ts_recent, 4),
            "applied": True,
        }

    def _ts_values(self, logs: list[dict]) -> list[float]:
        """Compute ts_pct for each log where shooting volume is meaningful."""
        values = []
        for l in logs:
            fga = l.get("fga") or 0
            fta = l.get("fta") or 0
            pts = l.get("pts") or 0
            denom = 2 * (fga + 0.44 * fta)
            if denom > 0 and (l.get("min") or 0) >= 5:
                values.append(pts / denom)
        return values

    def _classify(self, ts_deviation: float) -> str:
        t = self.config["thresholds"]
        if ts_deviation > t["hot_streak"]:
            return "hot_streak"
        if ts_deviation < t["slump"]:
            return "slump"
        if ts_deviation < t["cold_streak"]:
            return "cold_streak"
        return "normal"

    def _neutral(self) -> dict:
        return {
            "pts_modifier": 1.0,
            "confidence_modifier": 1.0,
            "streak_class": "normal",
            "ts_deviation": 0.0,
            "ts_season": 0.0,
            "ts_l5": 0.0,
            "applied": False,
        }
