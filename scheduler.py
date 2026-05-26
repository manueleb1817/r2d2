import logging
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

import httpx
from apscheduler.schedulers.blocking import BlockingScheduler

from bot.telegram_bot import send_alert, send_report
from config import ACTUALS_CONFIG, INJURY_OUT_STATUSES
from db.db_schema import get_db, setup_collections
from models.bias_corrector import BiasCorrector
from pipeline import DailyPipeline
from repositories import (
    ActualsRepository,
    GameLogsRepository,
    GamesRepository,
    InjuriesRepository,
    ProjectionErrorsRepository,
    ProjectionsRepository,
)
from scrapers.actuals_collector import ActualsCollector
from scrapers.injuries_scraper import ESPNInjuriesScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

# Puerto que Render asigna via env var PORT (default 8080 para local)
PORT = int(os.getenv("PORT", "8080"))
# URL pública del servicio en Render — se configura como env var en el dashboard
# Ejemplo: https://nba-props-scheduler.onrender.com
RENDER_URL = os.getenv("RENDER_EXTERNAL_URL", "")


# ------------------------------------------------------------------ #
#  Health check server (hilo separado)                               #
# ------------------------------------------------------------------ #

class _PingHandler(BaseHTTPRequestHandler):
    """Servidor HTTP mínimo — solo responde /ping y /health."""

    def do_GET(self):  # noqa: N802
        if self.path in ("/ping", "/health", "/"):
            body = b"OK"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt, *args):  # silenciar logs de cada request
        pass


def _start_health_server() -> None:
    """Lanza el servidor HTTP en un daemon thread — muere cuando muere el proceso principal."""
    server = HTTPServer(("0.0.0.0", PORT), _PingHandler)
    logger.info("Health server listening on port %d", PORT)
    server.serve_forever()


def _self_ping() -> None:
    """Job de APScheduler — hace GET /ping a la propia URL para evitar freeze de Render."""
    if not RENDER_URL:
        logger.debug("RENDER_EXTERNAL_URL not set — self-ping skipped (local mode)")
        return
    url = f"{RENDER_URL.rstrip('/')}/ping"
    try:
        resp = httpx.get(url, timeout=10)
        logger.debug("Self-ping %s → %d", url, resp.status_code)
    except Exception as exc:
        logger.warning("Self-ping failed: %s", exc)


def _check_invalidations(db, today: str) -> list[str]:
    """
    Compare current injury statuses against players projected as Active at 9AM.
    Returns player names that have gone Active → OUT since the morning run.
    Called before evening_run re-pipeline so bets can be voided.
    """
    proj_repo = ProjectionsRepository(db)
    injuries_repo = InjuriesRepository(db)

    today_projections = proj_repo.get_by_date(today)
    # Only players projected as Active in the morning run
    active_projected = {
        p["player_name"]
        for p in today_projections
        if (p.get("injury_status") or "Active") == "Active"
    }

    invalidated = []
    for name in active_projected:
        current_status = injuries_repo.get_player_status(name)
        normalized = current_status.strip().lower()
        if any(s in normalized for s in INJURY_OUT_STATUSES):
            invalidated.append(name)
    return invalidated


def morning_run() -> None:
    """9AM ET — full pipeline run + Telegram report."""
    logger.info("=== Morning run (9AM ET) ===")
    try:
        setup_collections()
        pipeline = DailyPipeline()
        result = pipeline.run()
        value_bets = result["value_bets"]
        narratives = result["narratives"]
        games = result["games"]
        if value_bets:
            send_report(value_bets, narratives, games, report_type="preliminar")
        else:
            logger.info("No value bets — skipping Telegram send")
    except Exception:
        logger.exception("Morning run failed")
        try:
            send_alert("❌ <b>Morning run failed</b> (9AM)\nCheck scheduler logs for traceback.", "error")
        except Exception:
            pass


