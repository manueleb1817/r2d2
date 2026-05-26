from nba_api.stats.endpoints import scoreboardv3

from repositories.games import GamesRepository
from utils import et_today, et_now, utc_now
from .base import BaseScraper


class NBAApiGamesScraper(BaseScraper):
    def __init__(self, repo: GamesRepository, game_date: str | None = None):
        super().__init__()
        self.repo = repo
        self.game_date = game_date or et_now().strftime("%m/%d/%Y")

    def fetch(self) -> list[dict]:
        self.logger.info("Fetching NBA games for %s", self.game_date)
        board = scoreboardv3.ScoreboardV3(game_date=self.game_date, league_id="00")
        data = board.get_dict()

        today_str = et_today()
        games = []

        for game in data.get("scoreboard", {}).get("games", []):
            games.append({
                "game_id": game.get("gameId"),
                "date": today_str,
                "home_team": game.get("homeTeam", {}).get("teamName"),
                "home_team_abbr": game.get("homeTeam", {}).get("teamTricode"),
                "home_team_id": game.get("homeTeam", {}).get("teamId"),
                "away_team": game.get("awayTeam", {}).get("teamName"),
                "away_team_abbr": game.get("awayTeam", {}).get("teamTricode"),
                "away_team_id": game.get("awayTeam", {}).get("teamId"),
                "status": game.get("gameStatusText", ""),
                "arena": game.get("arenaName", ""),
                "fetched_at": utc_now(),
            })

        self.logger.info("Found %d games", len(games))
        self.repo.upsert_today(games)
        self.logger.info("Saved %d games to MongoDB", len(games))
        return games


if __name__ == "__main__":
    import logging
    from db.db_schema import get_db
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    db = get_db()
    scraper = NBAApiGamesScraper(GamesRepository(db))
    games = scraper.fetch()
    if not games:
        print("No games today.")
    for g in games:
        print(f"  {g['away_team_abbr']} @ {g['home_team_abbr']}  [{g['status']}]  game_id={g['game_id']}")
