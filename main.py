import argparse
import io
import logging
import sys

from config import BANKROLL
from db.db_schema import setup_collections
from models.kelly import bet_amount
from pipeline import DailyPipeline

STAT_LABELS = {"pts": "Puntos", "reb": "Rebotes", "ast": "Asistencias"}


def headless(game_date: str | None = None) -> None:
    """Run the pipeline without UI — output to stdout + Telegram."""
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    setup_collections()
    kwargs = {}
    if game_date:
        kwargs["game_date"] = game_date

    pipeline = DailyPipeline()
    result = pipeline.run()

    games     = result["games"]
    props     = result["props"]
    injuries  = result["injuries"]
    game_logs = result["game_logs"]
    b2b_teams = result["b2b_teams"]
    value_bets = result["value_bets"]

    print("\n" + "=" * 60)
    print("NBA PROPS ANALYZER — Reporte del día")
    print("=" * 60)

    print(f"\nJuegos hoy: {len(games)}")
    for g in games:
        b2b = " ⚠ B2B" if g.get("home_team_id") in b2b_teams or g.get("away_team_id") in b2b_teams else ""
        print(f"  {g['away_team_abbr']} @ {g['home_team_abbr']}  [{g['status']}]{b2b}")

    players_with_props = {p["player"] for p in props}
    out_count = sum(1 for i in injuries if i.get("status") == "Out")
    print(f"\nProps:    {len(players_with_props)} jugadores")
    print(f"Injuries: {out_count} Out")
    print(f"Logs:     {len(game_logs)} actualizados")
    print(f"B2B:      {b2b_teams or 'ninguno'}")

    print(f"\n{'=' * 60}")
    print(f"VALUE BETS: {len(value_bets)}")
    print("=" * 60)

    if not value_bets:
        print("  No se detectaron value bets hoy.")
    else:
        for bet in sorted(value_bets, key=lambda b: b.edge, reverse=True):
            stat_label = STAT_LABELS.get(bet.stat, bet.stat)
            amount = bet_amount(bet.our_prob, bet.odds, BANKROLL)
            narrative = bet.__dict__.get("narrative", "")
            print(f"""
🏀 {bet.player_name} — vs {bet.opponent_abbr}
📊 {bet.side} {bet.line} {stat_label}
🎯 Proyección: {bet.projection} | Línea: {bet.line}
💰 Edge: {bet.edge * 100:.1f}% | Odds: {bet.odds}
⚠  Confianza: {bet.confidence}/10 | Kelly: {bet.kelly_pct * 100:.1f}% (${amount})
📝 {narrative}
✅ {'BET' if bet.confidence >= 6 else 'PASS (baja confianza)'}""")


def _is_interactive() -> bool:
    """True when run directly by a human (not from scheduler or CI)."""
    import sys
    return sys.stdin.isatty()


def _launch_ui(game_date: str | None = None) -> None:
    """Open the TUI in a new Windows Terminal window, then exit this process."""
    import subprocess, sys, os
    script = os.path.abspath(__file__)
    cmd = f'python "{script}" --ui-internal' + (f' --date {game_date}' if game_date else '')
    # Try Windows Terminal first, fall back to running in-place
    try:
        subprocess.Popen(
            ["wt", "-w", "new", "--title", "NBA Props Analyzer", "cmd", "/k", cmd],
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except FileNotFoundError:
        # wt not available — run TUI in current terminal
        from ui.app import run_ui
        run_ui(game_date=game_date)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="NBA Props Analyzer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py              Run pipeline headless (logs + Telegram)
  python main.py --ui         Open the terminal UI
  python main.py --ui --date 05/17/2026   Analyze specific date
  python main.py --history    Open UI on the history screen
""",
    )
    parser.add_argument("--ui", action="store_true", help="Open TUI in new window")
    parser.add_argument("--ui-internal", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--date", metavar="MM/DD/YYYY", help="Analyze a specific date")
    parser.add_argument("--history", action="store_true", help="Open UI on history screen")
    args = parser.parse_args()

    if args.ui_internal or args.history:
        # Running inside the spawned window — start TUI directly
        from ui.app import run_ui
        run_ui(game_date=args.date)
    elif args.ui or _is_interactive():
        # Interactive session — open new window
        _launch_ui(args.date)
    else:
        # Called from scheduler/cron — run headless
        headless(game_date=args.date)


if __name__ == "__main__":
    main()
