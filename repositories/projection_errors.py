from pymongo import UpdateOne

from .base import BaseRepository


class ProjectionErrorsRepository(BaseRepository):
    """
    Repository for the projection_errors collection.
    Tracks prediction errors to feed the BiasCorrector feedback loop.
    """

    collection_name = "projection_errors"

    # ------------------------------------------------------------------ #
    #  Writes                                                              #
    # ------------------------------------------------------------------ #

    def upsert_many(self, errors: list[dict]) -> None:
        if not errors:
            return
        ops = [
            UpdateOne(
                {"player_id": e["player_id"], "game_date": e["game_date"], "stat": e["stat"]},
                {"$set": e},
                upsert=True,
            )
            for e in errors
        ]
        self.col.bulk_write(ops, ordered=False)

    # ------------------------------------------------------------------ #
    #  Reads                                                               #
    # ------------------------------------------------------------------ #

    def get_player_errors(self, player_id: int, stat: str, limit: int = 10) -> list[dict]:
        """Recent projection errors for a player/stat, newest first."""
        return list(
            self.col.find(
                {"player_id": player_id, "stat": stat},
                {"_id": 0},
            )
            .sort("game_date", -1)
            .limit(limit)
        )

    def get_biases(self, min_games: int = 3) -> list[dict]:
        """
        Aggregate avg error_pct per player/stat with >= min_games samples.
        Returns sorted by abs(avg_error_pct) descending.
        """
        pipeline = [
            {
                "$group": {
                    "_id": {"player_name": "$player_name", "stat": "$stat"},
                    "player_id": {"$first": "$player_id"},
                    "avg_error_pct": {"$avg": "$error_pct"},
                    "avg_error": {"$avg": "$error"},
                    "games": {"$sum": 1},
                }
            },
            {"$match": {"games": {"$gte": min_games}}},
            {
                "$addFields": {
                    "abs_error_pct": {"$abs": "$avg_error_pct"}
                }
            },
            {"$sort": {"abs_error_pct": -1}},
        ]
        return list(self.col.aggregate(pipeline))

    def get_by_date(self, date: str) -> list[dict]:
        return list(self.col.find({"game_date": date}, {"_id": 0}))
