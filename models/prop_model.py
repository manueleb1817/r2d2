import logging
from dataclasses import dataclass, field

import numpy as np

from config import LOOKBACK_GAMES, BACK_TO_BACK_PENALTY
from repositories.game_logs import GameLogsRepository
from repositories.injuries import InjuriesRepository

logger = logging.getLogger(__name__)

STATS = ("pts", "reb", "ast")
MIN_GAMES_REQUIRED = 5
MATCHUP_MIN_GAMES = 3
MATCHUP_WEIGHT = 0.30


@dataclass
class PropProjection:
    player_id: int
    player_name: str
    team_id: int
    opponent_abbr: str
    stat: str
    projection: float
    std: float
    confidence: float
    n_games: int
    b2b: bool
    matchup_adj: float
    injury_status: str
    # Minutes adjuster output
    role: str = "unknown"
    expected_min: float = 0.0
    avg_min_l10: float = 0.0
    # Shooting adjuster output (pts only)
    streak_class: str = "normal"
    ts_deviation: float = 0.0
    # Blowout adjuster output
    game_class: str = "competitive"
    blowout_adj_pct: float = 0.0


class PropModel:
    def __init__(
        self,
        game_logs_repo: GameLogsRepository,
        injuries_repo: InjuriesRepository,
        minutes_adjuster=None,
        shooting_adjuster=None,
        bias_corrector=None,
        blowout_adjuster=None,
    ):
        self.game_logs_repo = game_logs_repo
        self.injuries_repo = injuries_repo
        self.minutes_adjuster = minutes_adjuster
        self.shooting_adjuster = shooting_adjuster
        self.bias_corrector = bias_corrector
        self.blowout_adjuster = blowout_adjuster

    def project_all(
        self,
        players: list[tuple[int, str, int]],
        opponent_map: dict[int, str],
        b2b_teams: set[int],
        game_context_map: dict[int, dict] | None = None,
    ) -> list[PropProjection]:
        projections = []
        for player_id, player_name, team_id in players:
            opponent_abbr = opponent_map.get(team_id, "")
            injury_status = self.injuries_repo.get_player_status(player_name)
            game_context = (game_context_map or {}).get(team_id)

            if injury_status == "Out":
                logger.debug("Skipping %s — Out", player_name)
                continue

            for stat in STATS:
                proj = self._project(player_id, player_name, team_id,
                                     opponent_abbr, stat, b2b_teams,
                                     injury_status, game_context)
                if proj:
                    projections.append(proj)

        logger.info("Generated %d projections for %d players", len(projections), len(players))
        return projections

    def _project(
        self,
        player_id: int,
        player_name: str,
        team_id: int,
        opponent_abbr: str,
        stat: str,
        b2b_teams: set[int],
        injury_status: str,
        game_context: dict | None = None,
    ) -> PropProjection | None:
        logs = self.game_logs_repo.get_recent(player_id, n=LOOKBACK_GAMES)

        # ── Base projection ────────────────────────────────────────────
        role = "unknown"
        expected_min = 0.0
        avg_min_l10 = 0.0

        if self.minutes_adjuster:
            min_result = self.minutes_adjuster.adjust(stat, logs, injury_status)
            if not min_result["applied"]:
                return None
            base = min_result["adjusted"]
            role = min_result["role"]
            expected_min = min_result["expected_min"]
            avg_min_l10 = min_result["avg_min_l10"]
            confidence_base = min_result["confidence_modifier"]
        else:
            values = [l.get(stat, 0) for l in logs if l.get("min", 0) > 0]
            if len(values) < MIN_GAMES_REQUIRED:
                logger.debug("Not enough logs for %s %s (%d games)", player_name, stat, len(values))
                return None
            filtered_logs = [l for l in logs if l.get("min", 0) > 0]
            weights = self._source_aware_weights(filtered_logs[:len(values)])
            base = float(np.average(values, weights=weights))
            confidence_base = 1.0

        if base <= 0:
            return None

        # Std dev from raw values (used for probability distribution)
        raw_values = [l.get(stat, 0) for l in logs if (l.get("min") or 0) >= 5]
        std = float(np.std(raw_values)) if len(raw_values) > 1 else base * 0.25

        # ── Matchup adjustment ─────────────────────────────────────────
        matchup_avg = self.game_logs_repo.get_matchup_avg(player_id, opponent_abbr, stat)
        matchup_adj = 0.0
        if matchup_avg is not None and base > 0:
            vs_logs = self.game_logs_repo.get_vs_opponent(player_id, opponent_abbr)
            if len(vs_logs) >= MATCHUP_MIN_GAMES:
                matchup_adj = ((matchup_avg - base) / base) * MATCHUP_WEIGHT

        # ── Back-to-back penalty ───────────────────────────────────────
        b2b = team_id in b2b_teams
        b2b_adj = -BACK_TO_BACK_PENALTY if b2b else 0.0

        projection = max(0.0, base * (1 + matchup_adj + b2b_adj))

        # ── Confidence from CV ─────────────────────────────────────────
        cv = std / projection if projection > 0 else 1.0
        confidence = round(
            max(1.0, min(10.0, 10.0 * confidence_base * (1 - min(cv, 0.9)))), 1
        )

        # ── Shooting efficiency (pts only) ─────────────────────────────
        streak_class = "normal"
        ts_deviation = 0.0
        if stat == "pts" and self.shooting_adjuster:
            shoot = self.shooting_adjuster.adjust(logs)
            if shoot["applied"]:
                projection = round(projection * shoot["pts_modifier"], 2)
                confidence = round(confidence * shoot["confidence_modifier"], 1)
                streak_class = shoot["streak_class"]
                ts_deviation = shoot["ts_deviation"]
                if streak_class != "normal":
                    logger.debug(
                        "%s pts [%s] ts_dev=%.3f → proj %.1f",
                        player_name, streak_class, ts_deviation, projection,
                    )

        # ── Bias correction (needs actuals data — activates after 3+ games) ──
        if self.bias_corrector:
            projection, _ = self.bias_corrector.apply(projection, player_id, stat)

        # ── Blowout adjustment (spread-based, applied after all stat adjusters) ──
        game_class = "competitive"
        blowout_adj_pct = 0.0
        if self.blowout_adjuster and game_context and game_context.get("spread", 0) > 0:
            avg_min = float(np.mean([l.get("min", 30) for l in logs[:5]])) if logs else 30.0
            blowout = self.blowout_adjuster.adjust(
                projection,
                stat,
                is_underdog=game_context.get("is_underdog", False),
                spread=game_context.get("spread", 0.0),
                avg_min=avg_min,
            )
            projection = blowout["adjusted"]
            confidence = round(confidence * blowout["confidence_modifier"], 1)
            game_class = blowout["game_class"]
            blowout_adj_pct = blowout["adj_pct"]

        # ── Variance penalty ───────────────────────────────────────────
        # Players with high historical variability get lower confidence
        # regardless of other adjustments (Vassell case: 8.8 → ~6.6)
        if len(raw_values) >= 5:
            from config import VARIANCE_PENALTY_CONFIG as vpc
            cv_for_penalty = std / projection if projection > 0 else 1.0
            if cv_for_penalty > vpc["high_cv_threshold"]:
                confidence = round(confidence * vpc["high_cv_penalty"], 1)
                logger.debug("%s %s high-variance penalty (cv=%.2f) → conf %.1f",
                             player_name, stat, cv_for_penalty, confidence)
            elif cv_for_penalty > vpc["medium_cv_threshold"]:
                confidence = round(confidence * vpc["medium_cv_penalty"], 1)

        # Clamp confidence
        confidence = round(max(1.0, min(10.0, confidence)), 1)

        return PropProjection(
            player_id=player_id,
            player_name=player_name,
            team_id=team_id,
            opponent_abbr=opponent_abbr,
            stat=stat,
            projection=round(projection, 2),
            std=round(std, 2),
            confidence=confidence,
            n_games=len(raw_values),
            b2b=b2b,
            matchup_adj=round(matchup_adj, 4),
            injury_status=injury_status,
            role=role,
            expected_min=expected_min,
            avg_min_l10=avg_min_l10,
            streak_class=streak_class,
            ts_deviation=ts_deviation,
            game_class=game_class,
            blowout_adj_pct=blowout_adj_pct,
        )

    @staticmethod
    def _exp_weights(n: int, decay: float = 0.85) -> np.ndarray:
        w = np.array([decay ** (n - 1 - i) for i in range(n)])
        return w / w.sum()

    @staticmethod
    def _source_aware_weights(logs: list[dict], decay: float = 0.85) -> np.ndarray:
        """
        Source-aware weighted average:
        - actuals_collector entries: base 3.0 (real post-game box scores — gold standard)
        - nba_api entries (first 10 by position): base 2.0 (recent season)
        - historical / other: base 1.0
        All multiplied by positional decay (more recent = higher weight) and log_weight
        (0.7 for OT games, 0.5 for statistical outliers, 1.0 otherwise).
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
            positional = decay ** (n - 1 - i)  # higher index = more recent = higher weight
            lw = float(log.get("log_weight", 1.0))
            weights.append(base * positional * lw)
        w = np.array(weights, dtype=float)
        total = w.sum()
        return w / total if total > 0 else np.ones(n, dtype=float) / n
