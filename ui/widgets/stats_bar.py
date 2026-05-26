from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static


class StatsBar(Widget):
    def compose(self) -> ComposeResult:
        yield Static("Games [bold blue]0[/]", id="stat-games", classes="stat-item")
        yield Static("Players [bold blue]0[/]", id="stat-players", classes="stat-item")
        yield Static("Value Bets [bold green]0[/]", id="stat-bets", classes="stat-item")
        yield Static("Time [bold]—[/]", id="stat-time", classes="stat-item")
        yield Static("[bold yellow]Ready[/]", id="stat-status", classes="stat-item")

    def update_stats(
        self,
        games: int = 0,
        players: int = 0,
        value_bets: int = 0,
        elapsed: str = "—",
        status: str = "Complete",
    ) -> None:
        self.query_one("#stat-games", Static).update(f"Games [bold blue]{games}[/]")
        self.query_one("#stat-players", Static).update(f"Players [bold blue]{players}[/]")
        bet_color = "bright_green" if value_bets > 0 else "green"
        self.query_one("#stat-bets", Static).update(f"Value Bets [bold {bet_color}]{value_bets}[/]")
        self.query_one("#stat-time", Static).update(f"Time [bold]{elapsed}[/]")
        self.set_status(status)

    def set_status(self, status: str) -> None:
        color = "green" if status == "Complete" else ("red" if "Error" in status else "yellow")
        self.query_one("#stat-status", Static).update(f"[bold {color}]{status}[/]")
