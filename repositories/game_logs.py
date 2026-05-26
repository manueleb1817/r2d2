from pymongo import UpdateOne

from .base import BaseRepository


class GameLogsRepository(BaseRepository):
    collection_name = "game_logs"

    def get_recent(self, player_id: int, n: int = 10) -> list[dict]:
        return list(
            self.col.find({"player_id": player_id}, {"_id": 0})
            .sort("date", -1)
            .limit(n)
        )

    def get_vs_opponent(self, player_id: int, opponent_abbr: str) -> list[dict]:
        """Game logs for player against a specific opponent (by team abbreviation)."""
        return list(
            self.col.find(
                {"player_id": player_id, "opponent_abbr": opponent_abbr},
                {"_id": 0},
            ).sort("date", -1)
        )

    def get_matchup_avg(self, player_id: int, opponent_abbr: str, stat: str) -> float | None:
        """Average of a stat across all logs for player vs opponent. None if no data."""
        logs = self.get_vs_opponent(player_id, opponent_abbr)
        values = [l[stat] for l in logs if l.get(stat) is not None]
        return sum(values) / len(values) if values else None

    def find_player_id_by_name(self, name: str) -> int | None:
        """Fuzzy match player name → player_id using stored game logs."""
        log = self.col.find_one(
            {"player_name": {"$regex": name, "$options": "i"}},
            {"player_id": 1},
        )
        return log["player_id"] if log else None

    def has_recent_logs(self, player_id: int, min_games: int = 5) -> bool:
        return self.col.count_documents({"player_id": player_id}) >= min_games

    def bulk_upsert(self, logs: list[dict]) -> None:
        if not logs:
            return
        ops = [
            UpdateOne(
                {"player_id": l["player_id"], "date": l["date"]},
                {"$set": l},
                upsert=True,
            )
            for l in logs
        ]
        self.col.bulk_write(ops, ordered=False)
