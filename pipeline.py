import logging
import time
from typing import Callable

from analysis.claude_analyst import ClaudeAnalyst
from db.db_schema import get_db
from models.bias_corrector import BiasCorrector
from models.blowout_adjuster import BlowoutAdjuster
from models.minutes_adjuster import MinutesAdjuster
from models.prop_model import PropModel
from models.shooting_efficiency_adjuster import ShootingEfficiencyAdjuster
from models.value_detector import ValueBet, ValueDetector
from repositories import (
    GameLogsRepository,
    GamesRepository,
    InjuriesRepository,
    ProjectionsRepository,
    PropsRepository,
)
from scrapers.games_today import NBAApiGamesScraper
from scrapers.historical_loader import NBAApiHistoricalLoader
from scrapers.injuries_scraper import ESPNInjuriesScraper
from scrapers.props_scraper import OddsApiPropsScraper
from scrapers.schedule_utils import get_b2b_teams
from scrapers.spread_scraper import SpreadScraper
from utils import et_today, utc_now
from config import ACTUALS_CONFIG, BLOWOUT_CONFIG, MINUTES_CONFIG, SHOOTING_CONFIG

logger = logging.getLogger(__name__)

# Step names used in on_event dicts — UI depends on these strings
STEP_GAMES = "games"
STEP_PROPS = "props"
STEP_INJURIES = "injuries"
STEP_HISTORY = "historical_logs"
STEP_B2B = "b2b"
STEP_SPREAD = "spread"
STEP_INJURY_GATE = "injury_gate"
STEP_MODEL = "model"
STEP_CLAUDE = "claude"
STEP_DONE = "done"


