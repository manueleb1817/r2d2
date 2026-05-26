import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from bot.formatter import format_no_bets, format_player_projection, format_summary_header, format_value_bet
from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, EDGE_THRESHOLD
from db.db_schema import get_db
from repositories.game_logs import GameLogsRepository
from repositories.games import GamesRepository
from repositories.projections import ProjectionsRepository
from results_tracker import ResultsTracker

logger = logging.getLogger(__name__)

MAX_MSG_LEN = 4000


def _get_repos():
    db = get_db()
    return (
        GamesRepository(db),
        ProjectionsRepository(db),
        GameLogsRepository(db),
        ResultsTracker(db),
    )


def _all_value_bets(proj_repo: ProjectionsRepository) -> list[dict]:
    projs = proj_repo.get_today()
    bets = [p for p in projs if p.get("edge", 0) >= EDGE_THRESHOLD]
    return sorted(bets, key=lambda b: b.get("edge", 0), reverse=True)


def _bets_for_game(bets: list[dict], away: str, home: str) -> list[dict]:
    """Filter bets where the player's opponent is either team in this matchup."""
    teams = {away.upper(), home.upper()}
    return [b for b in bets if b.get("opponent_abbr", "").upper() in teams]


async def hoy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    games_repo, proj_repo, _, _ = _get_repos()
    games = games_repo.get_today()

    if not games:
        await update.message.reply_text("No hay partidos NBA hoy.")
        return

    value_bets = _all_value_bets(proj_repo)

    if len(games) == 1:
        # Un solo partido — ir directo al reporte sin menú
        await _send_game_bets(update.message, games[0], value_bets)
        return

    # Varios partidos — mostrar menú de selección
    keyboard = []
    for g in games:
        away = g.get("away_team_abbr", "?")
        home = g.get("home_team_abbr", "?")
        n_bets = len(_bets_for_game(value_bets, away, home))
        label = f"{away} @ {home}  ({n_bets} bets)"
        callback = f"game_{away}_{home}"
        keyboard.append([InlineKeyboardButton(label, callback_data=callback)])

    keyboard.append([InlineKeyboardButton("🏀 Todos los partidos", callback_data="game_ALL")])

    await update.message.reply_text(
        f"<b>Selecciona el partido:</b>\n{len(games)} partidos hoy | {len(value_bets)} value bets total",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def game_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    games_repo, proj_repo, _, _ = _get_repos()
    games = games_repo.get_today()
    value_bets = _all_value_bets(proj_repo)

    data = query.data  # "game_CLE_DET" o "game_ALL"

    if data == "game_ALL":
        filtered = value_bets
        title = "Todos los partidos"
    else:
        _, away, home = data.split("_", 2)
        filtered = _bets_for_game(value_bets, away, home)
        title = f"{away} @ {home}"

    if not filtered:
        await query.message.reply_text(f"No hay value bets para <b>{title}</b>.", parse_mode=ParseMode.HTML)
        return

    header = f"🏀 <b>{title}</b> — {len(filtered)} value bets\n{'─' * 32}"
    await query.message.reply_text(header, parse_mode=ParseMode.HTML)
    await _send_bets_paginated(query.message, filtered)


async def _send_game_bets(message, game: dict, value_bets: list[dict]) -> None:
    away = game.get("away_team_abbr", "?")
    home = game.get("home_team_abbr", "?")
    filtered = _bets_for_game(value_bets, away, home)

    if not filtered:
        await message.reply_text(format_no_bets(), parse_mode=ParseMode.HTML)
        return

    header = format_summary_header(len(filtered), 1)
    await message.reply_text(header, parse_mode=ParseMode.HTML)
    await _send_bets_paginated(message, filtered)


async def _send_bets_paginated(message, bets: list[dict]) -> None:
    buffer = ""
    for bet_dict in bets:
        narrative = bet_dict.get("narrative", "")
        msg = format_value_bet(_DictBet(bet_dict), narrative) + "\n\n"
        if len(buffer) + len(msg) > MAX_MSG_LEN:
            await message.reply_text(buffer.strip(), parse_mode=ParseMode.HTML)
            buffer = ""
        buffer += msg
    if buffer.strip():
        await message.reply_text(buffer.strip(), parse_mode=ParseMode.HTML)


async def jugador(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Uso: /jugador <nombre>\nEjemplo: /jugador Donovan Mitchell")
        return

    name = " ".join(context.args)
    _, proj_repo, _, _ = _get_repos()
    projections = proj_repo.get_today()
    player_projs = [p for p in projections if name.lower() in p.get("player_name", "").lower()]

    msg = format_player_projection(player_projs, name)
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML)


async def bankroll(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, _, _, tracker = _get_repos()
    summary = tracker.get_summary()
    msg = (
        f"💰 <b>Bankroll Summary</b>\n"
        f"Bankroll inicial: ${summary['initial_bankroll']:.2f}\n"
        f"Apuestas registradas: {summary['total_bets']}\n"
        f"Ganadas: {summary['wins']} | Perdidas: {summary['losses']}\n"
        f"ROI: <b>{summary['roi_pct']:.1f}%</b>\n"
        f"P&L neto: <b>${summary['net_pnl']:.2f}</b>"
    )
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML)


class _DictBet:
    def __init__(self, d: dict):
        self.__dict__.update(d)

    def __getattr__(self, item):
        return self.__dict__.get(item, "")


def send_report(value_bets: list, narratives: dict, games: list,
                report_type: str = "accionable") -> None:
    import asyncio
    asyncio.run(_send_report_async(value_bets, narratives, games, report_type))


async def _send_report_async(value_bets: list, narratives: dict, games: list,
                              report_type: str = "accionable") -> None:
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Telegram not configured — skipping send")
        return

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    async with app:
        if len(games) > 1:
            # Multiple games — send game selector
            keyboard = []
            for g in games:
                away = g.get("away_team_abbr", "?")
                home = g.get("home_team_abbr", "?")
                bets_count = len([b for b in value_bets
                                  if b.opponent_abbr.upper() in {away.upper(), home.upper()}])
                keyboard.append([InlineKeyboardButton(
                    f"{away} @ {home}  ({bets_count} bets)",
                    callback_data=f"game_{away}_{home}",
                )])
            keyboard.append([InlineKeyboardButton("🏀 Todos", callback_data="game_ALL")])
            tipo_label = "📋 PRELIMINAR (9AM)" if report_type == "preliminar" else "✅ ACCIONABLE (6PM)"
            nota = "\n⚠️ No apostar hasta 6PM" if report_type == "preliminar" else ""
            await app.bot.send_message(
                TELEGRAM_CHAT_ID,
                f"🏀 <b>NBA Props — {tipo_label}</b>\n"
                f"{len(games)} partidos | {len(value_bets)} value bets{nota}\n\n"
                f"Elige un partido:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        else:
            # Single game — send directly
            header = format_summary_header(len(value_bets), len(games), report_type)
            await app.bot.send_message(TELEGRAM_CHAT_ID, header, parse_mode=ParseMode.HTML)
            buffer = ""
            for bet in value_bets:
                key = f"{bet.player_name}|{bet.stat}"
                narrative = narratives.get(key, "")
                msg = format_value_bet(bet, narrative) + "\n\n"
                if len(buffer) + len(msg) > MAX_MSG_LEN:
                    await app.bot.send_message(TELEGRAM_CHAT_ID, buffer.strip(), parse_mode=ParseMode.HTML)
                    buffer = ""
                buffer += msg
            if buffer.strip():
                await app.bot.send_message(TELEGRAM_CHAT_ID, buffer.strip(), parse_mode=ParseMode.HTML)


# ------------------------------------------------------------------ #
#  Alert helpers (called by scheduler on job failures)               #
# ------------------------------------------------------------------ #

_ALERT_EMOJIS = {"error": "🚨", "warning": "⚠️", "info": "ℹ️"}


def send_alert(message: str, alert_type: str = "error") -> None:
    """Send a pipeline alert to Telegram. Fire-and-forget; never raises."""
    from config import ALERTING_CONFIG
    if not ALERTING_CONFIG.get("enabled", True):
        return
    emoji = _ALERT_EMOJIS.get(alert_type, "🔔")
    text = f"{emoji} <b>NBA Props Alert</b>\n{message}"
    try:
        import asyncio
        asyncio.run(_send_alert_async(text))
    except Exception:
        logger.debug("send_alert failed — swallowed", exc_info=True)


async def _send_alert_async(text: str) -> None:
    from telegram import Bot
    bot = Bot(token=TELEGRAM_TOKEN)
    await bot.send_message(TELEGRAM_CHAT_ID, text, parse_mode=ParseMode.HTML)


def run_bot() -> None:
    if not TELEGRAM_TOKEN:
        raise ValueError("TELEGRAM_TOKEN not set in .env")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("hoy", hoy))
    app.add_handler(CommandHandler("jugador", jugador))
    app.add_handler(CommandHandler("bankroll", bankroll))
    app.add_handler(CallbackQueryHandler(game_selected, pattern=r"^game_"))

    logger.info("Bot running — commands: /hoy /jugador /bankroll")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    # Run from project root: python -m bot.telegram_bot
    run_bot()
