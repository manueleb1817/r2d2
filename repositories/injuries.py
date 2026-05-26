from .base import BaseRepository


class InjuriesRepository(BaseRepository):
    collection_name = "injuries"

    def replace_all(self, injuries: list[dict]) -> None:
        self.col.delete_many({})
        if injuries:
            self.col.insert_many(injuries)

    def get_all(self) -> list[dict]:
        return list(self.col.find({}, {"_id": 0}))

    def get_player_status(self, player_name: str) -> str:
        record = self.col.find_one(
            {"player": {"$regex": player_name, "$options": "i"}},
            {"_id": 0},
        )
        raw = record.get("status", "Active") if record else "Active"
        return self._normalize_status(raw)

    @staticmethod
    def _normalize_status(raw: str) -> str:
        """Normalize ESPN/NBA injury strings to canonical pipeline values."""
        from config import INJURY_OUT_STATUSES
        lower = raw.strip().lower()
        if any(s in lower for s in INJURY_OUT_STATUSES):
            return "Out"
        if "questionable" in lower:
            return "Questionable"
        if "probable" in lower:
            return "Probable"
        return "Active"

    def get_out_players(self) -> list[dict]:
        players = self.col.find({}, {"_id": 0})
        return [p for p in players if self._normalize_status(p.get("status", "")) == "Out"]
