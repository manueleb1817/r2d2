from utils import et_today
from .base import BaseRepository


class ProjectionsRepository(BaseRepository):
    collection_name = "projections"

    def upsert(self, projection: dict) -> None:
        self.col.update_one(
            {"player_id": projection["player_id"], "date": projection["date"], "stat": projection["stat"]},
            {"$set": projection},
            upsert=True,
        )

    def get_today(self) -> list[dict]:
        return list(self.col.find({"date": et_today()}, {"_id": 0}))

    def get_by_date(self, date: str) -> list[dict]:
        return list(self.col.find({"date": date}, {"_id": 0}))

    def get_by_player_date(self, player_id: int, date: str) -> dict | None:
        return self.col.find_one({"player_id": player_id, "date": date}, {"_id": 0})
