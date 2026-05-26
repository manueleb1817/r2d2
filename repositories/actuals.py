from pymongo import UpdateOne

from .base import BaseRepository


class ActualsRepository(BaseRepository):
    """
    Repository for the player_actuals collection.
    Stores real post-game box score stats collected at 11PM ET.
    """

    collection_name = "player_actuals"

    # ------------------------------------------------------------------ #
    #  Writes                                                              #
    # ------------------------------------------------------------------ #

    def upsert_many(self, actuals: list[dict]) -> None:
        if not actuals:
            return
        ops = [
            UpdateOne(
                {"player_id": a["player_id"], "game_date": a["game_date"]},
                {"$set": a},
                upsert=True,
            )
            for a in actuals
        ]
        self.col.bulk_write(ops, ordered=False)

    # ------------------------------------------------------------------ #
    #  Reads                                                               #
    # ------------------------------------------------------------------ #

    def get_by_date(self, date: str) -> list[dict]:
        return list(self.col.find({"game_date": date}, {"_id": 0}))

    def get_by_player(self, player_id: int, limit: int = 20) -> list[dict]:
        return list(
            self.col.find({"player_id": player_id}, {"_id": 0})
            .sort("game_date", -1)
            .limit(limit)
        )

    def get_player_on_date(self, player_id: int, date: str) -> dict | None:
        return self.col.find_one(
            {"player_id": player_id, "game_date": date}, {"_id": 0}
        )
