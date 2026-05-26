from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Label, Static

from db.db_schema import get_db
from results_tracker import ResultsTracker

STAT_LABELS = {"pts": "Pts", "reb": "Reb", "ast": "Ast"}


class HistoryScreen(Screen):
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("u", "update_selected", "Update result"),
    ]

    def compose(self) -> ComposeResult:
        summary = self._load_summary()
        roi_color = "green" if summary["net_pnl"] >= 0 else "red"
        yield Label(
            f" BET HISTORY  |  ROI: [{roi_color}]{summary['roi_pct']:.1f}%[/]  "
            f"|  W/L: {summary['wins']}/{summary['losses']}  "
            f"|  P&L: [{roi_color}]${summary['net_pnl']:.2f}[/]  "
            f"|  Total: {summary['total_bets']} bets",
            id="history-header",
        )
        yield DataTable(id="history-table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self._load_table()

    def _load_summary(self) -> dict:
        try:
            return ResultsTracker(get_db()).get_summary()
        except Exception:
            return {"roi_pct": 0, "wins": 0, "losses": 0, "net_pnl": 0, "total_bets": 0}

    def _load_table(self) -> None:
        try:
            db = get_db()
            bets = list(db["results"].find({}).sort("logged_at", -1))
            table: DataTable = self.query_one("#history-table")
            table.add_columns("Date", "Player", "Bet", "Odds", "Amount", "Result", "P&L")
            for b in bets:
                outcome = b.get("outcome")
                pnl = b.get("pnl")
                if outcome == "win":
                    result_text = Text("WIN", style="bold bright_green")
                    pnl_text = Text(f"+${pnl:.2f}", style="bright_green")
                elif outcome == "loss":
                    result_text = Text("LOSS", style="bold red")
                    pnl_text = Text(f"-${abs(pnl):.2f}", style="red")
                else:
                    result_text = Text("PENDING", style="yellow")
                    pnl_text = Text("—", style="dim")

                table.add_row(
                    b.get("date", ""),
                    Text(b.get("player_name", ""), style="bold"),
                    f"{b.get('side')} {b.get('line')} {STAT_LABELS.get(b.get('stat',''), '')}",
                    str(b.get("odds", "")),
                    f"${b.get('amount', 0):.2f}",
                    result_text,
                    pnl_text,
                )
        except Exception:
            pass

    def action_dismiss(self) -> None:
        self.dismiss()

    def action_update_selected(self) -> None:
        self.app.notify("Manual result update: use results_tracker.record_outcome() in Python", severity="warning")
