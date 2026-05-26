import logging
from dataclasses import dataclass

from scipy.stats import norm

from config import EDGE_THRESHOLD, BET_FILTERS
from models.kelly import kelly_size
from models.prop_model import PropProjection

logger = logging.getLogger(__name__)


@dataclass
class ValueBet:
    player_name: str
    player_id: int
    team_id: int
    opponent_abbr: str
    stat: str
    line: float
    side: str           # "Over" | "Under"
    projection: float
    std: float
    odds: float
    implied_prob: float
    our_prob: float
    edge: float         # our_prob - implied_prob
    confidence: float   # 1–10
    kelly_pct: float
    bookmaker: str
    b2b: bool
    injury_status: str
    # Context fields from adjusters
    game_class: str = "competitive"       # competitive|comfortable|blowout_risk|massacre_risk
    blowout_adj_pct: float = 0.0          # e.g. -12.0 means projection reduced 12%
    role: str = "unknown"
    streak_class: str = "normal"


class ValueDetector:
    def __init__(self, threshold: float = EDGE_THRESHOLD,
                 min_confidence: float | None = None):
        self.threshold = threshold
        self.min_confidence = min_confidence if min_confidence is not None \
            else BET_FILTERS["min_confidence"]

    def detect(
        self,
        projection: PropProjection,
        props_for_player: list[dict],
    ) -> list[ValueBet]:
        stat_map = {"pts": "player_points", "reb": "player_rebounds", "ast": "player_assists"}
        stat_key = stat_map.get(projection.stat, f"player_{projection.stat}")
        relevant = [p for p in props_for_player if p.get("stat") == stat_key and p.get("line")]

        value_bets = []
        for prop in relevant:
            line = float(prop["line"])
            odds = float(prop["odds"])
            side = prop["side"]     # "Over" | "Under"
            bookmaker = prop["bookmaker"]

            implied_prob = 1 / odds

            if side == "Over":
                our_prob = float(1 - norm.cdf(line, loc=projection.projection, scale=projection.std))
            else:
                our_prob = float(norm.cdf(line, loc=projection.projection, scale=projection.std))

            edge = our_prob - implied_prob

            if edge < self.threshold:
                continue

            if projection.confidence < self.min_confidence:
                logger.debug(
                    "PASS (conf %.1f < min %.1f): %s %s %s @ %.1f",
                    projection.confidence, self.min_confidence,
                    projection.player_name, projection.stat, side, line,
                )
                continue

            kelly_pct = kelly_size(our_prob, odds)

            value_bets.append(ValueBet(
                player_name=projection.player_name,
                player_id=projection.player_id,
                team_id=projection.team_id,
                opponent_abbr=projection.opponent_abbr,
                stat=projection.stat,
                line=line,
                side=side,
                projection=projection.projection,
                std=projection.std,
                odds=round(odds, 3),
                implied_prob=round(implied_prob, 4),
                our_prob=round(our_prob, 4),
                edge=round(edge, 4),
                confidence=projection.confidence,
                kelly_pct=kelly_pct,
                bookmaker=bookmaker,
                b2b=projection.b2b,
                injury_status=projection.injury_status,
                game_class=projection.game_class,
                blowout_adj_pct=projection.blowout_adj_pct,
                role=projection.role,
                streak_class=projection.streak_class,
            ))

        return value_bets
