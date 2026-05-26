from config import BANKROLL
from models.kelly import bet_amount

STAT_LABELS = {"pts": "Puntos", "reb": "Rebotes", "ast": "Asistencias"}


def format_value_bet(bet, narrative: str = "") -> str:
    stat_label = STAT_LABELS.get(bet.stat, bet.stat)
    amount = bet_amount(bet.our_prob, bet.odds, BANKROLL)
    rec = "✅ BET" if bet.confidence >= 6 else "⚠️ PASS (baja confianza)"
    b2b_flag = " | ⚡ B2B" if getattr(bet, "b2b", False) else ""
    analysis = f"\n📝 {narrative}" if narrative else ""

    # Blowout / context badges
    game_class = getattr(bet, "game_class", "competitive")
    blowout_adj = getattr(bet, "blowout_adj_pct", 0.0)
    blowout_flag = ""
    if game_class == "massacre_risk":
        blowout_flag = " | 🔴 MASSACRE RISK"
    elif game_class == "blowout_risk":
        pct_str = f" {blowout_adj:+.1f}%" if blowout_adj else ""
        blowout_flag = f" | ⚠️ BLOWOUT RISK{pct_str}"
    elif game_class == "comfortable":
        blowout_flag = " | 🟡 SPREAD ALTO"

    # Shooting streak badge
    streak = getattr(bet, "streak_class", "normal")
    streak_flag = ""
    if streak == "hot_streak":
        streak_flag = " | 🔥 HOT"
    elif streak == "slump":
        streak_flag = " | 🥶 SLUMP"
    elif streak == "cold_streak":
        streak_flag = " | ❄️ COLD"

    return (
        f"🏀 <b>{bet.player_name}</b> — vs {bet.opponent_abbr}"
        f"{b2b_flag}{blowout_flag}{streak_flag}\n"
        f"📊 <b>{bet.side} {bet.line}</b> {stat_label}\n"
        f"🎯 Proyección: <b>{bet.projection}</b> | Línea: {bet.line}\n"
        f"💰 Edge: <b>{bet.edge * 100:.1f}%</b> | Odds: {bet.odds}\n"
        f"⚠️ Confianza: <b>{bet.confidence}/10</b>{analysis}\n"
        f"{rec} | Kelly: {bet.kelly_pct * 100:.1f}% (${amount})"
    )


def format_summary_header(n_bets: int, n_games: int,
                          report_type: str = "accionable") -> str:
    if report_type == "preliminar":
        label = "📋 <b>NBA Props — PRELIMINAR (9AM)</b>"
        note = "⚠️ <i>Orientación del día — NO apostar hasta el reporte de 6PM</i>"
    else:
        label = "✅ <b>NBA Props — ACCIONABLE (6PM)</b>"
        note = "💡 <i>Injury report post-warmup confirmado — estos son los BETs del día</i>"
    return (
        f"{label}\n"
        f"Partidos hoy: {n_games} | Value bets: {n_bets}\n"
        f"{note}\n"
        f"{'─' * 32}"
    )


def format_no_bets() -> str:
    return "🏀 <b>NBA Props — Reporte del día</b>\n\nNo se detectaron value bets hoy."


def format_player_projection(projections: list[dict], player_name: str) -> str:
    if not projections:
        return f"No encontré proyecciones para <b>{player_name}</b> hoy."

    lines = [f"🏀 <b>{player_name}</b>\n"]
    for p in projections:
        stat = STAT_LABELS.get(p["stat"], p["stat"])
        b2b = " ⚡B2B" if p.get("b2b") else ""
        lines.append(
            f"  {stat}: <b>{p['projection']}</b> ± {p['std']} "
            f"(conf {p['confidence']}/10){b2b}"
        )
    return "\n".join(lines)
