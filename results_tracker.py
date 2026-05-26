import logging

from config import BANKROLL
from utils import et_today, utc_now

logger = logging.getLogger(__name__)


class ResultsTracker:
    def __init__(self, db):
        self.col = db["results"]

    def log_bet(self, player_name: str, stat: str, line: float, side: str,
                odds: float, kelly_pct: float, amount: float, date: str | None = None) -> None:
        """Log a bet that was placed. outcome is filled later."""
        self.col.update_one(
            {"player_name": player_name, "stat": stat, "line": line, "side": side, "date": date or et_today()},
            {"$set": {
                "player_name": player_name,
                "stat": stat,
                "line": line,
                "side": side,
                "date": date or et_today(),
                "odds": odds,
                "kelly_pct": kelly_pct,
                "amount": amount,
                "outcome": None,     # "win" | "loss" — filled by record_outcome
                "actual": None,
                "pnl": None,
                "logged_at": utc_now(),
            }},
            upsert=True,
        )
        logger.info("Bet logged: %s %s %s %.1f @ %.2f ($%.2f)", side, player_name, stat, line, odds, amount)

    def record_outcome(self, player_name: str, stat: str, date: str, actual_value: float) -> dict | None:
        """Update a logged bet with the actual result once the game finishes."""
        bets = list(self.col.find({"player_name": player_name, "stat": stat, "date": date, "outcome": None}))
        if not bets:
            logger.warning("No open bet found for %s %s on %s", player_name, stat, date)
            return None

        updated = []
        for bet in bets:
            line = bet["line"]
            side = bet["side"]
            odds = bet["odds"]
            amount = bet["amount"]

            won = (side == "Over" and actual_value > line) or (side == "Under" and actual_value < line)
            pnl = amount * (odds - 1) if won else -amount

            self.col.update_one(
                {"_id": bet["_id"]},
                {"$set": {
                    "actual": actual_value,
                    "outcome": "win" if won else "loss",
                    "pnl": round(pnl, 2),
                    "settled_at": utc_now(),
                }},
            )
            updated.append({"side": side, "line": line, "outcome": "win" if won else "loss", "pnl": pnl})
            logger.info("Outcome recorded: %s %s %s (actual=%.1f) → %s $%.2f",
                        player_name, stat, side, actual_value, "WIN" if won else "LOSS", pnl)

        return updated

    def void_player_bets(self, player_name: str, date: str) -> int:
        """Mark all open bets for a player on a given date as 'void' (late scratch / injury)."""
        result = self.col.update_many(
            {"player_name": player_name, "date": date, "outcome": None},
            {"$set": {
                "outcome": "void",
                "voided_at": utc_now(),
                "void_reason": "injury_late_scratch",
            }},
        )
        n = result.modified_count
        if n:
            logger.info("Voided %d bets for %s on %s (injury_late_scratch)", n, player_name, date)
        return n

    def get_summary(self) -> dict:
        all_bets = list(self.col.find({"outcome": {"$ne": None}}))
        wins = [b for b in all_bets if b.get("outcome") == "win"]
        losses = [b for b in all_bets if b.get("outcome") == "loss"]
        net_pnl = sum(b.get("pnl", 0) for b in all_bets)
        total_wagered = sum(b.get("amount", 0) for b in all_bets)

        return {
            "initial_bankroll": BANKROLL,
            "total_bets": len(all_bets),
            "wins": len(wins),
            "losses": len(losses),
            "net_pnl": round(net_pnl, 2),
            "roi_pct": round((net_pnl / total_wagered * 100) if total_wagered > 0 else 0, 2),
            "total_wagered": round(total_wagered, 2),
        }
