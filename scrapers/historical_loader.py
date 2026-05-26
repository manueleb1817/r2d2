import time
from datetime import datetime

from nba_api.stats.endpoints import commonteamroster, playergamelog

from repositories.game_logs import GameLogsRepository
from repositories.games import GamesRepository
from utils import utc_now
from .base import BaseScraper

SEASONS = [
    ("2024-25", "Regular Season"),
    ("2025-26", "Regular Season"),
    ("2025-26", "Playoffs"),
]
DELAY_BETWEEN_CALLS = 0.8  # seconds — nba_api rate limit courtesy


class NBAApiHistoricalLoader(BaseScraper):
    def __init__(self, game_logs_repo: GameLogsRepository, games_repo: GamesRepository):
        super().__init__()
        self.game_logs_repo = game_logs_repo
        self.games_repo = games_repo

    def fetch(self) -> list[dict]:
        games = self.games_repo.get_today()
        if not games:
            self.logger.warning("No games today — skipping historical load")
            return []

        team_ids = self._extract_team_ids(games)
        self.logger.info("Loading game logs for %d teams: %s", len(team_ids), team_ids)

        all_logs: list[dict] = []
        for team_id in team_ids:
            player_ids = self._get_roster(team_id)
            self.logger.info("Team %s — %d players", team_id, len(player_ids))
            for player_id, player_name in player_ids:
                logs = self._fetch_player_logs(player_id, player_name, team_id=team_id)
                all_logs.extend(logs)

        self.game_logs_repo.bulk_upsert(all_logs)
        self.logger.info("Upserted %d game log records to MongoDB", len(all_logs))
        return all_logs

    def _extract_team_ids(self, games: list[dict]) -> list[int]:
        ids = set()
        for g in games:
            if g.get("home_team_id"):
                ids.add(g["home_team_id"])
            if g.get("away_team_id"):
                ids.add(g["away_team_id"])
        return list(ids)

    def _get_roster(self, team_id: int) -> list[tuple[int, str]]:
        try:
            roster = commonteamroster.CommonTeamRoster(team_id=team_id, season="2025-26")
            data = roster.get_dict()
            rows = data["resultSets"][0]["rowSet"]
            headers = data["resultSets"][0]["headers"]
            player_id_idx = headers.index("PLAYER_ID")
            name_idx = headers.index("PLAYER")
            time.sleep(DELAY_BETWEEN_CALLS)
            return [(row[player_id_idx], row[name_idx]) for row in rows]
        except Exception as exc:
            self.logger.warning("Failed to get roster for team %s: %s", team_id, exc)
            return []

    def _fetch_player_logs(self, player_id: int, player_name: str, team_id: int = None) -> list[dict]:
        logs = []
        for season, season_type in SEASONS:
            try:
                gl = playergamelog.PlayerGameLog(
                    player_id=player_id,
                    season=season,
                    season_type_all_star=season_type,
                )
                data = gl.get_dict()
                rows = data["resultSets"][0]["rowSet"]
                headers = data["resultSets"][0]["headers"]
                season_logs = [self._parse_log(player_id, player_name, dict(zip(headers, row)), team_id) for row in rows]
                logs.extend(season_logs)
                self.logger.debug("%s (%s %s) — %d games", player_name, season, season_type, len(season_logs))
                time.sleep(DELAY_BETWEEN_CALLS)
            except Exception as exc:
                self.logger.warning("Failed logs for %s %s %s: %s", player_name, season, season_type, exc)
        return logs

    @staticmethod
    def _parse_date(raw: str) -> str:
        """Convert 'MAY 15, 2025' → '2025-05-15' so MongoDB sorts correctly."""
        try:
            return datetime.strptime(raw, "%b %d, %Y").strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            return raw

    def _parse_log(self, player_id: int, player_name: str, row: dict, team_id: int = None) -> dict:
        return {
            "player_id": player_id,
            "player_name": player_name,
            "team_id": team_id,
            "date": self._parse_date(row.get("GAME_DATE", "")),  # ISO: "2025-05-15"
            "game_id": row.get("Game_ID", ""),
            "matchup": row.get("MATCHUP", ""),       # e.g. "CLE vs. DET"
            "home_away": "home" if "vs." in row.get("MATCHUP", "") else "away",
            "opponent_abbr": row.get("MATCHUP", "").split(" ")[-1],
            "win_loss": row.get("WL", ""),
            "min": row.get("MIN", 0),
            "pts": row.get("PTS", 0),
            "reb": row.get("REB", 0),
            "ast": row.get("AST", 0),
            "stl": row.get("STL", 0),
            "blk": row.get("BLK", 0),
            "tov": row.get("TOV", 0),
            "fg3m": row.get("FG3M", 0),
            "fg3a": row.get("FG3A", 0),
            "fga":  row.get("FGA", 0),
            "fgm":  row.get("FGM", 0),
            "fta":  row.get("FTA", 0),
            "ftm":  row.get("FTM", 0),
            "plus_minus": row.get("PLUS_MINUS", 0),
            "fetched_at": utc_now(),
        }


if __name__ == "__main__":
    import logging
    from db.db_schema import get_db
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    db = get_db()
    loader = NBAApiHistoricalLoader(GameLogsRepository(db), GamesRepository(db))
    logs = loader.fetch()
    print(f"Total logs cargados: {len(logs)}")
    if logs:
        sample = logs[0]
        print(f"  Muestra: {sample['player_name']} — {sample['date']} — {sample['pts']}pts {sample['reb']}reb {sample['ast']}ast")
