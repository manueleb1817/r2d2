from datetime import timedelta

import httpx

from config import ODDS_API_KEY, ODDS_API_BASE, ODDS_MARKETS, ODDS_REGIONS
from repositories.props import PropsRepository
from utils import et_today, utc_now
from .base import BaseScraper


class OddsApiPropsScraper(BaseScraper):
    def __init__(self, repo: PropsRepository):
        super().__init__()
        self.repo = repo

    def fetch(self) -> list[dict]:
        if not ODDS_API_KEY:
            raise ValueError("ODDS_API_KEY not set in .env")

        if self.repo.fetched_today():
            self.logger.info("Props already fetched today (%s ET), loading from MongoDB", et_today())
            return self.repo.get_today()

        events = self._get_events()
        self.logger.info("Found %d NBA events", len(events))

        now_utc = utc_now()
        cutoff = now_utc + timedelta(hours=36)
        today = et_today()
        all_props: list[dict] = []

        for event in events:
            ct_str = event.get("commence_time", "")
            if not ct_str:
                continue
            from datetime import datetime, timezone
            ct = datetime.fromisoformat(ct_str.replace("Z", "+00:00"))
            if ct > cutoff or ct < now_utc - timedelta(hours=3):
                continue
            try:
                event_data = self._get_event_odds(event["id"])
                props = self._parse_props(event_data, today)
                all_props.extend(props)
                self.logger.debug("Event %s — %d prop records", event["id"], len(props))
            except Exception as exc:
                self.logger.warning("Failed props for event %s: %s", event["id"], exc)

        self.repo.insert_many(all_props)
        self.logger.info("Saved %d prop records to MongoDB", len(all_props))
        return all_props

    def _get_events(self) -> list[dict]:
        with httpx.Client(timeout=30) as client:
            r = client.get(f"{ODDS_API_BASE}/sports/basketball_nba/events", params={"apiKey": ODDS_API_KEY})
            r.raise_for_status()
            self.logger.info("Odds API requests remaining: %s", r.headers.get("x-requests-remaining", "?"))
            return r.json()

    def _get_event_odds(self, event_id: str) -> dict:
        with httpx.Client(timeout=30) as client:
            r = client.get(
                f"{ODDS_API_BASE}/sports/basketball_nba/events/{event_id}/odds",
                params={
                    "apiKey": ODDS_API_KEY,
                    "markets": ODDS_MARKETS,
                    "regions": ODDS_REGIONS,
                    "oddsFormat": "decimal",
                },
            )
            r.raise_for_status()
            return r.json()

    def _parse_props(self, event_data: dict, date: str) -> list[dict]:
        records = []
        home = event_data.get("home_team", "")
        away = event_data.get("away_team", "")
        now = utc_now()

        for bm in event_data.get("bookmakers", []):
            for market in bm.get("markets", []):
                for outcome in market.get("outcomes", []):
                    records.append({
                        "date": date,
                        "event_id": event_data["id"],
                        "home_team": home,
                        "away_team": away,
                        "player": outcome["description"],
                        "stat": market["key"],
                        "side": outcome["name"],
                        "line": outcome.get("point"),
                        "odds": outcome["price"],
                        "bookmaker": bm["key"],
                        "fetched_at": now,
                    })
        return records


if __name__ == "__main__":
    import logging
    from db.db_schema import get_db
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    db = get_db()
    scraper = OddsApiPropsScraper(PropsRepository(db))
    props = scraper.fetch()
    players = {p["player"] for p in props}
    print(f"Props for {len(players)} players across {len(props)} records")
