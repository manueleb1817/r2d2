from rich.text import Text
from textual.app import ComposeResult
from textual.message import Message
from textual.widget import Widget
from textual.widgets import DataTable, Label, Static

STAT_LABELS = {"pts": "Pts", "reb": "Reb", "ast": "Ast"}


class PropSelected(Message):
    def __init__(self, bet: dict, **kwargs) -> None:
        super().__init__(**kwargs)
        self.bet = bet


class PropTable(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._bets: list[dict] = []

    def compose(self) -> ComposeResult:
        yield Label(" VALUE BETS", id="results-title")
        yield DataTable(id="prop-datatable", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        table: DataTable = self.query_one("#prop-datatable")
        table.add_columns("Player", "Stat", "Side", "Line", "Proj", "Edge", "Conf", "Rec")
        table.show_cursor = True

    def load_bets(self, bets: list[dict]) -> None:
        self._bets = sorted(bets, key=lambda b: b.get("edge", 0), reverse=True)
        table: DataTable = self.query_one("#prop-datatable")
        table.clear()

        for bet in self._bets:
            edge = bet.get("edge", 0)
            conf = bet.get("confidence", 0)
            is_bet = conf >= 6

            conf_style = "bright_green" if conf >= 7 else ("yellow" if conf >= 5 else "red")
            edge_style = "bright_green" if edge >= 0.10 else ("green" if edge >= 0.05 else "yellow")

            table.add_row(
                Text(bet.get("player_name", ""), style="bold"),
                Text(STAT_LABELS.get(bet.get("stat", ""), "?"), style="cyan"),
                Text(bet.get("side", ""), style="white"),
                Text(str(bet.get("line", "")), style="white"),
                Text(str(bet.get("projection", "")), style="green"),
                Text(f"{edge * 100:.1f}%", style=edge_style),
                Text(f"{conf}/10", style=conf_style),
                Text("★ BET" if is_bet else "○ PASS",
                     style="bold bright_green" if is_bet else "dim"),
            )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        row_idx = event.cursor_row
        if 0 <= row_idx < len(self._bets):
            self.post_message(PropSelected(self._bets[row_idx]))

    def get_selected_bet(self) -> dict | None:
        table: DataTable = self.query_one("#prop-datatable")
        idx = table.cursor_row
        if 0 <= idx < len(self._bets):
            return self._bets[idx]
        return None
