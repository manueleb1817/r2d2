import logging
import time
from datetime import datetime, timezone

from nba_api.stats.endpoints import boxscoretraditionalv2

from repositories.actuals import ActualsRepository
from repositories.game_logs import GameLogsRepository
from repositories.games import GamesRepository
from repositories.projection_errors import ProjectionErrorsRepository
from repositories.projections import ProjectionsRepository
from results_tracker import ResultsTracker
from utils import et_today, utc_now
from .base import BaseScraper

logger = logging.getLogger(__name__)

STATS = ("pts", "reb", "ast")
DELAY = 1.0  # seconds between API calls


class ActualsCollector(BaseScraper):
    """
    Collects real post-game box scores from nba_api.
    Runs at 11PM ET after games finish.
    Saves to: player_actuals, game_logs (for model), and auto-settles results.
    """

    def __init__(
        self,
        games_repo: GamesRepository,
        actuals_repo: ActualsRepository,
        game_logs_repo: GameLogsRepository,
        projections_repo: ProjectionsRepository,
        errors_repo: ProjectionErrorsRepository,
        db,
    ):
        super().__init__()
        self.games_repo = games_repo
        self.actuals_repo = actuals_repo
        self.game_logs_repo = game_logs_repo
        self.projections_repo = projections_repo
        self.errors_repo = errors_repo
        self.db = db  # kept for ResultsTracker (uses raw db)

    def fetch(self, date: str | None = None) -> list[dict]:
        """
        Collect post-game actuals for all games on `date` (ET, YYYY-MM-DD).
        If date is None, uses today (ET).
        """
        if date:
            games = self.games_repo.get_by_date(date)
            target_date = date
        else:
            games = self.games_repo.get_today()
            target_date = et_today()

        if not games:
            self.logger.warning("No games found for %s — skipping actuals collection", target_date)
            return []

        self.logger.info("Collecting actuals for %d games on %s", len(games), target_date)
        all_actuals: list[dict] = []
        for game in games:
            game_id = game.get("game_id")
            if not game_id:
                continue
            try:
                actuals = self._collect_game(game_id, game, target_date)
                all_actuals.extend(actuals)
                time.sleep(DELAY)
            except Exception as exc:
                self.logger.warning("Failed to collect actuals for game %s: %s", game_id, exc)

        if all_actuals:
            self.actuals_repo.upsert_many(all_actuals)
            self._upsert_to_game_logs(all_actuals)
            self._save_projection_errors(all_actuals, target_date)
            self._auto_settle_bets(all_actuals, target_date)
            self.logger.info("Saved %d actuals for %s, settled bets", len(all_actuals), target_date)

        return all_actuals

    # ------------------------------------------------------------------ #
    #  Collection                                                          #
    # ------------------------------------------------------------------ #

    def _collect_game(self, game_id: str, game: dict, target_date: str | None = None) -> list[dict]:
        box = boxscoretraditionalv2.BoxScoreTraditionalV2(game_id=game_id)
        data = box.get_dict()
        game_date = target_date or et_today()

        player_stats_rs = next(
            (rs for rs in data["resultSets"] if rs["name"] == "PlayerStats"), None
        )
        team_stats_rs = next(
            (rs for rs in data["resultSets"] if rs["name"] == "TeamStats"), None
        )
        if not player_stats_rs:
            return []

        headers = player_stats_rs["headers"]
        rows = player_stats_rs["rowSet"]

        # Detect overtime: any player with > 48 min played
        is_overtime = self._detect_overtime(player_stats_rs)

        actuals = []
        for row in rows:
            d = dict(zip(headers, row))
            player_id = d.get("PLAYER_ID")
            player_name = d.get("PLAYER_NAME", "")
            min_str = d.get("MIN") or "0"
            # MIN comes as "MM:SS" string
            minutes = self._parse_minutes(min_str)
            if minutes < 1:
                continue  # DNP

            pts = d.get("PTS") or 0
            reb = d.get("REB") or 0
            ast = d.get("AST") or 0

            actuals.append({
                "player_id": player_id,
                "player_name": player_name,
                "game_id": game_id,
                "game_date": game_date,
                "team_id": d.get("TEAM_ID"),
                "team_abbr": d.get("TEAM_ABBREVIATION", ""),
                "minutes_played": round(minutes, 1),
                "pts": pts,
                "reb": reb,
                "ast": ast,
                "stl": d.get("STL") or 0,
                "blk": d.get("BLK") or 0,
                "tov": d.get("TO") or 0,
                "fgm": d.get("FGM") or 0,
                "fga": d.get("FGA") or 0,
                "fg3m": d.get("FG3M") or 0,
                "fg3a": d.get("FG3A") or 0,
                "ftm": d.get("FTM") or 0,
                "fta": d.get("FTA") or 0,
                "plus_minus": d.get("PLUS_MINUS") or 0,
                "ts_pct": self._calc_ts(pts, d.get("FGA") or 0, d.get("FTA") or 0),
                "is_overtime": is_overtime,
                "source": "actuals_collector",
                "collected_at": utc_now(),
            })
        return actuals

    # ------------------------------------------------------------------ #
    #  Saving                                                              #
    # ------------------------------------------------------------------ #

    def _upsert_to_game_logs(self, actuals: list[dict]) -> None:
        """Insert actuals into game_logs so the model uses them next run."""
        from config import ACTUALS_CONFIG

        logs = []
        for a in actuals:
            min_played = a["minutes_played"]
            if min_played < 1:
                continue

            is_outlier = self._is_outlier(a)
            overtime_weight = ACTUALS_CONFIG["overtime_weight"] if a["is_overtime"] else 1.0
            outlier_weight = ACTUALS_CONFIG["outlier_weight"] if is_outlier else 1.0
            log_weight = round(overtime_weight * outlier_weight, 2)

            logs.append({
                "player_id": a["player_id"],
                "player_name": a["player_name"],
                "team_id": a["team_id"],
                "date": a["game_date"],
                "game_id": a["game_id"],
                "matchup": f"{a['team_abbr']} vs. ???",  # simplified
                "home_away": "home",  # unknown without additional data
                "opponent_abbr": "???",
                "win_loss": "W" if (a.get("plus_minus") or 0) > 0 else "L",
                "min": min_played,
                "pts": a["pts"], "reb": a["reb"], "ast": a["ast"],
                "stl": a["stl"], "blk": a["blk"], "tov": a["tov"],
                "fgm": a["fgm"], "fga": a["fga"],
                "fg3m": a["fg3m"], "fg3a": a["fg3a"],
                "ftm": a["ftm"], "fta": a["fta"],
                "plus_minus": a["plus_minus"],
                "ts_pct": a["ts_pct"],
                "source": "actuals_collector",
                "is_overtime": a["is_overtime"],
                "is_outlier": is_outlier,
                "log_weight": log_weight,
                "fetched_at": utc_now(),
            })

        if logs:
            self.game_logs_repo.bulk_upsert(logs)
            self.logger.info("Upserted %d actuals into game_logs", len(logs))

    def _save_projection_errors(self, actuals: list[dict], date: str | None = None) -> None:
        """Cross actuals with that day's projections to compute prediction error."""
        today = date or et_today()
        projections = self.projections_repo.get_by_date(today)
        proj_map: dict[tuple, dict] = {
            (p.get("player_id"), p.get("stat")): p for p in projections
        }

        errors = []
        for actual in actuals:
            pid = actual["player_id"]
            for stat in STATS:
                proj = proj_map.get((pid, stat))
                if not proj:
                    continue
                real_val = float(actual.get(stat, 0))
                proj_val = float(proj.get("projection", 0))
                if proj_val == 0:
                    continue
                error = real_val - proj_val
                error_pct = (error / proj_val) * 100

                errors.append({
                    "player_id": pid,
                    "player_name": actual["player_name"],
                    "game_date": today,
                    "game_id": actual["game_id"],
                    "stat": stat,
                    "projection": proj_val,
                    "actual": real_val,
                    "error": round(error, 2),
                    "error_pct": round(error_pct, 2),
                    "direction": "over" if error > 0 else "under",
                    "minutes_projected": proj.get("expected_min", 0),
                    "minutes_actual": actual["minutes_played"],
                    "minutes_error": round(actual["minutes_played"] - proj.get("expected_min", 0), 1),
                    "was_injury": proj.get("injury_status", "Active") != "Active",
                    "injury_status": proj.get("injury_status", "Active"),
                    "is_overtime": actual["is_overtime"],
                    "created_at": utc_now(),
                })

        if errors:
            self.errors_repo.upsert_many(errors)
            self.logger.info("Saved %d projection errors", len(errors))

    def _auto_settle_bets(self, actuals: list[dict], date: str | None = None) -> int:
        """Auto-call record_outcome for each player/stat from actuals."""
        tracker = ResultsTracker(self.db)
        settled = 0
        today = date or et_today()
        for actual in actuals:
            for stat in STATS:
                val = actual.get(stat)
                if val is None:
                    continue
                try:
                    results = tracker.record_outcome(
                        player_name=actual["player_name"],
                        stat=stat,
                        date=today,
                        actual_value=float(val),
                    )
                    if results:
                        settled += len(results)
                except Exception as exc:
                    self.logger.debug("Settle failed %s %s: %s", actual["player_name"], stat, exc)
        self.logger.info("Auto-settled %d bet outcomes", settled)
        return settled

    # ------------------------------------------------------------------ #
    #  Helpers                                                             #
    # ------------------------------------------------------------------ #

    def _is_outlier(self, actual: dict) -> bool:
        """Flag if any stat is > 2.5 std_dev from player's historical avg."""
        import numpy as np
        from config import ACTUALS_CONFIG
        threshold = ACTUALS_CONFIG["outlier_std_threshold"]
        pid = actual["player_id"]
        # Use game_logs_repo — get recent logs excluding actuals_collector entries
        logs = list(
            self.game_logs_repo.col.find(
                {"player_id": pid, "source": {"$ne": "actuals_collector"}},
                {"pts": 1, "reb": 1, "ast": 1},
            ).limit(20)
        )
        for stat in STATS:
            val = actual.get(stat, 0)
            vals = [l.get(stat, 0) for l in logs if l.get(stat) is not None]
            if len(vals) < 5:
                continue
            mean = float(np.mean(vals))
            std = float(np.std(vals))
            if std > 0 and abs(val - mean) / std > threshold:
                return True
        return False

    @staticmethod
    def _parse_minutes(min_str: str) -> float:
        """Parse 'MM:SS' or numeric string to float minutes."""
        try:
            if ":" in str(min_str):
                parts = str(min_str).split(":")
                return float(parts[0]) + float(parts[1]) / 60
            return float(min_str)
        except (ValueError, TypeError):
            return 0.0

    @staticmethod
    def _calc_ts(pts: int, fga: int, fta: int) -> float:
        denom = 2 * (fga + 0.44 * fta)
        return round(pts / denom, 4) if denom > 0 else 0.0

    @staticmethod
    def _detect_overtime(player_stats_rs: dict | None) -> bool:
        """Detect OT by checking if any player logged > 48 minutes."""
        if not player_stats_rs:
            return False
        headers = player_stats_rs.get("headers", [])
        rows = player_stats_rs.get("rowSet", [])
        try:
            min_idx = headers.index("MIN")
        except ValueError:
            return False
        for row in rows:
            min_str = row[min_idx] if min_idx < len(row) else None
            if min_str and ActualsCollector._parse_minutes(str(min_str)) > 48.0:
                return True
        return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    from db.db_schema import get_db
    from repositories import (
        ActualsRepository, GameLogsRepository, GamesRepository,
        ProjectionErrorsRepository, ProjectionsRepository,
    )

    db = get_db()
    collector = ActualsCollector(
        games_repo=GamesRepository(db),
        actuals_repo=ActualsRepository(db),
        game_logs_repo=GameLogsRepository(db),
        projections_repo=ProjectionsRepository(db),
        errors_repo=ProjectionErrorsRepository(db),
        db=db,
    )
    actuals = collector.fetch()
    print(f"Collected {len(actuals)} player actuals")
    for a in actuals[:5]:
        print(f"  {a['player_name']}: {a['pts']}pts {a['reb']}reb {a['ast']}ast ({a['minutes_played']} min)")
