from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from config import BANKROLL
from db.db_schema import get_db
from models.kelly import bet_amount
from results_tracker import ResultsTracker

STAT_LABELS = {"pts": "Puntos", "reb": "Rebotes", "ast": "Asistencias"}


class BetModal(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Cancel")]

    def __init__(self, bet: dict, **kwargs) -> None:
        super().__init__(**kwargs)
        self._bet = bet

    def compose(self) -> ComposeResult:
        bet = self._bet
        stat_label = STAT_LABELS.get(bet.get("stat", ""), "")
        suggested = bet_amount(bet.get("our_prob", 0.5), bet.get("odds", 2.0), BANKROLL)

        with Static(id="bet-dialog"):
            yield Label(
                f"Register Bet — {bet.get('player_name')} {bet.get('side')} {bet.get('line')} {stat_label}",
                id="bet-title",
            )
            yield Label(f"Edge: {bet.get('edge', 0) * 100:.1f}%  |  Kelly: {bet.get('kelly_pct', 0) * 100:.1f}%  |  Odds: {bet.get('odds', '')}")
            with Static(id="bet-amount-row"):
                yield Label("Amount ($):", id="bet-amount-label")
                yield Input(value=str(suggested), id="bet-amount-input", type="number")
            with Static(id="bet-footer"):
                yield Button("Confirm", id="btn-confirm", classes="primary")
                yield Button("Cancel", id="btn-cancel", classes="secondary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-confirm":
            self._save_bet()
        self.dismiss()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._save_bet()
        self.dismiss()

    def action_dismiss(self) -> None:
        self.dismiss()

    def _save_bet(self) -> None:
        try:
            amount_str = self.query_one("#bet-amount-input", Input).value
            amount = float(amount_str)
            bet = self._bet
            tracker = ResultsTracker(get_db())
            tracker.log_bet(
                player_name=bet.get("player_name", ""),
                stat=bet.get("stat", ""),
                line=bet.get("line", 0),
                side=bet.get("side", ""),
                odds=bet.get("odds", 0),
                kelly_pct=bet.get("kelly_pct", 0),
                amount=amount,
            )
            self.app.notify(f"Bet logged: ${amount:.2f}", severity="information")
        except Exception as e:
            self.app.notify(f"Error saving bet: {e}", severity="error")
