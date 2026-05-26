from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Label, Static

from config import BANKROLL
from db.db_schema import get_db
from models.kelly import bet_amount
from repositories.game_logs import GameLogsRepository
from ui.screens.bet_modal import BetModal

STAT_LABELS = {"pts": "Puntos", "reb": "Rebotes", "ast": "Asistencias"}


class DetailScreen(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("b", "register_bet", "Bet"),
    ]

    def __init__(self, bet: dict, **kwargs) -> None:
        super().__init__(**kwargs)
        self._bet = bet

    def compose(self) -> ComposeResult:
        bet = self._bet
        stat_label = STAT_LABELS.get(bet.get("stat", ""), bet.get("stat", ""))
        player = bet.get("player_name", "")
        opponent = bet.get("opponent_abbr", "")
        side = bet.get("side", "")
        line = bet.get("line", "")
        proj = bet.get("projection", "")
        std = bet.get("std", "")
        edge = bet.get("edge", 0)
        conf = bet.get("confidence", 0)
        our_prob = bet.get("our_prob", 0)
        implied_prob = 1 / bet.get("odds", 1) if bet.get("odds") else 0
        kelly = bet.get("kelly_pct", 0)
        amount = bet_amount(our_prob, bet.get("odds", 1), BANKROLL)
        narrative = bet.get("narrative", "Sin análisis narrativo disponible.")
        b2b = "⚡ Back-to-Back" if bet.get("b2b") else ""

        with Static(id="detail-dialog"):
            yield Label(
                f"🏀 {player}  vs {opponent}  {b2b}",
                id="detail-title",
            )
            with Static(id="detail-body"):
                yield Label("PROJECTION BREAKDOWN", classes="detail-section-title")
                yield Label(f"  Weighted avg (L{bet.get('n_games', 10)}):  {proj} {stat_label}", classes="detail-row")
                matchup_adj = bet.get("matchup_adj", 0)
                if matchup_adj:
                    sign = "+" if matchup_adj > 0 else ""
                    yield Label(f"  Matchup adj:          {sign}{matchup_adj:.3f}", classes="detail-row")
                yield Label(f"  B2B penalty:          {'-0.10' if bet.get('b2b') else '0.00'}", classes="detail-row")
                yield Label(f"  Final projection:     {proj} ± {std}", classes="detail-highlight")

                yield Label("LINE ANALYSIS", classes="detail-section-title")
                yield Label(f"  House line:           {line}", classes="detail-row")
                yield Label(f"  House implied prob:   {implied_prob * 100:.1f}%", classes="detail-row")
                yield Label(f"  Model estimated prob: {our_prob * 100:.1f}%", classes="detail-row")
                edge_sign = "+" if edge > 0 else ""
                edge_color = "bright_green" if edge >= 0.05 else "yellow"
                yield Label(
                    f"  Edge:                 {edge_sign}{edge * 100:.1f}%  ← {'VALUE BET' if edge >= 0.05 else 'MARGINAL'}",
                    classes="detail-highlight" if edge >= 0.05 else "detail-row",
                )

                yield Label("CLAUDE ANALYSIS", classes="detail-section-title")
                yield Label(f"  {narrative}", classes="detail-row")

                yield Label("SIZING", classes="detail-section-title")
                yield Label(f"  Confidence:  {conf}/10", classes="detail-row")
                yield Label(f"  Kelly:       {kelly * 100:.1f}%  →  ${amount} of ${BANKROLL:.0f} bankroll",
                            classes="detail-highlight")

                yield Label("LAST 5 GAMES", classes="detail-section-title")
                yield DataTable(id="detail-logs", show_cursor=False)

            with Static(id="detail-footer"):
                yield Button("Register Bet", id="btn-bet", classes="primary")
                yield Button("Back", id="btn-back", classes="secondary")

    def on_mount(self) -> None:
        self._load_logs()

    def _load_logs(self) -> None:
        try:
            db = get_db()
            repo = GameLogsRepository(db)
            pid = self._bet.get("player_id")
            if not pid:
                return
            logs = repo.get_recent(pid, n=5)
            table: DataTable = self.query_one("#detail-logs")
            table.add_columns("Date", "Matchup", "Min", "Pts", "Reb", "Ast")
            for log in logs:
                table.add_row(
                    str(log.get("date", ""))[:10],
                    log.get("matchup", ""),
                    str(log.get("min", "")),
                    Text(str(log.get("pts", "")), style="green"),
                    str(log.get("reb", "")),
                    str(log.get("ast", "")),
                )
        except Exception:
            pass

    def action_dismiss(self) -> None:
        self.dismiss()

    def action_register_bet(self) -> None:
        self.app.push_screen(BetModal(self._bet))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-bet":
            self.action_register_bet()
        elif event.button.id == "btn-back":
            self.dismiss()
