from utils import et_today
from .base import BaseRepository


class GamesRepository(BaseRepository):
    collection_name = "games"

    def upsert_today(self, games: list[dict]) -> None:
        self.col.delete_many({"date": et_today()})
        if games:
            self.col.insert_many(games)

    def get_today(self) -> list[dict]:
        return list(self.col.find({"date": et_today()}, {"_id": 0}))

    def get_by_date(self, date: str) -> list[dict]:
        return list(self.col.find({"date": date}, {"_id": 0}))
