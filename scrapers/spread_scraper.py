"""
Fetches game spreads from The Odds API for blowout risk detection.

The Odds API uses its own event UUIDs — NOT the NBA API's game_id format.
We resolve the correct event_id from the props collection (already fetched today)
by matching on team names, then call the spreads market for each event.
"""
import logging

import httpx

from config import ODDS_API_KEY, ODDS_API_BASE, ODDS_REGIONS
from repositories.props import PropsRepository
from utils import et_today
from .base import BaseScraper

logger = logging.getLogger(__name__)

SPREAD_MARKET = "spreads"
TIMEOUT = 10


class SpreadScraper(BaseScraper):
    """
    Fetches game spreads via The Odds API.

    Uses event_ids already stored in the props collection (same Odds API source)
    to avoid the NBA game_id ↔ Odds API UUID mismatch.
    """

    def __init__(self, props_repo: PropsRepository):
        super().__init__()
        self.props_repo = props_repo

    def fetch(self, games: list[dict] | None = None) -> dict[str, dict]:
        """
        Returns {nba_game_id: {"spread": float, "home_is_favorite": bool, ...}}

        Strategy:
        1. Get unique Odds API event_ids from today's props (already in MongoDB)
        2. For each event_id, fetch the spreads market
        3. Match back to our NBA game_id by team name
        """
        if not ODDS_API_KEY:
            self.logger.warning("ODDS_API_KEY not set — blowout filter disabled")
            return {}

        if not games:
            self.logger.warning("No games provided — spread fetch skipped")
            return {}

        # Step 1: resolve Odds API event_ids from props collection
        odds_events = self._get_odds_events_from_props()
        if not odds_events:
            self.logger.warning("No Odds API event_ids in props — spread fetch skipped")
            return {}

        # Step 2: fetch spreads for each event
        spread_by_event: dict[str, dict] = {}
        for odds_event_id, meta in odds_events.items():
            try:
                data = self._fetch_event_odds(odds_event_id)
                spread = self._parse_spread(data)
                if spread:
                    spread_by_event[odds_event_id] = {**spread, **meta}
            except Exception as exc:
                self.logger.warning("Spread fetch failed for event %s: %s", odds_event_id, exc)

        # Step 3: match back to NBA game_id by team name
        result: dict[str, dict] = {}
        for game in games:
            nba_game_id = game.get("game_id")
            if not nba_game_id:
                continue
            matched = self._match_game_to_event(game, spread_by_event)
            if matched:
                result[nba_game_id] = matched
                self.logger.info(
                    "Spread: %s @ %s → spread=%.1f (%s fav)",
                    game.get("away_team_abbr", "?"),
                    game.get("home_team_abbr", "?"),
                    matched["spread"],
                    "home" if matched["home_is_favorite"] else "away",
                )
            else:
                self.logger.debug(
                    "No spread matched for %s @ %s",
                    game.get("away_team_abbr", "?"),
                    game.get("home_team_abbr", "?"),
                )

        self.logger.info("Spreads fetched: %d/%d games matched", len(result), len(games))
        return result

    # ------------------------------------------------------------------ #
    #  Internal helpers                                                    #
    # ------------------------------------------------------------------ #

    def _get_odds_events_from_props(self) -> dict[str, dict]:
        """
        Pull unique (event_id, home_team, away_team) from today's props.
        Returns {event_id: {"home_team": str, "away_team": str}}
        """
        today = et_today()
        pipeline = [
            {"$match": {"date": today, "event_id": {"$exists": True}}},
            {
                "$group": {
                    "_id": "$event_id",
                    "home_team": {"$first": "$home_team"},
                    "away_team": {"$first": "$away_team"},
                }
            },
        ]
        events = {}
        for doc in self.props_repo.col.aggregate(pipeline):
            events[doc["_id"]] = {
                "home_team": doc.get("home_team", ""),
                "away_team": doc.get("away_team", ""),
            }
        self.logger.debug("Resolved %d Odds API event_ids from props", len(events))
        return events

    def _fetch_event_odds(self, event_id: str) -> dict:
        url = f"{ODDS_API_BASE}/sports/basketball_nba/events/{event_id}/odds"
        resp = httpx.get(
            url,
            params={
                "apiKey": ODDS_API_KEY,
                "markets": SPREAD_MARKET,
                "regions": ODDS_REGIONS,
                "oddsFormat": "decimal",
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _parse_spread(data: dict) -> dict | None:
        """
        Extract spread from first available bookmaker.
        Negative home spread → home is favorite.
        """
        home_team = data.get("home_team", "")
        for bookmaker in data.get("bookmakers", []):
            for market in bookmaker.get("markets", []):
                if market.get("key") != SPREAD_MARKET:
                    continue
                outcomes = market.get("outcomes", [])
                if len(outcomes) < 2:
                    continue
                home_outcome = next(
                    (o for o in outcomes if o.get("name", "").lower() == home_team.lower()),
                    outcomes[0],
                )
                raw = float(home_outcome.get("point", 0))
                return {
                    "spread": abs(raw),
                    "home_is_favorite": raw < 0,
                    "raw_home_spread": raw,
                    "bookmaker": bookmaker.get("key", ""),
                }
        return None

    @staticmethod
    def _match_game_to_event(game: dict, spread_by_event: dict) -> dict | None:
        """
        Match a game (with home/away team names) to a spread entry.
        Tries substring matching since NBA API names may differ slightly from Odds API.
        e.g. "Oklahoma City Thunder" vs "Oklahoma City"
        """
        home = game.get("home_team", "").lower()
        away = game.get("away_team", "").lower()

        for event_id, data in spread_by_event.items():
            evt_home = data.get("home_team", "").lower()
            evt_away = data.get("away_team", "").lower()
            if _teams_match(home, evt_home) and _teams_match(away, evt_away):
                return {k: v for k, v in data.items() if k not in ("home_team", "away_team")}

        return None


# ------------------------------------------------------------------ #
#  Module-level helper (used internally and kept for testability)     #
# ------------------------------------------------------------------ #

def _teams_match(name_a: str, name_b: str) -> bool:
    """
    Fuzzy team name match — handles 'Oklahoma City Thunder' vs 'Oklahoma City'.
    Takes the last word (team nickname) and checks containment.
    """
    if not name_a or not name_b:
        return False
    if name_a in name_b or name_b in name_a:
        return True
    last_a = name_a.split()[-1] if name_a.split() else ""
    last_b = name_b.split()[-1] if name_b.split() else ""
    return last_a == last_b and len(last_a) > 3
