import httpx

from repositories.injuries import InjuriesRepository
from utils import utc_now
from .base import BaseScraper

ESPN_API_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


class ESPNInjuriesScraper(BaseScraper):
    def __init__(self, repo: InjuriesRepository):
        super().__init__()
        self.repo = repo

    def fetch(self) -> list[dict]:
        self.logger.info("Fetching injury report from ESPN API")
        data = self._fetch_raw()
        injuries = self._parse(data)
        self.logger.info("Parsed %d injury records", len(injuries))
        self.repo.replace_all(injuries)
        self.logger.info("Saved %d injury records to MongoDB", len(injuries))
        return injuries

    def _fetch_raw(self) -> dict:
        with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
            r = client.get(ESPN_API_URL)
            r.raise_for_status()
            return r.json()

    def _parse(self, data: dict) -> list[dict]:
        records = []
        now = utc_now()

        for team_entry in data.get("injuries", []):
            team_name = team_entry.get("team", {}).get("displayName", "")
            team_abbr = team_entry.get("team", {}).get("abbreviation", "")

            for injury in team_entry.get("injuries", []):
                athlete = injury.get("athlete", {})
                player_name = athlete.get("displayName", "")
                if not player_name:
                    continue
                records.append({
                    "player": player_name,
                    "team": team_name,
                    "team_abbr": team_abbr,
                    "position": athlete.get("position", {}).get("abbreviation", ""),
                    "status": injury.get("status", ""),
                    "injury_type": injury.get("type", {}).get("description", ""),
                    "comment": injury.get("longComment") or injury.get("shortComment", ""),
                    "updated_at": now,
                })
        return records


if __name__ == "__main__":
    import logging
    from db.db_schema import get_db
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    db = get_db()
    scraper = ESPNInjuriesScraper(InjuriesRepository(db))
    injuries = scraper.fetch()
    for i in injuries[:10]:
        print(f"  {i['player']} ({i['team_abbr']}) — {i['status']}: {i['comment'][:60]}")
    print(f"  Total: {len(injuries)}")
