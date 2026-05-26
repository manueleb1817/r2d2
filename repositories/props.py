from pymongo import UpdateOne

from utils import et_today
from .base import BaseRepository


class PropsRepository(BaseRepository):
    collection_name = "props"

    def fetched_today(self) -> bool:
        return self.col.count_documents({"date": et_today()}) > 0

    def insert_many(self, props: list[dict]) -> None:
        if not props:
            return
        # Upsert keyed on (date, event_id, player, stat, side, bookmaker)
        # so re-runs never duplicate records
        ops = [
            UpdateOne(
                {
                    "date": p["date"],
                    "event_id": p["event_id"],
                    "player": p["player"],
                    "stat": p["stat"],
                    "side": p["side"],
                    "bookmaker": p["bookmaker"],
                },
                {"$set": p},
                upsert=True,
            )
            for p in props
        ]
        self.col.bulk_write(ops, ordered=False)

    def get_today(self) -> list[dict]:
        return list(self.col.find({"date": et_today()}, {"_id": 0}))

    def get_today_by_player(self, player: str) -> list[dict]:
        return list(self.col.find(
            {"date": et_today(), "player": {"$regex": player, "$options": "i"}},
            {"_id": 0},
        ))