class DailyPipeline:
    def __init__(self, on_event: Callable[[dict], None] | None = None):
        self._on_event = on_event  # optional UI callback — None = headless mode

        db = get_db()
        self.games_repo = GamesRepository(db)
        self.props_repo = PropsRepository(db)
        self.injuries_repo = InjuriesRepository(db)
        self.game_logs_repo = GameLogsRepository(db)
        self.projections_repo = ProjectionsRepository(db)

        self.games_scraper = NBAApiGamesScraper(self.games_repo)
        self.props_scraper = OddsApiPropsScraper(self.props_repo)
        self.injuries_scraper = ESPNInjuriesScraper(self.injuries_repo)
        self.historical_loader = NBAApiHistoricalLoader(self.game_logs_repo, self.games_repo)
        self.spread_scraper = SpreadScraper(self.props_repo)

        self.blowout_adjuster = BlowoutAdjuster(BLOWOUT_CONFIG)
        self.prop_model = PropModel(
            self.game_logs_repo,
            self.injuries_repo,
            minutes_adjuster=MinutesAdjuster(MINUTES_CONFIG),
            shooting_adjuster=ShootingEfficiencyAdjuster(SHOOTING_CONFIG),
            bias_corrector=BiasCorrector(db, ACTUALS_CONFIG),
            blowout_adjuster=self.blowout_adjuster,
        )
        self.value_detector = ValueDetector()
        self.claude_analyst = ClaudeAnalyst()

        self._t0 = 0.0

    # ------------------------------------------------------------------ #
    #  Public                                                              #
    # ------------------------------------------------------------------ #

    def run(self) -> dict:
        self._t0 = time.time()
        logger.info("=== DailyPipeline starting ===")

        # — Fase 1: datos del día —
        games = self._step(STEP_GAMES, "Fetching today's games from NBA API...", self.games_scraper.fetch)
        if not games:
            self._emit(STEP_DONE, "error", "No games today — pipeline stopped early")
            logger.warning("No games today — pipeline stopping early")
            return {"games": [], "props": [], "injuries": [], "game_logs": [],
                    "b2b_teams": set(), "value_bets": [], "narratives": {}}

        props = self._step(STEP_PROPS, "Fetching player props from The Odds API...", self.props_scraper.fetch)
        injuries = self._step(STEP_INJURIES, "Loading injury report from ESPN...", self.injuries_scraper.fetch)

        # — Fase 2: histórico y contexto —
        game_logs = self._step(STEP_HISTORY, "Loading historical game logs...", self.historical_loader.fetch)
        b2b_teams = self._step(STEP_B2B, "Detecting back-to-back teams...", lambda: get_b2b_teams(games)) or set()

        # — Fase 3: proyecciones y value bets —
        analysis_result = self._step(
            STEP_MODEL, "Running projection model + value detection...",
            lambda: self._run_analysis(games, props, b2b_teams),
        ) or ([], {})
        value_bets, narratives = analysis_result if isinstance(analysis_result, tuple) else (analysis_result, {})

        elapsed = round(time.time() - self._t0, 1)
        summary = f"Pipeline complete in {elapsed}s — {len(value_bets)} value bets found"
        logger.info("=== %s ===", summary)
        self._emit(STEP_DONE, "done", summary, {
            "elapsed": elapsed, "games": len(games), "props": len(props),
            "injuries": len(injuries), "game_logs": len(game_logs),
            "value_bets": len(value_bets),
        })

        return {
            "games": games, "props": props, "injuries": injuries,
            "game_logs": game_logs, "b2b_teams": b2b_teams,
            "value_bets": value_bets, "narratives": narratives,
        }

    # ------------------------------------------------------------------ #
    #  Event emission                                                      #
    # ------------------------------------------------------------------ #

    def _emit(self, step: str, status: str, msg: str, data: dict | None = None) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event({
                "step": step,
                "status": status,   # "start" | "progress" | "done" | "error"
                "msg": msg,
                "data": data or {},
                "ts": time.time(),
            })
        except Exception:
            pass  # UI errors never crash the pipeline

    def _step(self, name: str, start_msg: str, fn: Callable):
        self._emit(name, "start", start_msg)
        t = time.time()
        try:
            result = fn()
            elapsed = round(time.time() - t, 1)
            count = len(result) if hasattr(result, "__len__") else ""
            done_msg = f"{start_msg.split('...')[0]} — done ({elapsed}s)"
            if count != "":
                done_msg += f" [{count}]"
            self._emit(name, "done", done_msg, {"elapsed": elapsed, "count": count})
            return result
        except Exception:
            logger.exception("Pipeline step '%s' failed", name)
            self._emit(name, "error", f"{name} failed — check logs", {"elapsed": round(time.time() - t, 1)})
            return []

    # ------------------------------------------------------------------ #
    #  Fase 3 internals                                                    #
    # ------------------------------------------------------------------ #

    def _run_analysis(self, games: list[dict], props: list[dict], b2b_teams: set[int]):
        opponent_map: dict[int, str] = {}
        for g in games:
            opponent_map[g["home_team_id"]] = g["away_team_abbr"]
            opponent_map[g["away_team_id"]] = g["home_team_abbr"]

        # ── Fetch spreads for blowout detection ────────────────────────
        self._emit(STEP_SPREAD, "start", "Fetching game spreads from The Odds API...")
        try:
            spread_map = self.spread_scraper.fetch(games)
            game_context_map = self.blowout_adjuster.build_context_map(games, spread_map)
            n_blowout = sum(
                1 for ctx in game_context_map.values()
                if ctx.get("game_class", "competitive") != "competitive"
            )
            self._emit(STEP_SPREAD, "done",
                       f"Spreads loaded — {len(spread_map)}/{len(games)} games"
                       + (f" | {n_blowout} teams with BLOWOUT_RISK" if n_blowout else ""),
                       {"spread_count": len(spread_map), "blowout_teams": n_blowout})
        except Exception:
            logger.warning("Spread fetch failed — blowout filter disabled for this run")
            game_context_map = {}
            self._emit(STEP_SPREAD, "error", "Spread fetch failed — blowout filter disabled")

        players = self._resolve_players(props, opponent_map)
        if not players:
            logger.warning("Could not resolve any player IDs from props")
            return [], {}

        # ── InjuryGate: pre-filter OUT players before model runs ────────
        self._emit(STEP_INJURY_GATE, "start", f"Screening {len(players)} players for injury status...")
        players, blocked = self._screen_injuries(players)
        self._emit(STEP_INJURY_GATE, "done",
                   f"InjuryGate: {len(players)} cleared · {len(blocked)} blocked",
                   {"cleared": len(players), "blocked": len(blocked),
                    "blocked_names": [b[1] for b in blocked]})
        if not players:
            logger.warning("All players blocked by InjuryGate — no projections to run")
            return [], {}

        self._emit(STEP_MODEL, "progress", f"Projecting {len(players)} players...")
        projections = self.prop_model.project_all(
            players, opponent_map, b2b_teams, game_context_map
        )
        self._save_projections(projections)

        props_by_player = self._index_props_by_player(props)
        all_value_bets: list[ValueBet] = []
        for proj in projections:
            bets = self.value_detector.detect(proj, props_by_player.get(proj.player_id, []))
            all_value_bets.extend(bets)

        all_value_bets = self._deduplicate_bets(all_value_bets)
        self._emit(STEP_MODEL, "done", f"Model done — {len(all_value_bets)} value bets detected",
                   {"value_bets": len(all_value_bets), "projections": len(projections)})
        logger.info("Detected %d value bets across %d projections", len(all_value_bets), len(projections))

        narratives: dict[str, str] = {}
        if all_value_bets:
            self._emit(STEP_CLAUDE, "start", f"Sending {len(all_value_bets)} bets to Claude API...")
            logs_by_player = {p_id: self.game_logs_repo.get_recent(p_id, n=5) for p_id, _, _ in players}
            narratives = self.claude_analyst.analyze_batch(all_value_bets, logs_by_player)
            for bet in all_value_bets:
                key = f"{bet.player_name}|{bet.stat}"
                bet.__dict__["narrative"] = narratives.get(key, "")
            self._emit(STEP_CLAUDE, "done", "Claude analysis complete")

        self._save_value_bets(all_value_bets)
        return all_value_bets, narratives

    def _save_value_bets(self, bets: list) -> None:
        from results_tracker import ResultsTracker
        from models.kelly import bet_amount
        from config import BANKROLL
        tracker = ResultsTracker(get_db())
        today = et_today()
        for bet in bets:
            self.projections_repo.upsert({
                "player_id": bet.player_id, "player_name": bet.player_name,
                "date": today, "stat": bet.stat, "projection": bet.projection,
                "std": bet.std, "confidence": bet.confidence, "b2b": bet.b2b,
                "matchup_adj": 0, "injury_status": bet.injury_status,
                "line": bet.line, "side": bet.side, "odds": bet.odds,
                "edge": bet.edge, "our_prob": bet.our_prob, "kelly_pct": bet.kelly_pct,
                "opponent_abbr": bet.opponent_abbr,
                "narrative": bet.__dict__.get("narrative", ""),
                "role": bet.__dict__.get("role", "unknown"),
                "expected_min": bet.__dict__.get("expected_min", 0.0),
                "streak_class": bet.__dict__.get("streak_class", "normal"),
                "ts_deviation": bet.__dict__.get("ts_deviation", 0.0),
                "game_class": bet.__dict__.get("game_class", "competitive"),
                "blowout_adj_pct": bet.__dict__.get("blowout_adj_pct", 0.0),
                "updated_at": utc_now(),
            })
            # Auto-log to results so auto-settle can work at 11PM
            try:
                amount = bet_amount(bet.our_prob, bet.odds, BANKROLL)
                tracker.log_bet(
                    player_name=bet.player_name,
                    stat=bet.stat,
                    line=bet.line,
                    side=bet.side,
                    odds=bet.odds,
                    kelly_pct=bet.kelly_pct,
                    amount=amount,
                    date=today,
                )
            except Exception:
                logger.debug("log_bet failed for %s %s — skipping", bet.player_name, bet.stat)

    def _resolve_players(self, props, opponent_map):
        seen_names: set[str] = set()
        players: list[tuple[int, str, int]] = []
        for prop in props:
            name = prop.get("player", "")
            if not name or name in seen_names:
                continue
            seen_names.add(name)
            player_id = self.game_logs_repo.find_player_id_by_name(name)
            if not player_id:
                continue
            recent = self.game_logs_repo.get_recent(player_id, n=1)
            team_id = recent[0].get("team_id") if recent else None
            if team_id and team_id in opponent_map:
                players.append((player_id, name, team_id))
        return players

    def _screen_injuries(self, players: list[tuple]) -> tuple[list, list]:
        """
        Pre-filter players by injury status before the model runs.
        Blocked players are logged and excluded from projections.
        Returns (cleared_players, blocked_players).
        blocked entries are (player_id, name, team_id, status) tuples.
        """
        from config import INJURY_OUT_STATUSES
        cleared, blocked = [], []
        for player_id, name, team_id in players:
            status = self.injuries_repo.get_player_status(name)
            normalized = status.strip().lower()
            if any(s in normalized for s in INJURY_OUT_STATUSES):
                logger.info("InjuryGate: blocking %s (status=%r)", name, status)
                blocked.append((player_id, name, team_id, status))
            else:
                cleared.append((player_id, name, team_id))
        return cleared, blocked

    def _index_props_by_player(self, props):
        index: dict[int, list[dict]] = {}
        for prop in props:
            pid = self.game_logs_repo.find_player_id_by_name(prop.get("player", ""))
            if pid:
                index.setdefault(pid, []).append(prop)
        return index

    def _save_projections(self, projections) -> None:
        today = et_today()
        for proj in projections:
            self.projections_repo.upsert({
                "player_id": proj.player_id, "player_name": proj.player_name,
                "date": today, "stat": proj.stat, "projection": proj.projection,
                "std": proj.std, "confidence": proj.confidence, "n_games": proj.n_games,
                "b2b": proj.b2b, "matchup_adj": proj.matchup_adj,
                "injury_status": proj.injury_status,
                "role": proj.role, "expected_min": proj.expected_min,
                "avg_min_l10": proj.avg_min_l10,
                "streak_class": proj.streak_class, "ts_deviation": proj.ts_deviation,
                "updated_at": utc_now(),
            })

    @staticmethod
    def _deduplicate_bets(bets):
        """Keep 1 bet per (player_id, stat, side) — highest edge wins.
        This eliminates multiple lines for the same player/stat/side
        (e.g. SGA pts Under at 24.5, 25.5, 26.5... → 1 optimal line).
        """
        best: dict[tuple, ValueBet] = {}
        for bet in bets:
            key = (bet.player_id, bet.stat, bet.side)  # no line in key
            if key not in best or bet.edge > best[key].edge:
                best[key] = bet
        return list(best.values())
