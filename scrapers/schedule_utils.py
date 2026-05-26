import logging
from datetime import timedelta

from nba_api.stats.endpoints import scoreboardv3

from utils import et_now

logger = logging.getLogger(__name__)


def get_yesterday_team_ids() -> set[int]:
    """Returns team IDs that played yesterday (ET)."""
    yesterday = (et_now() - timedelta(days=1)).strftime("%m/%d/%Y")
    try:
        board = scoreboardv3.ScoreboardV3(game_date=yesterday, league_id="00")
        data = board.get_dict()
        team_ids = set()
        for game in data.get("scoreboard", {}).get("games", []):
            home_id = game.get("homeTeam", {}).get("teamId")
            away_id = game.get("awayTeam", {}).get("teamId")
            if home_id:
                team_ids.add(home_id)
            if away_id:
                team_ids.add(away_id)
        return team_ids
    except Exception as exc:
        logger.warning("Could not fetch yesterday's schedule: %s", exc)
        return set()


def is_back_to_back(team_id: int) -> bool:
    """Returns True if the team played yesterday."""
    yesterday_ids = get_yesterday_team_ids()
    return team_id in yesterday_ids


def get_b2b_teams(today_games: list[dict]) -> set[int]:
    """Returns team IDs in today's games that are on a back-to-back."""
    yesterday_ids = get_yesterday_team_ids()
    today_ids = set()
    for g in today_games:
        if g.get("home_team_id"):
            today_ids.add(g["home_team_id"])
        if g.get("away_team_id"):
            today_ids.add(g["away_team_id"])
    b2b = today_ids & yesterday_ids
    if b2b:
        logger.info("Back-to-back teams today: %s", b2b)
    return b2b
