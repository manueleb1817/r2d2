"""
Blowout Adjuster — reduces projections and confidence when the game spread
indicates a likely non-competitive game.

Evidence basis:
  Day 7 (OKC 82 - SAS 103, SAS +21):
    Vassell proj 17.4 pts → real 13 (SAS = favorite, reduced intensity)
    SGA 31 min (vs ~38 habitual), Dort 17 min, Hartenstein 17 min
  Day 1 (CLE 125 - DET 94, CLE +31):
    Starters played full minutes → no adjustment needed (threshold 10+)

Threshold calibration: 10pts captures day 7 (+21) without affecting
day 1-style blowouts where the box score shows normal minute distribution.
"""
import logging

import numpy as np

from config import BLOWOUT_CONFIG

logger = logging.getLogger(__name__)


class BlowoutAdjuster:
    def __init__(self, config: dict | None = None):
        self.config = config or BLOWOUT_CONFIG

    # ------------------------------------------------------------------ #

    def classify_game(self, spread: float) -> str:
        """
        Returns game risk class based on abs spread.
        competitive → comfortable → blowout_risk → massacre_risk
        """
        t = self.config["thresholds"]
        if spread >= t["massacre_risk"]:
            return "massacre_risk"
        if spread >= t["blowout_risk"]:
            return "blowout_risk"
        if spread >= t["comfortable"]:
            return "comfortable"
        return "competitive"

    def adjust(
        self,
        projection: float,
        stat: str,
        is_underdog: bool,
        spread: float,
        avg_min: float = 30.0,
    ) -> dict:
        """
        Apply blowout adjustment to a single projection.

        Args:
            projection:  Current projection value (post all other adjusters)
            stat:        "pts" | "reb" | "ast"
            is_underdog: True if player's team is expected to lose
            spread:      Absolute point spread (e.g. 10.5)
            avg_min:     Player's average minutes (recent logs)

        Returns dict:
            adjusted          — new projection value
            game_class        — "competitive" | "comfortable" | "blowout_risk" | "massacre_risk"
            adj_pct           — percentage change (e.g. -12.0 means -12%)
            confidence_modifier — multiplier to apply to confidence score
            is_underdog       — echoed back for logging
        """
        game_class = self.classify_game(spread)

        if game_class == "competitive":
            return {
                "adjusted": projection,
                "game_class": game_class,
                "adj_pct": 0.0,
                "confidence_modifier": 1.0,
                "is_underdog": is_underdog,
            }

        role = "underdog" if is_underdog else "favorite"
        factors = self.config[f"{role}_factors"].get(game_class, {})
        stat_factor = factors.get(stat, 1.0)

        # Extra penalty for role players who get benched in lopsided games
        if avg_min < self.config["low_minutes_extra_penalty_threshold"]:
            stat_factor = round(
                stat_factor - self.config["low_minutes_extra_penalty"], 4
            )

        adjusted = round(projection * stat_factor, 2)
        adj_pct = round((stat_factor - 1.0) * 100, 1)
        conf_mod = self.config["confidence_modifiers"][role].get(game_class, 1.0)

        logger.debug(
            "BlowoutAdj [%s %s] spread=%.1f class=%s: %.2f → %.2f (%.1f%%) conf×%.2f",
            "UDOG" if is_underdog else "FAV",
            stat,
            spread,
            game_class,
            projection,
            adjusted,
            adj_pct,
            conf_mod,
        )

        return {
            "adjusted": adjusted,
            "game_class": game_class,
            "adj_pct": adj_pct,
            "confidence_modifier": conf_mod,
            "is_underdog": is_underdog,
        }

    def build_context_map(
        self, games: list[dict], spread_map: dict[str, dict]
    ) -> dict[int, dict]:
        """
        Builds {team_id: {"spread": float, "is_underdog": bool, "game_class": str}}
        for all teams playing today.

        Args:
            games:      Today's games list (from GamesRepository.get_today())
            spread_map: {game_id: {"spread": float, "home_is_favorite": bool}}
        """
        context: dict[int, dict] = {}
        for game in games:
            game_id = game.get("game_id")
            spread_data = spread_map.get(game_id, {})
            spread = spread_data.get("spread", 0.0)
            home_is_fav = spread_data.get("home_is_favorite", True)
            game_class = self.classify_game(spread)

            home_id = game.get("home_team_id")
            away_id = game.get("away_team_id")

            if home_id:
                context[home_id] = {
                    "spread": spread,
                    "is_underdog": not home_is_fav,
                    "game_class": game_class,
                }
            if away_id:
                context[away_id] = {
                    "spread": spread,
                    "is_underdog": home_is_fav,
                    "game_class": game_class,
                }

            if game_class != "competitive":
                fav_abbr = game.get("home_team_abbr" if home_is_fav else "away_team_abbr", "?")
                dog_abbr = game.get("away_team_abbr" if home_is_fav else "home_team_abbr", "?")
                logger.info(
                    "BlowoutAdj: %s @ %s spread=%.1f → %s (fav=%s, dog=%s)",
                    game.get("away_team_abbr", "?"),
                    game.get("home_team_abbr", "?"),
                    spread,
                    game_class.upper(),
                    fav_abbr,
                    dog_abbr,
                )

        return context
