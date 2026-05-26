from textual.app import App

from ui.screens.main_screen import MainScreen

class NBAApp(App):
    CSS_PATH = "styles/terminal.tcss"  # relative to ui/app.py
    TITLE = "NBA Props Analyzer"
    SUB_TITLE = "Player Props · Value Detection · Claude Analysis"

    def __init__(self, game_date: str | None = None, **kwargs):
        super().__init__(**kwargs)
        self._game_date = game_date

    def on_mount(self) -> None:
        self.push_screen(MainScreen(game_date=self._game_date))


def run_ui(game_date: str | None = None) -> None:
    app = NBAApp(game_date=game_date)
    app.run()