def evening_run() -> None:
    """6PM ET — re-scrape injuries + re-run analysis only."""
    logger.info("=== Evening run (6PM ET) ===")
    try:
        db = get_db()

        from utils import et_today
        from results_tracker import ResultsTracker
        today = et_today()

        # Refresh injury report (post official 5PM ET report)
        injuries_scraper = ESPNInjuriesScraper(InjuriesRepository(db))
        injuries_scraper.fetch()

        # Detect 9AM→6PM invalidations: players who went Active → OUT
        invalidated = _check_invalidations(db, today)
        if invalidated:
            logger.info("InjuryGate invalidations detected: %s", invalidated)
            tracker = ResultsTracker(db)
            for name in invalidated:
                try:
                    n_voided = tracker.void_player_bets(name, today)
                    logger.info("Voided %d bets for %s", n_voided, name)
                except Exception:
                    logger.warning("Could not void bets for %s", name, exc_info=True)
            try:
                names_str = ", ".join(invalidated)
                send_alert(
                    f"⚠️ <b>Injury update — bets voided</b>\n"
                    f"Players now OUT (late scratch): {names_str}",
                    "warning",
                )
            except Exception:
                pass

        # Re-run full pipeline so projections reflect updated injury data
        pipeline = DailyPipeline()
        result = pipeline.run()
        value_bets = result["value_bets"]
        narratives = result["narratives"]
        games = result["games"]

        if value_bets:
            send_report(value_bets, narratives, games, report_type="accionable")
        else:
            logger.info("No value bets — skipping Telegram send")
    except Exception:
        logger.exception("Evening run failed")
        try:
            send_alert("❌ <b>Evening run failed</b> (6PM)\nCheck scheduler logs for traceback.", "error")
        except Exception:
            pass


def actuals_run() -> None:
    """11PM ET — collect real box scores, settle bets, detect biases."""
    logger.info("=== Actuals run (11PM ET) ===")
    try:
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

        if not actuals:
            logger.warning("No actuals collected — games may not have finished")
            return

        # Bias summary after collection
        corrector = BiasCorrector(db, ACTUALS_CONFIG)
        biases = corrector.get_summary()
        active_biases = [b for b in biases if b["bias"] != "neutral"]

        # Telegram summary
        n_actuals = len({a["player_name"] for a in actuals})
        wins = sum(1 for a in actuals
                   if a.get("plus_minus", 0) is not None and (a.get("plus_minus") or 0) > 0)
        msg = (
            f"📊 <b>Actuals collected — {len(actuals)} player lines</b>\n"
            f"Bets auto-settled ✓\n"
        )
        if active_biases:
            msg += f"\n🔍 <b>Biases detected ({len(active_biases)}):</b>\n"
            for b in active_biases[:5]:
                direction = "⬆️ underestimates" if b["bias"] == "under" else "⬇️ overestimates"
                msg += (f"  {b['_id']['player_name']} {b['_id']['stat']}: "
                        f"{direction} avg {abs(b['avg_error_pct']):.1f}%\n")

        from telegram import Bot
        from telegram.constants import ParseMode
        from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
        import asyncio
        async def _send():
            bot = Bot(token=TELEGRAM_TOKEN)
            await bot.send_message(TELEGRAM_CHAT_ID, msg, parse_mode=ParseMode.HTML)
        asyncio.run(_send())

    except Exception:
        logger.exception("Actuals run failed")
        try:
            send_alert("❌ <b>Actuals run failed</b> (11PM)\nCheck scheduler logs for traceback.", "error")
        except Exception:
            pass


def main() -> None:
    # Health server en thread daemon (necesario para Render web service)
    t = threading.Thread(target=_start_health_server, daemon=True)
    t.start()

    scheduler = BlockingScheduler(timezone=ET)
    scheduler.add_job(morning_run,  "cron",     hour=9,  minute=0,  id="morning")
    scheduler.add_job(evening_run,  "cron",     hour=18, minute=0,  id="evening")
    scheduler.add_job(actuals_run,  "cron",     hour=23, minute=0,  id="actuals")
    # Self-ping cada 10 minutos para evitar el freeze de Render (timeout = 15min)
    scheduler.add_job(_self_ping,   "interval", minutes=10,          id="ping")

    logger.info("Scheduler started — 9AM / 6PM / 11PM ET | self-ping every 10min")
    logger.info("Health server: http://0.0.0.0:%d/ping", PORT)
    if RENDER_URL:
        logger.info("Render URL: %s", RENDER_URL)
    logger.info("Next morning run: %s", scheduler.get_job("morning").next_run_time)
    logger.info("Next evening run: %s", scheduler.get_job("evening").next_run_time)
    logger.info("Next actuals run: %s", scheduler.get_job("actuals").next_run_time)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped")


if __name__ == "__main__":
    main()
